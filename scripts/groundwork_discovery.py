#!/usr/bin/env python3
"""Groundwork discovery projection: one derived list of work, merged from several read-only sources.

The projection is not a task ledger. It never creates, changes or completes a task, calls no
provider, and holds no permission: selecting an item records the owner's choice and nothing else.

State: $CLAUDE_CONFIG_DIR/groundwork/discovery/projection.json (versioned; atomic replace under a
lock). A file that is unreadable or has an unknown schema version is refused and left untouched.

A source reader passes refresh() one result per source it tried:

  {"source": "github", "ok": True, "complete": True, "error": "", "records": [record, ...]}

ok=False    the read failed; records are ignored and known records are kept.
complete    True only when every page was read; only then is a record marked absent.
record      {"id": identity, "title", "url", "state", "revision", "next_action", "previous",
             "task_ref", "aliases": [...], "links": [...], "mentions": [...]}
  id        built with jira_id(), pr_id(), note_id(), groundwork_id() or run_id()
  aliases   other exact names for this record, such as jira_key()
  links     identities or aliases the reader verified as the same work; these merge
  mentions  unverified references; these only flag a possible match

A record with a bad id, list entry or value is skipped on its own and the read counts as partial; a
url that is not http(s) is dropped. A result without a records list is a failed read.

A task's "uncertain" entries are {"task", "reason", "count"}: one other task each, or, when more than
MAX_PEERS tasks share the reason, a single entry with task "" and the count of the others.

A source left out of a refresh is untouched. Standard library only.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import tempfile
import time
import unicodedata
from pathlib import Path

try:
    import fcntl
except ImportError:  # non-POSIX: no lock, atomic replace still holds
    fcntl = None

SCHEMA = 1

# Source name -> identity prefix. Order is field precedence: live systems before notes.
SOURCES = {"jira": "jira", "groundwork": "gw", "github": "pr", "spacelift": "run", "obsidian": "note"}
# One logical task never holds two different items of an anchor kind.
ANCHORS = {"jira": "jira", "jira-key": "jira", "gw": "gw"}

TEXT_FIELDS = ("title", "url", "state", "revision", "next_action", "previous", "task_ref")
LIST_FIELDS = ("aliases", "links", "mentions")
MAX_TEXT = 500
MAX_ID = 300
MAX_URL = 2000
MAX_LIST = 100
MAX_PEERS = 5
MIN_TITLE_MATCH = 12
WEB_URL = re.compile(r"https?://[^\s/]\S*", re.IGNORECASE)
UNSAFE_CATEGORIES = {"Cc", "Cf", "Cs", "Zl", "Zp"}  # controls, format/bidi characters, surrogates


class ProjectionError(Exception):
    """The stored projection cannot be used and must not be overwritten."""


# ---------------------------------------------------------------------------------------- identities
def jira_id(site: str, issue_id) -> str:
    return f"jira:{site.lower()}/{issue_id}"


def jira_key(site: str, key: str) -> str:
    return f"jira-key:{site.lower()}/{key.upper()}"


def pr_id(host: str, repo: str, number) -> str:
    return f"pr:{host.lower()}/{repo.lower()}#{int(number)}"


def note_id(reference: str) -> str:
    return f"note:{reference}"


def groundwork_id(repo: str, key: str) -> str:
    return f"gw:{repo}/{key}"


def run_id(stack: str, run: str) -> str:
    return f"run:{stack}/{run}"


def _kind(identity: str) -> str:
    return identity.split(":", 1)[0]


# ------------------------------------------------------------------------------------------- storage
def state_path() -> Path:
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    return base / "groundwork" / "discovery" / "projection.json"


def _empty() -> dict:
    return {"schema": SCHEMA, "sources": {}, "records": {}, "task_ids": {}, "selected": {}, "tasks": []}


def load(path: Path | None = None) -> dict:
    """The stored projection, or an empty one when none exists yet. Raises ProjectionError."""
    path = Path(path or state_path())
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty()
    except (OSError, ValueError) as e:
        raise ProjectionError(f"{path} is unreadable: {e}") from e
    version = data.get("schema") if isinstance(data, dict) else None
    if type(version) is not int or version != SCHEMA:
        raise ProjectionError(f"{path} has unknown schema version {version!r} (supported: {SCHEMA})")
    for key, empty in _empty().items():
        if not isinstance(data.get(key), type(empty)):
            raise ProjectionError(f"{path}: '{key}' is missing or has the wrong type")
    if not _well_formed(data):
        raise ProjectionError(f"{path} has a malformed entry")
    return data


def _strings(item, *names) -> bool:
    return isinstance(item, dict) and all(isinstance(item.get(n), str) for n in names)


def _well_formed(data: dict) -> bool:
    for name, status in data["sources"].items():
        if not (name in SOURCES and _strings(status, "error", "last_attempt")
                and isinstance(status.get("ok"), bool) and isinstance(status.get("complete"), bool)
                and isinstance(status.get("last_success"), (str, type(None)))):
            return False
    for identity, record in data["records"].items():
        if not (_strings(record, "id", "source", "last_read", *TEXT_FIELDS) and record["id"] == identity
                and record["source"] in data["sources"] and isinstance(record.get("present"), bool)
                and all(isinstance(record.get(n), list) and all(isinstance(v, str) for v in record[n])
                        for n in LIST_FIELDS)):
            return False
    for task in data["tasks"]:
        if not (_strings(task, "id", "title", "state", "next_action", "previous", "task_ref")
                and isinstance(task.get("selected"), bool) and isinstance(task.get("uncertain"), list)
                and isinstance(task.get("sources"), list) and task["sources"]
                and all(_strings(x, "id", "source") and x["id"] in data["records"] for x in task["sources"])):
            return False
    return all(isinstance(v, str) for v in data["task_ids"].values())


def _write(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _update(path: Path | None):
    """Locked read-modify-write; nothing is written if the body raises."""
    path = Path(path or state_path())
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path.with_name(".lock"), "a") as lock:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        data = load(path)
        yield data
        _write(path, data)


# ------------------------------------------------------------------------------------------- refresh
def _unsafe(char: str) -> bool:
    return unicodedata.category(char) in UNSAFE_CATEGORIES or 0xE0000 <= ord(char) <= 0xE007F


def _text(value) -> str:
    if value is None:
        return ""
    return " ".join("".join(" " if _unsafe(c) else c for c in str(value)).split())[:MAX_TEXT]


def _identity(value) -> bool:
    return (isinstance(value, str) and ":" in value and len(value) <= MAX_ID
            and not any(_unsafe(c) for c in value))


def _url(value) -> str:
    if not isinstance(value, str) or len(value) > MAX_URL or any(_unsafe(c) for c in value):
        return ""
    return value if WEB_URL.fullmatch(value) else ""


def _record(source: str, raw) -> dict | None:
    """The sanitised record, or None when it cannot be trusted."""
    if not isinstance(raw, dict):
        return None
    identity = raw.get("id")
    prefix = SOURCES[source] + ":"
    if not _identity(identity) or not identity.startswith(prefix) or identity == prefix:
        return None
    out = {"id": identity, "source": source}
    for name in TEXT_FIELDS:
        value = raw.get(name)
        if not isinstance(value, (str, int, float, type(None))):
            return None
        try:
            out[name] = _url(value) if name == "url" else _text(value)
        except ValueError:  # an integer too large to print
            return None
    for name in LIST_FIELDS:
        values = raw.get(name)
        values = [] if values is None else values
        if not isinstance(values, list) or len(values) > MAX_LIST or not all(map(_identity, values)):
            return None
        out[name] = sorted({v for v in values if v != identity})
    return out


def _apply(data: dict, result: dict, now: str, new: list, changed: list) -> None:
    source = result.get("source")
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r} (known: {sorted(SOURCES)})")
    status = data["sources"].setdefault(source, {"last_success": None})
    status["last_attempt"] = now
    listed = result.get("records")
    if result.get("ok") is not True or not isinstance(listed, list):
        missing = "result has no records list" if result.get("ok") is True else "read failed"
        status.update(ok=False, complete=False, error=_text(result.get("error")) or missing)
        return

    records, rejected = {}, 0
    for raw in listed:
        record = _record(source, raw)
        if record is None:
            rejected += 1
        else:
            records[record["id"]] = record
    complete = result.get("complete") is True and not rejected
    error = f"{rejected} malformed record(s) skipped" if rejected else _text(result.get("error"))
    status.update(ok=True, complete=complete, error=error, last_success=now)

    for identity, record in records.items():
        old = data["records"].get(identity)
        if old is None:
            new.append(identity)
        elif any(old.get(k) != record[k] for k in TEXT_FIELDS + LIST_FIELDS):
            changed.append(identity)
        data["records"][identity] = dict(record, present=True, last_read=now)
    if complete:
        for identity, old in data["records"].items():
            if old["source"] == source and identity not in records:
                old["present"] = False


def refresh(results: list, path: Path | None = None, now: str | None = None) -> dict:
    """Apply source results and rebuild the task list. Returns {"new": [...], "changed": [...]}:
    the record identities that need interpretation; both are empty when nothing changed."""
    now = now or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    new: list = []
    changed: list = []
    with _update(path) as data:
        for result in results:
            _apply(data, result, now, new, changed)
        _rebuild(data)
    return {"new": sorted(new), "changed": sorted(changed)}


# ------------------------------------------------------------------------------------------- merging
def _components(nodes, edges) -> list:
    near = {n: set() for n in nodes}
    for a, b in edges:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    seen, out = set(), []
    for start in sorted(near):
        if start in seen:
            continue
        group, stack = [], [start]
        seen.add(start)
        while stack:
            node = stack.pop()
            group.append(node)
            for other in near[node] - seen:
                seen.add(other)
                stack.append(other)
        out.append(sorted(group))
    return out


def _conflict(identities) -> bool:
    kinds = [ANCHORS[_kind(i)] for i in identities if _kind(i) in ANCHORS]
    return len(kinds) != len(set(kinds))


def _aliases(records: dict) -> dict:
    owners: dict = {}
    for identity in sorted(records):
        for alias in records[identity]["aliases"]:
            owners.setdefault(alias, []).append(identity)
    return owners


def _group(records: dict):
    """Returns (groups of record identities, {(reason, subject): identities that may be the same})."""
    owners = _aliases(records)
    uncertain: dict = {}

    def flag(reason: str, subject, identities) -> None:
        uncertain.setdefault((reason, subject), set()).update(i for i in identities if i in records)

    def resolve(name: str) -> list:
        return [name] if name in records else owners.get(name) or [name]

    def shared(reason: str, name: str, identity: str, targets: list) -> None:
        if (reason, name) not in uncertain:
            flag(reason, name, targets)
        flag(reason, name, (identity,))

    edges = set()
    for identity, record in records.items():
        for link in record["links"]:
            targets = resolve(link)
            if len(targets) == 1:
                edges.add(tuple(sorted((identity, targets[0]))))
            else:
                shared("link matches more than one item", link, identity, targets)

    # A record connected to two anchors of one kind (a PR for two issues) merges with neither.
    near: dict = {}
    for a, b in edges:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    hubs = {node for node, others in near.items() if _kind(node) not in ANCHORS and _conflict(others)}
    for hub in hubs:
        for other in near[hub]:
            flag("linked to more than one task", (hub, other), (hub, other))
    edges = {e for e in edges if not hubs.intersection(e)}
    # A direct link between two anchors of one kind is not a merge either.
    for a, b in list(edges):
        if _conflict((a, b)):
            flag("linked, but separate items", (a, b), (a, b))
            edges.discard((a, b))

    groups = []
    for component in _components(records, edges):
        members = [i for i in component if i in records]
        if _conflict(component):
            flag("indirectly linked to more than one task", component[0], members)
            groups.extend([m] for m in members)
        elif members:
            groups.append(members)

    for identity, record in records.items():
        for mention in record["mentions"]:
            targets = resolve(mention)
            if len(targets) == 1:
                pair = (identity, targets[0])
                flag("mentioned but not verified", pair, pair)
            else:
                shared("mentioned but not verified", mention, identity, targets)
    for identity, record in records.items():
        if len(record["title"]) >= MIN_TITLE_MATCH:
            flag("same title", record["title"].casefold(), (identity,))
    return groups, uncertain


def _rank(record: dict):
    return (not record["present"], list(SOURCES).index(record["source"]), record["id"])


def _rebuild(data: dict) -> None:
    records = data["records"]
    groups, uncertain = _group(records)
    ids = data["task_ids"]
    used: set = set()
    task_of: dict = {}
    tasks = []
    # Larger groups choose first, so a split leaves the existing id with most of the work.
    for members in sorted(groups, key=lambda g: (-len(g), g)):
        ordered = sorted((records[m] for m in members), key=_rank)
        task_id = next((ids[r["id"]] for r in ordered if r["id"] in ids and ids[r["id"]] not in used), None)
        salt = 0
        while task_id is None or (task_id in used):
            task_id = "d-" + hashlib.sha256(f"{ordered[0]['id']}\0{salt}".encode()).hexdigest()[:12]
            salt += 1
        used.add(task_id)
        task = {"id": task_id}
        for name in ("title", "state", "next_action", "previous", "task_ref"):
            task[name] = next((r[name] for r in ordered if r[name]), "")
        task["sources"] = [{k: r[k] for k in ("id", "source", "url", "revision", "present", "last_read")}
                           for r in ordered]
        stale = {r["source"] for r in ordered if data["sources"][r["source"]]["ok"] is not True}
        task["stale_sources"] = sorted(stale)
        task["selected"] = any(r["id"] in data["selected"] for r in ordered)
        for record in ordered:
            ids[record["id"]] = task_id
            task_of[record["id"]] = task
        tasks.append(task)

    entries: dict = {}
    for (reason, _), identities in uncertain.items():
        peers = {task_of[i]["id"] for i in identities}
        if len(peers) < 2:
            continue
        for mine in peers:
            found = entries.setdefault(mine, set())
            if len(peers) > MAX_PEERS:
                found.add(("", reason, len(peers) - 1))
            else:
                found.update((other, reason, 1) for other in peers if other != mine)
    for task in tasks:
        task["uncertain"] = [{"task": other, "reason": reason, "count": count}
                             for other, reason, count in sorted(entries.get(task["id"], ()))]
    data["tasks"] = sorted(tasks, key=lambda t: (t["sources"][0]["id"], t["id"]))


# ------------------------------------------------------------------------------------ read interface
def view(path: Path | None = None) -> dict:
    """{"schema", "tasks", "sources"}. Every known source is listed. `state` is ok, partial, stale
    (failed; showing the last success), unavailable (failed; never succeeded) or never_read.
    `count` is None whenever an empty result could not be trusted as zero."""
    data = load(path)
    sources = {}
    for name in SOURCES:
        status = data["sources"].get(name)
        known = sum(1 for r in data["records"].values() if r["source"] == name and r["present"])
        if status is None:
            state = "never_read"
        elif not status["ok"]:
            state = "stale" if status["last_success"] else "unavailable"
        else:
            state = "ok" if status["complete"] else "partial"
        sources[name] = {
            "state": state,
            "count": known if state == "ok" else (known or None),
            "last_success": (status or {}).get("last_success"),
            "last_attempt": (status or {}).get("last_attempt"),
            "error": (status or {}).get("error", ""),
        }
    return {"schema": SCHEMA, "tasks": data["tasks"], "sources": sources}


def _set_selected(task_id: str, selected: bool, path: Path | None) -> None:
    with _update(path) as data:
        task = next((t for t in data["tasks"] if t["id"] == task_id), None)
        if task is None:
            raise KeyError(task_id)
        for source in task["sources"]:
            if selected:
                data["selected"][source["id"]] = True
            else:
                data["selected"].pop(source["id"], None)
        task["selected"] = selected


def select(task_id: str, path: Path | None = None) -> None:
    """Record that the owner chose this item. It approves no plan and grants no write."""
    _set_selected(task_id, True, path)


def deselect(task_id: str, path: Path | None = None) -> None:
    _set_selected(task_id, False, path)


def tracked(source: str, path: Path | None = None) -> list:
    """What a reader must re-read even when its filter no longer returns it: every record of a
    selected item or of an item with a Groundwork task, and whatever those records link to in this
    source, including items never read (for Jira these can be jira_key() aliases)."""
    data = load(path)
    records = data["records"]
    owners = _aliases(records)
    kinds = {kind for kind, anchor in ANCHORS.items() if anchor == SOURCES[source]} | {SOURCES[source]}
    out = set()
    for task in data["tasks"]:
        if not (task["selected"] or any(x["source"] == "groundwork" for x in task["sources"])):
            continue
        for item in task["sources"]:
            if item["source"] == source:
                out.add(item["id"])
            for link in records[item["id"]]["links"]:
                if _kind(link) in kinds:
                    out.update([link] if link in records else owners.get(link) or [link])
    return sorted(out)
