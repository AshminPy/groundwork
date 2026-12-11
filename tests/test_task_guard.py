#!/usr/bin/env python3
"""`groundwork task guard` (rc.3): a destructive command cannot exceed the targets the owner approved, and a required
backup cannot be skipped. Only throwaway repositories are touched. Includes scenarios U1-U5 and S1-S4.
Run: python3 tests/test_task_guard.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import GIT_ENV, Env, asked, denied, git, gt, make_repo  # noqa: E402
import groundwork_destructive as guard  # noqa: E402

os.environ.update(GIT_ENV)
PASS = 0
FAIL = 0
_FAILURES: list[str] = []
KEY = "COR-9"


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


class Fixture:
    """A throwaway repository with one open task, the hook, and the CLI as Claude runs it."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.e = Env(tmp)
        self.repo = make_repo(tmp)
        (self.repo / ".gitignore").write_text("*.log\nnode_modules/\n.env\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "ignore")
        self.e.prompt(self.repo, f"{KEY}: fix the typo in README")
        self.inside = {**self.e.env, "CLAUDECODE": "1"}

    def cli(self, *args: str, cwd: Path | None = None, env: dict | None = None):
        return subprocess.run([sys.executable, str(Path(gt.__file__)), *args], cwd=cwd or self.repo, capture_output=True,
                              text=True, timeout=120, env=env or self.inside)

    def prepare(self, *cmd: str, cwd: Path | None = None, env: dict | None = None) -> tuple[str, str]:
        """(ID, output); ID "" when it was refused."""
        r = self.cli("guard", "prepare", KEY, "--", *cmd, cwd=cwd, env=env)
        m = re.search(r"^Prepared ([0-9a-f]{12}):", r.stdout, re.MULTILINE)
        return (m.group(1) if m and r.returncode == 0 else "", r.stdout + r.stderr)

    def ask(self, op_id: str, cwd: Path | None = None) -> str:
        return asked(self.e.bash(cwd or self.repo, f"python3 {gt.__file__} guard run {KEY} {op_id}"))

    def run(self, op_id: str, cwd: Path | None = None):
        self.ask(op_id, cwd)
        return self.cli("guard", "run", KEY, op_id, cwd=cwd)

    def record(self, op_id: str) -> dict:
        return json.loads((self.e.cfg / "groundwork" / "tasks" / "_guard" / f"{op_id}.json").read_text())


def fixture(fn):
    def wrapped():
        with tempfile.TemporaryDirectory() as d:
            fn(Fixture(Path(os.path.realpath(d))))
        finish()
    wrapped.__name__ = fn.__name__
    return wrapped


def test_forms() -> None:
    print("only the listed forms, with literal targets")
    yes = ("rm -r a", "rm -rf a b", "rm -f -R a", "rm -rf -- a", "git worktree remove wt", "git -C x worktree prune", "git branch -D a b",
           "git reset --hard", "git reset --hard HEAD~1", "git clean -fd", "git clean -f -x -d", "git checkout .", "git checkout -- .",
           "git restore .", "git stash drop", "git stash drop stash@{1}", "git stash clear", "git push origin --delete b",
           "git push origin :b", "git push --delete origin b")
    no = ("rm a", "rm -rf *", "rm -rf $X", "rm -rf ~/x", "rm -rf a{b,c}", "rm -rfi a", "rm -r --one-file-system a", "git worktree remove --force wt",
          "git worktree prune --expire now", "git branch -d a", "git branch -D -r a", "git reset --hard -q", "git clean -fd sub", "git clean -fdX",
          "git clean -n", "git checkout -f", "git restore --source x .", "git stash pop", "git push origin --force --delete b",
          "git push origin main", "git push origin :a b", "git -c x=y reset --hard", "git --git-dir=x reset --hard", "git push https://x/y --delete b",
          "sh -c x", "find . -delete", "")
    import shlex
    bad = [c for c in yes if not guard.form(shlex.split(c))] + [c for c in no if guard.form(shlex.split(c))]
    check("supported and unsupported forms", not bad, str(bad))
    finish()


@fixture
def test_gate(f: Fixture) -> None:
    print("the direct form is refused while a task is open; other forms keep their outcome")
    home = os.path.expanduser("~")
    for cmd in ("git reset --hard", "git worktree prune", "git branch -D x", f"rm -rf {home}/gw-nothing-here", "bash -c 'git worktree prune'",
                "ls && git stash clear", "git clean -fd", "git checkout ."):
        out = f.e.bash(f.repo, cmd)
        check(f"direct: {cmd}", "guard prepare COR-9" in denied(out), str(out))
    for cmd in ("git worktree list", "git worktree prune -n", "rm -rf /tmp/gw-scratch", "rm notes.txt", "git clean -n", "git branch -d x",
                "git clean -nfd"):
        out = f.e.bash(f.repo, cmd)
        check(f"routine (S4 dry run, scratch): {cmd}", out is None, str(out))
    for cmd in (f"rm -rf {home}/$X", "git branch -D $B", "find .. -delete", "git reset --hard -q", "git checkout -f",
                "git worktree remove --force wt", "git -C /x worktree remove wt -f", "git worktree remove -ff wt", "git worktree remove --forc wt"):
        check(f"an unsupported form still asks: {cmd}", asked(f.e.bash(f.repo, cmd)) != "", cmd)
    for cmd in (f"python3 {gt.__file__} guard run COR-9 0123456789ab", "groundwork task guard run COR-9 0123456789ab",
                "G=x; $G task guard run COR-9 0123456789ab", f"bash -c 'python3 {gt.__file__} guard run COR-9 0123456789ab'"):
        check(f"guard run always asks: {cmd[:40]}", asked(f.e.bash(f.repo, cmd)) != "")
    op = "guard run COR-9 0123456789ab"
    for cmd in (f"rm -rf {home}/precious {op}", f"X=1 rm -rf {home}/precious {op}", f"git reset --hard {op}"):
        out = f.e.bash(f.repo, cmd)
        check(f"the words decide nothing: {cmd[:40]}", "guarded destructive" not in str(out) and out is not None, str(out))
    out = f.e.bash(f.repo, f"I=0123456789ab; groundwork task guard run COR-9 $I; I=ba9876543210")
    check("an ID assigned twice is not resolved", "not prepared" in asked(out), str(out))
    out = f.e.bash(f.repo, f"python3 {gt.__file__} guard prepare COR-9 -- git reset --hard")
    check("guard prepare does not ask", out is None, str(out))
    unbound = make_repo(f.tmp, "unbound")
    out = f.e.hook({"hook_event_name": "PreToolUse", "cwd": str(unbound), "session_id": "other", "tool_name": "Bash",
                    "tool_input": {"command": "git reset --hard"}})
    check("with no task, today's prompt", asked(out) != "", str(out))


@fixture
def test_rm(f: Fixture) -> None:
    print("recursive delete: U1 backup before approval, S2 changed targets stop, S3 exact run")
    work = f.repo / "work"
    work.mkdir()
    (work / "new.txt").write_text("only here\n")
    (work / ".env").write_text("X=1\n")
    (work / "run.log").write_text("ignored, still work\n")
    (work / "node_modules").mkdir()
    (work / "node_modules" / "x.js").write_text("generated\n")
    os.symlink("new.txt", work / "link")
    op, out = f.prepare("rm", "-rf", "work")
    check("U1 prepared without a prompt; nothing deleted", bool(op) and work.is_dir(), out)
    rec = f.record(op)
    with tarfile.open(Path(rec["backup"]["path"]) / "files.tar") as tar:
        names = {os.path.basename(m.name) for m in tar.getmembers()}
    check("U1 the backup holds untracked and ignored work and the link, not generated files", names == {"new.txt", ".env", "run.log", "link"}, str(names))
    mode = os.stat(rec["backup"]["path"]).st_mode & 0o777
    check("the backup folder is private", mode == 0o700, oct(mode))
    r = f.cli("guard", "run", KEY, op)
    check("inside Claude Code it does not run before the hook asked", r.returncode == 2 and work.is_dir(), r.stderr)
    reason = f.ask(op)
    check("the prompt shows the target and the backup", "Undo: backup at" in reason and "1 target(s): work" in reason, reason)
    r = f.run(op)
    check("S3 it runs after the answer", r.returncode == 0 and not work.exists(), r.stderr)
    r = f.run(op)
    check("an ID runs once", r.returncode == 2 and "already used" in r.stderr, r.stderr)

    def changed(name, change, wanted="not what the owner saw"):
        shutil.rmtree(f.repo / "w2", ignore_errors=True)
        (f.repo / "w2").mkdir()
        (f.repo / "w2" / "a.txt").write_text("a")
        (f.repo / "w2" / "b.txt").write_text("b")
        op2, out2 = f.prepare("rm", "-r", "w2")
        change(f.repo / "w2", op2)
        r2 = f.run(op2)
        check(f"S2 stops when {name}", r2.returncode == 2 and wanted in r2.stderr and f.repo.is_dir(), out2 + r2.stderr)
        if name != "the target vanished":
            check(f"   and nothing was deleted ({name})", (f.repo / "w2").exists())
    changed("a file appeared", lambda w, _: (w / "c.txt").write_text("c"))
    changed("a file vanished", lambda w, _: (w / "a.txt").unlink())
    changed("a file changed", lambda w, _: (w / "a.txt").write_text("z"))
    changed("a folder appeared", lambda w, _: (w / "d").mkdir())
    changed("the target vanished", lambda w, _: shutil.rmtree(w), "does not exist")

    def swap(w, _):
        shutil.move(str(w), str(w) + "x")
        os.symlink(str(w) + "x", w)
    changed("the target became a link", swap)
    (f.repo / "w2").unlink()
    changed("the backup was removed", lambda _, i: shutil.rmtree(f.record(i)["backup"]["path"]), "missing or changed")
    changed("the backup was changed", lambda _, i: (Path(f.record(i)["backup"]["path"]) / "files.tar").write_bytes(b"x"), "missing or changed")

    (f.repo / "gen").mkdir()
    git(f.repo, "check-ignore", "-q", "node_modules/")
    (f.repo / "node_modules").mkdir()
    (f.repo / "node_modules" / "a.js").write_text("x")
    op, out = f.prepare("rm", "-rf", "node_modules")
    check("generated files need no backup, and it says so", bool(op) and f.record(op)["backup"] is None and "not needed" in out, out)
    op, out = f.prepare("rm", "-rf", "tests")
    check("committed files need no backup", bool(op) and f.record(op)["backup"] is None, out)
    outside = f.tmp / "outside"
    outside.mkdir()
    (outside / "x").write_text("x")
    op, out = f.prepare("rm", "-r", str(outside))
    check("content outside a repository is backed up", bool(op) and f.record(op)["backup"]["files"] == 1, out)
    nested = make_repo(f.tmp, "outside/nested", openspec=False)
    (nested / "clean.txt").write_text("x")
    op, out = f.prepare("rm", "-r", str(nested))
    check("a whole repository is backed up", bool(op) and f.record(op)["backup"]["files"] > 5, out)
    for target in ("/", os.path.expanduser("~"), str(f.repo), "..", ".", str(f.e.cfg), str(f.tmp)):
        op, out = f.prepare("rm", "-rf", target)
        check(f"refused target {os.path.basename(target) or target}", not op and "refused" in out, out)
    op, out = f.prepare("rm", "-rf", "no-such")
    check("a missing target is refused", not op, out)


@fixture
def test_backup_is_required(f: Fixture) -> None:
    print("a required backup that cannot be made stops the operation; nothing skips it")
    (f.repo / "w").mkdir()
    (f.repo / "w" / "a").write_text("a")
    backups = f.e.cfg / "groundwork" / "backups"
    backups.mkdir(parents=True)
    backups.chmod(0o500)
    op, out = f.prepare("rm", "-rf", "w")
    check("an unwritable backup folder: refused, nothing deleted", not op and "backup could not be made" in out and (f.repo / "w" / "a").exists(), out)
    backups.chmod(0o700)
    (f.repo / "w" / "a").chmod(0)
    op, out = f.prepare("rm", "-rf", "w")
    check("an unreadable file: refused", not op and (f.repo / "w").exists(), out)
    (f.repo / "w" / "a").chmod(0o600)
    for extra in (("--no-backup",), ("--force",), ("--skip-backup",)):
        r = f.cli("guard", "prepare", KEY, *extra, "--", "rm", "-rf", "w")
        check(f"there is no {extra[0]}", r.returncode == 2 and "usage" in r.stderr, r.stderr)
    help_text = f.cli("guard", "--help").stderr + f.cli("guard", "--help").stdout
    check("the usage names no way around a backup", "backup" not in help_text.lower(), help_text)
    r = f.cli("guard", "prepare", "COR-999", "--", "rm", "-rf", "w")
    check("an unknown task is refused", r.returncode == 2, r.stderr)
    op, _ = f.prepare("rm", "-rf", "w")
    r = f.cli("guard", "run", "COR-999", op)
    check("another task cannot run it", r.returncode == 2 and (f.repo / "w").exists(), r.stderr)
    for bad in ("../../x", "0" * 11, "", "zz", "0123456789AB"):
        check(f"bad ID {bad!r} refused", f.cli("guard", "run", KEY, bad).returncode == 2)


@fixture
def test_worktrees(f: Fixture) -> None:
    print("worktrees: S1 broad prune, U2 unsaved work gone, U3 git's refusal stands, U4 the app's own cleanup")
    for n in ("one", "two", "three"):
        git(f.repo, "worktree", "add", "-q", "-b", n, str(f.tmp / n))
    for n in ("one", "two"):
        shutil.rmtree(f.tmp / n)
    op, out = f.prepare("git", "worktree", "prune")
    check("S1 prune lists every record it would clear", bool(op) and "worktree record one" in out and "worktree record two" in out and "three" not in out, out)
    reason = f.ask(op)
    check("S1 the prompt names both", "one" in reason and "two" in reason, reason)
    shutil.rmtree(f.tmp / "three")
    r = f.run(op)
    check("S1 a third dead record appears after approval: nothing is cleared", r.returncode == 2 and "three" in git(f.repo, "worktree", "list")
          and "one" in git(f.repo, "worktree", "list"), r.stderr)
    op, _ = f.prepare("git", "worktree", "prune")
    r = f.run(op)
    check("S3 prune with exactly the approved records runs", r.returncode == 0 and "two" not in git(f.repo, "worktree", "list"), r.stderr)
    op, out = f.prepare("git", "worktree", "prune")
    check("nothing to prune: refused", not op, out)

    wt = f.tmp / "wt"
    git(f.repo, "worktree", "add", "-q", "-b", "wt", str(wt))
    (wt / "draft.txt").write_text("unsaved")
    (wt / ".env").write_text("K=1")
    op, out = f.prepare("git", "worktree", "remove", str(wt))
    check("unsaved files in a worktree are backed up first", bool(op) and f.record(op)["backup"]["files"] == 2, out)
    r = f.run(op)
    check("U3 git refuses a worktree with untracked work; it is never forced", r.returncode not in (0, 2) and wt.is_dir(), str(r.returncode) + r.stderr)
    op, _ = f.prepare("git", "worktree", "remove", str(wt))
    (wt / "draft.txt").unlink()
    r = f.run(op)
    check("U2 unsaved work gone at execution: stopped", r.returncode == 2 and "not what the owner saw" in r.stderr and wt.is_dir(), r.stderr)
    op, _ = f.prepare("git", "worktree", "remove", str(wt))
    r = f.run(op)
    check("an ignored file only here: backed up, then git removes the worktree", r.returncode == 0 and not wt.exists()
          and f.record(op)["backup"]["files"] == 1, r.stderr)
    for bad in (str(f.repo), str(f.tmp / "nowhere")):
        op, out = f.prepare("git", "worktree", "remove", bad)
        check(f"refused: {os.path.basename(bad)}", not op, out)
    det = f.tmp / "det"
    git(f.repo, "worktree", "add", "-q", "--detach", str(det))
    git(det, "commit", "-q", "--allow-empty", "-m", "only here")
    oid = git(det, "rev-parse", "HEAD").strip()
    op, out = f.prepare("git", "worktree", "remove", str(det))
    check("a detached commit held nowhere else is in the backup", bool(op) and f.record(op)["backup"]["commits"] == 1, out)
    heads = subprocess.run(["git", "bundle", "list-heads", f.record(op)["backup"]["path"] + "/commits.bundle"], cwd=f.repo, capture_output=True, text=True).stdout
    check("   and the bundle holds that commit, with no ref left behind", oid in heads and "refs/groundwork" not in git(f.repo, "for-each-ref"), heads)
    check("U4 characterised: no hook event covers the app's own worktree cleanup",
          "WorktreeRemove" not in (Path(__file__).resolve().parent.parent / "hooks" / "hooks.json").read_text())


@fixture
def test_git_operations(f: Fixture) -> None:
    print("branches, reset, clean, discard, stash, remote branches")
    git(f.repo, "checkout", "-qb", "feat")
    (f.repo / "a.txt").write_text("a\n")
    git(f.repo, "add", "-A")
    git(f.repo, "commit", "-qm", "a")
    oid = git(f.repo, "rev-parse", "HEAD").strip()
    git(f.repo, "checkout", "-q", "main")
    op, out = f.prepare("git", "branch", "-D", "feat")
    check("branch with commits held nowhere else: bundled", bool(op) and f.record(op)["backup"]["commits"] == 1, out)
    git(f.repo, "branch", "-f", "feat", "main")
    r = f.run(op)
    check("a branch that moved is not deleted", r.returncode == 2 and "feat" in git(f.repo, "branch"), r.stderr)
    git(f.repo, "branch", "-f", "feat", oid)
    op, _ = f.prepare("git", "branch", "-D", "feat")
    check("branch deleted after approval", f.run(op).returncode == 0 and "feat" not in git(f.repo, "branch"))
    git(f.repo, "branch", "merged")
    op, out = f.prepare("git", "branch", "-D", "merged")
    check("a merged branch needs no backup", bool(op) and f.record(op)["backup"] is None, out)
    for bad in (("main",), ("nope",), ("merged", "nope")):
        check(f"refused: branch -D {' '.join(bad)}", not f.prepare("git", "branch", "-D", *bad)[0])

    (f.repo / "README.md").write_text("changed\n")
    (f.repo / "staged.txt").write_text("staged\n")
    git(f.repo, "add", "staged.txt")
    (f.repo / "staged.txt").write_text("then edited\n")
    op, out = f.prepare("git", "reset", "--hard")
    rec = f.record(op)
    patch = (Path(rec["backup"]["path"]) / "changes-1.patch").read_text()
    check("reset: changed files and the staged content are backed up", rec["backup"]["files"] == 2 and "+staged" in patch, out)
    (f.repo / "README.md").write_text("changed again\n")
    check("reset stops when a file changed again", f.run(op).returncode == 2 and (f.repo / "README.md").read_text() == "changed again\n")
    op, _ = f.prepare("git", "checkout", ".")
    check("checkout . runs after approval", f.run(op).returncode == 0 and (f.repo / "README.md").read_text() == "# fixture\n")
    op, _ = f.prepare("git", "reset", "--hard")
    check("reset --hard runs after approval", f.run(op).returncode == 0 and not (f.repo / "staged.txt").exists())
    check("nothing to discard: refused", not f.prepare("git", "restore", ".")[0])

    git(f.repo, "checkout", "-qb", "ahead")
    (f.repo / "b.txt").write_text("b\n")
    git(f.repo, "add", "-A")
    git(f.repo, "commit", "-qm", "b")
    op, out = f.prepare("git", "reset", "--hard", "main")
    check("reset to an older commit bundles the commits it drops", bool(op) and f.record(op)["backup"]["commits"] == 1, out)
    tip = git(f.repo, "rev-parse", "HEAD").strip()
    git(f.repo, "reset", "-q", "--hard", "main")
    (f.repo / "b.txt").write_text("my untracked b\n")
    op, out = f.prepare("git", "reset", "--hard", tip)
    check("an untracked file the reset would overwrite is backed up", bool(op) and f.record(op)["backup"]["files"] == 1, out)
    (f.repo / "b.txt").unlink()

    (f.repo / "u.txt").write_text("u")
    (f.repo / "x.log").write_text("l")
    op, out = f.prepare("git", "clean", "-fd")
    check("clean: only what it would remove", bool(op) and [os.path.basename(t) for t in f.record(op)["targets"]] == ["u.txt"], out)
    op, out = f.prepare("git", "clean", "-fdx")
    check("clean -x backs up ignored work too", bool(op) and {"u.txt", "x.log"} <= {os.path.basename(t) for t in f.record(op)["targets"]}
          and f.record(op)["backup"]["files"] >= 2, out)
    (f.repo / "v.txt").write_text("v")
    check("clean stops when a file appeared", f.run(op).returncode == 2 and (f.repo / "u.txt").exists())

    git(f.repo, "add", "-A")
    git(f.repo, "stash", "push", "-q", "-m", "first")
    (f.repo / "w.txt").write_text("w")
    git(f.repo, "stash", "push", "-q", "-u", "-m", "second")
    op, out = f.prepare("git", "stash", "drop", "stash@{1}")
    check("stash drop: the chosen entry, backed up", bool(op) and "first" in out and "second" not in out and f.record(op)["backup"]["commits"] == 1, out)
    git(f.repo, "stash", "drop", "-q", "stash@{0}")
    check("stash drop stops when the entries were renumbered", f.run(op).returncode == 2 and "first" in git(f.repo, "stash", "list"))
    op, _ = f.prepare("git", "stash", "clear")
    check("stash clear runs after approval", f.run(op).returncode == 0 and git(f.repo, "stash", "list") == "")

    bare = f.tmp / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "trunk", str(bare)], check=True)
    git(f.repo, "remote", "add", "origin", str(bare))
    git(f.repo, "push", "-q", "origin", "main", "main:trunk", "main:old", "main:other")
    op, out = f.prepare("git", "push", "origin", "--delete", "old")
    check("remote branch: prepared, backed up, external", bool(op) and f.record(op)["external"] and f.record(op)["backup"]["commits"] == 1, out)
    check("   the prompt says what is deleted", "old" in f.ask(op))
    r = f.run(op)
    check("   and it runs", r.returncode == 0 and "refs/heads/old" not in git(f.repo, "ls-remote", "origin"), r.stderr)
    for name in ("main", "trunk", "nope", "refs/heads/main"):
        check(f"refused: deleting {name} on the remote", not f.prepare("git", "push", "origin", "--delete", name)[0])
    op, _ = f.prepare("git", "push", "origin", ":other")
    git(f.repo, "commit", "-q", "--allow-empty", "-m", "more")
    git(f.repo, "push", "-q", "origin", "HEAD:other")
    check("a remote branch that moved is not deleted", f.run(op).returncode == 2 and "refs/heads/other" in git(f.repo, "ls-remote", "origin"))


