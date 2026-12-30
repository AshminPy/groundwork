#!/usr/bin/env python3
"""Tests for evidence receipts (openspec/changes/core-evidence-receipts/): PostToolUse saves a receipt per tool
result; Stop blocks a verified reply that no receipt backs; completion and pull requests need receipts on the code.

Run: python3 tests/test_evidence_receipts.py   (or: python3 -m pytest tests -q)
Hooks run as Claude Code runs them (JSON on stdin) in temporary git repositories, with CLAUDE_CONFIG_DIR in a
temporary directory. No cloud command is ever run: live-system commands appear only as text in hook payloads.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS = REPO_ROOT / "hooks"
GATE = HOOKS / "groundwork_task_gate.py"
REPLY = HOOKS / "groundwork_reply_check.py"
TASKS = HOOKS / "groundwork_tasks.py"
sys.path.insert(0, str(HOOKS))
import groundwork_task_gate as gate  # noqa: E402
import groundwork_tasks as gt  # noqa: E402

PASS = FAIL = 0
_FAILURES: list[str] = []
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
META = "`Harness metadata · Groundwork 2.9.1 · VALIDATE · single agent · evidence: {ev} · validation: {val}`"


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {detail}")


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **GIT_ENV}).stdout


def make_repo(base: Path) -> Path:
    repo = base / "repo"
    (repo / "src").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "src" / "app.py").write_text("x = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def reply(ev: str, val: str, extra: str = "") -> str:
    return f"Done.\n\nTechnical details\n- Tests: ran{extra}\n\n{META.format(ev=ev, val=val)}"


class Env:
    def __init__(self, base: Path):
        self.base = base
        self.cfg = base / "claude"
        self.cfg.mkdir(parents=True)
        self.env = {**os.environ, **GIT_ENV, "CLAUDE_CONFIG_DIR": str(self.cfg),
                    "GROUNDWORK_TOOL_TELEMETRY_PATH": str(base / "tool_events.jsonl")}
        for k in ("GROUNDWORK_TASK_GATE", "GROUNDWORK_REPLY_CHECK"):
            self.env.pop(k, None)

    def run(self, hook: Path, payload: dict):
        r = subprocess.run([sys.executable, str(hook)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=60, env=self.env)
        out = r.stdout.strip()
        return json.loads(out) if out else None

    def post(self, repo: Path, tool: str, tool_input: dict, failed: bool = False, session: str = "s1", **extra):
        payload = {"hook_event_name": "PostToolUseFailure" if failed else "PostToolUse", "cwd": str(repo),
                   "session_id": session, "tool_name": tool, "tool_input": tool_input, **extra}
        if failed:
            payload["error"] = "Exit code 2"
        else:
            payload.setdefault("tool_response", {"stdout": "", "stderr": ""})
        return self.run(GATE, payload)

    def pre(self, repo: Path, tool: str, tool_input: dict, session: str = "s1"):
        return self.run(GATE, {"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": session,
                               "tool_name": tool, "tool_input": tool_input})

    def receipts(self, session: str = "s1") -> list:
        p = self.cfg / "groundwork" / "state" / "receipts" / f"{session}.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def turn(self, repo: Path, session: str = "s1"):
        self.run(REPLY, {"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": session,
                         "prompt": "check it"})

    def stop(self, repo: Path, text: str, tools=("Bash",), session: str = "s1", active: bool = False):
        lines = [{"type": "user", "message": {"role": "user", "content": "check it"}}]
        for t in tools:
            lines.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": t, "input": {}}]}})
            lines.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x",
                                                                    "content": "ok"}]}})
        tp = self.base / "t.jsonl"
        tp.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        return self.run(REPLY, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": session,
                                "transcript_path": str(tp), "stop_hook_active": active, "last_assistant_message": text})

    def cli(self, cwd: Path, *args: str):
        return subprocess.run([sys.executable, str(TASKS), *args], cwd=cwd, capture_output=True, text=True,
                              timeout=60, env=self.env)


def blocked(out) -> str:
    return (out or {}).get("reason", "") if (out or {}).get("decision") == "block" else ""


def test_receipts_recorded() -> None:
    print("PostToolUse saves a compact receipt per tool result")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.turn(repo)
        env.post(repo, "Bash", {"command": "python3 -m pytest -q"})
        env.post(repo, "Bash", {"command": "python3 -m pytest -q"}, failed=True)
        env.post(repo, "Bash", {"command": "sleep 100", "run_in_background": True})
        env.post(repo, "Read", {"file_path": str(repo / "src" / "app.py")})
        env.post(repo, "Bash", {"command": "gcloud compute instances describe vm-1 --project=my-proj-1 --zone us-c1-a"})
        env.post(repo, "Bash", {"command": "kubectl --context ctx-1 -n ns-a get pods"})
        env.post(repo, "mcp__gcp__list_instances", {"project": "my-proj-2"}, tool_response={"content": []})
        env.post(repo, "mcp__gcp__list_instances", {"project": "my-proj-3"}, tool_response={"isError": True})
        env.post(repo, "ToolSearch", {"query": "x"})
        rs = env.receipts()
        check("one receipt per tool result, bookkeeping skipped", len(rs) == 8, str(len(rs)))
        r = rs[0]
        fp = gt.fingerprint(str(repo), {})
        check("tool, target, status, revision, time and turn recorded",
              r["tool"] == "Bash" and r["target"]["kind"] == "repo" and r["status"] == "ok" and
              r["revision"]["fp"] == fp and len(r["revision"]["head"]) == 40 and r["ts"] > 0 and r["turn"], str(r))
        check("a failure is an error with its exit code", rs[1]["status"] == "error" and rs[1].get("exit") == 2)
        check("a background start is not a success", rs[2]["status"] == "started")
        check("a file read targets its repository path", rs[3]["target"].get("path") == "src/app.py")
        check("a cloud command records its project and resource", rs[4]["target"]["kind"] == "live" and
              "project=my-proj-1" in rs[4]["target"]["id"] and "vm-1" in rs[4]["target"]["id"], rs[4]["target"]["id"])
        check("a cluster command records context and namespace", "context=ctx-1" in rs[5]["target"]["id"] and
              "n=ns-a" in rs[5]["target"]["id"])
        check("an MCP call is a live target with its identity", rs[6]["target"]["kind"] == "live" and
              "project=my-proj-2" in rs[6]["target"]["id"])
        check("an MCP error result is not a success", rs[7]["status"] == "error")
        st = (env.cfg / "groundwork" / "state" / "receipts" / "s1.jsonl").stat()
        check("the store is owner-only", oct(st.st_mode & 0o777) == "0o600", oct(st.st_mode & 0o777))
        env.pre(repo, "Bash", {"command": "touch b.txt"})
        (repo / "b.txt").write_text("")
        env.post(repo, "Bash", {"command": "touch b.txt"})
        records = list((env.cfg / "groundwork" / "tasks").glob("*/GW-1.json"))
        on_task = json.loads(records[0].read_text())["evidence"].get("receipts", []) if records else []
        check("receipts are also kept on the bound task", len(on_task) == 1 and on_task[0]["cmd"] == "touch b.txt",
              str(on_task))
        check("revision changes with the content", env.receipts()[-1]["revision"]["fp"] != fp)
    finish()


def test_stop_enforcement() -> None:
    print("Stop: a verified reply needs a matching receipt; limits and conceptual replies pass")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.turn(repo)
        check("conceptual reply, no tools: untouched", env.stop(repo, "Terraform state maps config to real objects.",
                                                                tools=()) is None)
        out = env.stop(repo, reply("repo, tests", "verified"))
        check("verified with no receipt: blocked with a reason", "no successful command" in blocked(out) and
              "not backed by a tool receipt" in blocked(out), str(out))
        check("asks once: a continuation is not checked again",
              env.stop(repo, reply("repo, tests", "verified"), active=True) is None)
        check("partial with the gap stated passes", env.stop(repo, reply("repo, tests", "partial")) is None)
        check("not verified passes", env.stop(repo, reply("repo", "not verified")) is None)
        env.post(repo, "Bash", {"command": "python3 -m pytest -q"}, failed=True)
        check("a failed run does not back it", blocked(env.stop(repo, reply("repo, tests", "verified"))) != "")
        env.post(repo, "Bash", {"command": "python3 -m pytest -q"})
        check("a successful run on the current code backs it", env.stop(repo, reply("repo, tests", "verified")) is None)
        (repo / "src" / "app.py").write_text("x = 2\n")
        out = env.stop(repo, reply("repo, tests", "verified"))
        check("code changed after the run: blocked", "current code" in blocked(out), str(out))
        env.post(repo, "Read", {"file_path": str(repo / "src" / "app.py")})
        check("a read is not a test run", "no successful command" in blocked(env.stop(repo, reply("repo, tests", "verified"))))
        check("a read backs a repo claim without tests", env.stop(repo, reply("repo", "verified")) is None)
        cite = ("Done.\n\nTechnical details\n- Tests: ran\n\nEvidence & references\n- `src/app.py:1`\n\n"
                + META.format(ev="docs", val="complete"))
        (repo / "src" / "app.py").write_text("x = 3\n")
        check("citing a repository file with no receipt on the current code: blocked",
              blocked(env.stop(repo, cite)) != "")
    finish()


def test_live_enforcement() -> None:
    print("Stop: live-system evidence must be fresh and match the target")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.turn(repo)
        live = reply("runtime", "verified", "\n- Resource / environment: project `my-proj-1`, production")
        check("no live receipt: blocked", "live system" in blocked(env.stop(repo, live)))
        env.post(repo, "Bash", {"command": "gcloud compute instances describe vm-1 --project=my-proj-1"})
        check("fresh receipt on the named target: passes", env.stop(repo, live) is None)
        other = reply("runtime", "verified", "\n- Resource / environment: project other-proj-9")
        check("a different target: blocked", "other-proj-9" in blocked(env.stop(repo, other)))
        store = env.cfg / "groundwork" / "state" / "receipts" / "s1.jsonl"
        rows = [json.loads(x) for x in store.read_text().splitlines()]
        for r in rows:
            r["ts"] -= 3 * 3600
            r["turn"] = "earlier"
        store.write_text("".join(json.dumps(r) + "\n" for r in rows))
        check("an old live receipt from an earlier turn: blocked", "live system" in blocked(env.stop(repo, live)))
        (env.cfg / "groundwork" / "config.json").write_text(json.dumps({"evidence": {"live_fresh_minutes": 600}}))
        check("the freshness window comes from config", env.stop(repo, live) is None)
        (env.cfg / "groundwork" / "config.json").write_text(json.dumps({"evidence": {"live_fresh_minutes": "x"}}))
        check("an invalid window falls back to 30 minutes", "30 minutes" in blocked(env.stop(repo, live)))
    finish()


def test_protected_transitions() -> None:
    print("completion and pull requests need receipts on the code")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.pre(repo, "Write", {"file_path": str(repo / "src" / "b.py"), "content": "y = 1\n"})
        (repo / "src" / "b.py").write_text("y = 1\n")
        env.post(repo, "Write", {"file_path": str(repo / "src" / "b.py"), "content": "y = 1\n"})
        r = env.cli(repo, "complete", "GW-1")
        check("a file write alone does not complete a task", r.returncode == 1 and "no command ran" in r.stderr,
              r.stdout + r.stderr)
        env.post(repo, "Bash", {"command": "python3 -m pytest -q"}, failed=True)
        check("a failed command does not complete it", env.cli(repo, "complete", "GW-1").returncode == 1)
        env.post(repo, "Bash", {"command": "python3 -m pytest -q"})
        r = env.cli(repo, "complete", "GW-1")
        check("a successful command on the final code completes it", r.returncode == 0, r.stdout + r.stderr)

        (repo / "src" / "c.py").write_text("z = 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "c")

        def decision(out):
            return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")
        out = env.pre(repo, "Bash", {"command": "gh pr ready 7"})
        check("pr ready, no successful run on the committed code: denied", decision(out) == "deny", str(out))
        check("the denial says why", "no command ran successfully" in str(out))
        out = env.pre(repo, "Bash", {"command": "gh pr ready 7 --undo"})
        check("pr ready --undo is not judged", decision(out) != "deny", str(out))
        out = env.pre(repo, "Bash", {"command": "gh pr ready 7"}, session="no-store")
        check("a session with no receipt store is not judged (as before)", decision(out) != "deny", str(out))
        env.post(repo, "Bash", {"command": "python3 -m pytest -q"})
        out = env.pre(repo, "Bash", {"command": "gh pr ready 7"})
        check("pr ready after a successful run on the code: not denied", decision(out) != "deny", str(out))
        os.environ["CLAUDE_CONFIG_DIR"] = str(env.cfg)
        try:
            gate._SESSION_ID = "s1"
            check("pr create: a receipt at the commit's fingerprint passes",
                  gate.pr_receipt_problem(str(repo), "HEAD") is None)
            (repo / "src" / "d.py").write_text("w = 1\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", "d")
            check("pr create: a newer commit with no run on it is refused",
                  "no command ran successfully" in (gate.pr_receipt_problem(str(repo), "HEAD") or ""))
        finally:
            gate._SESSION_ID = ""
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
    finish()


if __name__ == "__main__":
    for fn in (test_receipts_recorded, test_stop_enforcement, test_live_enforcement, test_protected_transitions):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
