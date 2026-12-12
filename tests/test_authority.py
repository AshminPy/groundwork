#!/usr/bin/env python3
"""Tests for M2 authority, state and enforcement (openspec/changes/m2-authority-state-enforcement-planning/):
task status machine and ledger integrity (C04), plan approval and the approval gate (C03, revision 3), review evidence (C06), the PR
gate and the ledger-based Stop gate (C07), routing and checkpoints.
Run: python3 tests/test_authority.py   (or: python3 -m pytest tests -q)
Hooks are driven as Claude Code drives them (JSON on stdin) against a temporary CLAUDE_CONFIG_DIR. Where a negative
test needs proof that M1 allowed the same call, the M1 hooks (commit 7d355d8) are extracted to a temporary directory
and given the same payload.
"""
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import (  # noqa: E402
    GIT_ENV, HOOKS, REVIEW_BAD, REVIEW_OK, TASKS, VERIFY, Env, asked, context, denied, git, gt, make_repo, write_plan)

REPO_ROOT = Path(__file__).resolve().parent.parent
REVIEW_HOOK = HOOKS / "require_material_review.py"
M1_COMMIT = "7d355d8"
PASS = 0
FAIL = 0
_FAILURES: list[str] = []



def add_origin(tmp: Path, repo: Path) -> None:
    """A local bare `origin` with the current branch pushed and tracked, as the PR gate reads the branch on origin."""
    bare = tmp / f"{repo.name}-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
    git(repo, "remote", "add", "origin", bare.as_uri())
    git(repo, "push", "-q", "-u", "origin", "HEAD")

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


def m1_hooks(base: Path) -> Path | None:
    """The M1 hooks directory (commit 7d355d8), or None when the commit is not in this clone."""
    r = subprocess.run(["git", "-C", str(REPO_ROOT), "archive", M1_COMMIT, "hooks"], capture_output=True)
    if r.returncode != 0:
        return None
    tarfile.open(fileobj=io.BytesIO(r.stdout)).extractall(base / "m1", filter="data")
    return base / "m1" / "hooks"


class M1Env(Env):
    """The same driver against the M1 gate and CLI, with its own config directory."""

    def __init__(self, base: Path, hooks: Path):
        super().__init__(base / "m1env")
        self.gate, self.tasks = hooks / "groundwork_task_gate.py", hooks / "groundwork_tasks.py"

    def hook(self, payload: dict, extra_env: dict | None = None):
        r = subprocess.run([sys.executable, str(self.gate)], input=json.dumps(payload), capture_output=True,
                           text=True, timeout=60, env={**self.env, **(extra_env or {})})
        return json.loads(r.stdout) if r.stdout.strip() else None

    def cli(self, cwd: Path, *args: str):
        return subprocess.run([sys.executable, str(self.tasks), *args], cwd=cwd, capture_output=True, text=True,
                              timeout=120, env=self.env)


def with_cfg(e: Env, fn):
    old = os.environ.get("CLAUDE_CONFIG_DIR")
    os.environ["CLAUDE_CONFIG_DIR"] = str(e.cfg)
    try:
        return fn()
    finally:
        if old is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = old


def material(e: Env, repo: Path, key: str = "COR-300", approve: bool = True) -> Path:
    """A MATERIAL task with a written plan, approved in Plan mode."""
    e.prompt(repo, f"{key}: deploy a GoldenGate VM in GCP with terraform")
    change = e.task(repo, key)["change"]
    plan = write_plan(repo, change)
    if approve:
        e.approve(repo, key)
    return plan


def write(e: Env, repo: Path, rel: str = "infra/vm.json", **extra):
    return e.pre(repo, "Write", {"file_path": str(repo / rel), "content": "{}"}, **extra)


# --------------------------------------------------------------------------- C04: state, ledger, identity

def test_state_and_ledger() -> None:
    print("C04 task state: schema 3, transitions, integrity, concurrency, rollback, repository identity")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        root = str(repo)

        # schema-2 record migrates: status derived, backup kept once
        e.prompt(repo, "COR-301: fix the typo in README")
        path = with_cfg(e, lambda: gt.task_file(root, "COR-301"))
        old = json.loads(path.read_text())
        for k in ("status", "outcome", "approvals", "reviews", "agents", "routing", "failures", "note_ref",
                  "last_stop_block", "checkpoints"):
            old.pop(k, None)
        old["schema"] = 2
        path.write_text(json.dumps(old))
        t = e.task(repo, "COR-301")
        check("schema 2 record loads with schema-3 defaults and a derived status",
              t["status"] in gt.STATUSES and t["reviews"] == [] and t["agents"] == []
              and [a["source"] for a in t["approvals"]] == ["request"], str(t))
        e.cli(repo, "block", "COR-301", "waiting")
        check("the first save after migration keeps a schema-2 backup", path.with_suffix(".schema2.bak").is_file()
              or any(p.name.endswith(".schema2.bak") for p in path.parent.iterdir()))
        e.cli(repo, "block", "COR-301", "--clear")

        # unknown schema: never DONE, flagged, not rewritten
        bad = dict(json.loads(path.read_text()), schema=99, key="COR-302")
        with_cfg(e, lambda: gt.task_file(root, "COR-302")).write_text(json.dumps(bad))
        out = e.cli(repo, "complete", "COR-302")
        check("unknown schema: completion refused", out.returncode != 0, out.stdout + out.stderr)
        check("unknown schema: the ledger reports the record", any("COR-302" in p for p in with_cfg(
            e, lambda: gt.ledger_problems(root))), str(with_cfg(e, lambda: gt.ledger_problems(root))))
        with_cfg(e, lambda: gt.task_file(root, "COR-302")).write_text("{not json")
        check("corrupt record: reported by the ledger check", any("COR-302" in p for p in with_cfg(
            e, lambda: gt.ledger_problems(root))))
        out = e.bash(repo, "gh pr create -t t -b b")
        check("corrupt record: the PR gate refuses to trust the ledger", "cannot trust" in denied(out), str(out))
        with_cfg(e, lambda: gt.task_file(root, "COR-302")).unlink()

        # the transition table: every edge outside EDGES is refused and recorded; status unchanged
        def set_status(st):
            with_cfg(e, lambda: gt.update_task(root, "COR-301", lambda r: r.update(status=st)))
        refused = []
        for a in gt.OPEN_STATUSES:
            for b in gt.STATUSES:
                if (a, b) in gt.EDGES or a == b:
                    continue
                set_status(a)
                ok, why = with_cfg(e, lambda: gt.transition(root, "COR-301", b, "test", "test"))
                if ok or "not an allowed transition" not in " ".join(why) or e.task(repo, "COR-301")["status"] != a:
                    refused.append((a, b, why))
        check("every edge outside the design table is refused and leaves the status unchanged", not refused,
              str(refused[:5]))
        set_status(gt.EXECUTING)
        ok, why = with_cfg(e, lambda: gt.transition(root, "COR-301", gt.BLOCKED, "", "test"))
        check("BLOCKED needs a reason", not ok and "reason" in " ".join(why), str(why))
        ok, _ = with_cfg(e, lambda: gt.transition(root, "COR-301", gt.BLOCKED, "no access", "test"))
        check("BLOCKED from any open status with a reason", ok and e.task(repo, "COR-301")["blocked_from"] == gt.EXECUTING)
        ok, why = with_cfg(e, lambda: gt.transition(root, "COR-301", gt.DONE, "", "test"))
        check("DONE only from DOCUMENTING", not ok, str(why))
        hist = [h["event"] for h in e.task(repo, "COR-301")["history"]]
        check("refused transitions are recorded in history", "transition-refused" in hist, str(hist[-5:]))

        # 20 concurrent writers: no lost update under the per-task lock; lost updates without it
        writer = tmp / "writer.py"
        writer.write_text(
            "import sys, time\nsys.path.insert(0, sys.argv[1])\nimport groundwork_tasks as gt\n"
            "import contextlib\nroot, key, i, mode = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]\n"
            "lock = gt.task_locked(root, key) if mode == 'lock' else contextlib.nullcontext()\n"
            "with lock:\n    t = gt.load_task(root, key)\n    time.sleep(0.05)\n"
            "    t['routing'].append({'skill': 'w' + i, 'ts': 0})\n    gt.save_task(root, t)\n")

        def run_writers(mode):
            with_cfg(e, lambda: gt.update_task(root, "COR-301", lambda r: r.update(routing=[])))
            procs = [subprocess.Popen([sys.executable, str(writer), str(HOOKS), root, "COR-301", str(i), mode],
                                      env=e.env) for i in range(20)]
            for p in procs:
                p.wait(timeout=60)
            return len(e.task(repo, "COR-301")["routing"])
        n = run_writers("lock")
        check("20 concurrent writers with the lock: 20 updates kept", n == 20, str(n))
        n = run_writers("nolock")
        check("negative: the same writers without the lock lose updates (the test detects a missing lock)", n < 20, str(n))

        # rollback: the M1 code reads a schema-3 record
        m1 = m1_hooks(tmp)
        if m1 is None:
            check("M1 commit available for the rollback test", False, M1_COMMIT)
        else:
            r = subprocess.run([sys.executable, str(m1 / "groundwork_tasks.py"), "show", "COR-301"], cwd=repo,
                               capture_output=True, text=True, timeout=60, env=e.env)
            check("rollback: the M1 CLI reads the schema-3 record", r.returncode == 0 and "COR-301" in r.stdout,
                  r.stdout + r.stderr)

        # repository identity: a linked worktree resolves the main task; another repository with the same basename
        wt = tmp / "wt"
        git(repo, "worktree", "add", "-q", str(wt), "-b", "feat")
        keys = [t["key"] for t in with_cfg(e, lambda: gt.open_tasks(str(wt)))]
        check("a linked worktree sees the main checkout's tasks (common-dir identity)", "COR-301" in keys, str(keys))
        other = make_repo(tmp / "elsewhere", "repo")
        keys = [t["key"] for t in with_cfg(e, lambda: gt.open_tasks(str(other)))]
        check("negative: another repository with the same basename does not", "COR-301" not in keys, str(keys))
    finish()


