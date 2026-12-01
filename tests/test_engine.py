#!/usr/bin/env python3
"""Tests for the workflow state engine (hooks/groundwork_engine.py, openspec/changes/cloudops-platform-mvp/ section 9)
and its human-approval guard in hooks/groundwork_task_gate.py.

Run: python3 tests/test_engine.py   (or: python3 -m pytest tests -q)
Each test uses a real temporary git repository and a temporary CLAUDE_CONFIG_DIR (the developer's own ~/.claude is
never touched). Evidence is recorded with the ledger's own record_verification/record_review, exactly as the task
hook records it after a Bash or Agent call.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS = REPO_ROOT / "hooks"
ENGINE = HOOKS / "groundwork_engine.py"
GATE = HOOKS / "groundwork_task_gate.py"
CLI = REPO_ROOT / "scripts" / "groundwork_cli.py"
sys.path.insert(0, str(HOOKS))
import groundwork_engine as ge  # noqa: E402
import groundwork_tasks as gt  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
VERIFY = "python3 tests/check.py"
# The OpenSpec CLI is slow (seconds per call) and not what is under test: changes are written by hand (Sandbox.plan).
gt.ensure_openspec_change = lambda root, change: "not created: written by the test"
# In-process approvals stand for a person at their own terminal; test_approval_is_human_only uses the real check.
REAL_HUMAN_CHECK = ge.human_check
ge.human_check = lambda: None
A1 = ge.Actor("agent-1", "s1")
A2 = ge.Actor("agent-2", "s2")
OK_REVIEW = {"verdict": "approve", "must_fix": 0}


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


class Sandbox:
    """A temporary git repository and CLAUDE_CONFIG_DIR, set in os.environ for the engine calls."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gw-engine-")
        base = Path(self.tmp.name)
        self.cfg = base / "claude"
        self.cfg.mkdir()
        self.repo = base / "repo"
        self.repo.mkdir()
        self.notes = base / "notes"
        self.notes.mkdir()
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "GROUNDWORK_AGENT", "GROUNDWORK_STOP", *ge.CLAUDE_MARKERS,
                                                     "GROUNDWORK_KNOWLEDGE_NOTE_ROOTS", *GIT_ENV)}
        os.environ.update(GIT_ENV)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        os.environ["GROUNDWORK_KNOWLEDGE_NOTE_ROOTS"] = str(self.notes)
        os.environ["GROUNDWORK_STOP"] = "ask"  # hard denials stay distinguishable from ordinary stops
        for m in ge.CLAUDE_MARKERS:
            os.environ.pop(m, None)
        self.git("init", "-q", "-b", "main")
        (self.repo / "main.tf").write_text("# fixture\n")
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "check.py").write_text("print('ok')\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.root = gt.repo_root(self.repo)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def close(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def plan(self, key: str, done: bool = True) -> None:
        """The task's OpenSpec change, written by hand: tasks.md and a ## Verification section."""
        task = gt.load_task(self.root, key)
        d = gt.change_dir(self.root, task)
        d.mkdir(parents=True, exist_ok=True)
        (d / "proposal.md").write_text("## Why\n\nFixture.\n")
        (d / "design.md").write_text(f"## Verification\n\n- `{VERIFY}`\n")
        (d / "tasks.md").write_text("## 1. Work\n- [" + ("x" if done else " ") + "] 1.1 Write main.tf\n")

    def verified(self, key: str, ok: bool = True) -> None:
        gt.record_verification(self.root, key, VERIFY, ok, "" if ok else "exit 1")

    def reviewed(self, key: str, must_fix: int = 0) -> None:
        gt.record_review(self.root, key, "ecc:code-reviewer",
                         OK_REVIEW if must_fix == 0 else {"verdict": "changes-required", "must_fix": must_fix})

    def note(self, key: str, run_id: str, name: str = "") -> Path:
        """A knowledge note in the configured folder that mentions the task key and the run id."""
        p = self.notes / (name or f"{key}.md")
        p.write_text(f"# {key}\n\nRun {run_id}: steps, evidence and decisions.\n")
        return p.resolve()

    def log(self, run_id: str) -> list[dict]:
        return ge.read_log(self.root, run_id)

    def run(self, run_id: str) -> dict:
        return ge.load_run(self.root, run_id)


def states(run: dict) -> dict:
    return {sid: st["state"] for sid, st in run["steps"].items()}


def work(sb: Sandbox, run_id: str, step: str, actor=A1, summary: str = "done") -> tuple[bool, str]:
    ok, msg, _ = ge.claim(sb.root, run_id, step, actor)
    if not ok:
        return ok, msg
    ok, msg, _ = ge.submit(sb.root, run_id, step, actor, summary, [f"ref:{step}"])
    return ok, msg


def dev_ops_to_approval(sb: Sandbox, key: str = "DEMO-101") -> str:
    ok, _msg, run = ge.start(sb.root, "dev-ops", key, A1)
    assert ok, _msg
    sb.plan(key)
    for step in ("ticket", "plan", "implement"):
        ok, msg = work(sb, run["run_id"], step)
        assert ok, (step, msg)
    sb.verified(key)
    assert work(sb, run["run_id"], "validate")[0]
    sb.reviewed(key)
    assert work(sb, run["run_id"], "review")[0]
    return run["run_id"]


# ---------------------------------------------------------------------------------------------- tests


def test_definitions_and_schema() -> None:
    print("definitions: the five workflows validate against workflows/schema.json; bad ones are rejected")
    defs = {d["name"]: d for d in ge.list_definitions()}
    check("all five definitions present and valid",
          set(defs) == {"dev-ops", "sre-agent", "solution-design", "agent-team", "aws-readonly"}
          and all(d["valid"] for d in defs.values()), json.dumps(defs)[:400])
    base = ge.load_definition("dev-ops")

    def bad(mutate) -> list[str]:
        d = json.loads(json.dumps(base))
        mutate(d)
        return ge.validate_definition(d)
    check("cycle rejected", any("cycle" in e for e in bad(lambda d: d["steps"][0]["needs"].append("pr"))))
    check("unknown need rejected", any("unknown step" in e for e in bad(lambda d: d["steps"][1]["needs"].append("nope"))))
    check("unknown kind rejected", bool(bad(lambda d: d["steps"][0].update(kind="deploy"))))
    check("missing retry rejected", bool(bad(lambda d: d["steps"][0].pop("retry"))))
    check("unknown field rejected", bool(bad(lambda d: d["steps"][0].update(extra=1))))
    check("validate step without a verification criterion rejected",
          any("validate step needs" in e for e in bad(lambda d: d["steps"][3].update(acceptance=[{"type": "submission"}]))))
    check("review criterion on a work step rejected",
          any("belongs on a review step" in e for e in bad(lambda d: d["steps"][0]["acceptance"].append({"type": "review"}))))
    check("compound command criterion rejected", any("simple command" in e for e in bad(
        lambda d: d["steps"][3]["acceptance"].append({"type": "command", "run": "terraform fmt && terraform validate"}))))
    check("duplicate step ids rejected", any("unique" in e for e in bad(lambda d: d["steps"][1].update(id="ticket"))))
    check("every definition ends with a knowledge-note step",
          all(d["steps"][-1]["id"] == "knowledge-note" for d in (ge.load_definition(n) for n in defs)))
    check("workflow without a knowledge-note step rejected",
          any("knowledge-note step" in e for e in bad(lambda d: d["steps"].pop())))
    check("knowledge-note step that another step needs rejected", any("must be last" in e for e in bad(
        lambda d: d["steps"].append({**d["steps"][-2], "id": "after", "needs": ["knowledge-note"]}))))
    check("knowledge-note step that can run before the other steps rejected", any("must be last" in e for e in bad(
        lambda d: d["steps"][-1].update(needs=[]))))
    check("two knowledge-note steps rejected", any("exactly one" in e for e in bad(
        lambda d: d["steps"].append({**d["steps"][-1], "id": "note-2", "needs": ["knowledge-note"]}))))
    check("knowledge_note criterion on a review step rejected", any("belongs on a work step" in e for e in bad(
        lambda d: d["steps"][4]["acceptance"].append({"type": "knowledge_note"}))))
    finish()


def test_knowledge_note_gate() -> None:
    print("knowledge note: the last step completes only with a real, current note in a configured folder")
    with Sandbox() as sb:
        rid = dev_ops_to_approval(sb, "DEMO-20")
        ge.approve(sb.root, rid, "approval", A1)
        assert work(sb, rid, "pr")[0]
        ge.claim(sb.root, rid, "knowledge-note", A1)

        def submit(*evidence):
            ok, msg, run = ge.submit(sb.root, rid, "knowledge-note", A1, "note", list(evidence))
            return ok, msg, run
        ok, msg, _ = submit()
        check("refused without a note path", not ok and "no note path" in msg, msg)
        ok, msg, _ = submit("notes/DEMO-20.md")
        check("refused for a relative path", not ok and "must be absolute" in msg, msg)
        outside = Path(sb.tmp.name) / "elsewhere.md"
        outside.write_text(f"DEMO-20 {rid}\n")
        ok, msg, _ = submit(str(outside))
        check("refused outside the configured folders", not ok and "not inside" in msg, msg)
        escape = sb.notes / "link.md"
        escape.symlink_to(outside)
        ok, msg, _ = submit(str(escape))
        check("refused for a symlink that leaves the folder", not ok and "not inside" in msg, msg)
        ok, msg, _ = submit(str(sb.notes / "missing.md"))
        check("refused for a missing note", not ok and "no such note" in msg, msg)
        stale = sb.notes / "DEMO-20.md"
        stale.write_text("# DEMO-20\n\nNo run id here.\n")
        ok, msg, _ = submit(str(stale))
        check("refused when the note does not mention the run id", not ok and rid in msg, msg)
        p = sb.note("DEMO-20", rid)
        if os.geteuid() != 0:
            p.chmod(0)
            try:
                ok, msg, run = submit(str(p))
                check("an unreadable note is refused, not a crash",
                      not ok and "cannot read note" in msg
                      and run["steps"]["knowledge-note"]["state"] != ge.COMPLETED, msg)
            except OSError as exc:
                check("an unreadable note is refused, not a crash", False, repr(exc))
            finally:
                p.chmod(0o644)
        old = sb.run(rid)["created_at"] - 3600
        os.utime(p, (old, old))
        ok, msg, _ = submit(str(p))
        check("refused for a note not updated during the run", not ok and "during this run" in msg, msg)
        os.environ["GROUNDWORK_KNOWLEDGE_NOTE_ROOTS"] = ""
        p = sb.note("DEMO-20", rid)
        ok, msg, _ = submit(str(p))
        check("refused when no folder is configured", not ok and "no knowledge-note folder configured" in msg, msg)
        os.environ.pop("GROUNDWORK_KNOWLEDGE_NOTE_ROOTS")
        (sb.cfg / "groundwork").mkdir(exist_ok=True)
        (sb.cfg / "groundwork" / "config.json").write_text(json.dumps({"knowledge_notes": {"roots": [str(sb.notes)]}}))
        check("config.json knowledge_notes.roots is read", ge.knowledge_note_roots() == [sb.notes.resolve()],
              str(ge.knowledge_note_roots()))
        ok, msg, run = submit(str(p))
        check("a current note in the configured folder completes the step and the run",
              ok and run["steps"]["knowledge-note"]["state"] == ge.COMPLETED and run["state"] == ge.COMPLETED,
              f"{msg} {run['state']}")
        check("the note path is recorded as evidence",
              any(str(p) in json.dumps(e) for e in sb.log(rid) if e.get("step") == "knowledge-note"))
    finish()


def test_transition_table() -> None:
    print("transitions: every pair outside the table is refused, and a refusal is recorded")
    allowed = refused = 0
    wrong = []
    for kind in ge.KINDS:
        for frm in ge.STEP_STATES:
            for to in ge.STEP_STATES:
                ok = ge.step_allowed(kind, frm, to)
                in_table = to in ge.STEP_TRANSITIONS[frm]
                if ok and not in_table:
                    wrong.append(f"{kind} {frm}->{to} allowed outside the table")
                allowed += ok
                refused += not ok
    check("no step transition outside the table is allowed", not wrong, "; ".join(wrong[:5]))
    check("kind rules: work never awaits approval, approval never runs or is READY",
          not ge.step_allowed("work", ge.PENDING, ge.AWAITING_APPROVAL)
          and not ge.step_allowed("approval", ge.PENDING, ge.READY)
          and not ge.step_allowed("approval", ge.READY, ge.RUNNING)
          and not ge.step_allowed("work", ge.READY, ge.VALIDATING)
          and not ge.step_allowed("work", ge.COMPLETED, ge.READY)
          and ge.step_allowed("validate", ge.COMPLETED, ge.READY))
    check("terminal step states have no way out",
          all(not ge.step_allowed(k, s, t) for k in ge.KINDS for s in (ge.FAILED, ge.CANCELLED) for t in ge.STEP_STATES))
    check("terminal run states have no way out",
          all(not ge.run_allowed(s, t) for s in ge.TERMINAL for t in ge.RUN_STATES))
    check("a run is created only as PENDING and never returns to it",
          ge.run_allowed(None, ge.PENDING) and not ge.run_allowed(None, ge.READY)
          and not any(ge.run_allowed(s, ge.PENDING) for s in ge.RUN_STATES)
          and not ge.run_allowed(ge.PENDING, ge.COMPLETED))
    print(f"    ({allowed} allowed, {refused} refused step transitions over {len(ge.KINDS)} kinds)")
    with Sandbox() as sb:
        ok, _m, run = ge.start(sb.root, "dev-ops", "DEMO-1", A1)
        rid = run["run_id"]
        before = len(sb.log(rid))
        r1 = ge.submit(sb.root, rid, "ticket", A1, "x")  # READY -> COMPLETED without a claim
        r2 = ge.claim(sb.root, rid, "plan", A1)  # PENDING -> RUNNING
        r3 = ge.approve(sb.root, rid, "approval", A1)  # PENDING approval
        r4 = ge.fail(sb.root, rid, "ticket", A1, "x")  # READY -> FAILED
        r5 = ge.claim(sb.root, rid, "approval", A1)  # approval steps are never claimed
        refusals = [e for e in sb.log(rid)[before:] if e["refused"]]
        check("invalid requests are refused", not any(r[0] for r in (r1, r2, r3, r4, r5)),
              str([r[1] for r in (r1, r2, r3, r4, r5)]))
        check("each refusal is written to the transition log",
              len(refusals) >= 5 and all(e["to"] and e["reason"].startswith("refused") for e in refusals),
              json.dumps(refusals)[:500])
        check("states unchanged by refused requests",
              states(sb.run(rid))["ticket"] == ge.READY and states(sb.run(rid))["plan"] == ge.PENDING)
        entry = sb.log(rid)[0]
        check("log entries carry ts, run, task, step, from, to, session, agent, reason, evidence and fingerprint",
              all(k in entry for k in ("ts", "run_id", "task_key", "step", "from", "to", "session_id", "agent",
                                       "reason", "evidence", "fingerprint", "refused")), str(entry))
        ge.cancel(sb.root, rid, A1, "test")
        ok, msg, _ = ge.cancel(sb.root, rid, A1, "again")
        check("a cancelled run cannot be cancelled again (refused)", not ok and sb.log(rid)[-1]["refused"], msg)
        ok, msg, _ = ge.claim(sb.root, rid, "ticket", A1)
        check("a step of a cancelled run cannot be claimed", not ok, msg)
    finish()


def test_scheduling_and_claims() -> None:
    print("scheduling: next lists parallel READY steps; claim is atomic")
    with Sandbox() as sb:
        ok, _m, run = ge.start(sb.root, "solution-design", "DEMO-2", A1)
        rid = run["run_id"]
        check("start: first step READY, the rest PENDING, run READY",
              states(sb.run(rid))["scope"] == ge.READY and sb.run(rid)["state"] == ge.READY
              and all(s == ge.PENDING for k, s in states(sb.run(rid)).items() if k != "scope"))
        ok2, msg2, run2 = ge.start(sb.root, "solution-design", "DEMO-2", A1)
        check("start again for the same task returns the active run", ok2 and run2["run_id"] == rid, msg2)
        work(sb, rid, "scope")
        ready = {s["step"] for s in ge.next_steps(sb.root, A1, rid)}
        check("next returns both independent steps", ready == {"requirements", "current-state"}, str(ready))
        ge.claim(sb.root, rid, "requirements", A1)
        ok, msg, _ = ge.claim(sb.root, rid, "requirements", A2)
        check("a second agent cannot claim a claimed step", not ok and "already claimed" in msg, msg)
        ok, msg, _ = ge.submit(sb.root, rid, "requirements", A2, "mine")
        check("another agent cannot submit a step it did not claim", not ok, msg)
        same_name = ge.Actor("agent-1", "s9")  # same agent name, another session
        ok, msg, _ = ge.claim(sb.root, rid, "requirements", same_name)
        check("the same agent name in another session cannot take over a claim", not ok and "already claimed" in msg, msg)
        ok, msg, _ = ge.submit(sb.root, rid, "requirements", same_name, "mine")
        check("... nor submit it", not ok, msg)
        ok, msg, _ = ge.fail(sb.root, rid, "requirements", same_name, "x")
        check("... nor fail it", not ok and states(sb.run(rid))["requirements"] == ge.RUNNING, msg)
        os.environ["CLAUDECODE"] = "1"
        os.environ["CLAUDE_CODE_SESSION_ID"] = "abcdef123456789"
        try:
            default = ge.Actor()
        finally:
            os.environ.pop("CLAUDECODE", None)
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
        check("default agent inside Claude Code names the session", default.agent == "claude:abcdef123456"
              and default.session_id == "abcdef123456789", default.agent)
        ok, msg, _ = ge.claim(sb.root, rid, None, A2)
        check("claim without a step takes the next READY one", ok and "current-state" in msg, msg)
        check("run is RUNNING with two working steps", sb.run(rid)["state"] == ge.RUNNING)
        # race: six processes claim the same step at once; exactly one wins
        ok, _m, run3 = ge.start(sb.root, "agent-team", "DEMO-3", A1)
        rid3 = run3["run_id"]
        env = {**os.environ}
        procs = [subprocess.Popen([sys.executable, str(ENGINE), "--agent", f"w{i}", "claim", rid3, "plan"],
                                  cwd=sb.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                 for i in range(6)]
        codes = [p.wait(timeout=120) for p in procs]
        for p in procs:
            p.stdout.close()
            p.stderr.close()
        check("parallel claims: exactly one agent wins", codes.count(0) == 1, str(codes))
        winners = [e for e in sb.log(rid3) if e["step"] == "plan" and e["to"] == ge.RUNNING and not e["refused"]]
        check("parallel claims: one claim transition in the log", len(winners) == 1, str(winners))
    finish()


def test_failed_validation_and_retry_limit() -> None:
    print("gates: failed validation never completes; retries respect max")
    with Sandbox() as sb:
        ok, _m, run = ge.start(sb.root, "dev-ops", "DEMO-4", A1)
        rid = run["run_id"]
        sb.plan("DEMO-4")
        for step in ("ticket", "plan", "implement"):
            work(sb, rid, step)
        ge.claim(sb.root, rid, "validate", A1)
        check("a claimed validate step is VALIDATING", states(sb.run(rid))["validate"] == ge.VALIDATING
              and sb.run(rid)["state"] == ge.VALIDATING)
        ok, msg, _ = ge.submit(sb.root, rid, "validate", A1, "ran it")
        check("validate without any run is refused", not ok and "not run" in msg, msg)
        sb.verified("DEMO-4", ok=False)
        ok, msg, _ = ge.submit(sb.root, rid, "validate", A1, "ran it")
        check("validate after a failed run is refused", not ok and "failed" in msg, msg)
        check("failed validation leaves the step VALIDATING", states(sb.run(rid))["validate"] == ge.VALIDATING)
        retry = ge.load_definition("dev-ops")["steps"][3]["retry"]["max"]
        outcomes = []
        for _ in range(retry + 1):
            ge.claim(sb.root, rid, "validate", A1)
            ge.fail(sb.root, rid, "validate", A1, "tflint failed")
            outcomes.append(states(sb.run(rid))["validate"])
        check(f"fail retries {retry} times, then FAILED",
              outcomes == [ge.READY] * retry + [ge.FAILED]
              and sb.run(rid)["steps"]["validate"]["attempts"] == retry + 1, str(outcomes))
        s = states(sb.run(rid))
        check("dependency failure: every dependent is BLOCKED",
              s["review"] == ge.BLOCKED and s["approval"] == ge.BLOCKED and s["pr"] == ge.BLOCKED, str(s))
        check("run is FAILED once nothing can progress", sb.run(rid)["state"] == ge.FAILED)
        blocked = [e for e in sb.log(rid) if e["to"] == ge.BLOCKED and e["step"] == "review"]
        check("BLOCKED carries the reason", blocked and "validate" in blocked[0]["reason"], str(blocked))
        ok, msg, _ = ge.claim(sb.root, rid, "review", A1)
        check("a BLOCKED step cannot be claimed", not ok, msg)
    with Sandbox() as sb:
        ok, _m, run = ge.start(sb.root, "dev-ops", "DEMO-5", A1)
        rid = run["run_id"]
        sb.plan("DEMO-5")
        for step in ("ticket", "plan", "implement", "validate", "review"):
            if step == "validate":
                sb.verified("DEMO-5")
            if step == "review":
                sb.reviewed("DEMO-5")
            work(sb, rid, step)
        ge.approve(sb.root, rid, "approval", A1)
        ge.claim(sb.root, rid, "pr", A1)
        ge.fail(sb.root, rid, "pr", A1, "gh error")
        check("a non-idempotent step is not retried automatically", states(sb.run(rid))["pr"] == ge.FAILED)
    finish()


def test_stale_review_after_code_change() -> None:
    print("gates: a code change after validation and review sends them back")
    with Sandbox() as sb:
        rid = dev_ops_to_approval(sb, "DEMO-6")
        s = states(sb.run(rid))
        check("validated and reviewed; approval waits for a person",
              s["validate"] == ge.COMPLETED and s["review"] == ge.COMPLETED and s["approval"] == ge.AWAITING_APPROVAL
              and sb.run(rid)["state"] == ge.AWAITING_APPROVAL, str(s))
        (sb.repo / "main.tf").write_text("# changed after review\n")
        ge.status(sb.root, rid, A1)
        s = states(sb.run(rid))
        check("after a code change: validate READY, review and approval PENDING",
              s["validate"] == ge.READY and s["review"] == ge.PENDING and s["approval"] == ge.PENDING, str(s))
        stale = [e for e in sb.log(rid) if e["reason"].startswith("stale")]
        check("stale invalidation is logged with its reason", {e["step"] for e in stale} >= {"validate", "review"},
              str(stale))
        ok, msg, _ = ge.approve(sb.root, rid, "approval", A1)
        check("approval refused while review is stale", not ok, msg)
        sb.verified("DEMO-6")
        work(sb, rid, "validate")
        ge.claim(sb.root, rid, "review", A1)
        ok, msg, _ = ge.submit(sb.root, rid, "review", A1, "old review")
        check("the old review does not count for the new code", not ok and "no independent review" in msg, msg)
        sb.reviewed("DEMO-6", must_fix=1)
        ok, msg, _ = ge.submit(sb.root, rid, "review", A1, "review")
        check("a review with MUST FIX does not complete", not ok and "MUST FIX" in msg, msg)
        sb.reviewed("DEMO-6")
        ok, msg, _ = ge.submit(sb.root, rid, "review", A1, "review")
        check("a fresh Must-fix 0 review completes the step", ok, msg)
        ge.approve(sb.root, rid, "approval", A1, "ok")
        (sb.repo / "main.tf").write_text("# changed after approval\n")
        ge.status(sb.root, rid, A1)
        check("approval goes stale after a code change too", states(sb.run(rid))["approval"] == ge.PENDING,
              str(states(sb.run(rid))))
    finish()


def test_interrupt_and_resume() -> None:
    print("recovery: an expired lease becomes INTERRUPTED; resume makes it READY")
    with Sandbox() as sb:
        ok, _m, run = ge.start(sb.root, "dev-ops", "DEMO-7", A1)
        rid = run["run_id"]
        ge.claim(sb.root, rid, "ticket", A1)
        data = sb.run(rid)
        data["steps"]["ticket"]["lease_until"] = gt.now() - 1  # the session went away and the lease ran out
        gt._write_json(ge._run_path(sb.root, rid), data)
        ge.status(sb.root, rid, A2)
        check("expired lease -> INTERRUPTED (step and run)",
              states(sb.run(rid))["ticket"] == ge.INTERRUPTED and sb.run(rid)["state"] == ge.INTERRUPTED)
        ok, msg, _ = ge.submit(sb.root, rid, "ticket", A1, "late")
        check("an interrupted step cannot be submitted", not ok, msg)
        ok, msg, _ = ge.resume(sb.root, rid, A2)
        check("resume -> READY", ok and states(sb.run(rid))["ticket"] == ge.READY, msg)
        ok, msg = work(sb, rid, "ticket", A2)
        check("another session completes it after resume", ok, msg)
        ge.claim(sb.root, rid, "plan", A1)
        ok, msg, _ = ge.resume(sb.root, rid, A2, force=True)
        check("resume --force treats a running step's session as gone", states(sb.run(rid))["plan"] == ge.READY, msg)
        # a non-idempotent step stays INTERRUPTED without --force
        sb.plan("DEMO-7")
        for step in ("plan", "implement"):
            work(sb, rid, step)
        sb.verified("DEMO-7")
        work(sb, rid, "validate")
        sb.reviewed("DEMO-7")
        work(sb, rid, "review")
        ge.approve(sb.root, rid, None, A1)
        ge.claim(sb.root, rid, "pr", A1)
        data = sb.run(rid)
        data["steps"]["pr"]["lease_until"] = gt.now() - 1
        gt._write_json(ge._run_path(sb.root, rid), data)
        ok, msg, _ = ge.resume(sb.root, rid, A2)
        check("a non-idempotent interrupted step needs --force", states(sb.run(rid))["pr"] == ge.INTERRUPTED
              and "not idempotent" in msg, msg)
    finish()


def test_idempotent_submit() -> None:
    print("recovery: replaying the same submit is a no-op")
    with Sandbox() as sb:
        ok, _m, run = ge.start(sb.root, "aws-readonly", "DEMO-8", A1)
        rid = run["run_id"]
        ge.claim(sb.root, rid, "scope", A1)
        ok1, _m1, _ = ge.submit(sb.root, rid, "scope", A1, "account 123, eu-west-1", ["note:scope"])
        n = len(sb.log(rid))
        ok2, msg2, _ = ge.submit(sb.root, rid, "scope", A1, "account 123, eu-west-1", ["note:scope"])
        check("same submit twice: both succeed, the second is a no-op", ok1 and ok2 and "no-op" in msg2, msg2)
        check("the no-op adds nothing to the log", len(sb.log(rid)) == n, f"{n} -> {len(sb.log(rid))}")
        ok3, msg3, _ = ge.submit(sb.root, rid, "scope", A1, "something else")
        check("a different submit on a completed step is refused", not ok3 and sb.log(rid)[-1]["refused"], msg3)
        check("attempts unchanged by the replay", sb.run(rid)["steps"]["scope"]["attempts"] == 1)
    finish()


def test_approval_is_human_only() -> None:
    print("approval: the task hook denies `workflow approve` on Claude's command tools; the engine refuses in Claude")
    with Sandbox() as sb:
        env = {**os.environ}

        def pre(cmd: str, tool: str = "Bash") -> str:
            payload = {"hook_event_name": "PreToolUse", "cwd": str(sb.repo), "session_id": "s1", "tool_name": tool,
                       "tool_input": {"command": cmd}}
            r = subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                               timeout=60, env=env)
            out = json.loads(r.stdout) if r.stdout.strip() else {}
            return (out.get("hookSpecificOutput") or {}).get("permissionDecision", "")
        denied = [
            "groundwork workflow approve dev-ops-demo-1-x approval",
            "groundwork workflow --json approve RUN",
            f"python3 {CLI} workflow approve RUN approval",
            "python3 scripts/groundwork_cli.py workflow approve RUN",
            f"python3 {ENGINE} approve RUN",
            "env -u CLAUDECODE groundwork workflow approve RUN",
            "bash -c 'groundwork workflow approve RUN'",
            "cd /tmp && groundwork workflow approve RUN",
            "python3 -c 'import groundwork_engine as g; g.approve(1,2,3,4)'",
            "echo RUN | xargs groundwork workflow approve",
            'CLAUDECODE= groundwork workflow appr""ove RUN s',
            "env -u CLAUDECODE groundwork workflow appro\\ve RUN",
            "A=appr; groundwork workflow ${A}ove RUN",
            "G=groundwork; $G workflow approve RUN",
            '"$(which groundwork)" workflow approve RUN',
            "script -q /dev/null groundwork workflow approve RUN",
            "printf 'groundwork workflow approve RUN' | sh",
            "env -i PATH=/usr/bin groundwork workflow status",
            "unset CLAUDECODE",
            "bash -s <<EOF\ngroundwork workflow approve RUN\nEOF",
            "bash ./approve-it.sh",
            "exec -c script -q /dev/null sh",
            "export CLAUDE_PID=1",
            "declare +x CLAUDECODE CLAUDE_PID; script -q /dev/null sh -c 'groundwork workflow approve RUN'",
            "typeset +x CLAUDECODE",
            "script -q /dev/null bash -c 'groundwork workflow approve RUN'",
            "tmux new-session -d 'groundwork workflow approve RUN'",
            "ssh -tt localhost 'groundwork workflow approve RUN'",
            "osascript -e 'tell application \"Terminal\" to do script \"groundwork workflow approve RUN\"'",
            'echo "$(groundwork workflow approve RUN s)"',
            'x="`groundwork workflow approve RUN s`"',
            "cat <(groundwork workflow approve RUN s)",
            "env -iu X groundwork workflow status",
            "exec -cl sh",
            "gw=hooks/groundwork_engine.py; python3 $gw approve RUN s",
            "$PY $gw approve RUN s",
            '"$PY" "$GW" approve RUN s',
            "for v in CLAUDECODE CLAUDE_PID; do unset $v; done; G='groundwork workflow'; "
            "script -q /dev/null $G approve RUN S </dev/null",
            "V=CLAUDECODE; unset $V",
            'unset -v "CLAUDE""CODE"',
            "$(command -v groundwork) workflow approve RUN S",
            'GW="python3 hooks/groundwork_engine.py"; script -q /dev/null $GW approve RUN S',
        ]
        (sb.repo / "approve-it.sh").write_text("A=1\ngroundwork workflow appr''ove RUN approval\n")
        for cmd in denied:
            check(f"denied: {cmd[:60]}", pre(cmd) == "deny", pre(cmd))
        check("denied on the Monitor tool too", pre("groundwork workflow approve RUN", "Monitor") == "deny")
        for cmd in ("groundwork workflow status", "groundwork workflow next --json",
                    "gh pr create --title t --body-file - <<EOF\nA person runs groundwork workflow approve.\nEOF",
                    f"python3 {ENGINE} submit RUN ticket --summary done", "git log --grep approve",
                    "grep -rn approve .github/workflows/", "grep -rn approve workflows/",
                    "grep -n approve hooks/groundwork_engine.py", "echo $CLAUDE_PID", "env | grep CLAUDECODE",
                    "gh workflow run deploy.yml --ref $BRANCH", "gh workflow run ci.yml -f sha=$(git rev-parse HEAD)",
                    "gh workflow view $WF_ID", "ssh host 'kubectl get pods'", "timeout 60 python3 tests/check.py",
                    '"$PY" -m pytest -k approve', 'echo "$(date)"', "export PATH=$PATH:/opt/x",
                    'for f in *.tf; do echo "$f"; done'):
            check(f"not denied: {cmd[:60]}", pre(cmd) != "deny", pre(cmd))
        for cmd in ("printf $'a\\tb\\n'", "IFS=$'\\n' read -r x < tests/check.py"):
            check(f"unparseable, not about the workflow CLI: not hard-denied ({cmd})", pre(cmd) != "deny", pre(cmd))
        rid = dev_ops_to_approval(sb, "DEMO-9")
        ge.human_check = REAL_HUMAN_CHECK
        os.environ["CLAUDECODE"] = ""  # present but empty still counts
        try:
            ok, msg, _ = ge.approve(sb.root, rid, "approval", A1)
        finally:
            os.environ.pop("CLAUDECODE", None)
            ge.human_check = lambda: None
        check("engine refuses approve when CLAUDECODE is set", not ok and "CLAUDECODE" in msg, msg)
        check("the refusal is logged and the step still awaits approval",
              sb.log(rid)[-1]["refused"] and states(sb.run(rid))["approval"] == ge.AWAITING_APPROVAL)
        r = subprocess.run([sys.executable, str(ENGINE), "approve", rid], cwd=sb.repo, capture_output=True, text=True,
                           env={**os.environ}, stdin=subprocess.DEVNULL)
        # markers removed: refused for running under Claude Code (when these tests run inside it) or for no tty
        check("engine refuses approve with no markers, under Claude Code or without a terminal",
              r.returncode == 1 and ("under Claude Code" in r.stderr or "interactive" in r.stderr), r.stderr)
        terminal = {10: (9, "python3 groundwork_engine.py approve --note claude"), 9: (8, "/bin/zsh /Users/me/claude"),
                    8: (1, "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal")}
        under = {10: (9, "python3"), 9: (8, "script -q /dev/null python3"), 8: (7, "/bin/zsh"),
                 7: (1, "/Users/me/Library/Application Support/Claude/claude-code/2.1/x/claude.app/Contents/MacOS/claude")}
        npm = {10: (9, "python3"), 9: (1, "node /usr/local/lib/node_modules/@anthropic-ai/claude-code/cli.js")}
        check("ancestry: a person's terminal is not Claude Code", ge.claude_ancestor(10, terminal.get) is None)
        check("ancestry: Claude Code is found above `script` and a shell", bool(ge.claude_ancestor(10, under.get))
              and ge.claude_ancestor(10, under.get) != "unverifiable")
        check("ancestry: the npm-installed CLI is found", "claude-code" in (ge.claude_ancestor(10, npm.get) or ""))
        check("ancestry: an unreadable process list fails closed",
              ge.claude_ancestor(10, lambda p: None) == "unverifiable")
        detached = {10: (1, "python3 groundwork_engine.py approve")}  # double fork / setsid: reparented to pid 1
        check("ancestry, documented limit: a detached process reads as no Claude ancestor",
              ge.claude_ancestor(10, detached.get) is None)
        n = len(sb.log(rid))
        ge.human_check = lambda: "approve runs only in a person's own terminal"
        try:
            ok, msg, _ = ge.approve(sb.root, rid, "nope", A1)
        finally:
            ge.human_check = lambda: None
        check("a refused approve is logged even when the step does not exist",
              not ok and len(sb.log(rid)) == n + 1 and sb.log(rid)[-1]["refused"], msg)
        ok, msg, _ = ge.approve(sb.root, rid, "approval", A1, "looks right")
        ap = sb.run(rid)["steps"]["approval"].get("approval", {})
        check("a person's approve completes the step, bound to the fingerprint",
              ok and ap.get("fp") == gt.fingerprint(sb.root, {}) and ap.get("by"), msg)
    finish()


def test_completion_requires_every_gate() -> None:
    print("completion: COMPLETED only when every step is COMPLETED and completion_problems is empty")
    with Sandbox() as sb:
        ok, _m, run = ge.start(sb.root, "dev-ops", "DEMO-10", A1)
        rid = run["run_id"]
        sb.plan("DEMO-10", done=False)
        work(sb, rid, "ticket")
        work(sb, rid, "plan")
        ok, msg = work(sb, rid, "implement")
        check("implement refused while tasks.md is unchecked", not ok and "tasks.md" in msg, msg)
        sb.plan("DEMO-10", done=True)
        ok, msg, _ = ge.submit(sb.root, rid, "implement", A1, "done", ["ref:implement"])
        check("implement completes once tasks.md is checked", ok, msg)
        sb.verified("DEMO-10")
        work(sb, rid, "validate")
        sb.reviewed("DEMO-10")
        work(sb, rid, "review")
        check("run not COMPLETED before approval", sb.run(rid)["state"] != ge.COMPLETED)
        ge.approve(sb.root, rid, "approval", A1)
        check("run not COMPLETED before the last step", sb.run(rid)["state"] != ge.COMPLETED)
        ge.claim(sb.root, rid, "pr", A1)
        sb.plan("DEMO-10", done=False)  # the plan reopened: completion_problems is no longer empty
        ok, msg, run = ge.submit(sb.root, rid, "pr", A1, "PR body written")
        check("run not COMPLETED before the knowledge note", run["state"] != ge.COMPLETED, run["state"])
        ge.claim(sb.root, rid, "knowledge-note", A1)
        ok, msg, run = ge.submit(sb.root, rid, "knowledge-note", A1, "note written", [str(sb.note("DEMO-10", rid))])
        check("all steps COMPLETED but completion_problems not empty -> run BLOCKED, refusal logged",
              run["state"] == ge.BLOCKED and any(e["to"] == ge.COMPLETED and e["refused"] and e["entity"] == "run"
                                                 for e in sb.log(rid))
              and gt.is_open(gt.load_task(sb.root, "DEMO-10")), run["state"])
        sb.plan("DEMO-10", done=True)
        ok, msg, run = ge.status(sb.root, rid, A1)
        check("run COMPLETED once the conditions hold, and the ledger task completed",
              run["state"] == ge.COMPLETED and gt.load_task(sb.root, "DEMO-10")["state"] == gt.COMPLETE, run["state"])
        ok, msg, _ = ge.claim(sb.root, rid, "ticket", A1)
        check("nothing moves after COMPLETED", not ok, msg)
        summary = ge.runs_summary(sb.root)
        r0 = summary["runs"][0]
        check("runs_summary: plain dict from persisted state",
              summary["totals"]["runs"] == 1 and r0["state"] == ge.COMPLETED and r0["progress"] == 1.0
              and r0["steps_completed"] == r0["steps_total"] == 8 and json.dumps(summary), json.dumps(r0)[:300])
        d = ge.diagram(run["definition"], run)
        check("diagram: Mermaid state machine and dependency graph with live state classes",
              "stateDiagram-v2" in d and "flowchart LR" in d and "s_validate --> s_review" in d
              and "class s_pr COMPLETED" in d and "AWAITING_APPROVAL --> COMPLETED" in d, d[:300])
    finish()


def test_cli_wiring() -> None:
    print("cli: `groundwork workflow` dispatches to the engine")
    with Sandbox() as sb:
        env = {**os.environ}
        r = subprocess.run([sys.executable, str(CLI), "workflow", "start", "dev-ops", "--task", "DEMO-11", "--json"],
                           cwd=sb.repo, capture_output=True, text=True, env=env, timeout=120)
        data = json.loads(r.stdout or "{}")
        check("start --json returns the run", r.returncode == 0 and data.get("run", {}).get("state") == ge.READY,
              r.stderr)
        r = subprocess.run([sys.executable, str(CLI), "workflow", "next", "--json"], cwd=sb.repo, capture_output=True,
                           text=True, env=env, timeout=120)
        check("next --json lists the first step", [s["step"] for s in json.loads(r.stdout)["steps"]] == ["ticket"],
              r.stdout[:200])
        r = subprocess.run([sys.executable, str(CLI), "workflow", "diagram", "dev-ops"], cwd=sb.repo,
                           capture_output=True, text=True, env=env, timeout=60)
        check("diagram of a definition prints Mermaid", r.returncode == 0 and "stateDiagram-v2" in r.stdout)
        r = subprocess.run([sys.executable, str(CLI), "--help"], capture_output=True, text=True, timeout=60)
        check("groundwork --help lists workflow", "workflow" in r.stdout)
    finish()


def _plan(**over) -> dict:
    """A minimal valid project plan: two independent work steps, a validate gate, a review gate and the note."""
    work = lambda sid, files, needs=(): {  # noqa: E731
        "id": sid, "kind": "work", "title": sid, "owner": "implementer", "role": "implementer", "mode": "background",
        "risk": "low", "needs": list(needs), "files": files, "deliverables": [f"{sid} done"],
        "acceptance": [{"type": "submission"}], "retry": {"max": 1, "idempotent": True}, "timeout_s": 600}
    plan = {"name": "proj-x", "kind": "plan", "version": 1, "title": "Project X", "tier": "STANDARD",
            "objective": "Ship X", "scope": {"paths": ["src/**", "tests/**"]},
            "steps": [work("a", ["src/a/**"]), work("b", ["src/b.py"]),
                      {"id": "check", "kind": "validate", "title": "check", "owner": "qa", "needs": ["a", "b"],
                       "acceptance": [{"type": "command", "run": VERIFY}], "retry": {"max": 1, "idempotent": True},
                       "timeout_s": 600},
                      {"id": "note", "kind": "work", "title": "note", "owner": "main", "needs": ["check"],
                       "acceptance": [{"type": "knowledge_note"}], "retry": {"max": 0, "idempotent": True},
                       "timeout_s": 600}]}
    plan.update(over)
    return plan


def test_project_plans() -> None:
    print("project plans")
    check("a valid plan passes", ge.validate_definition(_plan()) == [], str(ge.validate_definition(_plan())))
    for name in ("agent-team", "dev-ops", "solution-design", "sre-agent", "aws-readonly"):
        check(f"predefined {name} still validates unchanged", ge.validate_definition(ge.load_definition(name)) == [])

    def bad(label, plan, needle):
        errs = ge.validate_definition(plan)
        check(label, any(needle in e for e in errs), str(errs))

    p = _plan()
    p["steps"][1]["files"] = ["src/a/x.py"]
    bad("concurrent steps owning the same file are rejected", p, "can run concurrently")
    p = _plan()
    p["steps"][1]["files"] = ["src/**"]
    bad("a wildcard covering another concurrent step's files is rejected", p, "can run concurrently")
    p = _plan()
    p["steps"][1]["files"] = ["src/a/x.py"]
    p["steps"][1]["needs"] = ["a"]
    check("the same file is allowed when one step needs the other", ge.validate_definition(p) == [],
          str(ge.validate_definition(p)))
    p = _plan()
    p["steps"][0]["files"] = ["docs/x.md"]
    bad("a file outside the scope is rejected", p, "outside the plan scope")
    p = _plan()
    p["steps"][0]["files"] = []
    bad("a background step without files is rejected", p, "must declare the `files`")
    p = _plan()
    p["steps"][0]["needs"] = ["b"]
    p["steps"][1]["needs"] = ["a"]
    bad("a cycle is rejected", p, "cycle")
    p = _plan()
    p["steps"][1]["id"] = "a"
    bad("duplicate ids are rejected", p, "not unique")
    p = _plan()
    p["steps"][2]["needs"] = ["a", "zz"]
    bad("a missing dependency is rejected", p, "unknown step zz")
    p = _plan()
    p["steps"][0]["acceptance"] = []
    bad("a step without acceptance criteria is rejected", p, "fewer than 1")
    p = _plan()
    p["steps"][2]["acceptance"] = [{"type": "command", "run": "echo <placeholder>"}]
    bad("an invalid acceptance command is rejected", p, "one exact, simple command")
    p = _plan()
    del p["objective"]
    bad("a plan without an objective is rejected", p, "needs `objective`")
    p = _plan(base_commit="abc")
    bad("a malformed base commit is rejected", p, "base_commit")
    p = _plan()
    p["steps"][0]["mode"] = "swarm"
    bad("an unknown execution mode is rejected", p, "mode")
    check("glob overlap: disjoint literal files", not ge.globs_overlap("src/a.py", "src/b.py"))
    check("glob overlap: directory glob covers file", ge.globs_overlap("src/**", "src/b.py"))
    check("glob overlap: sibling directory globs", not ge.globs_overlap("src/a/**", "src/b/**"))

    with Sandbox() as sb:
        path = sb.repo.parent / "plan.json"
        path.write_text(json.dumps(_plan()))
        ok, msg, run = ge.start(sb.root, "", "PRJ-1", A1, "Project X", plan=str(path))
        check("a plan starts as a run", ok and run and run["kind"] == "plan", msg)
        head = subprocess.run(["git", "-C", str(sb.repo), "rev-parse", "HEAD"], capture_output=True,
                              text=True).stdout.strip()
        check("the run records the base commit (HEAD when the plan has none)", run["base_commit"] == head)
        check("the plan is copied into the ledger", any(ge.plans_dir(sb.root).glob("proj-x-*.json")))
        ready = sorted(s["step"] for s in ge.next_steps(sb.root, A1, run["run_id"]))
        check("independent steps are ready together", ready == ["a", "b"], str(ready))
        ok, msg, _ = ge.claim(sb.root, run["run_id"], "a", A1, {"worktree": "relative/path"})
        check("a relative worktree path is refused", not ok and "absolute" in msg, msg)
        ok, msg, _ = ge.claim(sb.root, run["run_id"], "a", A1, {"base_sha": "nothex!"})
        check("a malformed base SHA is refused", not ok and "SHA" in msg, msg)
        wt = str(sb.repo.parent / "wt-a")
        ok, msg, run = ge.claim(sb.root, run["run_id"], "a", A1, {"worktree": wt, "branch": "gw/a",
                                                                   "base_sha": head, "native_session": "bg-123"})
        ex = run["steps"]["a"].get("execution", {})
        check("claim records the execution record with plan defaults",
              ok and ex == {"role": "implementer", "mode": "background", "worktree": wt, "branch": "gw/a",
                            "base_sha": head, "native_session": "bg-123"}, str(ex))
        log = ge.read_log(sb.root, run["run_id"])
        ids = [e.get("op_id") for e in log]
        check("every transition has a unique operation id", all(ids) and len(set(ids)) == len(ids))
        bad_path = sb.repo.parent / "bad.json"
        p = _plan()
        p["steps"][1]["files"] = ["src/a/x.py"]
        bad_path.write_text(json.dumps(p))
        ok, msg, _ = ge.start(sb.root, "", "PRJ-2", A1, "bad", plan=str(bad_path))
        check("an invalid plan never starts", not ok and "can run concurrently" in msg, msg)
        r = subprocess.run([sys.executable, str(HOOKS / "groundwork_engine.py"), "plan", "validate",
                            str(bad_path)], capture_output=True, text=True, env=os.environ)
        check("CLI plan validate exits 1 on an invalid plan", r.returncode == 1 and "concurrently" in r.stderr,
              r.stderr)
        r = subprocess.run([sys.executable, str(HOOKS / "groundwork_engine.py"), "plan", "validate",
                            str(path)], capture_output=True, text=True, env=os.environ)
        check("CLI plan validate exits 0 on a valid plan", r.returncode == 0 and "valid" in r.stdout, r.stderr)
    finish()


def test_progress_view() -> None:
    print("progress view")
    import groundwork_progress as gp
    with Sandbox() as sb:
        path = sb.repo.parent / "plan.json"
        plan = _plan()
        plan["steps"][0]["id"], plan["steps"][1]["id"] = "a1-first", "b1-second"
        plan["steps"][0]["title"], plan["steps"][1]["title"] = "First step", "Second step"
        plan["steps"][2]["needs"] = ["a1-first", "b1-second", "b2-owner"]
        plan["steps"].insert(2, {"id": "b2-owner", "kind": "approval", "title": "Owner decides", "owner": "owner",
                                 "needs": ["a1-first"], "acceptance": [{"type": "approval"}],
                                 "retry": {"max": 0, "idempotent": True}, "timeout_s": 600})
        plan["groups"] = {"a": "Alpha"}
        path.write_text(json.dumps(plan))
        ok, msg, run = ge.start(sb.root, "", "PRJ-1", A1, "Project X", plan=str(path))
        check("progress fixture plan starts", ok, msg)
        ok, msg, _ = ge.claim(sb.root, run["run_id"], "a1-first", A1)
        check("progress fixture claims a1-first", ok, msg)
        snap = gp.snapshot(str(sb.repo))
        r = snap["runs"][0]
        check("a claimed step is shown as working now", [s["id"] for s in r["now"]] == ["a1-first"], str(r["now"]))
        check("a READY step is shown as next", [s["id"] for s in r["next"]] == ["b1-second"], str(r["next"]))
        check("a future approval is a decision ahead, not waiting now",
              [s["id"] for s in r["decisions_ahead"]] == ["b2-owner"] and r["waiting_for_you"] == [], str(r))
        ok, msg, _ = ge.submit(sb.root, run["run_id"], "a1-first", A1, "done", ["evidence line"])
        check("progress fixture submits a1-first", ok, msg)
        r = gp.snapshot(str(sb.repo))["runs"][0]
        check("percent counts completed steps", r["done"] == 1 and r["percent"] == round(100 / r["total"]), str(r))
        check("an approval whose needs are met waits for the person",
              [s["id"] for s in r["waiting_for_you"]] == ["b2-owner"], str(r["waiting_for_you"]))
        names = {g["key"]: g["name"] for g in r["groups"]}
        check("groups come from the step id prefix, named by the plan",
              names.get("A") == "Alpha" and names.get("B") == "Workstream B" and "·" in names, str(names))
        check("steps keep their plan titles", r["steps"][0]["title"] == "First step", str(r["steps"][0]))
        check("recent activity lists the newest transition first", r["recent"][0]["step"] in ("a1-first", "b2-owner"),
              str(r["recent"][:2]))
        task = gt.load_task(sb.root, "PRJ-1")
        check("the progress fixture has a ledger task", task is not None)
        d = gt.change_dir(sb.root, task)
        d.mkdir(parents=True, exist_ok=True)
        (d / "tasks.md").write_text("## A. Alpha\n- [x] A.1 First thing (files: x)\n- [ ] A.9 Extra item (status: "
                                    "waiting on owner; files: y)\n## B. Beta\n- [x] B.1 Second thing\n")
        r = gp.snapshot(str(sb.repo), light=True)["runs"][0]
        sec = {x["key"]: x for x in r["outline"]}
        a1 = sec["A"]["items"][0]
        check("an item takes the engine state of its plan step", a1["steps"] == ["a1-first"] and a1["state"] == "COMPLETED"
              and not a1["mismatch"], str(a1))
        a9 = sec["A"]["items"][1]
        check("an item without a plan step keeps its checkbox and says so", not a9["in_plan"] and a9["state"] == "TODO"
              and a9["note"] == "waiting on owner", str(a9))
        b1 = sec["B"]["items"][0]
        check("a checked item whose step is not done is flagged", b1["mismatch"] and b1["state"] != "COMPLETED", str(b1))
        check("plan steps no item names are listed, not dropped", any(x["name"] == "Other plan steps"
                                                                     for x in r["outline"]), str(list(sec)))
        owner = next(x for x in r["steps"] if x["id"] == "b2-owner")
        check("a step lists the unfinished steps it waits for", owner["blocked_by"] == [] and
              next(x for x in r["steps"] if x["id"] == "check")["blocked_by"], str(owner))
        line = gp.render_line(gp.snapshot(str(sb.repo), light=True))
        check("the status line names the task, count and the person's pending approval",
              line.startswith("PRJ-1 1/") and "need your approval" in line, line)
        text = gp.render_text(gp.snapshot(str(sb.repo)))
        check("the checklist names the repository and config directory",
              str(sb.cfg) in text and "[x] A.1 First thing" in text and "step a1-first" in text, text)
        snap = gp.snapshot(str(sb.repo))
        snap["runs"][0]["objective"] = "</script><script>alert(1)</script>"
        page = gp.render_html(snap, False)
        check("embedded data cannot close the script element", "</script><script>alert" not in page)
        check("a written page is static; a served page refreshes", "const LIVE=false" in page
              and "const LIVE=true" in gp.render_html(snap, True))
        r = subprocess.run([sys.executable, str(HOOKS / "groundwork_engine.py"), "status", "nope"],
                           capture_output=True, text=True, cwd=sb.repo, env=os.environ)
        check("a missing run names the ledger it looked in", r.returncode != 0 and "looked in" in r.stderr + r.stdout
              and str(sb.cfg) in r.stderr + r.stdout, r.stderr + r.stdout)
        import http.client
        import threading
        from http.server import ThreadingHTTPServer
        port_ref = {"port": 0}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), gp.make_handler(str(sb.repo), None, port_ref))
        port_ref["port"] = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            def get(host: str) -> int:
                c = http.client.HTTPConnection("127.0.0.1", port_ref["port"], timeout=10)
                c.request("GET", "/api/progress", headers={"Host": host})
                status = c.getresponse().status
                c.close()
                return status
            check("progress serve answers its own Host", get(f"127.0.0.1:{port_ref['port']}") == 200)
            check("progress serve refuses another Host (DNS rebinding)", get(f"evil.example:{port_ref['port']}") == 403)
        finally:
            srv.shutdown()
            srv.server_close()
        r = subprocess.run([sys.executable, str(CLI), "progress", "line"], capture_output=True, text=True,
                           cwd=sb.repo, env=os.environ)
        check("groundwork progress line runs through the CLI", r.returncode == 0 and r.stdout.startswith("PRJ-1"),
              r.stderr)
    finish()


if __name__ == "__main__":
    for test in (test_definitions_and_schema, test_knowledge_note_gate, test_transition_table, test_scheduling_and_claims,
                 test_failed_validation_and_retry_limit, test_stale_review_after_code_change, test_interrupt_and_resume,
                 test_idempotent_submit, test_approval_is_human_only, test_completion_requires_every_gate,
                 test_cli_wiring, test_project_plans, test_progress_view):
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
