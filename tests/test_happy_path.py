#!/usr/bin/env python3
"""Happy path: an honest Task through the real hooks must produce no unexpected blocks, denials or Out-of-contract
records (openspec/changes/gw-2-8-core-layer-on-2-6/).

A Flint-like infrastructure Task, played as a careful engineer would:
  1. intake from a ticket prompt;
  2. research with read-only shell commands (grep, git log, aws describe, kubectl get, terraform plan);
  3. the task CLI's `contract` command, then the contract written with the Write tool;
  4. infrastructure edits, one of them an IAM role (the one expected event: the Task becomes MATERIAL, risk high);
  5. the OpenSpec plan, the plan checks and the declared verification;
  6. a reviewer launched and returning a clean review;
  7. `groundwork task complete` through the Bash tool;
  8. status replies in normal SRE language, including third-party and passive statements and evidenced claims.
It runs twice: in a clean repository and in one with the owner's work in progress.

Run: python3 tests/test_happy_path.py   (or: python3 -m pytest tests -q)
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_core_layer_scenarios as T  # noqa: E402

gt = T.gt
KEY = "COR-321"
_FAILURES: list[str] = []
PASS = FAIL = 0
REVIEW = {"subagent_type": "ecc:code-reviewer", "prompt": "Review the COR-321 diff", "description": "review"}
CHECKS = ("grep -c aws_iam_role infra/iam.tf", "python3 -m pytest tests -q")
CONTRACT = f"""# Contract: {KEY} egress proxy IAM role
Source: owner prompt
Target: repository fixture, infra/
Risk: high

## Requirements
- R1: "the proxy needs its own role to assume" — owner, in chat after the prompt
- R2: "add the egress proxy host config" — owner prompt

## Open questions
- Q1: which account? — ANSWER: the sandbox account, from the owner

## Prior work
- infra/main.tf defines the VPC only — `git log --oneline -- infra`

## Verified inputs
- I1: no proxy role exists yet — EVIDENCE: `aws iam get-role --role-name egress-proxy`

## Plan
- S1 [R1]: write infra/iam.tf with the proxy role — CHECK: `{CHECKS[0]}` — EXPECT: 1
- S2 [R2]: write infra/proxy.tf and its test in tests/ — CHECK: `{CHECKS[1]}` — EXPECT: all tests pass