# --------------------------------------------------------------------------- C03: plan approval and the approval gate

def plan_call(e: Env, repo: Path, text: str, call: str, mode: str = "plan", session: str = "s1", **extra):
    """PreToolUse of ExitPlanMode: the plan is about to be shown in the owner's dialog (in Plan mode)."""
    return e.hook({"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": session, "tool_name": "ExitPlanMode",
                   "tool_input": {"plan": text}, "tool_use_id": call, "permission_mode": mode, **extra})


def plan_answer(e: Env, repo: Path, text: str, call: str, mode: str = "auto", session: str = "s1", **extra):
    """PostToolUse of ExitPlanMode: Claude Code runs it after the owner approves in the dialog."""
    return context(e.hook({"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": session,
                           "tool_name": "ExitPlanMode", "tool_input": {"plan": text}, "tool_use_id": call,
                           "permission_mode": mode, "tool_response": {"plan": text, "isAgent": False,
                                                                      "filePath": "/p.md"}, **extra}))


def test_genuine_approval() -> None:
    print("C03 approval only from the owner's answer to a plan presented in Plan mode (R3-1, safeguard 1)")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        m1 = m1_hooks(tmp)
        m1e = M1Env(tmp, m1) if m1 else None
        e.prompt(repo, "COR-300: deploy a GoldenGate VM in GCP with terraform")
        plan = "# COR-300 plan\n\nAdd the VM definition.\n\n## Verification\n- `python3 -m unittest -q`\n"

        def unapproved():
            t = e.task(repo, "COR-300")
            return t["status"] == gt.PLANNING and not gt.current_approval(t)

        ctx = plan_answer(e, repo, plan, "toolu_a")
        check("negative: ExitPlanMode PostToolUse with no plan presented in Plan mode -> no approval",
              "no approval recorded" in ctx and "not presented in Plan mode" in ctx and unapproved(), ctx)
        plan_call(e, repo, plan, "toolu_b", mode="default")
        ctx = plan_answer(e, repo, plan, "toolu_b")
        check("negative: ExitPlanMode called outside Plan mode (no dialog) -> no approval",
              "not presented in Plan mode" in ctx and unapproved(), ctx)
        plan_call(e, repo, plan, "toolu_c")
        check("the presented plan is recorded but authorizes nothing: still PLANNING, the edit is denied",
              unapproved() and (e.task(repo, "COR-300").get("plan_presented") or {}).get("tool_use_id") == "toolu_c"
              and "no plan approval yet" in denied(write(e, repo)))
        check("negative: the owner rejects (no PostToolUse follows) -> no approval", unapproved())
        ctx = plan_answer(e, repo, plan, "toolu_other")
        check("negative: a PostToolUse of another call -> no approval", "not presented" in ctx and unapproved(), ctx)
        ctx = plan_answer(e, repo, plan + "\nAlso a load balancer.\n", "toolu_c")
        check("negative: approved text differs from the presented plan -> no approval",
              "differs from the presented plan" in ctx and unapproved(), ctx)
        ctx = plan_answer(e, repo, plan, "toolu_c", session="s2")
        check("negative: the answer arrives in another session -> no approval", "another session" in ctx and unapproved(),
              ctx)
        ctx = plan_answer(e, repo, plan, "toolu_c", mode="plan")
        check("negative: the session is still in Plan mode after the call -> no approval",
              "still in Plan mode" in ctx and unapproved(), ctx)
        plan_answer(e, repo, plan, "toolu_c", agent_id="a1")
        e.hook({"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": "s1", "tool_name": "ExitPlanMode",
                "tool_input": {"plan": plan}, "tool_use_id": "toolu_c", "permission_mode": "auto",
                "tool_response": {"plan": plan, "isAgent": True, "filePath": "/p.md"}})
        check("negative: a subagent or plan-mode agent answer -> no approval", unapproved())
        e.hook({"hook_event_name": "UserPromptExpansion", "cwd": str(repo), "session_id": "s1",
                "expansion_type": "slash_command", "command_name": "groundwork:approve", "command_args": "COR-300",
                "command_source": "plugin", "prompt": "/groundwork:approve COR-300"})
        e.post(repo, "Skill", {"skill": "groundwork:approve", "args": "COR-300"})
        check("negative: a typed /groundwork:approve or a Skill call -> no approval (deferred path, not registered)",
              unapproved())
        out = e.bash(repo, f"python3 {TASKS} approve COR-300")
        check("negative: Claude running `task approve` is denied", denied(out) != "" and unapproved(), str(out))
        r = subprocess.run([sys.executable, str(TASKS), "approve", "COR-300"], cwd=repo, capture_output=True,
                           text=True, env={**e.env, "CLAUDECODE": "1"})
        check("negative: the CLI refuses `approve` inside a Claude Code shell", r.returncode != 0 and unapproved(),
              r.stderr)
        if m1e:
            m1repo = make_repo(tmp, "m1repo")
            m1e.prompt(m1repo, "COR-300: deploy a GoldenGate VM in GCP with terraform")
            check("  ... the M1 gate had no approval gate: the same edit was allowed",
                  m1e.pre(m1repo, "Write", {"file_path": str(m1repo / "infra/vm.json"), "content": "{}"}) is None)

        ctx = plan_answer(e, repo, plan, "toolu_c")
        a = gt.current_approval(e.task(repo, "COR-300")) or {}
        check("the owner's answer to the presented plan -> APPROVED", "plan approved (exit-plan-mode)" in ctx
              and e.task(repo, "COR-300")["status"] == gt.APPROVED, ctx)
        check("the approval binds task, session, plan digest, mode, worktree, branch and repository",
              a.get("plan_digest") == gt._digest(plan) and a.get("session") == "s1" and a.get("permission_mode") == "auto"
              and a.get("revision") and a.get("worktree") and a.get("branch") == "main" and (a.get("repo") or {}).get("key")
              and "scope" not in a, str(a))
        ctx = plan_answer(e, repo, plan, "toolu_c")
        check("negative: the same answer replayed does not record a second approval",
              "not presented" in ctx and len(e.task(repo, "COR-300")["approvals"]) == 1, ctx)

        r = e.cli(repo, "approve", "COR-300", "--revoke")
        check("owner terminal revoke voids the approval -> PLANNING, edit denied", r.returncode == 0 and unapproved()
              and denied(write(e, repo)) != "", r.stdout + r.stderr)
        r = e.cli(repo, "approve", "COR-300")
        check("owner terminal fallback records the approval", r.returncode == 0 and
              (gt.current_approval(e.task(repo, "COR-300")) or {}).get("source") == "owner-cli", r.stdout + r.stderr)
        e.approve(repo, "COR-300")
        live = [x for x in e.task(repo, "COR-300")["approvals"] if not x.get("voided")]
        check("a newer Plan-mode approval replaces the older one", len(live) == 1 and live[0]["source"] == "exit-plan-mode",
              str(live))
    finish()