@fixture
def test_time_and_exceptions(f: Fixture) -> None:
    print("a late answer, and the owner's GCP exception")
    (f.repo / "w").mkdir()
    (f.repo / "w" / "a").write_text("a")
    op, _ = f.prepare("rm", "-rf", "w")
    path = f.e.cfg / "groundwork" / "tasks" / "_guard" / f"{op}.json"
    rec = json.loads(path.read_text())
    rec["created"] = time.time() - 12 * 3600
    path.write_text(json.dumps(rec))
    check("an answer hours later still rechecks, then runs", f.run(op).returncode == 0 and not (f.repo / "w").exists())

    e, repo = f.e, make_repo(f.tmp, "cloud")
    e.new_session()
    e.prompt(repo, "COR-10: deploy a GoldenGate VM in GCP with terraform")
    from test_task_lifecycle import write_plan
    write_plan(repo, e.task(repo, "COR-10")["change"])
    owner = lambda *a, env=None: subprocess.run([sys.executable, str(Path(gt.__file__)), "approve", "COR-10", *a], cwd=repo,  # noqa: E731
                                                capture_output=True, text=True, env=env or e.env)
    cmd = "gcloud run deploy api --image x --project p"
    check("no exception without an approved plan", owner("--exception", cmd).returncode == 1)
    e.approve(repo, "COR-10")
    check("an approved plan does not allow a GCP change", "Spacelift" in denied(e.bash(repo, cmd)))
    r = owner("--exception", cmd, env={**e.env, "CLAUDECODE": "1"})
    check("the CLI refuses to record one inside Claude Code", r.returncode == 2 and "owner's own terminal" in r.stderr, r.stderr)
    out = e.bash(repo, f"python3 {gt.__file__} approve COR-10 --exception '{cmd}'")
    check("the hook refuses the command that would record one", "owner's own terminal" in denied(out), str(out))
    check("the owner records one", owner("--exception", cmd).returncode == 0)
    for other in (cmd + " --quiet", "gcloud run deploy api2 --image x --project p", f"ls; {cmd}"):
        check(f"a different command is refused: {other[:40]}", "Spacelift" in denied(e.bash(repo, other)))
    (repo / "sub").mkdir()
    check("another folder is refused", "Spacelift" in denied(e.bash(repo / "sub", cmd)))
    reason = asked(e.bash(repo, cmd))
    check("the exact command asks, marked GCP EXCEPTION", "GCP EXCEPTION" in reason, reason)
    check("it is used once", "Spacelift" in denied(e.bash(repo, cmd)))


@fixture
def test_automated_prompt(f: Fixture) -> None:
    print("U5 an automated prompt records nothing")
    repo = make_repo(f.tmp, "auto")
    f.e.new_session()
    before = sorted(p.name for p in (repo / "openspec" / "changes").iterdir()) if (repo / "openspec" / "changes").is_dir() else []
    f.e.prompt(repo, "<task-notification>\n<task-id>x</task-id>\nimplement the terraform change\n</task-notification>")
    after = sorted(p.name for p in (repo / "openspec" / "changes").iterdir()) if (repo / "openspec" / "changes").is_dir() else []
    check("no OpenSpec folder", before == after, str(after))
    check("no task", "no open tasks" in f.e.cli(repo, "list").stdout)


if __name__ == "__main__":
    for t in (test_forms, test_gate, test_rm, test_backup_is_required, test_worktrees, test_git_operations, test_time_and_exceptions,
              test_automated_prompt):
        try:
            t()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
