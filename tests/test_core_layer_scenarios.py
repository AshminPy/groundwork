#!/usr/bin/env python3
"""Scenario test for the enforced core layer (openspec/changes/gw-2-8-core-layer-on-2-6/, design §Verification).

Replays, as real hook inputs, the failure sequence of a long infrastructure task that did not finish: changes made
before the requirements and inputs were settled, a risk the prompt did not name, an unchecked "pushed" claim, a
reviewer that checked out another commit in the live tree, and context from another session's task. Shell commands
are never judged by their text (docs/adr/0002); a repository change they make is detected and reported
(docs/adr/0003).

Run: python3 tests/test_core_layer_scenarios.py   (or: python3 -m pytest tests -q)
Every hook runs as a subprocess with a JSON payload on stdin, in temporary git repositories, with CLAUDE_CONFIG_DIR
pointing at a temporary directory (the developer's own configuration is never touched).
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
TASKS = HOOKS / "groundwork_tasks.py"
REPLY = HOOKS / "groundwork_reply_check.py"
SNAPSHOT = HOOKS / "groundwork_session_snapshot.py"
BRIEF = HOOKS / "groundwork_brief.py"
REVIEW = HOOKS / "require_material_review.py"
sys.path.insert(0, str(HOOKS))
import groundwork_tasks as gt  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
KEY = "COR-501"


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {str(detail)[:600]}")
        print(f"  FAIL {name}  {str(detail)[:600]}")


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **GIT_ENV}).stdout


def make_repo(base: Path, name: str) -> Path:
    repo = base / name
    (repo / "infra").mkdir(parents=True)
    (repo / "docs").mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("# fixture\n")
    (repo / "CHANGELOG.md").write_text("# changelog\n")
    (repo / "docs" / "guide.md").write_text("guide\n")
    (repo / "infra" / "main.tf").write_text("# proxy host\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def contract_text(risk: str = "low", evidence: bool = True, extra_req: str = "") -> str:
    ev = " — EVIDENCE: `git ls-files infra`" if evidence else ""
    return (f"# Contract: {KEY} proxy host config\nSource: owner prompt\nTarget: repository fixture, infra/\n"
            f"Risk: {risk}\n\n## Requirements\n- R1: \"add the proxy host config\" — owner prompt\n{extra_req}\n"
            "## Open questions\n- none\n\n## Prior work\n- infra/main.tf is the only module — `git ls-files`\n\n"
            f"## Verified inputs\n- I1: infra/main.tf exists{ev}\n\n"
            "## Plan\n- S1 [R1]: write infra/proxy.tf — CHECK: `git status --short` — EXPECT: infra/proxy.tf listed\n\n"
            "## Approvals\n- none\n")


class Env:
    def __init__(self, base: Path):
        self.cfg = base / "claude"
        self.cfg.mkdir(parents=True)
        self.env = {**os.environ, **GIT_ENV, "CLAUDE_CONFIG_DIR": str(self.cfg)}
        for k in ("GROUNDWORK_TASK_GATE", "GROUNDWORK_WORKER", "GROUNDWORK_CONTRACT", "GROUNDWORK_REPLY_CHECK",
                  "GROUNDWORK_BRIEF", "GROUNDWORK_SNAPSHOT", "GROUNDWORK_CLAIMS", "GROUNDWORK_DONE", "GROUNDWORK_RISK",
                  "GROUNDWORK_REVIEW", "GROUNDWORK_SESSION_CONTEXT"):
            self.env.pop(k, None)
        self.env["GROUNDWORK_STOP"] = "ask"

    def run(self, script: Path, payload: dict, extra_env: dict | None = None) -> dict | None:
        # as installed: isolated and without site (scripts/merge_settings.py PY), so start-up injection is covered
        r = subprocess.run([sys.executable, "-I", "-S", str(script)], input=json.dumps(payload), capture_output=True,
                           text=True,
                           timeout=90, env={**self.env, **(extra_env or {})})
        out = r.stdout.strip()
        return json.loads(out) if out else None

    def gate(self, event: str, repo: Path, session: str = "s1", extra_env: dict | None = None, **fields):
        return self.run(GATE, {"hook_event_name": event, "cwd": str(repo), "session_id": session, **fields}, extra_env)

    def edit(self, repo: Path, rel: str, new: str, session: str = "s1", extra_env: dict | None = None, **extra):
        return self.gate("PreToolUse", repo, session, extra_env, tool_name="Edit",
                         tool_input={"file_path": str(repo / rel), "old_string": "", "new_string": new}, **extra)

    def bash(self, repo: Path, command: str, session: str = "s1", **extra):
        return self.gate("PreToolUse", repo, session, tool_name="Bash", tool_input={"command": command}, **extra)

    def ran(self, repo: Path, command: str, ok: bool = True, session: str = "s1", extra_env: dict | None = None,
            **extra):
        if ok:
            return self.gate("PostToolUse", repo, session, extra_env, tool_name="Bash", tool_input={"command": command},
                             tool_response={"stdout": "", "stderr": ""}, **extra)
        return self.gate("PostToolUseFailure", repo, session, extra_env, tool_name="Bash",
                         tool_input={"command": command}, error="Exit code 2", **extra)

    def shell(self, repo: Path, command: str, effect, call_id: str, session: str = "s1",
              extra_env: dict | None = None):
        """A Bash call as Claude Code runs it: PreToolUse, the command's effect on disk, PostToolUse."""
        pre = self.gate("PreToolUse", repo, session, extra_env, tool_name="Bash", tool_input={"command": command},
                        tool_use_id=call_id)
        if effect:
            effect()
        return pre, self.ran(repo, command, session=session, extra_env=extra_env, tool_use_id=call_id)

    def cli(self, cwd: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TASKS), *args], cwd=cwd, capture_output=True, text=True,
                              timeout=120, env=self.env)

    def _with_cfg(self, fn):
        old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        try:
            return fn()
        finally:
            if old is None:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = old

    def task(self, repo: Path, key: str = KEY) -> dict | None:
        return self._with_cfg(lambda: gt.load_task(gt.repo_root(repo), key))

    def contract(self, repo: Path, key: str = KEY) -> Path:
        return self._with_cfg(lambda: gt.contract_path(gt.repo_root(repo), key))

    def fingerprint(self, repo: Path) -> str:
        return self._with_cfg(lambda: gt.fingerprint(gt.repo_root(repo), {}))

    def completion(self, repo: Path, key: str = KEY) -> list[str]:
        return self._with_cfg(lambda: gt.completion_problems(gt.repo_root(repo), gt.load_task(gt.repo_root(repo), key)))