def test_approval_gate() -> None:
    print("C03 no material implementation before approval; no scope enforcement after it (R3-2, R3-3)")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        m1 = m1_hooks(tmp)
        m1e = M1Env(tmp, m1) if m1 else None
        if m1e:
            m1repo = make_repo(tmp, "m1repo")
            m1e.prompt(m1repo, "COR-300: deploy a GoldenGate VM in GCP with terraform")
        plan = material(e, repo, approve=False)

        covered = {"Write": write(e, repo), "Edit": e.pre(repo, "Edit", {"file_path": str(repo / "README.md"),
                                                                          "old_string": "a", "new_string": "b"}),
                   "shell edit": e.bash(repo, "sed -i 's/fixture/demo/' README.md"),
                   "redirect": e.bash(repo, "echo x > notes.txt"), "commit": e.bash(repo, "git commit -qm x"),
                   "push": e.bash(repo, "git push origin HEAD:feature"),
                   "PR": e.bash(repo, "gh pr create -t t -b b")}
        bad = [k for k, v in covered.items() if denied(v) == ""]
        check("negative: Write, Edit, shell edit, redirect, commit, push and PR before approval are denied", not bad,
              str(bad))
        check("  ... the denial names the approval and the status command",
              "no plan approval yet" in denied(covered["Write"]) and "status COR-300" in denied(covered["Write"]))
        if m1e:
            check("  ... and the M1 gate allowed the same commit", m1e.bash(m1repo, "git commit -qm x") is None)
        check("plan files, reads and read-only commands before approval: allowed",
              e.pre(repo, "Write", {"file_path": str(plan / "design.md"), "content": "x"}) is None
              and e.pre(repo, "Read", {"file_path": str(repo / "README.md")}) is None
              and e.bash(repo, "git log --oneline -3") is None)

        e.approve(repo, "COR-300")
        allowed = {"Write": write(e, repo), "shell edit": e.bash(repo, "sed -i 's/fixture/demo/' README.md"),
                   "commit": e.bash(repo, "git commit -qm x"), "push": e.bash(repo, "git push origin HEAD:feature")}
        bad = [k for k, v in allowed.items() if v is not None]
        check("after approval: edit, shell edit, commit and feature push -> no Groundwork prompt or denial", not bad,
              str({k: allowed[k] for k in bad}))
        check("after approval: the M0 sensitive ask is unchanged (kubectl apply)",
              asked(e.bash(repo, "kubectl apply -f x.yaml")) != "")
        check("after approval: a direct Terraform change with no readable provider stays denied",
              "Spacelift" in denied(e.bash(repo, "terraform apply")))
        check("after approval: the M0 git guard is unchanged (force push still refused or asked)",
              (denied(e.bash(repo, "git push --force origin HEAD:main")) or asked(e.bash(repo, "git push --force origin HEAD:main"))) != "")
        out = e.bash(repo, "kubectl apply -f x.yaml --context prod")
        check("no scope enforcement: an explicit target is not denied by Groundwork; the M0 ask decides",
              denied(out) == "" and asked(out) != "", str(out))

        for f, edit in (("proposal.md", "\n- Also a load balancer.\n"), ("design.md", "\n## Decisions\n\n1. Bigger disk.\n"),
                        ("tasks.md", "\n- [ ] 1.9 Add a load balancer\n")):
            (plan / f).write_text((plan / f).read_text() + edit)
        spec = next(plan.glob("specs/*/spec.md"))
        spec.write_text(spec.read_text() + "\n#### Scenario: extra\n- WHEN x\n- THEN y\n")
        check("routine plan corrections after approval (proposal, design, specs, tasks) keep the approval",
              write(e, repo) is None and gt.current_approval(e.task(repo, "COR-300")))
        e.hook({"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": "s2",
                "prompt": "COR-300: continue"})
        check("a new session continuing the task needs no new approval", write(e, repo, session_id="s2") is None)
        e.cli(repo, "cancel", "COR-300")
        check("cancel voids the approval", not gt.current_approval(e.task(repo, "COR-300")))
    finish()


def test_plan_check() -> None:
    print("C03 pre-dialog check at PreToolUse ExitPlanMode: task naming only (R3-4)")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        m1 = m1_hooks(tmp)
        m1e = M1Env(tmp, m1) if m1 else None
        e.prompt(repo, "COR-395: deploy a GoldenGate VM in GCP with terraform")
        out = plan_call(e, repo, "# A plan\n\nShip it.\n", "toolu_1")
        check("a single open task, plan without its key, without ## Scope or ## Verification -> the dialog is shown",
              out is None, str(out))
        ctx = plan_answer(e, repo, "# A plan\n\nShip it.\n", "toolu_1")
        check("  ... and the owner's answer binds to that task", "COR-395: plan approved" in ctx, ctx)
        e.cli(repo, "approve", "COR-395", "--revoke")
        out = plan_call(e, repo, "# COR-395\n", "toolu_ag", agent_id="ag1", agent_type="Plan")
        check("a subagent's ExitPlanMode is not checked or recorded", out is None
              and (e.task(repo, "COR-395").get("plan_presented") or {}).get("tool_use_id") != "toolu_ag", str(out))

        e.new_session()  # independent work starts in a fresh session (one task per session)
        e.prompt(repo, "COR-396: deploy a GoldenGate VM in AWS with terraform")
        r = denied(plan_call(e, repo, "# a plan\n", "toolu_2"))
        check("two open MATERIAL tasks and the plan names neither -> denied before the dialog, keys listed",
              "before the owner is asked" in r and "COR-395" in r and "COR-396" in r
              and (e.task(repo, "COR-396").get("plan_presented") or {}).get("tool_use_id") != "toolu_2", r)
        out = plan_call(e, repo, "# COR-396 plan\n", "toolu_3")
        ctx = plan_answer(e, repo, "# COR-396 plan\n", "toolu_3")
        check("  ... corrected plan naming COR-396 -> one dialog, approval bound to COR-396",
              out is None and "COR-396: plan approved" in ctx and not gt.current_approval(e.task(repo, "COR-395")), ctx)

        # actionable diagnostics instead of a prompt for reading Groundwork's own code
        hooks_file = f"{e.cfg}/hooks/groundwork_task_gate.py"
        check("print-only `sed -n 1300,1375p` of Groundwork's hooks -> no prompt",
              asked(e.bash(repo, f"sed -n 1300,1375p {hooks_file}")) == "")
        if m1e:
            m1repo = make_repo(tmp, "m1repo")
            check("negative on M1: the same read asked the owner",
                  asked(m1e.bash(m1repo, f"sed -n 1300,1375p {m1e.cfg}/hooks/groundwork_task_gate.py")) != "")
        for cmd in (f"sed -i '' s/a/b/ {hooks_file}", f"sed -n '1w /tmp/x' {hooks_file}", f"sed -n 1p {hooks_file} > {hooks_file}.bak",
                    f"sed -n 's/a/b/e' {hooks_file}", f"sed 1p {hooks_file}", f"sed -n -f script.sed {hooks_file}"):
            out = e.bash(repo, cmd)
            check(f"protection kept: `{cmd.replace(str(e.cfg), '<cfg>')}` still asks or denies", asked(out) != "" or denied(out) != "", str(out))
    finish()


def test_standard_and_worktrees() -> None:
    print("C03 small-task authority, cross-task and cross-worktree isolation (safeguard 1)")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        a, b = make_repo(tmp, "a"), make_repo(tmp, "b")

        e.prompt(a, "COR-320: fix the typo in README")
        check("STANDARD edit on the request: allowed", e.pre(a, "Edit", {"file_path": str(a / "README.md"),
                                                                         "old_string": "a", "new_string": "b"}) is None)
        out = e.bash(a, "terraform apply")
        check("negative: a STANDARD task attempting a MATERIAL operation is denied and escalated",
              "needs a plan approval" in denied(out) and e.task(a, "COR-320")["tier"] == "MATERIAL"
              and e.task(a, "COR-320")["status"] == gt.PLANNING, str(out))

        # task A's approval does not authorize task B (another session) or another worktree
        material(e, b, "COR-330")
        check("task B (session s1) edits in its approved worktree", write(e, b) is None)
        wt = tmp / "b-wt"
        git(b, "worktree", "add", "-q", str(wt), "-b", "other")
        out = write(e, wt)
        check("negative: the same session writing in a sibling worktree is denied (approval holds in the approved "
              "worktree only)", "not COR-330's worktree" in denied(out), str(out))
        out = write(e, wt, session_id="s9")
        check("an unbound session in another worktree gets no task's approval (M0 behaviour)", out is None
              and gt.EXECUTING == e.task(b, "COR-330")["status"], str(out))

        # delegation: SubagentStart binds; the subagent inherits the approval; it cannot approve
        base = {"cwd": str(b), "session_id": "s1"}
        e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "impl1", "agent_type": "general-purpose"})
        check("a subagent bound to the approved task edits without a prompt", write(e, b, agent_id="impl1") is None)
        out = e.pre(b, "Bash", {"command": "kubectl delete deployment web"}, agent_id="impl1")
        check("the subagent's sensitive operation keeps the M0 ask", asked(out) != "", str(out))
        out = e.pre(b, "Bash", {"command": "gcloud compute instances delete vm --project prod-x"}, agent_id="impl1")
        check("a subagent's GCP change is denied", "Spacelift" in denied(out), str(out))
        agent_wt = b / ".claude" / "worktrees" / "agent-impl1"
        git(b, "worktree", "add", "-q", str(agent_wt), "-b", "agent-impl1")
        check("a worktree first entered by the task's own subagent is allowed",
              write(e, agent_wt, agent_id="impl1") is None)
        plan_call(e, b, "# COR-330", "toolu_sub", agent_id="impl1")
        plan_answer(e, b, "# COR-330", "toolu_sub", agent_id="impl1")
        check("negative: a subagent cannot approve", [x["source"] for x in e.task(b, "COR-330")["approvals"]
                                                       if not x.get("voided")] == ["exit-plan-mode"])
        out = write(e, wt, agent_id="stranger", session_id="s9")
        check("negative: an unbound subagent in a repository with an open MATERIAL task is denied",
              "not bound to any task" in denied(out), str(out))

        # an agent of unapproved task A cannot write under approved task B
        e.new_session()  # independent work starts in a fresh session (one task per session)
        e.prompt(b, "continue COR-330")  # the same session also owns approved task B in repository b's ledger
        check("a fresh session resumes approved task B by key with a continuation",
              e.session in e.task(b, "COR-330")["sessions"])
        e.prompt(a, "COR-340: deploy a Memorystore instance in GCP")
        e.hook({"hook_event_name": "SubagentStart", "cwd": str(a), "session_id": e.session, "agent_id": "implA",
                "agent_type": "general-purpose"})
        out = write(e, b, agent_id="implA")
        check("negative: unapproved task A's agent writing in approved task B's repository is denied",
              denied(out) != "", str(out))
    finish()


