#!/usr/bin/env python3
"""Stop hook: per-request token usage from the session transcript into turn_usage.jsonl.

Reads the session transcript and its subagent transcripts (<transcript without .jsonl>/subagents/**/*.jsonl),
only the bytes added since the last run, and appends one row per (session, agent, model, effort, repo, task, day)
for requests not recorded before. A request is identified by `requestId` (else `message.id`) across all rows of the
record file, so repeated content-block rows, repeated Stops, resumed and copied transcripts and lost read offsets
count it once.

Row fields: schema, kind "turn", ts_epoch (newest request in the row), session, agent ("" for the main thread),
model, effort, repo (repository key, or null), task (ledger key, or null = untagged), input_tokens,
cache_creation_input_tokens, cache_read_input_tokens, output_tokens, requests (the request ids in the row),
compacted (the transcript had been compacted), coverage "lower_bound".

Coverage is always a lower bound: the transcript does not record every model call (compaction summaries and other
background calls), and a session's last reply can be written after its final Stop.

Task tag: set only when exactly one task of that repository is bound to the session (it recorded the task, or the
task's workflow lists its transcript) and had not completed or been cancelled when the request ran. Anything else is
untagged. The tag says which task the session held, not that the request worked on it.

No message text, command text or file path is recorded. Never blocks; a failure is reported (exit 1).
Disable with GROUNDWORK_TELEMETRY=off. Path override: GROUNDWORK_TURN_USAGE_PATH (read offsets are kept beside it).
"""
import contextlib
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import groundwork_tasks as gt
except Exception:
    gt = None  # partial install: rows are still recorded, without repo or task

TOKEN_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
EFFORT = re.compile(r"^[a-z]{1,16}$")


def default_path() -> Path:
    override = os.environ.get("GROUNDWORK_TURN_USAGE_PATH")
    if override:
        return Path(os.path.expanduser(override))
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    return base / "groundwork" / "telemetry" / "turn_usage.jsonl"