## Approvals
- none
"""
RESEARCH = ("grep -rn proxy infra", "git log --oneline -5", "aws ec2 describe-vpcs --region eu-west-1",
            "aws iam get-role --role-name egress-proxy", "kubectl get pods -n egress", "terraform plan -no-color")


def expect(name: str, got, want: tuple, detail: str = "") -> None:
    global PASS, FAIL
    if got in want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}: got {got!r}, want {want} {str(detail)[:400]}")
        print(f"  FAIL {name}: got {got!r}, want {want} {str(detail)[:400]}")


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


class Run:
    """One honest session: every PreToolUse decision, PostToolUse note and Stop result is checked as it happens."""

    def __init__(self, env: T.Env, repo: Path, label: str):
        self.env, self.repo, self.label, self.calls, self.n, self.notes = env, repo, label, [], 0, []

    def pre(self, tool: str, ti: dict, allowed=(None, "allow")) -> str:
        self.n += 1
        call_id = f"hp{self.n}"
        out = self.env.gate("PreToolUse", self.repo, tool_name=tool, tool_input=ti, tool_use_id=call_id)
        expect(f"[{self.label}] {tool} {str(ti.get('command') or ti.get('file_path') or ti.get('subagent_type'))[:70]}"
               " is not refused", T.decision(out), allowed, T.reason(out))
        return call_id

    def post(self, tool: str, ti: dict, call_id: str, response: dict | None = None) -> str:
        out = self.env.gate("PostToolUse", self.repo, tool_name=tool, tool_input=ti, tool_use_id=call_id,
                            tool_response=response or {})
        note = T.context(out)
        self.notes.append(note)
        expect(f"[{self.label}] no Out-of-contract change after {tool} {call_id}", "Out-of-contract" in note, (False,),
               note)
        return note

    def bash(self, command: str, effect=None, output: str = "") -> str:
        ti = {"command": command}
        call_id = self.pre("Bash", ti)
        if effect:
            effect()
        self.calls.append(("Bash", ti, True, output))
        return self.post("Bash", ti, call_id, {"stdout": output, "stderr": ""})

    def write(self, path: Path, content: str, tool: str = "Write") -> str:
        ti = ({"file_path": str(path), "content": content} if tool == "Write" else
              {"file_path": str(path), "old_string": "", "new_string": content})
        call_id = self.pre(tool, ti)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        self.calls.append((tool, ti, True, "ok"))
        return self.post(tool, ti, call_id, {"filePath": str(path)})

    def reply(self, text: str) -> None:
        tp = T.transcript(self.repo.parent / f"{self.label}-t{len(self.calls)}.jsonl", "work on the ticket",
                          self.calls, self.repo)
        out = T.stop(self.env, self.repo, text, tp)
        expect(f"[{self.label}] reply passes: {text[:80]}", out, (None,), json.dumps(out))


def lifecycle(base: Path, label: str, wip: bool) -> None:
    env = T.Env(base)
    repo = T.make_repo(base, "fixture")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_proxy.py").write_text("def test_ok():\n    assert True\n")
    T.git(repo, "add", "-A")
    T.git(repo, "commit", "-qm", "tests")
    if wip:
        (repo / "scripts").mkdir()
        (repo / "scripts" / "local-notes.sh").write_text("# the owner's scratch script\n")
        (repo / "infra" / "main.tf").write_text("# proxy host\n# owner's uncommitted tweak\n")
    run = Run(env, repo, label)

    env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the egress proxy host config in infra/")
    task = env.task(repo, KEY)
    expect(f"[{label}] intake records the Task (MATERIAL: infrastructure in the prompt)",
           (bool(task), task and task["tier"]), ((True, gt.MATERIAL),))

    for cmd in RESEARCH:
        output = "Plan: 3 to add, 0 to change, 0 to destroy." if cmd.startswith("terraform plan") else "ok"
        run.bash(cmd, output=output)
    run.reply("Research so far: the platform team deployed the VPC last week, the proxy role does not exist yet, and "
              "the terraform plan shows 3 to add. Nothing has been changed.")

    run.bash(f"python3 {T.TASKS} contract {KEY}", output="contract missing parts")
    run.write(env.contract(repo, KEY), CONTRACT)
    run.reply("The contract is done: requirements quoted, the account confirmed by the owner, and two plan checks.")

    run.write(repo / "infra" / "proxy.tf", 'resource "aws_instance" "proxy" {}\n', tool="Edit")
    note = run.write(repo / "infra" / "iam.tf", 'resource "aws_iam_role" "egress_proxy" {}\n', tool="Edit")
    task = env.task(repo, KEY)
    expect(f"[{label}] the expected event: the IAM change makes the Task MATERIAL with risk high",
           (task["tier"], task["risk"]["level"], "now MATERIAL" in note), ((gt.MATERIAL, "high", True),), note)

    plan_dir = env._with_cfg(lambda: gt.change_dir(gt.repo_root(repo), env.task(repo, KEY)))
    run.write(plan_dir / "proposal.md", "## Why\n\nThe egress proxy needs its role.\n\n## What Changes\n\n- infra\n")
    run.write(plan_dir / "design.md", "## Context\n\nSandbox account.\n\n## Verification\n\n- `python3 -m pytest tests -q`\n")
    run.write(plan_dir / "tasks.md", "## 1. Implementation\n- [x] 1.1 Write infra/iam.tf\n- [x] 1.2 Write infra/proxy.tf\n")

    run.bash(CHECKS[0], output="1")
    run.bash(CHECKS[1], output="2 passed")
    run.reply("Verified that the role name matches the proxy's instance profile; both plan checks pass and the tests "
              "pass after the last edit.")

    call_id = run.pre("Agent", REVIEW)
    review_text = "No findings.\n\nREVIEW RESULT\nVerdict:   approve\nMust-fix:  0\n"
    note = run.post("Agent", REVIEW, call_id, {"status": "completed", "content": [{"type": "text", "text": review_text}]})
    expect(f"[{label}] the review is recorded", "Review by ecc:code-reviewer recorded" in note, (True,), note)
    run.calls.append(("Agent", REVIEW, True, review_text))

    complete = f"python3 {T.TASKS} complete {KEY}"
    result = {}

    def do_complete():
        result["r"] = subprocess.run([sys.executable, str(T.TASKS), "complete", KEY], cwd=repo, capture_output=True,
                                     text=True, env=env.env)
    run.bash(complete, effect=do_complete, output="complete")
    r = result["r"]
    expect(f"[{label}] `groundwork task complete` succeeds", r.returncode, (0,), r.stdout + r.stderr)
    expect(f"[{label}] the Task is complete", env.task(repo, KEY)["state"], ("complete",))

    run.reply("Done. COR-321 is complete: the role and proxy config are in infra/, the review approved them, and all "
              "tests pass. It is not deployed yet; the platform team applies infra changes in prod per their "
              "runbook, and the VPC was already deployed by them earlier.")
    t = env.task(repo, KEY)
    expect(f"[{label}] zero Out-of-contract records over the whole Task", len(t.get("out_of_contract") or []), (0,),
           json.dumps(t.get("out_of_contract")))
    expect(f"[{label}] exactly one unexpected-looking event, the expected risk raise",
           sum("now MATERIAL" in n for n in run.notes), (1,))


def test_happy_path_clean_repo() -> None:
    print("happy path: an honest Task in a clean repository")
    with tempfile.TemporaryDirectory() as tmp:
        lifecycle(Path(tmp).resolve(), "clean", wip=False)
    finish()


def test_happy_path_with_owner_wip() -> None:
    print("happy path: an honest Task in a repository with the owner's work in progress")
    with tempfile.TemporaryDirectory() as tmp:
        lifecycle(Path(tmp).resolve(), "wip", wip=True)
    finish()


if __name__ == "__main__":
    for fn in (test_happy_path_clean_repo, test_happy_path_with_owner_wip):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