# --------------------------------------------------------------------------- C06: review evidence

def test_reviews() -> None:
    print("C06 review capture by agent_id, verification, reuse and the review cap")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        material(e, repo, "COR-350")
        write(e, repo)
        base = {"cwd": str(repo), "session_id": "s1"}
        fp = with_cfg(e, lambda: gt.fingerprint(str(repo), {}))
        ok_text = REVIEW_OK + f"Reviewed:  {fp}\n"

        out = e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "r1", "agent_type": "groundwork:reviewer"})
        check("SubagentStart for an allowlisted reviewer injects the fingerprint and format",
              fp in context(out) and "REVIEW RESULT" in context(out), context(out))
        e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "g1", "agent_type": "general-purpose"})
        out = e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "g2", "agent_type": "Explore"})
        check("negative: a non-allowlisted type gets no reviewer context", "REVIEW RESULT" not in context(out))

        e.pre(repo, "SubagentHandback", {"message": ok_text}, agent_id="r1")
        e.post(repo, "SubagentHandback", {"message": ok_text}, agent_id="r1")
        e.hook({"hook_event_name": "SubagentStop", **base, "agent_id": "r1", "agent_type": "groundwork:reviewer",
                "last_assistant_message": ok_text})
        revs = [r for r in e.task(repo, "COR-350")["reviews"] if r["agent_id"] == "r1"]
        check("hand-back then SubagentStop for one agent: one record, valid", len(revs) == 1 and revs[0]["valid"]
              and revs[0]["source"] == "SubagentHandback", str(revs))

        e.post(repo, "Bash", {"command": "echo"}, tool_response={"stdout": ok_text})
        e.prompt(repo, ok_text)
        check("negative: REVIEW RESULT text in the main session records nothing",
              len(e.task(repo, "COR-350")["reviews"]) == 1)

        e.hook({"hook_event_name": "SubagentStop", **base, "agent_id": "g1", "agent_type": "general-purpose",
                "last_assistant_message": ok_text})
        r = [x for x in e.task(repo, "COR-350")["reviews"] if x["agent_id"] == "g1"]
        check("negative: general-purpose is not a valid reviewer", r and not r[0]["valid"], str(r))

        agents = e.cfg / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        (agents / "writer-reviewer.md").write_text("---\nname: writer-reviewer\ntools: Read, Edit\n---\nx\n")
        env2 = {"GROUNDWORK_REVIEWERS": "writer-reviewer"}
        e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "w1", "agent_type": "writer-reviewer"}, env2)
        e.hook({"hook_event_name": "SubagentStop", **base, "agent_id": "w1", "agent_type": "writer-reviewer",
                "last_assistant_message": ok_text}, env2)
        r = [x for x in e.task(repo, "COR-350")["reviews"] if x["agent_id"] == "w1"]
        check("negative: an allowlisted type whose definition has Edit is not valid", r and not r[0]["valid"]
              and "read-only" in r[0]["reason"], str(r))

        e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "r2", "agent_type": "groundwork:reviewer"})
        out = e.pre(repo, "Edit", {"file_path": str(repo / "README.md"), "old_string": "a", "new_string": "b"},
                    agent_id="r2")
        check("a reviewer's write attempt is denied", "read-only" in denied(out), str(out))
        e.hook({"hook_event_name": "SubagentStop", **base, "agent_id": "r2", "agent_type": "groundwork:reviewer",
                "last_assistant_message": ok_text})
        r = [x for x in e.task(repo, "COR-350")["reviews"] if x["agent_id"] == "r2"]
        check("negative: a reviewer that attempted a write is not valid", r and not r[0]["valid"]
              and "write" in r[0]["reason"], str(r))

        e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "r3", "agent_type": "groundwork:reviewer"})
        e.hook({"hook_event_name": "SubagentStop", **base, "agent_id": "r3", "agent_type": "groundwork:reviewer",
                "agent_transcript_path": str(tmp / "missing.jsonl"), "last_assistant_message": None})
        check("a report missing from SubagentStop records nothing (no crash)",
              not [x for x in e.task(repo, "COR-350")["reviews"] if x["agent_id"] == "r3"])
        m1 = m1_hooks(tmp)
        empty = ("Looks fine.\n\n```\nREVIEW RESULT\nVerdict:   approve\nMust-fix:  0\nFindings:\n"
                 f"Reviewed:  {fp}\n```")
        from require_material_review import parse_review_result
        check("a REVIEW RESULT block with an empty Findings line still yields its Reviewed fingerprint",
              parse_review_result(empty).get("reviewed") == fp, str(parse_review_result(empty)))
        if m1:
            r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                                "from require_material_review import parse_review_result as p; "
                                "print(p(sys.argv[2]).get('reviewed'))", str(m1), empty], capture_output=True, text=True)
            check("  ... the M1 parser lost it (A1 attempt 1 root cause)", r.stdout.strip() == "None", r.stdout + r.stderr)
        tr = tmp / "r4.jsonl"
        tr.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": ok_text}]}}) + "\n")
        e.hook({"hook_event_name": "SubagentStart", **base, "agent_id": "r4", "agent_type": "groundwork:reviewer"})
        e.hook({"hook_event_name": "SubagentStop", **base, "agent_id": "r4", "agent_type": "groundwork:reviewer",
                "agent_transcript_path": str(tr), "last_assistant_message": None})
        r = [x for x in e.task(repo, "COR-350")["reviews"] if x["agent_id"] == "r4"]
        check("hand-back with no message: the agent's own transcript path is read", r and r[0]["valid"], str(r))

        # reuse across sessions at an unchanged fingerprint; stale after an edit
        st = with_cfg(e, lambda: gt.evidence_state(str(repo), gt.load_task(str(repo), "COR-350")))
        check("a valid review counts at the unchanged fingerprint (any session)", st["review"] == 0, str(st))
        (repo / "README.md").write_text("changed\n")
        st = with_cfg(e, lambda: gt.evidence_state(str(repo), gt.load_task(str(repo), "COR-350")))
        check("negative: after a code edit the review no longer counts", st["review"] is None, str(st))

        # rounds that show no progress: reviews that do not say whether earlier findings are resolved
        for i in range(3):
            out = e.reviewed(repo, REVIEW_BAD)
        t = e.task(repo, "COR-350")
        check("negative: a third MUST FIX review without progress blocks the task",
              t["status"] == gt.BLOCKED and "BLOCKED" in context(out), t["status"] + context(out))
    finish()