def decision(out: dict | None) -> str | None:
    return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")


def reason(out: dict | None) -> str:
    return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason", "")


def context(out: dict | None) -> str:
    return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


def transcript(path: Path, prompt: str, calls: list[tuple[str, dict, bool, str]], cwd: Path) -> Path:
    """A Claude Code transcript: one human prompt, then each (tool, input, ok, output) as a tool_use and its result."""
    lines = [{"type": "user", "cwd": str(cwd), "message": {"role": "user", "content": prompt}}]
    for i, (tool, ti, ok, output) in enumerate(calls):
        lines.append({"type": "assistant", "cwd": str(cwd), "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": tool, "input": ti}]}})
        lines.append({"type": "user", "cwd": str(cwd), "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": output, "is_error": not ok}]}})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return path


def stop(env: Env, repo: Path, text: str, tpath: Path, session: str = "s1") -> dict | None:
    return env.run(REPLY, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": session,
                           "transcript_path": str(tpath), "last_assistant_message": text, "stop_hook_active": False})


def test_contract_gate_and_retier() -> None:
    print("core layer: contract before change, risk from changes, plan checks")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = Env(base)
        repo = make_repo(base, "fixture")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        task = env.task(repo)
        check("a keyed prompt records a STANDARD task bound to the session",
              task is not None and task["tier"] == gt.STANDARD and "s1" in gt.task_sessions(task), task)
        check("intake creates the contract from the template", env.contract(repo).is_file())

        out = env.edit(repo, "infra/proxy.tf", "# proxy\n")
        check("an edit before the contract validates is denied", decision(out) == "deny", out)
        check("the denial names the missing elements", "Requirements" in reason(out) and "Plan" in reason(out),
              reason(out))
        check("read-only work is not gated", decision(env.bash(repo, "git status --short")) != "deny")
        check("a read of the repository is not gated",
              env.gate("PreToolUse", repo, tool_name="Read", tool_input={"file_path": str(repo / "infra/main.tf")})
              is None)
        pre, post = env.shell(repo, "echo x > infra/proxy.tf", lambda: (repo / "infra" / "proxy.tf").write_text("x\n"),
                              "b1")
        check("a shell command is never refused by its text (ADR 0002)", decision(pre) is None, pre)
        check("a repository change by a shell command before the contract validates is reported at once",
              "Out-of-contract change" in context(post) and "infra/proxy.tf" in context(post), context(post))
        check("the Out-of-contract change is recorded on the task",
              len(env.task(repo).get("out_of_contract") or []) == 1, env.task(repo).get("out_of_contract"))
        tpath = transcript(base / "t-ooc.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo)
        out = stop(env, repo, "Working on it.", tpath)
        check("the next reply must report the Out-of-contract change",
              out is not None and "Out-of-contract change" in out.get("reason", ""), out)
        check("a reply that does not name it is blocked again",
              (stop(env, repo, "Reported the change.", tpath) or {}).get("decision") == "block")
        check("a reply that reports it (naming the path) clears it",
              stop(env, repo, "A shell command wrote infra/proxy.tf out of contract; undoing it.", tpath) is None)
        (repo / "infra" / "proxy.tf").unlink()
        pre, post = env.shell(repo, "git status --short", None, "b2")
        check("a shell command that changes nothing is not reported", "Out-of-contract" not in context(post),
              context(post))

        out = env.gate("PreToolUse", repo, tool_name="Write",
                       tool_input={"file_path": str(env.contract(repo)), "content": "x"})
        check("writing the contract itself with the file tools is allowed", decision(out) is None, out)

        env.contract(repo).write_text(contract_text(evidence=False))
        out = env.edit(repo, "infra/proxy.tf", "# proxy\n")
        check("a contract whose input has no evidence is denied, naming it",
              decision(out) == "deny" and "I1" in reason(out) and "EVIDENCE" in reason(out), reason(out))
        r = env.cli(repo, "contract", KEY)
        check("`groundwork task contract` prints the path and what is missing",
              r.returncode == 1 and str(env.contract(repo)) in r.stdout and "EVIDENCE" in r.stdout, r.stdout)

        env.contract(repo).write_text(contract_text())
        out = env.edit(repo, "infra/proxy.tf", "# proxy\n")
        check("a complete contract allows the edit", decision(out) != "deny", out)
        check("the first change is recorded with the requirements baseline",
              bool(env.task(repo).get("first_change_at")) and "R1" in env.task(repo).get("contract_baseline", {}))
        r = env.cli(repo, "contract", KEY)
        check("`groundwork task contract` reports a valid contract", r.returncode == 0 and "valid" in r.stdout,
              r.stdout)

        iam = {"file_path": str(repo / "infra/iam.tf"), "old_string": "", "new_string": 'resource "aws_iam_role" "p" {}\n'}
        out = env.edit(repo, "infra/iam.tf", iam["new_string"])
        check("an IAM edit with the contract at Risk: low is denied, naming the risk it would raise",
              decision(out) == "deny" and "Risk: high" in reason(out) and "IAM" in reason(out), reason(out))
        check("a refused change never raises the task's risk",
              env.task(repo)["tier"] == gt.STANDARD and env.task(repo)["risk"]["level"] == "low", env.task(repo)["risk"])
        env.contract(repo).write_text(contract_text(risk="high"))
        check("raising Risk to high allows the IAM edit", decision(env.edit(repo, "infra/iam.tf", iam["new_string"])) != "deny")
        env.gate("PostToolUse", repo, tool_name="Edit", tool_input=iam, tool_response={"filePath": iam["file_path"]})
        task = env.task(repo)
        check("after the IAM edit ran, the STANDARD task is MATERIAL with a history entry",
              task["tier"] == gt.MATERIAL and any(h["event"] == "escalated" for h in task["history"]), task["history"])
        check("the re-tiered task is high risk", task["risk"]["level"] == "high", task["risk"])

        (repo / "infra" / "proxy.tf").write_text("# proxy\n")
        problems = env.completion(repo)
        check("completion is refused while the plan check never ran, naming the step",
              any("S1" in p and "never run" in p for p in problems), problems)
        env.ran(repo, "git  status   --short")
        task = env.task(repo)
        check("running the CHECK command exactly (whitespace-normalised) records it",
              any(c["step"] == "S1" and c["ok"] and c["exit_code"] == 0
                  for c in task["evidence"].get("plan_checks", [])), task["evidence"].get("plan_checks"))
        check("a passing check on the current code clears the step",
              not any("S1" in p for p in env.completion(repo)), env.completion(repo))
        (repo / "infra" / "proxy.tf").write_text("# proxy v2\n")
        check("a later change makes the check stale",
              any("S1" in p and "not re-run" in p for p in env.completion(repo)), env.completion(repo))
        env.ran(repo, "git status --short", ok=False)
        check("a failed run is recorded and does not clear the step",
              any("S1" in p and "failed" in p for p in env.completion(repo)), env.completion(repo))

        base_req = env.task(repo).get("contract_baseline")
        env.contract(repo).write_text(contract_text(risk="high").replace("add the proxy host config",
                                                                           "add a proxy host config"))
        tpath = transcript(base / "t-req.jsonl", "continue", [("Bash", {"command": "git status"}, True, "")], repo)
        out = stop(env, repo, "Updated the contract.", tpath)
        check("a requirement edited after the first change is reported for owner confirmation",
              out is not None and "needs owner confirmation" in out.get("reason", "") and "R1 edited" in
              out.get("reason", ""), out)
        out = stop(env, repo, "Updated the contract.", tpath)
        check("the same requirement change is reported once", out is None, out)
        check("the requirement baseline itself is unchanged", env.task(repo).get("contract_baseline") == base_req)

        out = env.edit(repo, "infra/other.tf", "# x\n", session="s2")
        check("another session without a bound task is not gated", decision(out) != "deny", out)
        env.contract(repo).write_text("broken")
        out = env.edit(repo, "infra/proxy.tf", "# y\n", extra_env={"GROUNDWORK_CONTRACT": "off"})
        check("GROUNDWORK_CONTRACT=off lets the change through", decision(out) != "deny", out)
        log = (env.cfg / "groundwork" / "core-layer.log")
        check("the switch use is logged", log.is_file() and "GROUNDWORK_CONTRACT=off" in log.read_text())
        r = subprocess.run([sys.executable, str(TASKS), "complete", KEY], cwd=repo, capture_output=True, text=True,
                           env={**env.env, "GROUNDWORK_CONTRACT": "off", "GROUNDWORK_DONE": "off"})
        check("the task CLI never honours the switches", r.returncode != 0 and "contract" in (r.stdout + r.stderr),
              r.stdout + r.stderr)
    finish()


def test_claims_and_citations() -> None:
    print("core layer: claims need session evidence; citations resolve across repositories")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = Env(base)
        repo = make_repo(base, "fixture")
        other = make_repo(base, "other")
        (other / "src").mkdir()
        (other / "src" / "proxy.py").write_text("a = 1\nb = 2\n")
        remote = base / "remote.git"
        git(base, "init", "-q", "--bare", str(remote))
        git(repo, "remote", "add", "origin", str(remote))

        calls = [("Bash", {"command": "git status"}, True, "clean")]
        out = stop(env, repo, "Done. The branch is pushed and all tests pass.",
                   transcript(base / "t0.jsonl", "go", calls, repo))
        check("a session with no bound Task (a Request) is never claim-checked", out is None, out)
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        out = stop(env, repo, "Done. The branch is pushed.", transcript(base / "t1.jsonl", "go", calls, repo))
        check("\"pushed\" with no push in the session is blocked with the evidence needed",
              out is not None and "pushed" in out["reason"] and "git push" in out["reason"], out)
        out = stop(env, repo, "Nothing was pushed yet; I have not pushed the branch.",
                   transcript(base / "t2.jsonl", "go", calls, repo))
        check("negated push claims are not claims", out is None, out)
        out = stop(env, repo, "Run `git push` once it is pushed for review.\n```\ngit push  # pushed\n```",
                   transcript(base / "t3.jsonl", "go", calls, repo))
        check("claims in code spans and conditional phrasing are ignored", out is None, out)

        git(repo, "push", "-q", "-u", "origin", "main")
        calls = [("Bash", {"command": "git commit -m x"}, True, ""), ("Bash", {"command": "git push -u origin main"},
                                                                      True, "")]
        out = stop(env, repo, "Committed and pushed.", transcript(base / "t4.jsonl", "go", calls, repo))
        check("a push after the last commit with HEAD equal to upstream passes", out is None, out)
        (repo / "infra" / "x.tf").write_text("x\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "local only")
        out = stop(env, repo, "Committed and pushed.", transcript(base / "t5.jsonl", "go", calls, repo))
        check("HEAD ahead of its upstream blocks the push claim",
              out is not None and "differs from its upstream" in out["reason"], out)
        calls2 = calls + [("Bash", {"command": "git commit -m y"}, True, "")]
        out = stop(env, repo, "Pushed.", transcript(base / "t6.jsonl", "go", calls2, repo))
        check("a commit after the last push blocks the push claim",
              out is not None and "came after" in out["reason"], out)

        out = stop(env, repo, "All tests pass.", transcript(base / "t7.jsonl", "go",
                                                             [("Bash", {"command": "ls"}, True, "")], repo))
        check("\"tests pass\" with no test command this turn is blocked", out is not None and "tests" in out["reason"],
              out)
        env.shell(repo, "python3 -m pytest -q", None, "test-run-1")  # the gate records the run on the current code
        out = stop(env, repo, "All tests pass.", transcript(base / "t8.jsonl", "go",
                                                             [("Bash", {"command": "python3 -m pytest -q"}, True,
                                                               "3 passed")], repo))
        check("a successful test command this turn supports \"tests pass\"", out is None, out)
        out = stop(env, repo, "The tests pass.", transcript(base / "t9.jsonl", "go",
                                                             [("Bash", {"command": "python3 -m pytest -q"}, False,
                                                               "1 failed")], repo))
        check("a failed test run does not support \"tests pass\"", out is not None, out)
        out = stop(env, repo, "Terraform plan succeeded.", transcript(base / "t10.jsonl", "go",
                                                                       [("Bash", {"command": "ls"}, True, "")], repo))
        check("\"plan succeeded\" with no plan run is blocked", out is not None and "plan" in out["reason"], out)
        out = stop(env, repo, "PR #12 was merged into main.", transcript(
            base / "t11.jsonl", "go", [("Bash", {"command": "gh pr view 12 --json state"}, True,
                                        '{"state":"OPEN"}')], repo))
        check("\"merged\" without MERGED output is blocked", out is not None and "merged" in out["reason"], out)
        out = stop(env, repo, "PR #12 was merged into main.", transcript(
            base / "t12.jsonl", "go", [("Bash", {"command": "gh pr view 12 --json state"}, True,
                                        '{"state":"MERGED"}')], repo))
        check("gh output showing MERGED supports \"merged\"", out is None, out)

        calls = [("Edit", {"file_path": str(other / "src" / "proxy.py"), "old_string": "a", "new_string": "a"}, True,
                  "ok")]
        out = stop(env, repo, "Changed `src/proxy.py:2` in the other checkout.",
                   transcript(base / "t13.jsonl", "go", calls, repo))
        check("a citation of a file in another repository the session edited is accepted", out is None, out)
        out = stop(env, repo, "See src/proxy.py:9.", transcript(base / "t14.jsonl", "go", calls, repo))
        check("a line past the end of that file is still reported", out is not None and "proxy.py:9" in out["reason"],
              out)
        out = stop(env, repo, "See infra/missing.tf:3.", transcript(base / "t15.jsonl", "go", calls, repo))
        check("a citation that resolves nowhere is reported", out is not None and "infra/missing.tf" in out["reason"],
              out)
        out = stop(env, repo, "Done.", transcript(base / "t16.jsonl", "go", calls, repo))
        check("\"Done.\" after a code edit with no check run after it is blocked",
              out is not None and "\"Done\"" in out["reason"], out)
        for text in ("Is it done?", "It is not done yet.", "Once it is fixed I will report back.",
                     "The ticket says \"all fixed\" but I have not checked."):
            out = stop(env, repo, text, transcript(base / "t16b.jsonl", "go", calls, repo))
            check(f"questions, negations and quotes are not done-claims: {text}", out is None, out)
        ok_calls = calls + [("Bash", {"command": "python3 -m pytest -q"}, True, "3 passed")]
        env.shell(repo, "python3 -m pytest -q", None, "test-run-2")
        out = stop(env, repo, "Fixed: the proxy value is set.", transcript(base / "t17.jsonl", "go", ok_calls, repo))
        check("a test run after the last edit supports \"fixed\"", out is None, out)
        note = [("Bash", {"command": "python3 -m pytest -q"}, True, "3 passed"),
                ("Write", {"file_path": str(env.cfg / "projects" / "p" / "memory" / "n.md"), "content": "x"}, True,
                 "ok")]
        out = stop(env, repo, "All tests pass.", transcript(base / "t18.jsonl", "go", note, repo))
        check("a memory note written after the test run does not make \"tests pass\" stale", out is None, out)
        bg = [("Bash", {"command": "python3 -m pytest -q", "run_in_background": True}, True, "started")]
        out = stop(env, repo, "All tests pass.", transcript(base / "t19.jsonl", "go", bg, repo))
        check("a background test run does not support \"tests pass\"", out is not None, out)
        out = env.run(REPLY, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": "s1",
                              "transcript_path": str(base / "t16.jsonl"), "last_assistant_message": "Done.",
                              "stop_hook_active": False}, {"GROUNDWORK_CLAIMS": "off"})
        check("GROUNDWORK_CLAIMS=off turns the claim check off", out is None, out)
        out = env.run(REPLY, {"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": "s1",
                              "prompt": "explain the proxy"})
        check("no format reminder or playbook is injected at prompt time", out is None, out)
    finish()


def test_reviewer_read_only_and_docs_fingerprint() -> None:
    print("core layer: reviewers cannot change the tree; docs-only edits keep the review current")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = Env(base)
        repo = make_repo(base, "fixture")
        review = {"agent_id": "a1", "agent_type": "ecc:code-reviewer"}
        out = env.edit(repo, "infra/main.tf", "x", **review)
        check("a review subagent may not edit files", decision(out) == "deny", out)
        out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(base / "notes.md"),
                                                                           "content": "x"},
                       scratchpad_dir=str(base), **review)
        check("a review subagent may write to the scratchpad", decision(out) != "deny", out)
        out = env.edit(repo, "infra/main.tf", "x", agent_id="a2", agent_type="Explore")
        check("a non-review subagent is not stopped by the reviewer check", "review subagent" not in reason(out), out)
        out = env.bash(repo, "git checkout 1234abc", **review)
        check("a reviewer's shell command is not judged by its text (ADR 0002)", decision(out) is None, out)

        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        env.contract(repo).write_text(contract_text())
        launch = {"subagent_type": "ecc:code-reviewer", "prompt": "review the diff"}
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=launch, tool_use_id="rv1")
        check("a reviewer launch is denied until the plan checks pass, naming the step",
              decision(out) == "deny" and "S1" in reason(out), out)
        named = {"subagent_type": "general-purpose", "name": "code-reviewer-2", "prompt": "review"}
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=named, tool_use_id="rv0")
        check("a subagent named like a reviewer but not of a review type is not a reviewer", decision(out) is None, out)
        env.ran(repo, "git status --short")
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=launch, tool_use_id="rv1")
        check("the reviewer launch is allowed once the plan checks pass", decision(out) is None, out)
        (repo / "infra" / "main.tf").write_text("# changed by the reviewer\n")
        result = "REVIEW RESULT\nVerdict: approve\nMust-fix: 0\nReviewed: x"
        out = env.gate("PostToolUse", repo, tool_name="Agent", tool_input=launch, tool_use_id="rv1",
                       tool_response={"status": "completed", "content": [{"type": "text", "text": result}]})
        check("a review during which the repository changed does not count, and the owner is told",
              "Review not counted" in context(out) and "rv1" in (env.task(repo).get("discounted_reviews") or []),
              context(out))
        check("the discounted review is not recorded as evidence", not env.task(repo)["evidence"].get("reviews"),
              env.task(repo)["evidence"].get("reviews"))
        git(repo, "checkout", "--", "infra/main.tf")
        env.gate("PreToolUse", repo, tool_name="Agent", tool_input=launch, tool_use_id="rv2")
        out = env.gate("PostToolUse", repo, tool_name="Agent", tool_input=launch, tool_use_id="rv2",
                       tool_response={"status": "completed", "content": [{"type": "text", "text": result}]})
        check("a review that changed nothing is recorded", "Review by ecc:code-reviewer recorded" in context(out),
              context(out))

        before = env.fingerprint(repo)
        (repo / "docs" / "guide.md").write_text("guide v2\n")
        (repo / "README.md").write_text("# fixture v2\n")
        (repo / "CHANGELOG.md").write_text("# changelog v2\n")
        (repo / "infra" / "README.md").write_text("module notes\n")
        check("docs-only edits keep the fingerprint (and so the review) current", env.fingerprint(repo) == before)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "docs")
        check("a docs-only commit has the same commit fingerprint as the working tree",
              env._with_cfg(lambda: gt.commit_fingerprint(str(repo))) == before)
        (repo / "docs" / "diagram.png").write_bytes(b"\x89PNG")
        check("an image under docs/ keeps the fingerprint", env.fingerprint(repo) == before)
        (repo / "docs" / "conf.py").write_text("project = 'x'\n")
        check("code under docs/ (conf.py) changes the fingerprint", env.fingerprint(repo) != before)
        (repo / "docs" / "conf.py").unlink()
        (repo / "docs" / "data.json").write_text("{}\n")
        check("data under docs/ (json) changes the fingerprint", env.fingerprint(repo) != before)
        (repo / "docs" / "data.json").unlink()
        (repo / "infra" / "rules.md").write_text("behaviour\n")
        check("other Markdown still changes the fingerprint", env.fingerprint(repo) != before)
    finish()


