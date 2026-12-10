#!/usr/bin/env python3
"""Tests for subagent handover (C5) and model routing (C6) in 3.0.0-rc.2 (openspec/changes/gw-2-groundwork-3-0-0-rc/):
the assignment frame at SubagentStart, the HANDOVER RESULT captured at SubagentStop, step assignment from an Agent
prompt, the Follow-up rule for messaging a finished agent, and the opt-in hybrid routing profile that never touches
reviewers, forks, critical agents, permissions or approvals.
Run: python3 tests/test_subagent_handover.py   (or: python3 -m pytest tests -q)
Hooks and the CLI are driven as Claude Code drives them (JSON on stdin) against a temporary CLAUDE_CONFIG_DIR.
"""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import REVIEW_OK, TASKS as TASKS_PY, Env, gt, make_repo  # noqa: E402
from test_authority import material, write  # noqa: E402
from test_workflow_status import status, steps, tracked_task  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []
ROOT = Path(__file__).resolve().parent.parent

HANDOVER = """Configured the job.

HANDOVER RESULT
Status: completed
Step: 1.1 Cloud Run job configuration
Deliverables: job configuration
Files: infra/job.yaml
Verification: python3 check.py passed
Risks: none
Next: none
"""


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


def context(out) -> str:
    return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


def denied(out) -> str:
    h = (out or {}).get("hookSpecificOutput") or {}
    return h.get("permissionDecisionReason", "") if h.get("permissionDecision") == "deny" else ""


def start(e: Env, repo: Path, agent_id: str, agent_type: str):
    return e.hook({"hook_event_name": "SubagentStart", "cwd": str(repo), "session_id": e.session,
                   "agent_id": agent_id, "agent_type": agent_type})


def stop(e: Env, repo: Path, agent_id: str, agent_type: str, text: str):
    return e.hook({"hook_event_name": "SubagentStop", "cwd": str(repo), "session_id": e.session,
                   "agent_id": agent_id, "agent_type": agent_type, "last_assistant_message": text,
                   "stop_hook_active": False})


