#!/usr/bin/env python3
"""Tests for task continuity (openspec/changes/core-task-continuity/): a session is bound to one ledger task before
its first change, the task keeps the owner's instructions word for word and Claude's next step, and it is reloaded
after compaction or on resume.

Run: python3 tests/test_task_continuity.py   (or: python3 -m pytest tests -q)
Hooks run exactly as Claude Code runs them (JSON on stdin) in temporary git repositories with CLAUDE_CONFIG_DIR in a
temporary directory; the developer's own ~/.claude is never touched.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS = REPO_ROOT / "hooks"
GATE = HOOKS / "groundwork_task_gate.py"
BRIEF = HOOKS / "groundwork_brief.py"
TASKS = HOOKS / "groundwork_tasks.py"
sys.path.insert(0, str(HOOKS))
import groundwork_task_gate as gate  # noqa: E402

PASS = FAIL = 0
_FAILURES: list[str] = []
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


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


def make_repo(base: Path, name: str = "repo") -> Path:
    repo = base / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("# fixture\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


class Env:
    def __init__(self, base: Path):
        self.cfg = base / "claude"
        self.cfg.mkdir(parents=True)
        self.env = {**os.environ, **GIT_ENV, "CLAUDE_CONFIG_DIR": str(self.cfg),
                    "GROUNDWORK_TELEMETRY_PATH": str(base / "events.jsonl")}
        for k in ("GROUNDWORK_TASK_GATE", "GROUNDWORK_BRIEF"):
            self.env.pop(k, None)

    def run(self, hook: Path, payload: dict) -> dict | None:
        r = subprocess.run([sys.executable, str(hook)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=60, env=self.env)
        out = r.stdout.strip()
        return json.loads(out) if out else None

    def prompt(self, repo: Path, text: str, session: str = "s1"):
        return self.run(GATE, {"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": session,
                               "prompt": text})

    def pre(self, repo: Path, tool: str, tool_input: dict, session: str = "s1"):
        return self.run(GATE, {"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": session,
                               "tool_name": tool, "tool_input": tool_input})

    def cli(self, cwd: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TASKS), *args], cwd=cwd, capture_output=True, text=True,
                              timeout=60, env=self.env)

    def tasks(self, repo: Path) -> dict:
        found = {}
        for d in (self.cfg / "groundwork" / "tasks").glob("*"):
            for p in d.glob("*.json"):
                if p.name != "repo.json":
                    found[p.stem] = json.loads(p.read_text())
        return found

    def transcript(self, base: Path, tools) -> Path:
        lines = [{"type": "user", "message": {"role": "user", "content": "do it"}}]
        for t in tools:
            lines.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": t, "input": {}}]}})
            lines.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x",
                                                                    "content": "ok"}]}})
        p = base / "t.jsonl"
        p.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        return p

    def stop(self, repo: Path, base: Path, session: str = "s1", tools=("Edit",)):
        return self.run(BRIEF, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": session,
                                "transcript_path": str(self.transcript(base, tools)), "stop_hook_active": False,
                                "last_assistant_message": "done"})

    def start(self, repo: Path, source: str, session: str = "s1"):
        out = self.run(BRIEF, {"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": session,
                               "source": source})
        return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


def context(out) -> str:
    return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_read_only_work_records_nothing() -> None:
    print("read-only work and conversation record nothing")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        check("a question prompt gives no output", env.prompt(repo, "what does the snapshot hook do?") is None)
        for cmd in ("ls -la", "git status --short", "cat README.md | grep fixture", "git log -3 --oneline",
                    "echo $(git rev-parse HEAD)", "gh pr view 12", "openspec list", f"python3 {TASKS} list",
                    "sed -n 1,5p README.md", "FOO=1 ls"):
            env.pre(repo, "Bash", {"command": cmd})
        env.pre(repo, "Read", {"file_path": str(repo / "README.md")})
        env.pre(repo, "Grep", {"pattern": "x", "path": str(repo)})
        check("no task after reads", env.tasks(repo) == {}, str(list(env.tasks(repo))))
        outside = base / "scratch" / "notes.txt"
        env.pre(repo, "Write", {"file_path": str(outside), "content": "x"})
        check("a write outside any repository records nothing", env.tasks(repo) == {})
        for cmd in ("echo x > out.txt", "touch new.txt", "git commit -m x", "echo $(touch y)", "a='unbalanced"):
            check(f"state-changing: {cmd}", gate.command_changes_state(cmd))
        for cmd in ("ls", "git diff HEAD~1", "cat a | wc -l", "echo hi > /dev/null"):
            check(f"read-only: {cmd}", not gate.command_changes_state(cmd))
    finish()


def test_first_change_binds_keyless_task() -> None:
    print("the first change binds a keyless GW-n task to the session")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        words = "please tidy the README  wording,\n keep the title exactly as it is"
        env.prompt(repo, words)
        check("a keyless non-material prompt still records no task", env.tasks(repo) == {})
        out = env.pre(repo, "Edit", {"file_path": str(repo / "README.md"), "old_string": "a", "new_string": "b"})
        tasks = env.tasks(repo)
        check("GW-1 recorded on the first Edit", list(tasks) == ["GW-1"], str(list(tasks)))
        t = tasks.get("GW-1", {})
        check("bound to the session", t.get("session_id") == "s1" and "s1" in t.get("sessions", []))
        check("branch is a field", t.get("branch") == "main", str(t.get("branch")))
        check("the owner's words kept verbatim", [i["text"] for i in t.get("instructions", [])] == [words],
              str(t.get("instructions")))
        check("Claude is told the key and the update command", "GW-1" in context(out) and "update GW-1" in context(out))
        env.pre(repo, "Write", {"file_path": str(repo / "b.txt"), "content": "x"})
        env.pre(repo, "Bash", {"command": "touch c.txt"})
        check("later changes add no task", list(env.tasks(repo)) == ["GW-1"])
        env.pre(repo, "Bash", {"command": "touch d.txt"}, session="s2")
        check("another session gets its own task", sorted(env.tasks(repo)) == ["GW-1", "GW-2"])
        env.prompt(repo, "also fix the typo in line 2")
        ins = env.tasks(repo)["GW-1"]["instructions"]
        check("a later prompt is added to the bound task", ins[-1]["text"] == "also fix the typo in line 2")
        env.prompt(repo, "/compact")
        check("a slash command is not an instruction", len(env.tasks(repo)["GW-1"]["instructions"]) == len(ins))
        long = "x" * 5000
        env.prompt(repo, long)
        last = env.tasks(repo)["GW-1"]["instructions"][-1]["text"]
        check("a long instruction is cut with a visible marker", last.startswith("x" * 4000) and
              "[truncated: 1000 more characters not kept]" in last, last[-60:])
        for n in range(4):
            env.prompt(repo, f"{n}" * 4000)
        t = env.tasks(repo)["GW-1"]
        check("over the total cap older instructions are counted, never silently dropped",
              t.get("instructions_dropped", 0) > 0, str(t.get("instructions_dropped")))
        shown = env.cli(repo, "show", "GW-1").stdout
        check("show names the dropped count", "earlier not kept" in shown)
    finish()


def test_update_cli_and_stop_ask() -> None:
    print("update CLI and the once-per-task next-step ask")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        check("Stop on an untracked turn does not ask", env.stop(repo, base) is None)
        env.pre(repo, "Bash", {"command": "touch a.txt"})
        out = env.stop(repo, base)
        check("Stop asks for a next step on a tracked task", (out or {}).get("decision") == "block" and
              "GW-1" in (out or {}).get("reason", ""), str(out))
        check("asked once per task", env.stop(repo, base) is None)
        r = env.cli(repo, "update", "GW-1", "--decision", "use the ledger")
        check("a decision without evidence is refused", r.returncode == 1 and "cite its evidence" in r.stderr, r.stderr)
        r = env.cli(repo, "update", "GW-1", "--next", "write the tests", "--decision",
                    "ledger is authoritative, see hooks/groundwork_tasks.py:1", "--constraint", "never merge",
                    "--rejected", "a Task: prefix", "--progress", "binding done", "--goal", "continuity")
        check("update succeeds", r.returncode == 0, r.stderr)
        t = env.tasks(repo)["GW-1"]
        check("fields recorded", t.get("next_step") == "write the tests" and t["constraints"][0]["text"] == "never merge"
              and t["rejected"][0]["text"] == "a Task: prefix" and t.get("goal") == "continuity")
        shown = env.cli(repo, "show", "GW-1").stdout
        check("show lists next step and decisions", "next step: write the tests" in shown and "ledger is authoritative"
              in shown)
        listed = env.cli(repo, "list").stdout
        check("list shows the next step as next action", "next: write the tests" in listed, listed)
        check("update of an unknown key fails", env.cli(repo, "update", "GW-9", "--next", "x").returncode == 1)
        check("update with nothing fails", env.cli(repo, "update", "GW-1").returncode == 1)
    finish()


def test_reload() -> None:
    print("reload after compaction or on resume")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.prompt(repo, "rename the helper and keep the public API")
        env.pre(repo, "Bash", {"command": "touch a.txt"})
        env.cli(repo, "update", "GW-1", "--next", "run the suite")
        env.pre(repo, "Bash", {"command": "touch b.txt"}, session="s2")
        for source in ("compact", "resume"):
            ctx = env.start(repo, source)
            check(f"{source}: the bound task is reloaded", "[Groundwork task GW-1" in ctx and "next step: run the suite"
                  in ctx and "rename the helper and keep the public API" in ctx, ctx)
            block = ctx.split("\n[Groundwork task brief")[0]
            check(f"{source}: capped at 1 KB", len(block) <= 1024, str(len(block)))
            check(f"{source}: other open tasks on one line", "other open tasks: GW-2" in ctx)
        for source in ("startup", "clear", "fork"):
            check(f"{source}: no reload", "[Groundwork task GW-1" not in env.start(repo, source))
        env.prompt(repo, "y" * 4000)
        env.prompt(repo, "z" * 4000)
        ctx = env.start(repo, "compact")
        block = ctx.split("\n[Groundwork task brief")[0]
        check("a long record is cut visibly within the cap", len(block) <= 1024 and "[truncated; full record:" in block,
              str(len(block)))
        env.cli(repo, "complete", "GW-1")
        check("a closed task is never reloaded", "[Groundwork task GW-1" not in env.start(repo, "compact"))
        check("an unbound session gets no task", "[Groundwork task" not in env.start(repo, "compact", session="s9"))
    finish()


def test_brief_migration_and_compat() -> None:
    print("brief migration; the brief keeps working alongside")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        sys.path.insert(0, str(HOOKS))
        os.environ["CLAUDE_CONFIG_DIR"] = str(env.cfg)
        try:
            import groundwork_brief as gb
            path = gb.brief_path(str(repo))
        finally:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        path.parent.mkdir(parents=True)
        brief = ("## Goal\nShip continuity.\n\n## Decisions\n- Ledger first, see hooks/groundwork_tasks.py:1\n\n"
                 "## Next step\nWrite the migration test.\n")
        path.write_text(brief)
        ctx = env.start(repo, "startup")
        check("without a task the brief loads as before", "Ship continuity." in ctx and "[Groundwork task GW" not in ctx)
        env.pre(repo, "Bash", {"command": "touch a.txt"})
        t = env.tasks(repo)["GW-1"]
        check("goal imported", t.get("goal") == "Ship continuity.", str(t.get("goal")))
        check("next step imported", t.get("next_step") == "Write the migration test.")
        check("decision imported and marked", t.get("decisions", [{}])[0].get("source") == "brief")
        check("migration recorded once", bool(t.get("brief_migrated")))
        check("the brief file is not changed by migration", path.read_text().startswith(brief))
        env.cli(repo, "update", "GW-1", "--next", "newer step")
        env.start(repo, "compact")
        check("migration never overwrites newer fields", env.tasks(repo)["GW-1"]["next_step"] == "newer step")
        ctx = env.start(repo, "compact")
        check("compact loads the task first, then the brief", ctx.index("[Groundwork task GW-1") <
              ctx.index("[Groundwork task brief"), ctx[:200])
        check("Stop with a next step recorded does not ask", env.stop(repo, base) is None)
    finish()


def test_escalation_keeps_one_task() -> None:
    print("keyless MATERIAL work in a bound session escalates the same task")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.pre(repo, "Bash", {"command": "touch a.txt"})
        env.prompt(repo, "deploy the terraform change to the production cluster")
        tasks = env.tasks(repo)
        check("still one task", list(tasks) == ["GW-1"], str(list(tasks)))
        check("escalated to MATERIAL", tasks["GW-1"].get("tier") == "MATERIAL")
    finish()


def test_review_regressions() -> None:
    print("closing housekeeping, a busy ledger and the CLI session never mis-bind")
    import fcntl
    import groundwork_tasks as gt
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.pre(repo, "Bash", {"command": "touch a.txt"})
        check("complete the bound task", env.cli(repo, "complete", "GW-1").returncode == 0)
        for cmd in ("openspec archive gw-1-x --yes", "git commit -am done", "git push origin HEAD"):
            check(f"no stray task for housekeeping: {cmd}", env.pre(repo, "Bash", {"command": cmd}) is None)
        check("still only GW-1", list(env.tasks(repo)) == ["GW-1"], str(list(env.tasks(repo))))
        env.pre(repo, "Edit", {"file_path": str(repo / "README.md"), "old_string": "a", "new_string": "b"})
        check("a file change after closing is new work", sorted(env.tasks(repo)) == ["GW-1", "GW-2"])

        os.environ["CLAUDE_CONFIG_DIR"] = str(env.cfg)
        try:
            root = gt.repo_root(str(repo))  # the hook keys the ledger by the resolved top level
            gt.ledger_dir(root).mkdir(parents=True, exist_ok=True)
            fh = open(gt.ledger_dir(root) / ".lock", "a")
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                import time
                t0 = time.monotonic()
                out = env.pre(repo, "Bash", {"command": "rm -rf ~/elsewhere"}, session="busy")
                took = time.monotonic() - t0
                decision = ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")
                check("a busy ledger leaves the gate's decision unchanged", decision == "ask", str(out))
                check("and the wait is bounded", took < 8, f"{took:.1f}s")
                check("no task recorded while busy", not any("busy" in t.get("sessions", []) for t in env.tasks(repo).values()))
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
                fh.close()
        finally:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)

    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.cli(repo, "intake", "COR-5 fix the typo in README")
        env.cli(repo, "intake", "deploy the new IAM role binding to production with terraform apply")
        tasks = env.tasks(repo)
        check("CLI intake never escalates another CLI task", tasks.get("COR-5", {}).get("tier") == "STANDARD",
              str({k: v.get("tier") for k, v in tasks.items()}))
        check("CLI tasks are not bound to a session", tasks.get("COR-5", {}).get("sessions") == [])
        env.prompt(repo, "COR-7 fix the typo in docs")
        env.prompt(repo, "deploy the terraform change to the production cluster")
        tasks = env.tasks(repo)
        check("a keyed STANDARD task is not escalated by a keyless MATERIAL prompt",
              tasks.get("COR-7", {}).get("tier") == "STANDARD", str({k: v.get("tier") for k, v in tasks.items()}))
    finish()


def test_second_review_regressions() -> None:
    print("the brief import never waits without limit; the task CLI and an open MATERIAL task keep one task")
    import fcntl
    import time
    import groundwork_tasks as gt
    import groundwork_task_gate as gate
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.pre(repo, "Bash", {"command": "touch a.txt"})
        os.environ["CLAUDE_CONFIG_DIR"] = str(env.cfg)
        try:
            import groundwork_brief as gb
            path = gb.brief_path(str(repo))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("## Goal\nShip it.\n\n## Next step\nTest it.\n")
            root = gt.repo_root(str(repo))
            fh = open(gt.ledger_dir(root) / ".lock", "a")
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                t0 = time.monotonic()
                try:
                    gt.migrate_brief(root, "GW-1", str(repo), wait=0.3)
                    busy = False
                except gt.LedgerBusy:
                    busy = True
                check("a busy ledger stops the brief import after its wait", busy and time.monotonic() - t0 < 3)
                task = gt.load_task(root, "GW-1")
                real = gt.ensure_bound
                gt.ensure_bound = lambda r, s: (task, True)
                try:
                    t0 = time.monotonic()
                    ctx = gate.bind_before_change("Bash", {"command": "touch b.txt"}, str(repo), "s1")
                    took = time.monotonic() - t0
                finally:
                    gt.ensure_bound = real
                check("binding with the lock taken right after the task was recorded stays bounded", took < 5,
                      f"{took:.1f}s")
                check("and still reports the recorded task", "GW-1" in ctx)
                check("the import is left for later", not (gt.load_task(root, "GW-1") or {}).get("brief_migrated"))
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
                fh.close()
        finally:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)

    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        work = "deploy the new IAM role binding to production with terraform apply"
        out = env.pre(repo, "Bash", {"command": f'python3 {TASKS} intake "{work}"'})
        check("running the task CLI records no task of its own", env.tasks(repo) == {}, str(list(env.tasks(repo))))
        env.cli(repo, "intake", work)
        env.prompt(repo, "deploy the terraform change to the production cluster")
        tasks = env.tasks(repo)
        material = [k for k, t in tasks.items() if t.get("tier") == "MATERIAL"]
        check("one MATERIAL task after the CLI intake and a keyless MATERIAL prompt", len(material) == 1,
              str({k: t.get("tier") for k, t in tasks.items()}))

    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        env, repo = Env(base), make_repo(base)
        env.pre(repo, "Bash", {"command": "touch a.txt"})
        env.cli(repo, "intake", "deploy the new IAM role binding to production with terraform apply")
        env.prompt(repo, "deploy the terraform change to the production cluster")
        tasks = env.tasks(repo)
        material = [k for k, t in tasks.items() if t.get("tier") == "MATERIAL"]
        check("a bound session that records missed MATERIAL work keeps one MATERIAL task", len(material) == 1,
              str({k: t.get("tier") for k, t in tasks.items()}))
        check("its own first-change task is not escalated", tasks.get("GW-1", {}).get("tier") == "STANDARD")
    finish()


if __name__ == "__main__":
    for fn in (test_read_only_work_records_nothing, test_first_change_binds_keyless_task, test_update_cli_and_stop_ask,
               test_reload, test_brief_migration_and_compat, test_escalation_keeps_one_task, test_review_regressions,
               test_second_review_regressions):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