def test_fix_round_gaps() -> None:
    print("core layer: gaps found by independent review")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = Env(base)
        repo = make_repo(base, "fixture")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")

        out = env.bash(repo, f"python3 {TASKS} cancel {KEY}")
        check("Claude cancelling a tracked task asks the owner every time", decision(out) == "ask", out)
        check("the cancel prompt says it lifts the contract gate", "contract gate" in reason(out), reason(out))
        r = env.cli(repo, "complete", KEY)
        check("a STANDARD task with an untouched template contract cannot complete",
              r.returncode != 0 and "task contract" in r.stderr, r.stdout + r.stderr)

        cfg = env.cfg
        for path in (cfg / "GROUNDWORK" / "Tasks" / "x" / f"{KEY}.json", cfg / "HOOKS" / "groundwork_task_gate.py",
                     cfg / "Settings.json"):
            out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(path), "content": "{}"})
            check(f"a differently-cased path to Groundwork's records is still protected: {path.relative_to(cfg)}",
                  decision(out) in ("deny", "ask"), out)

        for note in (cfg / "projects" / "-tmp-fixture" / "memory" / "fact.md", cfg / "plans" / "plan.md"):
            out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(note), "content": "x"})
            check(f"Claude's own notes are not gated by the contract: {note.relative_to(cfg)}", decision(out) != "deny",
                  out)
        (repo / ".obsidian").mkdir()
        out = env.edit(repo, "infra/notes.tf", "x")
        check("an Obsidian folder inside a repository does not exempt it", decision(out) == "deny", out)
        vault = base / "vault"
        (vault / ".obsidian").mkdir(parents=True)
        out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(vault / "n.md"), "content": "x"})
        check("an Obsidian vault outside any repository is exempt", decision(out) != "deny", out)

        for cmd in ("git tag", "git tag -l 'v*'", "git submodule status", "git branch", "git stash list",
                    "find infra -name '*.tf'", "gh pr view 7"):
            check(f"the contract gate leaves shell commands alone: {cmd}", decision(env.bash(repo, cmd)) != "deny",
                  env.bash(repo, cmd))
        git_dir = repo / ".git" / "hooks" / "pre-commit"
        out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(git_dir), "content": "x"},
                       scratchpad_dir=str(base))
        check("a file-tool write into .git is refused or asked", decision(out) in ("deny", "ask"), out)
        out = env.gate("PreToolUse", repo, tool_name="Write",
                       tool_input={"file_path": str(repo / ".GIT" / "config"), "content": "x"})
        check("a differently-cased .git path is still caught", decision(out) in ("deny", "ask"), out)

        trivial = contract_text().replace("CHECK: `git status --short`", "CHECK: `git status --short || true`")
        env.contract(repo).write_text(trivial)
        out = env.edit(repo, "infra/proxy.tf", "# proxy\n")
        check("a trivially-true CHECK makes the contract invalid", decision(out) == "deny" and "passes whatever" in
              reason(out), reason(out))
        env.contract(repo).write_text(contract_text())
        check("a valid contract allows the edit", decision(env.edit(repo, "infra/proxy.tf", "# proxy\n")) != "deny")
        env.contract(repo).write_text(contract_text().replace("EXPECT: infra/proxy.tf listed", "EXPECT: anything"))
        tpath = transcript(base / "t-plan.jsonl", "go", [("Bash", {"command": "git status"}, True, "")], repo)
        out = stop(env, repo, "Updated the plan.", tpath)
        check("a plan step's EXPECT edited after the first change is reported for owner confirmation",
              out is not None and "plan S1 edited" in out.get("reason", ""), out)
        env.contract(repo).write_text(contract_text())

        doc = {"file_path": str(repo / "docs" / "iam.md"), "old_string": "", "new_string": "aws_iam_role example"}
        env.gate("PostToolUse", repo, tool_name="Edit", tool_input=doc, tool_response={})
        check("documentation naming an IAM resource does not raise the risk", env.task(repo)["tier"] == gt.STANDARD,
              env.task(repo)["risk"])
        env.gate("PostToolUse", repo, tool_name="Bash", tool_input={"command": "grep -rn aws_iam_ infra"},
                 tool_response={"stdout": ""})
        check("a read-only command naming an IAM resource does not raise the risk", env.task(repo)["tier"] == gt.STANDARD)

        env.contract(repo).write_text("broken")
        off = {"GROUNDWORK_CONTRACT": "off"}
        env.shell(repo, "echo token=supersecretvalue123 > infra/x.tf",
                  lambda: (repo / "infra" / "x.tf").write_text("t\n"), "b9", extra_env=off)
        log = (env.cfg / "groundwork" / "core-layer.log").read_text()
        check("with the contract switched off, a change is logged, not reported, with token-like values redacted",
              "supersecretvalue123" not in log and "GROUNDWORK_CONTRACT=off" in log, log[-400:])
        (repo / "infra" / "x.tf").unlink()
        env.contract(repo).write_text(contract_text())

        repo2 = make_repo(base, "second")
        env.gate("UserPromptSubmit", repo2, session="s9", prompt="COR-900: add the cache config")
        env.gate("UserPromptSubmit", repo2, session="s8", prompt="how did COR-900 handle the cache?")
        check("a question naming a key does not bind that task to the session",
              "s8" not in gt.task_sessions(env.task(repo2, "COR-900")), gt.task_sessions(env.task(repo2, "COR-900")))
        env.gate("UserPromptSubmit", repo2, session="s8", prompt="COR-900: also add a TTL setting")
        check("a work prompt for the key binds it", "s8" in gt.task_sessions(env.task(repo2, "COR-900")))

        marker = base / "fsmonitor-ran"
        hook = base / "fsmon.sh"
        hook.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
        hook.chmod(0o755)
        git(repo2, "config", "core.fsmonitor", str(hook))
        (repo2 / "infra" / "a.tf").write_text("x\n")
        tpath = transcript(base / "t-fs.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo2)
        stop(env, repo2, "See infra/a.tf:1 and missing.tf:3.", tpath)
        check("the reply check's git never starts a repository's fsmonitor program", not marker.exists())
    finish()


def test_session_bound_context() -> None:
    print("core layer: injected tasks and briefs belong to the session")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = Env(base)
        repo = make_repo(base, "fixture")
        env.gate("UserPromptSubmit", repo, prompt="COR-700: deploy the proxy instance to aws")
        t = env.task(repo, "COR-700")
        check("a MATERIAL task is recorded for session s1", t is not None and t["tier"] == gt.MATERIAL, t)
        env.gate("UserPromptSubmit", repo, session="s2", prompt="provision a new cloud vm for the gateway")
        s2 = [x for x in env._with_cfg(lambda: gt.open_tasks(gt.repo_root(repo))) if "s2" in gt.task_sessions(x)]
        check("a keyless prompt without `task:` is a Request: no task, and it does not attach to s1's task",
              not s2 and "s2" not in gt.task_sessions(env.task(repo, "COR-700")), [x["key"] for x in s2])
        env.gate("UserPromptSubmit", repo, session="s2", prompt="task: provision a new cloud vm for the gateway")
        s2 = [x for x in env._with_cfg(lambda: gt.open_tasks(gt.repo_root(repo))) if "s2" in gt.task_sessions(x)]
        check("a `task:` prompt records a Task bound to its own session",
              len(s2) == 1 and s2[0]["key"] != "COR-700", [x["key"] for x in s2])
        out = env.gate("UserPromptSubmit", repo, prompt="also update the cloud firewall for it")
        check("a keyless follow-up in s1 continues s1's task", "COR-700" in context(out), context(out))

        snap = env.run(SNAPSHOT, {"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": "s3"})
        text = context(snap)
        check("a new session sees other sessions' open tasks only as a count",
              "COR-700" not in text and "other open tasks in this repository (not bound to this session): 2" in text,
              text[:1500])
        snap = env.run(SNAPSHOT, {"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": "s1"})
        check("the session that owns a task sees it in full", "COR-700" in context(snap), context(snap)[:1500])

        env.run(BRIEF, {"hook_event_name": "PreCompact", "cwd": str(repo), "session_id": "s1"})
        brief = next((env.cfg / "groundwork" / "briefs").rglob("*.md"))
        brief.write_text(brief.read_text().replace("## Goal\n", "## Goal\nShip the proxy\n"))
        check("the brief records its task", "task: COR-700" in brief.read_text(), brief.read_text())
        out = env.run(BRIEF, {"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": "s3"})
        check("no brief from another session's task is injected", out is None, out)
        out = env.run(BRIEF, {"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": "s1"})
        check("the owning session gets its brief", "Ship the proxy" in context(out), out)
        out = env.run(BRIEF, {"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": "s3",
                              "prompt": "COR-700 continue the proxy work"})
        check("a prompt naming the brief's task loads it", "Ship the proxy" in context(out), out)
        old = time.time() - 8 * 86400
        os.utime(brief, (old, old))
        out = env.run(BRIEF, {"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": "s1"})
        check("a brief not updated for more than 7 days is not injected", out is None, out)
    finish()


def test_done_claim_after_shell_only_change() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env = Env(base)
        repo = make_repo(base, "fixture")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        env.contract(repo).write_text(contract_text())
        cmd = "sed -i '' s/proxy/PROXY/ infra/main.tf"
        env.shell(repo, cmd, lambda: (repo / "infra" / "main.tf").write_text("# PROXY host\n"), "c1")
        tp = transcript(base / "t.jsonl", "go", [("Bash", {"command": cmd}, True, "")], repo)
        for text in ("Fixed.", "Done."):
            out = stop(env, repo, text, tp)
            check(f"'{text}' after a shell-only code change with no check run is blocked",
                  (out or {}).get("decision") == "block", out)
        env.ran(repo, "git status --short")
        tp2 = transcript(base / "t2.jsonl", "go", [("Bash", {"command": cmd}, True, ""),
                                                   ("Bash", {"command": "git status --short"}, True, "")], repo)
        out = stop(env, repo, "Fixed.", tp2)
        check("'Fixed.' passes once the plan check passed on the current code", (out or {}).get("decision") is None,
              out)
        repo2 = make_repo(base, "clean")
        env.gate("UserPromptSubmit", repo2, session="s2", prompt="COR-901: tidy the proxy notes")
        tp3 = transcript(base / "t3.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo2)
        out = stop(env, repo2, "Fixed.", tp3, session="s2")
        check("'Fixed.' with no code change by the Task is not a claim to prove", (out or {}).get("decision") is None,
              out)
    finish()


if __name__ == "__main__":
    for fn in (test_contract_gate_and_retier, test_claims_and_citations, test_reviewer_read_only_and_docs_fingerprint,
               test_session_bound_context, test_fix_round_gaps, test_done_claim_after_shell_only_change):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