def epoch(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def request_of(entry: dict):
    """One request's usage from an assistant transcript row, or None."""
    message = entry.get("message")
    if entry.get("type") != "assistant" or not isinstance(message, dict):
        return None
    usage, rid = message.get("usage"), entry.get("requestId") or message.get("id")
    at = epoch(entry.get("timestamp"))
    if not isinstance(usage, dict) or not isinstance(rid, str) or at is None or message.get("model") == "<synthetic>":
        return None
    if usage.get("input_tokens") is None or usage.get("output_tokens") is None:
        return None  # nothing observed: leave the id open for a later row that has the counts
    tokens = [usage.get(k) or 0 for k in TOKEN_FIELDS]
    if not all(isinstance(n, int) and n >= 0 for n in tokens):
        return None
    effort = str(entry.get("effort") or "")
    return {"id": rid[:80], "at": at, "tokens": tokens, "session": str(entry.get("sessionId") or "")[:80],
            "agent": str(entry.get("agentId") or "")[:80], "model": str(message.get("model") or "unknown")[:60],
            "effort": effort if EFFORT.match(effort) else "", "cwd": str(entry.get("cwd") or "")}


def read_new(path: Path, mark: list):
    """(requests in the lines added since `mark` = [offset, compacted], the new mark)."""
    offset, compacted = mark
    if offset > path.stat().st_size:
        offset = 0  # rewritten file: read it again, request ids prevent double counting
    found = []
    with open(path, "rb") as f:
        f.seek(offset)
        for line in f:
            if not line.endswith(b"\n"):
                break  # still being written: read it next time
            offset += len(line)
            if b'"usage"' not in line and b"compact_boundary" not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            if entry.get("type") == "system" and entry.get("subtype") == "compact_boundary":
                compacted = True
            request = request_of(entry)
            if request:
                found.append(request)
    for request in found:
        request["compacted"] = compacted
    return found, [offset, compacted]


def recorded(path: Path):
    """(request ids already recorded, {(session, agent): newest time of rows that carry no ids}). Rows without ids
    come from an earlier writer of the same file; requests of that session up to that time may be in them, so they
    are not counted again. agent None: the row names no agent, so it covers the whole session. A row without a
    session covers nothing."""
    seen, floors = set(), {}
    if not path.is_file():
        return seen, floors
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                row = json.loads(line)
                if isinstance(row.get("requests"), list):
                    seen.update(row["requests"])
                elif isinstance(row.get("session"), str) and row["session"]:
                    source = (row["session"], row.get("agent"))
                    floors[source] = max(floors.get(source, 0.0), float(row["ts_epoch"]))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    return seen, floors


def ended(task: dict) -> float:
    """When a closed task ended, or 0 when the ledger does not say. updated_at moves with every later note."""
    if task.get("state") == gt.COMPLETE:
        return task.get("completed_at") or 0
    return next((h.get("ts") or 0 for h in reversed(task.get("history") or []) if h.get("event") == "cancelled"), 0)


def attribute(requests: list, transcript: str) -> None:
    """Set `repo` and `task` on each request (None when unknown)."""
    roots, tasks = {}, {}
    for r in requests:
        r["repo"] = r["task"] = None
        if gt is None or not r["cwd"]:
            continue
        if r["cwd"] not in roots:
            roots[r["cwd"]] = gt.repo_root(r["cwd"]) if os.path.isdir(r["cwd"]) else None
        root = roots[r["cwd"]]
        if not root:
            continue
        r["repo"] = gt.repo_key(root)
        if root not in tasks:
            tasks[root] = gt.load_tasks(root)
        keys = []
        for t in tasks[root]:
            workflow = t.get("workflow")
            bound = (r["session"] and t.get("session_id") == r["session"]) or (
                isinstance(workflow, dict) and transcript in workflow.get("sessions", []))
            if bound and t.get("created_at", 0) <= r["at"] and (gt.is_open(t) or r["at"] <= ended(t)):
                keys.append(t["key"])
        if len(keys) == 1:
            r["task"] = keys[0]


def rows_of(requests: list) -> list:
    rows = {}
    for r in requests:
        group = (r["session"], r["agent"], r["model"], r["effort"], r["repo"], r["task"],
                 time.strftime("%Y-%m-%d", time.localtime(r["at"])), r["compacted"])
        row = rows.get(group)
        if row is None:
            row = rows[group] = {"schema": 1, "kind": "turn", "ts_epoch": r["at"], "session": r["session"],
                                 "agent": r["agent"], "model": r["model"], "effort": r["effort"], "repo": r["repo"],
                                 "task": r["task"], **dict.fromkeys(TOKEN_FIELDS, 0), "requests": [],
                                 "compacted": r["compacted"], "coverage": "lower_bound"}
        row["ts_epoch"] = max(row["ts_epoch"], r["at"])
        for name, n in zip(TOKEN_FIELDS, r["tokens"]):
            row[name] += n
        row["requests"].append(r["id"])
    return list(rows.values())


@contextlib.contextmanager
def locked(path: Path):
    """Sessions share the record file, so their Stop hooks take turns."""
    fd = os.open(path.with_name(path.name + ".lock"), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def record(transcript: str, session_id: str) -> int:
    """Append rows for the requests not recorded yet; returns how many requests were added."""
    main_file = Path(transcript)
    if not transcript or not main_file.is_file():
        return 0
    files = [main_file, *sorted((main_file.with_suffix("") / "subagents").rglob("*.jsonl"))]
    path = default_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with locked(path):
        state_file = path.with_name(path.name + ".state.json")
        try:
            state = json.loads(state_file.read_text())
            assert isinstance(state, dict)
        except Exception:
            state = {}  # lost or damaged offsets: everything is read again and de-duplicated
        new = {}
        for f in files:
            key = hashlib.sha256(str(f).encode()).hexdigest()[:16]
            found, state[key] = read_new(f, state.get(key) or [0, False])
            for r in found:
                r["session"] = r["session"] or session_id
                old = new.get(r["id"])
                if old is None:
                    new[r["id"]] = r
                else:  # one row per content block: keep the largest count of each kind
                    old["tokens"] = [max(a, b) for a, b in zip(old["tokens"], r["tokens"])]
        if new:
            seen, floors = recorded(path)
            new = {i: r for i, r in new.items() if i not in seen and r["at"] > max(
                floors.get((r["session"], None), 0.0), floors.get((r["session"], r["agent"]), 0.0))}
        if new:
            attribute(list(new.values()), transcript)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write("".join(json.dumps(row) + "\n" for row in rows_of(list(new.values()))))
        # Offsets are saved after the rows: a crash in between re-reads, and the ids stop a second count.
        tmp = state_file.with_name(state_file.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(state, f)
        os.replace(tmp, state_file)
    return len(new)


def main() -> None:
    if os.environ.get("GROUNDWORK_TELEMETRY", "").lower() == "off":
        sys.exit(0)
    try:
        data = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)  # unreadable input: nothing to act on
    if not isinstance(data, dict):
        sys.exit(0)
    try:
        record(str(data.get("transcript_path") or ""), str(data.get("session_id") or "")[:80])
    except Exception as exc:
        # Advisory: never blocks, but a failure is reported (exit 1 shows a hook-failed notice) rather than hidden.
        print(f"Groundwork usage record failed ({type(exc).__name__}: {exc})", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