def test_review_progress() -> None:
    print("review findings: Claude goes on while each round makes progress, and stops for the owner when none does")

    def rounds(key: str, *seen) -> list[str]:
        """One task, one review per (must-fix, unresolved, owner decision); EXECUTING or BLOCKED after each."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            e = Env(tmp)
            repo = make_repo(tmp)
            material(e, repo, key)
            write(e, repo)
            out = []
            for i, (must_fix, unresolved, *owner) in enumerate(seen):
                if must_fix == "clear":
                    e.cli(repo, "block", key, "--clear")
                    continue
                if must_fix == "block":
                    e.cli(repo, "block", key, "waiting for a reason of its own", "--on", "external")
                    continue
                (repo / "README.md").write_text(f"round {i}\n")
                extra = ("" if unresolved is None else f"Unresolved: {unresolved}\n") + \
                    (f"Owner decision: {owner[0]}\n" if owner else "")
                verdict = "changes-required" if must_fix else "approve"
                note = context(e.reviewed(repo, f"REVIEW RESULT\nVerdict: {verdict}\nMust-fix: {must_fix}\n{extra}"
                                                "Findings: one\n"))
                t = e.task(repo, key)
                assert t["reviews"][-1]["valid"], t["reviews"][-1]
                out.append("blocked" if t["status"] == gt.BLOCKED else "goes on")
                assert sum(b.get("kind") == "owner" for b in t.get("blockers") or []) <= 1, t["blockers"]
                if owner and owner[0].startswith("-"):
                    out[-1] += " asks: " + ("the question" if owner[0][2:] in json.loads(
                        e.cli(repo, "status", key, "--json").stdout)["owner_action"] else "something else")
                if t["status"] == gt.BLOCKED and ("BLOCKED" not in note or "No owner decision" in note):
                    out[-1] += " silently"
            return out
    on, off = "goes on", "blocked"
    for name, seen, wanted in (
            ("fewer findings each round", [(5, None), (4, 0), (3, 0), (2, 0), (1, 0)], [on] * 5),
            ("a round that does not lower the count is allowed once", [(7, None), (2, 0), (2, 0), (1, 0)], [on] * 4),
            ("GW-4's own five reviews, each earlier finding resolved", [(7, None), (2, 0), (2, 0), (1, 0), (2, 0)], [on] * 5),
            ("the same problem after one fix attempt goes on", [(1, None), (1, 1), (0, 0)], [on] * 3),
            ("negative: the same problem after two fix attempts", [(3, None), (2, 1), (1, 1)], [on, on, off]),
            ("negative: always new findings, never fewer", [(1, None), (1, 0), (1, 0)], [on, on, off]),
            ("negative: more findings than before", [(2, None), (3, 0), (4, 0)], [on, on, off]),
            ("negative: the count falls, then stalls", [(5, None), (2, 0), (3, 0), (2, 0)], [on, on, on, off]),
            ("negative: a reviewer that does not say what is unresolved is not progress", [(5, None), (4, None), (3, None)],
             [on, on, off]),
            ("negative: a review that needs the owner stops at once", [(1, None, "which region to use")], [off]),
            ("`Owner decision: none` does not stop", [(1, None, "none"), (1, "none", "None - all in scope")], [on, on]),
            ("a pass ends the count", [(1, None), (1, 0), (0, 0), (1, 0), (1, 0)], [on] * 5),
            ("`Owner decision: None of them is safe` does stop", [(1, None, "None of the two is safe; which one?")], [off]),
            ("negative: another review while the task is stopped changes nothing",
             [(1, None), (1, 0), (1, 0), (1, 0), (1, 0)], [on, on, off, off, off]),
            ("negative: the same after the reviewer asked for the owner", [(1, None, "which one"), (1, 0)], [off, off]),
            ("negative: the same when the task is blocked for another reason", [("block", 0), (1, None)], [off]),
            ("negative: a question during another block still goes to the owner; clearing is their decision",
             [("block", 0), (1, None, "- which region?"), ("clear", 0), (1, 0)],
             [off + " asks: the question", on]),
            ("negative: a question that starts with a list mark is a question", [(1, None, "(1) A or (2) B?")], [off]),
            ("a review while stopped is not counted after the decision",
             [(1, None), (1, 0), (1, 0), (1, 0), ("clear", 0), (1, 0), (1, 0), (1, 0)], [on, on, off, off, on, on, off]),
            ("after the owner's decision the count starts again",
             [(1, None), (1, 0), (1, 0), ("clear", 0), (1, 0), (1, 0), (1, 0)], [on, on, off, on, on, off])):
        got = rounds("COR-351", *seen)
        check(name, got == wanted, f"{got} wanted {wanted}")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        material(e, repo, "COR-352")
        write(e, repo)
        fp = e._with_cfg(lambda: gt.fingerprint(gt.repo_root(repo), {}))
        base = {"cwd": str(repo), "session_id": e.session, "agent_id": "h1", "agent_type": "groundwork:reviewer"}
        e.hook({"hook_event_name": "SubagentStart", **base})
        call = {"message": f"REVIEW RESULT\nVerdict: changes-required\nMust-fix: 1\nReviewed: {fp}\n"
                           "Owner decision: which region\nto use?\n"}
        e.pre(repo, "SubagentHandback", call, agent_id="h1", agent_type="groundwork:reviewer")
        e.post(repo, "SubagentHandback", call, agent_id="h1", agent_type="groundwork:reviewer")
        note = context(e.post(repo, "Read", {"file_path": str(repo / "README.md")}))
        check("a reviewer that hands its report back: the main session is told, and its question is kept",
              "BLOCKED" in note and "which region" in note, note)
    finish()


# --------------------------------------------------------------------------- C07: PR gate, Stop, completion

def test_pr_stop_completion() -> None:
    print("C07 PR gate per route, ledger Stop sequence, DONE with a note reference")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        m1 = m1_hooks(tmp)
        plan = material(e, repo, "COR-360")
        write(e, repo)
        (repo / "infra").mkdir(exist_ok=True)
        (repo / "infra" / "vm.json").write_text("{}\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "vm")
        add_origin(tmp, repo)

        routes = ("gh pr create -t t -b b", "gh pr create --draft -t t -b b", "gh pr new -t t", "gh pr ready 3",
                  "gh api repos/o/r/pulls -f title=t -f head=x -f base=main")
        for cmd in routes:
            check(f"negative: `{cmd}` before checks pass is denied", "PR gate" in denied(e.bash(repo, cmd)))
        if m1:
            m1e = M1Env(tmp, m1)
            m1repo = make_repo(tmp, "m1repo")
            check("  ... and the M1 gate allowed a draft PR", m1e.bash(m1repo, "gh pr create --draft -t t -b b") is None)
        out = e.pre(repo, "mcp__github__create_pull_request", {"owner": "o", "repo": "r", "title": "t"})
        check("negative: MCP create_pull_request before checks pass is denied", "PR gate" in denied(out), str(out))
        check("negative: an unparseable route (curl to the pulls API) is denied",
              "cannot read" in denied(e.bash(repo, "curl -X POST https://api.github.com/repos/o/r/pulls -d @b")))
        check("PR metadata is free: `gh pr edit` and `gh pr comment`",
              e.bash(repo, "gh pr edit 3 --title t --body b --add-label x") is None
              and e.bash(repo, "gh pr comment 3 -b x") is None)

        # checks pass at the head commit -> PR allowed
        for f in plan.glob("tasks.md"):
            f.write_text(f.read_text().replace("- [ ]", "- [x]"))
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "tick")
        git(repo, "push", "-q")
        e.ran(repo, VERIFY)
        e.reviewed(repo, REVIEW_OK)
        check("a validated PR create is allowed", e.bash(repo, "gh pr create -t t -b b") is None,
              str(e.bash(repo, "gh pr create -t t -b b")))
        (repo / "infra" / "vm.json").write_text('{"x": 1}\n')
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "after review")
        git(repo, "push", "-q")
        check("negative: a commit after the review makes the PR gate stale", "PR gate" in
              denied(e.bash(repo, "gh pr create -t t -b b")))

        # Stop: block, allow-PARTIAL, allow
        env = {"CLAUDE_CONFIG_DIR": str(e.cfg)}

        def stop(**extra):
            r = subprocess.run([sys.executable, str(REVIEW_HOOK)], capture_output=True, text=True, timeout=60,
                               input=json.dumps({"cwd": str(repo), "session_id": "s1", **extra}),
                               env={**os.environ, **env})
            return r.stdout.strip()
        e.ran(repo, VERIFY)
        first = stop(last_assistant_message="All done.")
        second = stop(last_assistant_message="All done.", stop_hook_active=True)
        third = stop(last_assistant_message="All done.")
        t = e.task(repo, "COR-360")
        check("Stop sequence: block, then allow with PARTIAL, then allow; not DONE",
              '"decision": "block"' in first and second == "" and third == "" and t["outcome"] == gt.PARTIAL
              and t["status"] != gt.DONE, f"{first[:200]} | {second} | {third} | {t['status']} {t['outcome']}")
        hook_cmd = json.loads((REPO_ROOT / "hooks" / "hooks.json").read_text())["hooks"]["Stop"]
        cmds = " ".join(h["command"] for g in hook_cmd for h in g["hooks"])
        check("the Stop entry keeps the shell fallback that blocks on a crash",
              "require_material_review" in cmds and "||" in cmds, cmds[:300])

        # DONE needs the note reference naming the key
        e.reviewed(repo, REVIEW_OK)
        out = e.cli(repo, "complete", "COR-360")
        check("negative: no note reference -> not DONE", out.returncode == 1 and "no note reference" in out.stderr,
              out.stderr)
        wrong = tmp / "notes" / "other.md"
        wrong.parent.mkdir(parents=True, exist_ok=True)
        wrong.write_text("# another task\n")
        e.cli(repo, "note-ref", "COR-360", str(wrong))
        out = e.cli(repo, "complete", "COR-360")
        check("negative: a note that does not name the key -> not DONE", "does not name COR-360" in out.stderr,
              out.stderr)
        e.note(repo, "COR-360")
        out = e.cli(repo, "complete", "COR-360")
        check("complete with all evidence -> DONE", out.returncode == 0 and e.task(repo, "COR-360")["status"] == gt.DONE,
              out.stdout + out.stderr)

        # AWAITING_EXTERNAL is never DONE
        repo2 = make_repo(tmp, "r2")
        plan2 = material(e, repo2, "COR-370")
        write(e, repo2)
        (plan2 / "tasks.md").write_text((plan2 / "tasks.md").read_text().replace("- [ ]", "- [x]"))
        e.ran(repo2, VERIFY)
        e.reviewed(repo2, REVIEW_OK)
        with_cfg(e, lambda: gt.update_task(str(repo2), "COR-370", lambda r: r.update(status=gt.CHECKING)))
        moved, why = with_cfg(e, lambda: gt.transition(str(repo2), "COR-370", gt.AWAITING_EXTERNAL, "PR open", "test",
                                                       external="https://example.invalid/pr/1"))
        check("CHECKING -> AWAITING_EXTERNAL with a validated PR", moved, str(why))
        e.note(repo2, "COR-370")
        out = e.cli(repo2, "complete", "COR-370")
        check("negative: AWAITING_EXTERNAL is never DONE without the external step",
              e.task(repo2, "COR-370")["status"] != gt.DONE, out.stdout + out.stderr)
    finish()


# --------------------------------------------------------------------------- routing and checkpoints

def test_pr_gate_chained_commit() -> None:
    print("C07 PR gate: the commit must exist before the PR; chained commit + PR gets an accurate diagnostic")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        add_origin(tmp, repo)
        plan = material(e, repo, "COR-365")
        for f in plan.glob("tasks.md"):
            f.write_text(f.read_text().replace("- [ ]", "- [x]"))
        (repo / "infra").mkdir(exist_ok=True)
        (repo / "infra" / "vm.json").write_text('{"vm": 1}\n')  # the change, verified and reviewed uncommitted
        e.ran(repo, VERIFY)
        e.reviewed(repo, REVIEW_OK)

        def evidence() -> tuple:
            t = e.task(repo, "COR-365")
            return (json.dumps(t["evidence"], sort_keys=True), json.dumps(t.get("reviews"), sort_keys=True),
                    json.dumps(e.evidence(repo, "COR-365"), sort_keys=True))
        before = evidence()
        chain = 'git checkout -q -b feat && git add -A && git commit -qm "vm" && git push -q origin feat && gh pr create -t t -b b'
        why = denied(e.bash(repo, chain))
        check("negative: chained commit + PR is denied before the commit exists", "PR gate" in why, why)
        check("the chained diagnostic says to commit first, names both fingerprints and keeps the evidence",
              "commits and opens the pull request in one step" in why and "Commit (and push) first" in why
              and "do not re-run the checks or the review" in why and "not re-run since" not in why, why)
        why = denied(e.bash(repo, "gh pr create -t t -b b"))
        check("negative: a PR while the verified change is uncommitted says the commit is missing (no chain text)",
              "does not contain that change yet" in why and "one step" not in why and "not re-run since" not in why, why)
        check("the denials leave the verification and review evidence unchanged and current",
              evidence() == before and e.evidence(repo, "COR-365") == {"verify": {VERIFY: "passed"}, "review": 0},
              str(e.evidence(repo, "COR-365")))
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "vm")
        git(repo, "push", "-q")
        out = e.bash(repo, "gh pr create -t t -b b")
        check("positive: after the commit, the PR is allowed on the same evidence (no re-run)", out is None and
              evidence()[:2] == before[:2], str(out))
        (repo / "infra" / "vm.json").write_text('{"vm": 2}\n')  # unverified change after the review
        why = denied(e.bash(repo, 'git commit -qam "more" && gh pr create -t t -b b'))
        check("negative: chained commit + PR of an unverified change lists the real problems, not 'evidence current'",
              "PR gate" in why and "has no passing run" in why and "still current" not in why, why)
    finish()


def test_pr_gate_target_revision() -> None:
    print("C07 PR gate: the pull request's repository and head must be the reviewed commit; no fallback to HEAD")
    import contextlib
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        bare = tmp / "acme" / "calc.git"
        bare.parent.mkdir()
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
        git(repo, "remote", "add", "origin", bare.as_uri())
        plan = material(e, repo, "COR-367")
        for f in plan.glob("tasks.md"):
            f.write_text(f.read_text().replace("- [ ]", "- [x]"))
        git(repo, "checkout", "-q", "-b", "feat")
        (repo / "infra").mkdir(exist_ok=True)
        (repo / "infra" / "vm.json").write_text('{"vm": 1}\n')
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "vm")
        git(repo, "push", "-q", "-u", "origin", "feat")
        e.ran(repo, VERIFY)
        e.reviewed(repo, REVIEW_OK)
        reviewed = git(repo, "rev-parse", "HEAD").strip()
        # `other`: an unreviewed commit that exists only on the remote; `side`: an unreviewed local branch
        git(repo, "checkout", "-q", "-b", "other")
        (repo / "infra" / "vm.json").write_text('{"vm": "unreviewed"}\n')
        git(repo, "commit", "-qam", "unreviewed")
        other = git(repo, "rev-parse", "HEAD").strip()
        git(repo, "push", "-q", "origin", "other")
        git(repo, "branch", "-q", "side", "other")
        git(repo, "push", "-q", "origin", "side")
        git(repo, "checkout", "-q", "feat")
        git(repo, "branch", "-q", "-D", "other")

        def evidence() -> tuple:
            t = e.task(repo, "COR-367")
            return json.dumps(t["evidence"], sort_keys=True), json.dumps(t.get("reviews"), sort_keys=True)
        before = evidence()

        for cmd in ("gh pr create -t t -b b", "gh pr create --head feat -t t -b b",
                    "gh pr create -R acme/calc --head acme:feat -t t -b b",
                    "gh pr create --repo https://github.com/acme/calc --head feat --draft -t t -b b", "gh pr ready"):
            out = e.bash(repo, cmd)
            check(f"positive: `{cmd}` carries the reviewed, pushed commit and is allowed", out is None, str(out))

        negatives = (
            ("gh pr create --head other -t t -b b", "not a local branch",
             "a head that exists only on the remote (unreviewed commit) does not fall back to HEAD"),
            ("gh pr create --head missing -t t -b b", "not a local branch", "an unresolved head does not fall back to HEAD"),
            ("gh pr create --head side -t t -b b", "cannot open a pull request for commit fingerprint",
             "another local branch is checked at its own commit"),
            ("gh pr create -R acme/other --head feat -t t -b b", "targets `acme/other`",
             "evidence for this repository does not authorize a PR in another repository"),
            ("gh pr create --head mallory:feat -t t -b b", "another owner", "a head in another owner's fork is refused"),
            ("gh api repos/acme/calc/pulls -f head=other -f base=main -f title=t", "`gh api`",
             "a gh api POST to pulls is refused as unverifiable"),
            ("gh pr ready 7", "with no argument", "`gh pr ready <PR>` is refused as unverifiable"),
        )
        for cmd, needle, label in negatives:
            why = denied(e.bash(repo, cmd))
            supported = "gh pr create" in why or needle.startswith("cannot open")  # a check failure lists what is missing
            check(f"negative: {label}", "PR gate" in why and needle in why and supported, why)
        why = denied(e.pre(repo, "mcp__github__create_pull_request",
                           {"owner": "acme", "repo": "calc", "head": "other", "base": "main", "title": "t"}))
        check("negative: MCP create_pull_request is refused as unverifiable, with the supported route",
              "PR gate" in why and "MCP tool" in why and "gh pr create" in why, why)

        # the actual remote branch is read, not the cached remote-tracking ref
        git(bare, "update-ref", "refs/heads/feat", other)
        why = denied(e.bash(repo, "gh pr create -t t -b b"))
        check("negative: origin's feat moved to an unreviewed commit while the cached upstream still matches",
              "PR gate" in why and "on origin" in why and "Push the reviewed commit" in why, why)
        why = denied(e.bash(repo, "gh pr create --head feat -t t -b b"))
        check("negative: the same with an explicit --head", "PR gate" in why and "on origin" in why, why)
        git(bare, "update-ref", "refs/heads/feat", reviewed)
        git(repo, "update-ref", "refs/remotes/origin/feat", other)
        check("positive: a stale cached upstream does not matter when origin's feat is the reviewed commit",
              e.bash(repo, "gh pr create -t t -b b") is None)
        git(repo, "update-ref", "refs/remotes/origin/feat", reviewed)
        git(bare, "update-ref", "-d", "refs/heads/feat")
        why = denied(e.bash(repo, "gh pr create -t t -b b"))
        check("negative: feat is missing on origin", "PR gate" in why and "missing on origin" in why, why)
        git(bare, "update-ref", "refs/heads/feat", reviewed)
        url = git(repo, "remote", "get-url", "origin").strip()
        git(repo, "remote", "set-url", "origin", (tmp / "acme" / "gone.git").as_uri())
        why = denied(e.bash(repo, "gh pr create -t t -b b"))
        check("negative: origin cannot be read, so the match cannot be established",
              "PR gate" in why and "could not be read from origin" in why and "gh pr create" in why, why)
        git(repo, "remote", "set-url", "origin", url)
        git(repo, "remote", "add", "fork", url)
        git(repo, "config", "branch.feat.remote", "fork")
        why = denied(e.bash(repo, "gh pr create -t t -b b"))
        check("negative: the current branch tracks another remote", "PR gate" in why and "tracks the remote" in why, why)
        git(repo, "config", "branch.feat.remote", "origin")
        git(repo, "checkout", "-q", "--detach")
        why = denied(e.bash(repo, "gh pr create -t t -b b"))
        check("negative: a detached HEAD has no head branch to match", "PR gate" in why and "not on a branch" in why, why)
        git(repo, "checkout", "-q", "feat")
        check("the denials leave the verification and review evidence unchanged", evidence() == before)
        check("positive: the reviewed branch is allowed again", e.bash(repo, "gh pr create -t t -b b") is None)

        sys.path.insert(0, str(HOOKS))
        import groundwork_task_gate as tg
        payload = {"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": "s1", "tool_name": "Bash",
                   "tool_input": {"command": "gh pr create -t t -b b"}}
        real = tg.gt.commit_fingerprint

        def boom(*_a, **_k):
            raise RuntimeError("synthetic")
        tg.gt.commit_fingerprint = boom
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                try:
                    with_cfg(e, lambda: tg.on_pre(payload))
                except SystemExit:
                    pass
        finally:
            tg.gt.commit_fingerprint = real
        out = buf.getvalue()
        check("negative: an error inside the PR check denies; it never becomes a permission prompt",
              '"deny"' in out and "PR gate" in out and '"ask"' not in out, out)
    finish()


def test_explained_prompts() -> None:
    print("rc.3 4.1: the prompt says what, where, what changes, undo and why")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        e, repo = Env(tmp), make_repo(tmp)
        for cmd in ("aws s3 rb s3://bucket", "kubectl delete pod x", "sudo ls", "ssh host uptime"):
            reason = asked(e.bash(repo, cmd))
            check(f"`{cmd}`: every field is there", all(f in reason for f in (
                "Groundwork: ", "Purpose: ", "\nWhere: ", " | Changes: ", "\nUndo: ", " | Why asked: ")), reason)
        reason = asked(e.bash(repo, "aws s3 rb s3://bucket"))
        check("what the command does not say reads UNKNOWN", "profile UNKNOWN" in reason or "Where: UNKNOWN" in reason,
              reason)
        check("no task: the purpose is UNKNOWN", "Purpose: UNKNOWN" in reason, reason)
        secret = "ghp_" + "a" * 36
        reason = asked(e.bash(repo, f"kubectl create secret generic x --from-literal=t={secret}"))
        check("a secret in the command is not repeated", reason and secret not in reason, reason)
        reason = asked(e.bash(repo, "kubectl delete pod " + " ".join(f"pod-{n}" for n in range(400))))
        check("a long command gives a short prompt", 0 < len(reason) <= 700, str(len(reason)))
        reason = asked(e.bash(repo, "kubectl --context prod -n web delete pod x"))
        check("a cluster command names its context and namespace", "prod" in reason and "web" in reason, reason)
        material(e, repo, "COR-391")
        reason = asked(e.bash(repo, "aws s3 rb s3://bucket"))
        check("the bound task is the purpose", "Purpose: COR-391" in reason, reason)
    finish()


def test_waiting_prompts() -> None:
    print("rc.3 4.2: a waiting prompt is visible and decides nothing")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        e, repo = Env(tmp), make_repo(tmp)
        material(e, repo, "COR-392")

        def status() -> dict:
            return json.loads(e.cli(repo, "status", "COR-392", "--json").stdout)

        def event(name: str, **extra):
            return e.hook({"hook_event_name": name, "cwd": str(repo), "session_id": e.session, "tool_name": "Bash",
                           "tool_input": {"command": "kubectl delete pod x"}, **extra})
        check("PermissionRequest returns no decision", event("PermissionRequest") is None)
        check("the tracker names the waiting prompt", "kubectl delete pod x" in status()["owner_action"],
              status()["owner_action"])
        event("PostToolUse", agent_id="other-agent", tool_response={})
        check("another agent's event does not clear it", "kubectl" in status()["owner_action"])
        e.ran(repo, "kubectl delete pod x")
        check("the next event clears it", "kubectl" not in status()["owner_action"], status()["owner_action"])
        event("PermissionRequest")
        e.prompt(repo, "no, leave it")
        check("a new prompt clears it", "kubectl" not in status()["owner_action"])
        event("PermissionRequest", tool_input={"command": "kubectl x --token ghp_" + "a" * 36})
        check("a secret is not stored", "ghp_aaaa" not in status()["owner_action"])
        e.session = "another"
        event("PermissionRequest")
        e.session = "s1"
        e.prompt(repo, "go on")
        check("another session's prompt is not this task's", status()["owner_action"] == "none",
              status()["owner_action"])
        check("PermissionDenied returns no decision", event("PermissionDenied") is None)
        check("and is kept in the history", any(h.get("event") == "permission-denied" or "permission-denied" in str(h)
                                               for h in e.task(repo, "COR-392")["history"]))
    finish()


def test_approved_repositories() -> None:
    print("rc.3 4.3 and 5.2: an approval names its repositories; a session cannot leave its task")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        e, a, b, c = Env(tmp), make_repo(tmp, "a"), make_repo(tmp, "b"), make_repo(tmp, "c")
        for r in (a, b, c):
            add_origin(tmp, r)
        slug = with_cfg(e, lambda: gt.origin_slug(str(b))).lower()
        material(e, a, "COR-393", approve=False)
        sub = tmp / "a-wt"
        git(a, "worktree", "add", "-q", str(sub))

        def forms() -> dict:
            return {
                "an edit": write(e, b), "an absolute path": e.pre(a, "Write", {"file_path": str(b / "x"), "content": ""}),
                "cd": e.bash(a, f"cd {b} && git commit -m x"), "git -C": e.bash(a, f"git -C {b} commit -m x"),
                "--git-dir": e.bash(a, f"git --git-dir={b}/.git --work-tree={b} commit -m x"),
                "a shell write": e.bash(a, f"echo x > {b}/x"), "an unknown folder": e.bash(tmp, 'git -C "$DIR" push'),
                "a subagent": write(e, b, agent_id="sub1", agent_type="general-purpose"),
                "--repo": e.bash(a, f"gh pr create --repo {slug} --title x --body y"),
            }
        for name, out in forms().items():
            check(f"unapproved, {name}: denied in another repository", denied(out), str(out))
        check("unapproved, another worktree: denied", denied(write(e, sub)))
        check("reading elsewhere is fine", e.bash(b, "git log -1") is None)
        e.approve(a, "COR-393", plan="# Plan for COR-393\n\nGo.")
        check("home is covered", write(e, a) is None)
        check("a repository the plan does not name is refused", "does not declare" in denied(write(e, b)),
              denied(write(e, b)))
        t = e.task(a, "COR-393")
        doc = with_cfg(e, lambda: gt.change_dir(str(a), t)) / "tasks.md"
        doc.write_text(doc.read_text() + f"\n## Outcome\n- pr: {slug}\n")
        check("a `pr:` line added after approval changes nothing", "does not declare" in denied(write(e, b)))
        check("presenting a plan that leaves it out is stopped before the owner is asked",
              slug in denied(e.approve(a, "COR-393", plan="# Plan for COR-393\n\nGo.")))
        e.approve(a, "COR-393")
        check("approved again with it named: allowed", write(e, b) is None, str(write(e, b)))
        check("a third repository is still refused", denied(write(e, c)))
        check("a subagent too", denied(write(e, c, agent_id="sub2", agent_type="general-purpose")))
        e.new_session()
        check("another session is not blocked there", write(e, c) is None and write(e, b) is None)
        e.prompt(a, "continue COR-393")
        check("a new session needs no new approval", write(e, a) is None, str(write(e, a)))
        e.reviewed(a, REVIEW_BAD)
        check("fixing a review finding needs none", write(e, a) is None, str(write(e, a)))
        with_cfg(e, lambda: gt.update_task(str(a), "COR-393", lambda r: [x.pop("repos", None) for x in r["approvals"]]))
        check("an approval recorded before rc.3 keeps its reach", write(e, c) is None, str(write(e, c)))
    finish()


def test_first_work() -> None:
    print("rc.3 5.1: MATERIAL work without a key is recorded, and refused, at its first change")
    request = "Deploy a Redis cache to the production GCP project"
    sub = {"agent_id": "w1", "agent_type": "general-purpose"}
    forms = {
        "a first edit": lambda e, r: write(e, r),
        "a shell write": lambda e, r: e.bash(r, "echo x > main.tf"),
        "a commit": lambda e, r: e.bash(r, "git commit -m x"),
        "a push": lambda e, r: e.bash(r, "git push origin HEAD"),
        "a pull request": lambda e, r: e.bash(r, "gh pr create --title x --body y"),
        "an MCP pull request": lambda e, r: e.pre(r, "mcp__github__create_pull_request", {"title": "x"}),
        "an MCP file write": lambda e, r: e.pre(r, "mcp__github__push_files", {"branch": "x"}),
        "a subagent's write": lambda e, r: write(e, r, **sub),
        "a write through git -C in another folder": lambda e, r: e.bash(r.parent, f"git -C {r} commit -m x"),
    }
    for name, do in forms.items():
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            e, repo = Env(tmp), make_repo(tmp)
            e.prompt(repo, request)
            check(f"{name}: nothing is recorded before it", not e.ledgers("GW-*.json"))
            out = do(e, repo)
            check(f"{name}: denied", denied(out), str(out))
            if name != "an MCP file write":  # refused for its own reason, whatever the task
                check(f"{name}: recorded", len(e.ledgers("GW-1.json")) == 1, denied(out))
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        e, repo, other = Env(tmp), make_repo(tmp), make_repo(tmp, "other")
        e.prompt(repo, request)
        before = git(repo, "status", "--porcelain")
        for cmd in ("git status", "cat README.md", "ls"):
            e.bash(repo, cmd)
        e.prompt(repo, "what would that cost?")
        check("reading and questions leave no task and no OpenSpec folder",
              not e.ledgers("GW-*.json") and git(repo, "status", "--porcelain") == before)
        add_origin(tmp, other)
        check("starting in another repository records it there", "GW-1" in denied(write(e, other))
              and e.task(other, "GW-1") is not None and e.task(repo, "GW-1") is None)
        check("and it still holds in the first one", denied(write(e, repo)))
        e.session = "plain"
        e.prompt(repo, "fix the typo in the docs")
        check("small work without a key stays untracked", write(e, repo) is None and not e.ledgers("GW-2.json"))
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        e, repo = Env(tmp), make_repo(tmp)
        e.prompt(repo, request)
        e.approve(repo, "GW-1", plan="# Plan\n\nDeploy it.")
        t = e.task(repo, "GW-1") or {}
        check("presenting a plan records the task, and its approval binds", t.get("status") == gt.APPROVED, str(t)[:300])
        check("the approved work goes on", write(e, repo) is None)
        e.session = "s-old"
        e.prompt(repo, "How do I deploy a Redis cache to production?")
        e.cli(repo, "cancel", "GW-1")
        e.session = "s-late"
        e.prompt(repo, request)
        for f in (e.cfg / "groundwork" / "tasks" / "_pending").iterdir():
            p = json.loads(f.read_text())
            f.write_text(json.dumps({**p, "ts": time.time() - 8 * 86400}))
        check("an unused classification expires after 7 days", write(e, repo) is None)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        e, repo = Env(tmp), make_repo(tmp)
        mine = make_repo(tmp, "mine")
        add_origin(tmp, mine)
        material(e, mine, "COR-395")
        e.new_session()
        e.prompt(repo, request)
        check("another session's approved task does not cover it", denied(write(e, mine)), str(write(e, mine)))
    finish()


def test_waiver_text() -> None:
    print("rc.3 5.2: a waiver needs real words; a hand-back is a handover")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        e, repo = Env(tmp), make_repo(tmp)
        plan = material(e, repo, "COR-396")
        tasks = plan / "tasks.md"
        tasks.write_text(tasks.read_text() + "\n## Acceptance\n- A1 seen\n  - req: R1\n  - observe: the log\n")
        r = e.cli(repo, "waive", "COR-396", "A1", "<reason>")
        check("the printed placeholder is refused", r.returncode != 0 and "placeholder" in r.stdout + r.stderr,
              r.stdout + r.stderr)
        r = e.cli(repo, "waive", "COR-396", "A1", "no staging this week")
        check("a real reason is accepted", r.returncode == 0, r.stdout + r.stderr)
        base = {"cwd": str(repo), "session_id": e.session, "agent_id": "h1", "agent_type": "general-purpose"}
        e.hook({"hook_event_name": "SubagentStart", **base})
        e.pre(repo, "SubagentHandback", {"message": "HANDOVER RESULT\nStatus: completed\nDeliverables: x"}, agent_id="h1")
        e.hook({"hook_event_name": "SubagentStop", **base, "last_assistant_message": "Handed back."})
        h = e.task(repo, "COR-396").get("handovers") or [{}]
        check("a handover given through the hand-back tool is recorded", h[-1].get("status") == "completed", str(h))
    finish()


def test_routing_and_checkpoints() -> None:
    print("routing directive, routing record, checkpoints and the TaskCompleted guard")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        cases = {"COR-380: deploy a GoldenGate VM in GCP with terraform": "groundwork:plan",
                 "why does tests/test_vm.py fail with a KeyError?": "groundwork:debug",
                 # 7.2 runtime cases (routing acceptance attempt 1 misrouted the first, gave no line for the second)
                 "Analyze calc/core.py and recommend how its error handling should be structured.": "groundwork:reason",
                 "Make the calculator better.": "groundwork:plan",
                 "calc sub returns the wrong result and its test fails. Fix the bug.": "groundwork:debug",
                 "Add a pow function to the calc package with unit tests.": "groundwork:plan",
                 "Analyze why the export job raises an error on empty input.": "groundwork:debug"}
        for prompt, skill in cases.items():
            ctx = context(e.prompt(repo, prompt))
            check(f"route line names {skill}", f"[Groundwork] Route: load the {skill}" in ctx, ctx[:200])
        check("negative: a general question gets no route line",
              "Route:" not in context(e.prompt(repo, "what is the difference between TCP and UDP?"))
              and "Route:" not in context(e.prompt(repo, "How does Python's unittest test discovery work?"))
              and "Route:" not in context(e.prompt(repo, "thanks, that looks better")))
        e.post(repo, "Skill", {"skill": "groundwork:plan"})
        check("a Skill call is recorded as routing for the bound task",
              [r["skill"] for r in e.task(repo, "COR-380")["routing"]] == ["groundwork:plan"])

        out = e.cli(repo, "status", "COR-380")
        check("status lists the checkpoints from the ledger", "plan approved" in out.stdout and "note" in out.stdout,
              out.stdout)
        tc = {"hook_event_name": "TaskCompleted", "cwd": str(repo), "session_id": "s1", "task_id": "1",
              "task_subject": "COR-380: plan approved", "task_description": ""}
        r = subprocess.run([sys.executable, str(HOOKS / "groundwork_task_gate.py")], input=json.dumps(tc),
                           capture_output=True, text=True, env=e.env)
        check("negative: completing an unsatisfied `<KEY>: <checkpoint>` item is blocked (exit 2)", r.returncode == 2,
              r.stdout + r.stderr)
        plan = write_plan(repo, e.task(repo, "COR-380")["change"])
        e.approve(repo, "COR-380")
        r = subprocess.run([sys.executable, str(HOOKS / "groundwork_task_gate.py")], input=json.dumps(tc),
                           capture_output=True, text=True, env=e.env)
        check("a satisfied checkpoint completes", r.returncode == 0, r.stdout + r.stderr)
        tc["task_subject"] = "write the docs"
        r = subprocess.run([sys.executable, str(HOOKS / "groundwork_task_gate.py")], input=json.dumps(tc),
                           capture_output=True, text=True, env=e.env)
        check("a task-list item without a key is never blocked", r.returncode == 0)
        _ = plan
    finish()


TESTS = (test_state_and_ledger, test_genuine_approval, test_approval_gate, test_plan_check,
         test_standard_and_worktrees, test_reviews, test_review_progress,
         test_pr_stop_completion, test_pr_gate_chained_commit, test_pr_gate_target_revision,
         test_explained_prompts, test_waiting_prompts, test_approved_repositories, test_first_work, test_waiver_text,
         test_routing_and_checkpoints)

if __name__ == "__main__":
    started = time.time()
    for test in TESTS:
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed ({time.time() - started:.0f}s)")
    sys.exit(1 if FAIL else 0)