def test_handover() -> None:
    print("C5: assignment frame, HANDOVER RESULT capture, step assignment, follow-up rule")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        tracked_task(e, repo, "COR-800")

        ctx = context(start(e, repo, "g1", "general-purpose"))
        check("a bound helper agent gets the assignment frame", "COR-800" in ctx and "HANDOVER RESULT" in ctx
              and "Step:" in ctx, ctx)
        check("  ... which is not the reviewer format", "REVIEW RESULT" not in ctx, ctx)
        ctx = context(start(e, repo, "r1", "groundwork:reviewer"))
        check("a reviewer keeps the review frame and no handover frame", "REVIEW RESULT" in ctx
              and "HANDOVER RESULT" not in ctx, ctx)

        stop(e, repo, "g1", "general-purpose", HANDOVER)
        h = (e.task(repo, "COR-800").get("handovers") or [{}])[-1]
        check("HANDOVER RESULT is recorded with status, step and files", h.get("status") == "completed"
              and h.get("step") == "1.1" and h.get("files") == "infra/job.yaml" and h.get("agent_id") == "g1", str(h))
        st = steps(status(e, repo, "COR-800"))
        check("the handed-over step is REPORTED COMPLETE by its agent, not VERIFIED",
              st.get("1.1", {}).get("state") == "REPORTED COMPLETE" and st["1.1"].get("agent") == "general-purpose",
              str(st.get("1.1")))
        verify = e.evidence(repo, "COR-800")["verify"]
        check("the agent's verification claim records no evidence", all(v == "not run" for v in verify.values()),
              str(verify))
        ctx = context(e.post(repo, "Read", {"file_path": str(repo / "README.md")}))
        check("the main session is told about the handover", "COR-800" in ctx and "handover" in ctx.lower()
              and "completed" in ctx, ctx)

        start(e, repo, "g2", "Explore")
        stop(e, repo, "g2", "Explore", "All done, everything works.")
        h = e.task(repo, "COR-800")["handovers"][-1]
        check("negative: no HANDOVER RESULT block -> status unknown, flagged", h.get("status") == "unknown"
              and h.get("block") is False and h.get("agent_id") == "g2", str(h))
        ctx = context(e.post(repo, "Read", {"file_path": str(repo / "README.md")}))
        check("  ... and the main session is told the outcome is unknown", "unknown" in ctx, ctx)

        start(e, repo, "g3", "general-purpose")
        stop(e, repo, "g3", "general-purpose", "HANDOVER RESULT\nStatus: blocked\nStep: 1.3\nRisks: no access to "
                                                "acme/infra\n")
        st = steps(status(e, repo, "COR-800"))
        check("a blocked handover blocks its step with the agent's reason", st.get("1.3", {}).get("state") == "BLOCKED"
              and "acme/infra" in st["1.3"].get("why", ""), str(st.get("1.3")))

        out = e.pre(repo, "SendMessage", {"to": "g1", "message": "please also do the scheduler"})
        check("negative: messaging a finished agent without a Follow-up reason is denied",
              "Follow-up:" in denied(out), str(out))
        out = e.pre(repo, "SendMessage", {"to": "g1", "message": "Follow-up: rerun the check after the fix"})
        check("a Follow-up message with a reason is allowed", denied(out) == "", str(out))
        out = e.pre(repo, "SendMessage", {"to": "g1", "message": "Follow-up:"})
        check("negative: an empty Follow-up reason is denied", "Follow-up:" in denied(out), str(out))
        start(e, repo, "g4", "general-purpose")
        out = e.pre(repo, "SendMessage", {"to": "g4", "message": "status?"})
        check("a running agent can be messaged", denied(out) == "", str(out))
        out = e.pre(repo, "SendMessage", {"to": "r1", "message": "Follow-up: look again"})
        check("a reviewer still cannot be resumed, even with Follow-up", "fresh" in denied(out), str(out))

        prompt = "Implement the certificate retrieval.\nStep: 2.1\nReport with a HANDOVER RESULT block."
        out = e.pre(repo, "Agent", {"subagent_type": "general-purpose", "description": "retrieval", "prompt": prompt})
        st = steps(status(e, repo, "COR-800"))
        check("an Agent prompt naming Step: N.M starts that step for the agent type",
              st.get("2.1", {}).get("state") == "RUNNING" and st["2.1"].get("agent") == "general-purpose"
              and denied(out) == "", str(st.get("2.1")))
        out = e.pre(repo, "Agent", {"subagent_type": "Explore", "description": "again", "prompt": prompt})
        check("a duplicate step assignment is warned, not denied", "already" in context(out) and "2.1" in context(out)
              and denied(out) == "", str(out))
        out = e.pre(repo, "Agent", {"subagent_type": "Explore", "description": "x", "prompt": "Step: 9.9 do it"})
        check("an unknown step is reported, not recorded", "no step 9.9" in context(out)
              and "9.9" not in steps(status(e, repo, "COR-800")), str(out))
        out = e.hook({"hook_event_name": "SubagentStop", "cwd": str(repo), "session_id": e.session,
                      "agent_id": "stranger", "agent_type": "Explore", "last_assistant_message": HANDOVER})
        check("an unbound agent's handover records nothing", len(e.task(repo, "COR-800")["handovers"]) == 3, str(out))

        e.new_session()  # a STANDARD task in its own session
        e.prompt(repo, "COR-801: fix the typo in the README")
        ctx = context(start(e, repo, "s1agent", "general-purpose"))
        check("a STANDARD task's agent gets the same frame its handover is recorded against",
              "COR-801" in ctx and "HANDOVER RESULT" in ctx, ctx)
    finish()


def routing(e: Env, *args: str, profile: str | None = None) -> dict:
    env = dict(e.env)
    if profile is not None:
        env["GROUNDWORK_ROUTING_PROFILE"] = profile
    r = subprocess.run([sys.executable, str(TASKS_PY), "routing", *args], capture_output=True, text=True,
                       timeout=60, env=env, cwd=str(e.cfg))
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"_raw": r.stdout + r.stderr, "_rc": r.returncode}


