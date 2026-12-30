#!/usr/bin/env python3
"""Checks for hooks/groundwork_usage.py with synthetic transcripts; no Claude Code needed.

Run: python3 tests/test_turn_usage.py
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK = REPO_ROOT / "hooks" / "groundwork_usage.py"
sys.path.insert(0, str(REPO_ROOT / "hooks"))
import groundwork_tasks as gt  # noqa: E402

PASS = FAIL = 0


def check(name: str, condition: bool, detail: object = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


def row(rid, cwd, n=1, at="2026-12-28T10:00:00.000Z", session="s1", **more):
    return {"type": "assistant", "requestId": rid, "sessionId": session, "timestamp": at, "cwd": str(cwd),
            "effort": "high", "message": {"id": "m-" + rid, "model": "model-a", "content": [{"type": "text", "text": "x"}],
                                          "usage": {"input_tokens": n, "output_tokens": 1000 * n,
                                                    "cache_creation_input_tokens": 10 * n,
                                                    "cache_read_input_tokens": 100 * n}}, **more}


def write(path: Path, *entries, mode="w"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, mode) as f:
        f.write("".join(json.dumps(e) + "\n" for e in entries))


class Env:
    def __init__(self, tmp: Path):
        self.cfg = tmp / "cfg"
        self.ledger = self.cfg / "groundwork" / "telemetry" / "turn_usage.jsonl"
        self.repo = Path(os.path.realpath(tmp)) / "repo"
        self.repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GROUNDWORK_")}
        self.env["CLAUDE_CONFIG_DIR"] = os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)

    def stop(self, transcript, session="s1", raw=None, **extra):
        payload = json.dumps({"hook_event_name": "Stop", "transcript_path": str(transcript), "session_id": session})
        return subprocess.run([sys.executable, str(HOOK)], input=raw if raw is not None else payload,
                              capture_output=True, text=True, env={**self.env, **extra})

    def rows(self):
        return [json.loads(x) for x in self.ledger.read_text().splitlines()] if self.ledger.is_file() else []

    def total(self, field="input_tokens", **where):
        return sum(r[field] for r in self.rows() if all(r.get(k) == v for k, v in where.items()))

    def task(self, key, session, created, state=None, updated=None, **more):
        task = {"key": key, "session_id": session, "created_at": created, "state": state or gt.OPEN,
                "updated_at": updated or created, **more}
        gt._write_json(gt.task_file(str(self.repo), key), task)


def test_usage() -> None:
    at = 1798452000.0  # 2026-12-28T10:00:00Z
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(Path(tmp))
        t = Path(tmp) / "p" / "s1.jsonl"
        write(t, {"type": "user", "message": {"content": "secret prompt"}}, row("r1", e.repo, 1), row("r1", e.repo, 1),
              row("r2", e.repo, 2), {"type": "assistant", "message": {"model": "<synthetic>", "usage": {}}})
        r = e.stop(t)
        check("exit 0, silent", r.returncode == 0 and not r.stdout and not r.stderr, r.stderr)
        check("content-block rows of one request count once", e.total() == 3 and e.total("output_tokens") == 3000, e.rows())
        first = e.rows()[0]
        check("row carries repo, lower bound, untagged",
              first["repo"] == gt.repo_key(str(e.repo)) and first["coverage"] == "lower_bound" and first["task"] is None
              and first["compacted"] is False and first["kind"] == "turn" and first["effort"] == "high", first)
        check("no text or path recorded", "secret" not in e.ledger.read_text() and str(e.repo) not in e.ledger.read_text())
        check("owner-only record file", stat.S_IMODE(e.ledger.stat().st_mode) == 0o600)
        e.stop(t)
        check("repeated Stop adds nothing", len(e.rows()) == 1 and e.total() == 3, e.rows())

        write(t, {"type": "system", "subtype": "compact_boundary"}, row("r2", e.repo, 2), row("r3", e.repo, 4), mode="a")
        with open(t, "a") as f:
            f.write(json.dumps(row("r4", e.repo, 8)))  # no newline yet
        e.stop(t)
        check("after compaction: only new requests, flagged", e.total() == 7 and e.total(compacted=True) == 4, e.rows())
        with open(t, "a") as f:
            f.write("\n")
        write(t.with_suffix("") / "subagents" / "agent-a.jsonl", row("r5", e.repo, 16, agentId="a", isSidechain=True))
        e.stop(t)
        check("half-written line read later", e.total(agent="") == 15, e.rows())
        check("subagent usage kept apart from the main thread", e.total(agent="a") == 16, e.rows())

        fork = Path(tmp) / "p" / "s2.jsonl"
        write(fork, row("r1", e.repo, 1), row("r6", e.repo, 32, session="s2"))
        e.stop(fork, "s2")
        check("history copied into a resumed session counts once", e.total() == 63 and e.total(session="s2") == 32, e.rows())
        e.ledger.with_name(e.ledger.name + ".state.json").write_text("damaged")
        e.stop(t)
        check("lost offsets: re-read without double counting", e.total() == 63, e.rows())


def test_tasks() -> None:
    at = 1798452000.0
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(Path(tmp))
        t = Path(tmp) / "p" / "s1.jsonl"
        e.task("GW-1", "s1", at - 60)
        write(t, row("a", e.repo, 1), row("before", e.repo, 2, at="2026-12-28T09:00:00Z"))
        e.stop(t)
        check("one task bound to the session is tagged", e.total(task="GW-1") == 1, e.rows())
        check("requests before the task stay untagged", e.total(task=None) == 2, e.rows())
        e.task("GW-2", "s1", at - 60)
        write(t, row("b", e.repo, 4), mode="a")
        e.stop(t)
        check("two candidate tasks: untagged", e.total(task=None) == 6 and e.total(task="GW-2") == 0, e.rows())
        e.task("GW-2", "s1", at - 60, state=gt.COMPLETE, updated=at + 60, completed_at=at + 60)
        e.task("GW-1", "other", at - 60)
        write(t, row("c", e.repo, 8), row("d", e.repo, 16, at="2026-12-28T11:00:00Z"), mode="a")
        e.stop(t)
        check("a closed task keeps the usage from before it closed", e.total(task="GW-2") == 8, e.rows())
        check("usage after it closed is untagged", e.total(task=None) == 22, e.rows())
        write(t, row("n", Path(tmp) / "gone", 32), mode="a")
        e.stop(t)
        check("no repository: repo and task null", e.total(repo=None) == 32, e.rows())


def test_task_end() -> None:
    """A later note moves updated_at; only the completion or cancellation time ends a task."""
    at = 1798452000.0  # 2026-12-28T10:00:00Z
    later = "2026-12-28T10:05:00Z"
    ended = {"completed": {"state": gt.COMPLETE, "completed_at": at + 1},
             "cancelled": {"state": gt.CANCELLED, "history": [{"ts": at + 1, "event": "cancelled"}]},
             "closed, end unknown": {"state": gt.COMPLETE}}
    for name, how in ended.items():
        with tempfile.TemporaryDirectory() as tmp:
            e = Env(Path(tmp))
            t = Path(tmp) / "s1.jsonl"
            e.task("GW-1", "s1", at - 60, updated=at + 600, **how)
            write(t, row("during", e.repo, 1), row("after", e.repo, 2, at=later))
            e.stop(t)
            expected = 0 if name == "closed, end unknown" else 1
            check(f"{name}: only usage up to the end is tagged",
                  e.total(task="GW-1") == expected and e.total(task=None) == 3 - expected, e.rows())


def test_missing_usage() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(Path(tmp))
        t = Path(tmp) / "s1.jsonl"
        empty, zero = row("x", e.repo, 1), row("z", e.repo, 0)
        empty["message"]["usage"] = {}
        write(t, empty, zero)
        e.stop(t)
        check("an empty usage row is not recorded", [r["requests"] for r in e.rows()] == [["z"]], e.rows())
        write(t, row("x", e.repo, 3), mode="a")
        e.stop(t)
        check("its real usage is counted once when it arrives", e.total() == 3, e.rows())


def test_legacy_rows_cover_only_their_session() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(Path(tmp))
        e.ledger.parent.mkdir(parents=True)
        legacy = {"schema": 1, "kind": "turn", "session": "a", "ts_epoch": 1798455600.0, "input_tokens": 100}
        anonymous = {"schema": 1, "kind": "turn", "ts_epoch": 1798455600.0, "input_tokens": 100}
        e.ledger.write_text(json.dumps(legacy) + "\n" + json.dumps(anonymous) + "\n")
        t = Path(tmp) / "b.jsonl"
        write(t, row("b1", e.repo, 1, session="b"))
        e.stop(t, "b")
        e.stop(t, "b")
        added = [r for r in e.rows() if r.get("requests")]
        check("another session's earlier request is captured once", [r["requests"] for r in added] == [["b1"]], e.rows())


def test_edges() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(Path(tmp))
        t = Path(tmp) / "s1.jsonl"
        write(t, row("old", e.repo, 1, at="2026-12-10T10:00:00Z"), row("new", e.repo, 2))
        e.ledger.parent.mkdir(parents=True)
        legacy = {"schema": 1, "kind": "turn", "session": "s1", "ts_epoch": 1797000000.0, "input_tokens": 100}
        e.ledger.write_text(json.dumps(legacy) + "\nnot json\n")
        r = e.stop(t)
        added = [json.loads(x) for x in e.ledger.read_text().splitlines()[2:]]
        check("requests covered by rows without ids are not counted again",
              r.returncode == 0 and [x["requests"] for x in added] == [["new"]], (r.stderr, added))
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(Path(tmp))
        t = Path(tmp) / "s1.jsonl"
        write(t, row("x", e.repo, 1))
        check("telemetry off writes nothing", e.stop(t, GROUNDWORK_TELEMETRY="off").returncode == 0 and not e.rows())
        check("missing transcript: silent", e.stop(Path(tmp) / "none.jsonl").returncode == 0 and not e.rows())
        check("unreadable input: silent", e.stop(t, raw="{").returncode == 0 and not e.rows())
        blocked = Path(tmp) / "file"
        blocked.write_text("")
        r = e.stop(t, GROUNDWORK_TURN_USAGE_PATH=str(blocked / "u.jsonl"))
        check("write failure is reported, not hidden", r.returncode == 1 and "usage record failed" in r.stderr, r)


if __name__ == "__main__":
    test_usage()
    test_tasks()
    test_task_end()
    test_missing_usage()
    test_legacy_rows_cover_only_their_session()
    test_edges()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
