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
MIN_TITLE_MATCH = 12
CONTROL = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]")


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
    return data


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
def _text(value) -> str:
    if value is None:
        return ""
    return " ".join(CONTROL.sub(" ", str(value)).split())[:MAX_TEXT]


def _record(source: str, raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    identity = raw.get("id")
    prefix = SOURCES[source] + ":"
    if not isinstance(identity, str) or not identity.startswith(prefix) or identity == prefix:
        return None
    if CONTROL.search(identity):
        return None
    out = {"id": identity, "source": source}
    for name in TEXT_FIELDS:
        out[name] = _text(raw.get(name))
    for name in LIST_FIELDS:
        values = raw.get(name) or []
        if not isinstance(values, list):
            return None
        out[name] = sorted({v for v in values if isinstance(v, str) and ":" in v and v != identity})
    return out


def _apply(data: dict, result: dict, now: str, new: list, changed: list) -> None:
    source = result.get("source")
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r} (known: {sorted(SOURCES)})")
    status = data["sources"].setdefault(source, {"last_success": None})
    status["last_attempt"] = now
    if result.get("ok") is not True:
        status.update(ok=False, complete=False, error=_text(result.get("error")) or "read failed")
        return

    records, rejected = {}, 0
    for raw in result.get("records") or []:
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


def _group(records: dict):
    """Returns (groups of record identities, {(identity, identity): reason} uncertain pairs)."""
    owners: dict = {}
    for identity, record in records.items():
        for alias in record["aliases"]:
            owners.setdefault(alias, set()).add(identity)

    uncertain: dict = {}

    def flag(a: str, b: str, reason: str) -> None:
        if a != b and a in records and b in records:
            uncertain.setdefault(tuple(sorted((a, b))), reason)

    def resolve(name: str) -> list:
        if name in records:
            return [name]
        return sorted(owners.get(name, ())) or [name]

    edges = set()
    for identity, record in records.items():
        for link in record["links"]:
            targets = resolve(link)
            if len(targets) == 1:
                edges.add(tuple(sorted((identity, targets[0]))))
            else:
                for target in targets:
                    flag(identity, target, "link matches more than one item")

    # A record connected to two anchors of one kind (a PR for two issues) merges with neither.
    near: dict = {}
    for a, b in edges:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    hubs = {node for node, others in near.items() if _kind(node) not in ANCHORS and _conflict(others)}
    for hub in hubs:
        for other in near[hub]:
            flag(hub, other, "linked to more than one task")
    edges = {e for e in edges if not hubs.intersection(e)}
    # A direct link between two anchors of one kind is not a merge either.
    for a, b in list(edges):
        if _conflict((a, b)):
            flag(a, b, "linked, but separate items")
            edges.discard((a, b))

    groups = []
    for component in _components(records, edges):
        members = [i for i in component if i in records]
        if _conflict(component):
            for a in members:
                for b in members:
                    flag(a, b, "indirectly linked to more than one task")
            groups.extend([m] for m in members)
        elif members:
            groups.append(members)

    for identity, record in records.items():
        for mention in record["mentions"]:
            for target in resolve(mention):
                flag(identity, target, "mentioned but not verified")
    titles: dict = {}
    for identity, record in records.items():
        if len(record["title"]) >= MIN_TITLE_MATCH:
            titles.setdefault(record["title"].casefold(), []).append(identity)
    for same in titles.values():
        for a in same:
            for b in same:
                flag(a, b, "same title")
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
        task["uncertain"] = []
        for record in ordered:
            ids[record["id"]] = task_id
            task_of[record["id"]] = task
        tasks.append(task)

    for (a, b), reason in sorted(uncertain.items()):
        for mine, theirs in ((a, b), (b, a)):
            entry = {"task": task_of[theirs]["id"], "reason": reason}
            if task_of[mine] is not task_of[theirs] and entry not in task_of[mine]["uncertain"]:
                task_of[mine]["uncertain"].append(entry)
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
    """Identities a reader must re-read even when its filter no longer returns them: every record
    of a selected item, or of an item that has a Groundwork task."""
    out = []
    for task in load(path)["tasks"]:
        if task["selected"] or any(s["source"] == "groundwork" for s in task["sources"]):
            out.extend(s["id"] for s in task["sources"] if s["source"] == source)
    return sorted(out)