def test_model_routing() -> None:
    print("C6: baseline by default; hybrid routes routine agents only; never reviewers, forks, critical agents")
    d = gt.routing_decision
    check("baseline never changes a model", d("baseline", "Explore", False, "opus")["model"] is None)
    check("hybrid routes a routine agent to sonnet", d("hybrid", "Explore", False, "opus")["model"] == "sonnet")
    check("hybrid routes general-purpose", d("hybrid", "general-purpose", False, "claude-opus-5-5")["model"]
          == "sonnet")
    for agent in ("groundwork:reviewer", "ecc:code-reviewer", "ecc:security-reviewer", "Plan", "ecc:architect",
                  "groundwork:debug", "incident-responder"):
        check(f"negative: hybrid leaves the critical agent {agent} alone", d("hybrid", agent, False, "opus")["model"]
              is None)
    check("negative: hybrid leaves a fork alone", d("hybrid", "general-purpose", True, "opus")["model"] is None)
    check("hybrid leaves an agent already on a smaller model", d("hybrid", "Explore", False, "haiku")["model"] is None)
    check("an unknown profile is baseline", d("turbo", "Explore", False, "opus")["model"] is None)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        js = routing(e, "--json")
        check("the default profile is baseline", js.get("profile") == "baseline" and js.get("version") == 1, str(js))
        check("  ... and lists the hybrid model and the critical-agent rule", js.get("hybrid_model") == "sonnet"
              and "review" in js.get("critical", ""), str(js))
        check("the env profile wins", routing(e, "--json", profile="hybrid").get("profile") == "hybrid")
        js = routing(e, "--json", profile="fast")
        check("negative: an invalid profile falls back to baseline and says so", js.get("profile") == "baseline"
              and "invalid" in js.get("source", ""), str(js))
        (e.cfg / "groundwork").mkdir(parents=True, exist_ok=True)
        (e.cfg / "groundwork" / "routing.json").write_text(json.dumps({"profile": "hybrid"}))
        js = routing(e, "--json")
        check("the profile file is read", js.get("profile") == "hybrid" and "routing.json" in js.get("source", ""),
              str(js))
        js = routing(e, "--agent", "Explore", "--model", "opus")
        check("a per-spawn decision under the profile file", js.get("model") == "sonnet", str(js))
        js = routing(e, "--agent", "groundwork:reviewer", "--model", "opus")
        check("negative: the reviewer decision keeps the session model", js.get("model") is None, str(js))
        js = routing(e, "--agent", "Explore", "--model", "opus", "--fork")
        check("negative: a fork keeps the session model", js.get("model") is None, str(js))

        rec = {"session": "s1", "tool_use_id": "t1", "agent_id": "a1", "agent_type": "Explore", "requested": "opus",
               "decided": "sonnet", "actual": "claude-sonnet-5-5", "prompt": "secret text"}
        js = routing(e, "--record", json.dumps(rec))
        log = e.cfg / "groundwork" / "telemetry" / "routing.jsonl"
        lines = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
        check("requested, decided and actual models are recorded", len(lines) == 1 and lines[0]["requested"] == "opus"
              and lines[0]["actual"] == "claude-sonnet-5-5" and lines[0]["profile"] == "hybrid", str(lines))
        check("  ... without the prompt text", "prompt" not in (lines[0] if lines else {"prompt": 1}), str(lines))
        check("  ... owner-only", log.exists() and (log.stat().st_mode & 0o077) == 0)
        js = routing(e, "--record", "not json")
        check("negative: a malformed record is refused", js.get("_rc") == 2, str(js))

        repo = make_repo(tmp)
        material(e, repo, "COR-810", approve=False)
        base = denied(write(e, repo))
        hybrid = denied(e.hook({"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": e.session,
                                "tool_name": "Write", "tool_input": {"file_path": str(repo / "infra/vm.json"),
                                                                     "content": "{}"}},
                               extra_env={"GROUNDWORK_ROUTING_PROFILE": "hybrid"}))
        check("routing never changes an approval decision", base != "" and base == hybrid, f"{base!r} vs {hybrid!r}")

    mod = (ROOT / "hooks" / "groundwork_mod.tsx").read_text()
    check("the Mod routes through agent.spawn using the CLI decision", "'agent.spawn'" in mod and "'routing'" in mod
          and "e.fork" in mod and "'--record'" in mod, "")
    check("  ... only when the profile is hybrid", "profile === 'hybrid'" in mod, "")
    finish()


TESTS = (test_handover, test_model_routing)

if __name__ == "__main__":
    started = time.time()
    for test in TESTS:
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed ({time.time() - started:.0f}s)")
    sys.exit(1 if FAIL else 0)
