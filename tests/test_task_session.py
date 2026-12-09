#!/usr/bin/env python3
"""Tests for one task per session in 3.0.0-rc.2 (openspec/changes/gw-2-groundwork-3-0-0-rc/, C3): an unrelated
request in a bound session is blocked with a new-session action, a referenced ticket creates no task, questions and
continuations pass, recovery binds explicitly, legacy multi-bound sessions keep RC1 resolution with a warning, and
PreToolUse attribution never borrows another task's approval.
Run: python3 tests/test_task_session.py   (or: python3 -m pytest tests -q)
Hooks and the CLI are driven as Claude Code drives them (JSON on stdin) against a temporary CLAUDE_CONFIG_DIR.
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import Env, gt, make_repo, write_plan  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []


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


def prompt(e: Env, repo: Path, text: str, session: str):
    return e.hook({"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": session, "prompt": text})


def blocked(out) -> str:
    """The block reason when the prompt was blocked, else ''."""
    return (out or {}).get("reason", "") if (out or {}).get("decision") == "block" else ""


def context(out) -> str:
    return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


def sessions(e: Env, repo: Path, key: str) -> list:
    return (e.task(repo, key) or {}).get("sessions", [])


def write_as(e: Env, repo: Path, session: str, rel: str = "infra/vm.json"):
    return e.hook({"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": session, "tool_name": "Write",
                   "tool_input": {"file_path": str(repo / rel), "content": "{}"}})


def denied(out) -> str:
    h = (out or {}).get("hookSpecificOutput") or {}
    return h.get("permissionDecisionReason", "") if h.get("permissionDecision") == "deny" else ""


def test_one_task_per_session() -> None:
    print("C3: a bound session refuses independent work and creates no task for a referenced ticket")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        out = prompt(e, repo, "COR-500: deploy a GoldenGate VM in GCP with terraform", "s1")
        check("the first task binds the session", "s1" in sessions(e, repo, "COR-500") and not blocked(out),
              str(out))
        out = prompt(e, repo, "COR-501: deploy a Memorystore cache in GCP production", "s1")
        why = blocked(out)
        check("negative: another ticket named as the work is blocked", "COR-500" in why and "new session" in why,
              str(out))
        check("  ... with the command that starts the new session", "claude " in why, why)
        check("  ... and no task is created for it", e.task(repo, "COR-501") is None)
        out = prompt(e, repo, "[COR-502] Provision a VPC in GCP", "s1")
        check("negative: a bracketed key heading the prompt is blocked too", blocked(out) != ""
              and e.task(repo, "COR-502") is None, str(out))
        out = prompt(e, repo, "Deploy the cache in GCP production as part of COR-500; COR-777 has the sizing", "s1")
        check("a ticket only referenced creates no task", not blocked(out) and e.task(repo, "COR-777") is None,
              str(out))
        out = prompt(e, repo, "What is the status of COR-500?", "s1")
        check("a question passes", not blocked(out), str(out))
        out = prompt(e, repo, "also add the firewall rule for port 443", "s1")
        check("a keyless continuation passes and stays on the bound task", not blocked(out)
              and sessions(e, repo, "COR-500") == ["s1"], str(out))
        out = prompt(e, repo, "<task-notification>agent finished</task-notification>", "s1")
        check("a system envelope (notification) passes", not blocked(out), str(out))

        out = prompt(e, repo, "continue COR-500", "s2")
        check("recovery: a fresh session naming the key with a continuation binds to it", not blocked(out)
              and "s2" in sessions(e, repo, "COR-500"), str(out))
        out = prompt(e, repo, "COR-501: deploy a Memorystore cache in GCP production", "s2")
        check("negative: the recovery session refuses another ticket too", blocked(out) != "", str(out))

        out = prompt(e, repo, "COR-501: deploy a Memorystore cache in GCP production", "s3")
        check("a fresh session takes the other ticket", not blocked(out) and e.task(repo, "COR-501") is not None
              and sessions(e, repo, "COR-501") == ["s3"], str(out))
        change = e.task(repo, "COR-500")["change"]
        write_plan(repo, change)
        e.approve(repo, "COR-500", session="s1")
        why = denied(write_as(e, repo, "s3"))
        check("negative: a write in COR-501's session cannot use COR-500's approval", "COR-501" in why
              and "COR-500" not in why.split("COR-501")[0], why)
        check("the bound session can write under its own approval", denied(write_as(e, repo, "s1")) == "")
        check("attribution resolves the session's own task", e._with_cfg(
            lambda: (gt.bound_task(gt.repo_root(repo), "s3") or {}).get("key")) == "COR-501")
    finish()


def test_completed_and_legacy_sessions() -> None:
    print("C3: after completion new work goes to a fresh session; RC1 multi-bound sessions keep RC1 resolution")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        prompt(e, repo, "COR-510: fix the typo in README", "s1")
        e.cli(repo, "cancel", "COR-510")
        out = prompt(e, repo, "COR-511: deploy a GoldenGate VM in GCP with terraform", "s1")
        check("negative: new work in a session whose task is closed is blocked", "COR-510" in blocked(out)
              and e.task(repo, "COR-511") is None, str(out))
        out = prompt(e, repo, "archive the COR-510 change", "s1")
        check("housekeeping on the closed task passes", not blocked(out), str(out))

        prompt(e, repo, "COR-520: deploy a GoldenGate VM in GCP with terraform", "s7")
        prompt(e, repo, "COR-521: deploy a Memorystore cache in GCP production", "s8")
        root = e._with_cfg(lambda: gt.main_root(gt.repo_root(repo)))
        for key in ("COR-520", "COR-521"):
            path = e._with_cfg(lambda k=key: gt.task_file(root, k))
            rec = json.loads(path.read_text())
            rec["sessions"] = rec.get("sessions", []) + ["s9"]
            rec.pop("session_bound", None)
            path.write_text(json.dumps(rec))
            time.sleep(0.01)
        out = prompt(e, repo, "also add the firewall rule", "s9")
        check("a legacy session bound to two tasks is warned, not blocked", not blocked(out)
              and "several tasks" in context(out), str(out))
        newest = max(("COR-520", "COR-521"), key=lambda k: float(e.task(repo, k).get("created_at", 0)))
        check("  ... and keeps RC1 resolution (newest bound task)", e._with_cfg(
            lambda: (gt.bound_task(gt.repo_root(repo), "s9") or {}).get("key")) == newest)
        out = prompt(e, repo, "COR-530: deploy a cache in GCP", "s9")
        check("  ... and is not blocked from RC1 behaviour", not blocked(out), str(out))
    finish()


TESTS = (test_one_task_per_session, test_completed_and_legacy_sessions)

if __name__ == "__main__":
    started = time.time()
    for test in TESTS:
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed ({time.time() - started:.0f}s)")
    sys.exit(1 if FAIL else 0)
