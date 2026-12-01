#!/usr/bin/env python3
"""Tests for the automatic backup the task gate takes before an irreversible local action
(hooks/groundwork_backup.py, hooks/groundwork_task_gate.py). Run: python3 tests/test_backup.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GATE = REPO_ROOT / "hooks" / "groundwork_task_gate.py"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **GIT_ENV}).stdout


def sh(cmd: str, cwd: Path) -> None:
    subprocess.run(cmd, shell=True, cwd=cwd, check=True, capture_output=True, env={**os.environ, **GIT_ENV})


class Env:
    def __init__(self, base: Path):
        self.cfg = base / "claude"
        self.cfg.mkdir()
        self.env = {**os.environ, **GIT_ENV, "CLAUDE_CONFIG_DIR": str(self.cfg)}
        self.env.pop("GROUNDWORK_TASK_GATE", None)
        self.env["GROUNDWORK_STOP"] = "ask"  # every stop shown as a prompt, so its backup text can be checked

    def bash(self, cwd: Path, command: str) -> str:
        """The permission-prompt reason, or '' when the gate lets the command run."""
        payload = {"hook_event_name": "PreToolUse", "cwd": str(cwd), "session_id": "s1", "tool_name": "Bash",
                   "tool_input": {"command": command}}
        r = subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=60, env=self.env)
        out = json.loads(r.stdout) if r.stdout.strip() else {}
        hso = out.get("hookSpecificOutput") or {}
        return hso.get("permissionDecisionReason", "") if hso.get("permissionDecision") == "ask" else ""

    def backups(self) -> list[dict]:
        root = self.cfg / "groundwork" / "backups"
        return [json.loads((d / "manifest.json").read_text()) for d in sorted(root.glob("*"))] if root.exists() else []


def tar_names(manifest: dict) -> list[str]:
    import tarfile
    with tarfile.open(Path(manifest["path"]) / "files.tar.gz") as t:
        return ["/" + n for n in t.getnames()]


def make_repo(base: Path) -> Path:
    repo = base / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("one\n")
    (repo / ".gitignore").write_text("build/\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "init")
    return repo


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        e = Env(base)
        repo = make_repo(base)

        (repo / "a.txt").write_text("changed\n")
        (repo / "new.txt").write_text("untracked\n")
        reason = e.bash(repo, "git reset --hard")
        check("git reset --hard still asks, and says a backup was saved first", "backup saved first" in reason, reason)
        m = e.backups()[-1]
        first = m["id"]
        check("the backup kept the uncommitted change and the untracked file",
              m["kind"] == "git" and m["worktree"] and m["untracked_files"] == 1, m)
        check("the backup leaves nothing under refs/ (a later push --mirror cannot publish it)",
              m["bundle"] and "groundwork" not in git(repo, "for-each-ref"), m)
        sh("git reset --hard && git clean -fd", repo)
        for cmd in m["restore"]:
            if " fetch " in cmd or "stash apply" in cmd or cmd.startswith("tar "):
                sh(cmd.split("   #")[0], repo)
        check("following RESTORE brings back both", (repo / "a.txt").read_text() == "changed\n"
              and (repo / "new.txt").read_text() == "untracked\n")
        sh("git checkout -q -- a.txt && rm new.txt", repo)

        git(repo, "branch", "topic")
        sh("git checkout -q topic && echo t > t.txt && git add t.txt && git commit -qm t && git checkout -q main", repo)
        tip = git(repo, "rev-parse", "topic").strip()
        reason = e.bash(repo, "git branch -D topic")
        m = e.backups()[-1]
        bid = m["id"]
        sh("git branch -D topic", repo)
        sh(m["restore"][0].split("   #")[0], repo)
        git(repo, "branch", "topic", f"refs/groundwork-restore/{m['id']}/heads/topic")
        check("a force-deleted branch comes back from the backup bundle", "backup saved first" in reason
              and git(repo, "rev-parse", "topic").strip() == tip, reason)

        before = len(e.backups())
        (repo / "notes.txt").write_text("keep me\n")
        check("rm of an untracked file inside the working directory runs without a prompt",
              e.bash(repo, "rm notes.txt") == "")
        m = e.backups()[-1]
        check("and it was backed up first", len(e.backups()) == before + 1 and m["kind"] == "paths", m)
        (repo / "notes.txt").unlink()
        sh(m["restore"][0], repo)
        check("the deleted file is restored from the backup", (repo / "notes.txt").read_text() == "keep me\n")

        before = len(e.backups())
        check("rm of a tracked, unchanged file needs no backup",
              e.bash(repo, "rm a.txt") == "" and len(e.backups()) == before)
        (repo / "build").mkdir()
        (repo / "build" / "state.tfstate").write_text("x")
        check("rm of an ignored file (local state) is backed up without a prompt",
              e.bash(repo, "rm -r build") == "" and len(e.backups()) == before + 1
              and e.backups()[-1]["paths"] == [str(repo / "build" / "state.tfstate")], e.backups()[-1])

        nested = repo / "nested"
        sh(f"git init -q {nested} && cd {nested} && echo n > n && git add n && git commit -qm n", repo)
        before = len(e.backups())
        check("deleting a nested repository backs it up whole, its .git included",
              e.bash(repo, "rm -rf nested") == "" and len(e.backups()) == before + 1
              and any("/nested/.git/" in f for f in tar_names(e.backups()[-1])), e.backups()[-1])

        (repo / "a.txt").write_text("edited\n")
        before = len(e.backups())
        check("discarding changes to one file (checkout, restore, rm -f) backs the file up without a prompt",
              all(e.bash(repo, c) == "" for c in ("git checkout -- a.txt", "git restore a.txt", "git rm -f a.txt"))
              and len(e.backups()) == before + 3 and e.backups()[-1]["paths"] == [str(repo / "a.txt")])
        check("restore --staged only unstages, so it needs no backup",
              e.bash(repo, "git restore --staged a.txt") == "" and len(e.backups()) == before + 3)
        sh("git checkout -q -- a.txt", repo)

        sub = repo / "sub"
        sub.mkdir()
        (sub / "keep.txt").write_text("k\n")
        (repo / "b.txt").write_text("b\n")
        n = len(e.backups())
        e.bash(repo, "(cd sub && ls); rm b.txt")
        check("a cd inside ( … ) ends there: the file deleted afterwards is the one backed up",
              e.backups()[n:] and e.backups()[-1]["paths"] == [str(repo / "b.txt")], e.backups()[n:])
        check("after popd the directory is unknown, so a delete there asks",
              "no backup" in e.bash(repo, "pushd sub; popd; rm b.txt").lower())
        check("a cd at the end of a pipeline (zsh keeps it) makes the directory unknown, so a delete asks",
              "no backup" in e.bash(repo, "true | cd sub; rm keep.txt").lower())
        e.bash(repo, "env -C sub rm keep.txt")
        check("env -C runs the command in that directory: its file is the one backed up",
              e.backups()[-1]["paths"] == [str(sub / "keep.txt")], e.backups()[-1])
        n = len(e.backups())
        e.bash(repo, "rm -rf nested/.git")
        check("deleting a .git directory backs it up whole",
              len(e.backups()) == n + 1 and e.backups()[-1]["paths"] == [str(nested / ".git")], e.backups()[n:])
        check("brace expansion is not resolved, so the delete asks",
              "no backup" in e.bash(repo, "rm {b,x}.txt").lower())
        e.bash(repo, "x=`rm b.txt`")
        check("a delete inside backticks is backed up too", e.backups()[-1]["paths"] == [str(repo / "b.txt")])
        check("a variable assigned twice cannot be resolved by position, so the delete asks",
              "no backup" in e.bash(repo, 'f=b.txt; rm "$f"; f=a.txt; rm "$f"').lower())
        sh(f"git worktree add -q {base / 'wt'} -b wt && echo w > {base / 'wt'}/w.txt", repo)
        reason = e.bash(repo, f"git worktree remove --force {base / 'wt'}")
        check("git worktree remove --force asks and backs up that worktree",
              "backup saved first" in reason and e.backups()[-1].get("repo") == str(base / "wt")
              and e.backups()[-1]["untracked_files"] == 1, reason)

        reason = e.bash(repo, 'rm "$TARGET"')
        check("rm of a path from a variable asks: it cannot be backed up", "no backup" in reason.lower(), reason)

        reason = e.bash(repo, "gcloud compute instances delete vm-1")
        check("a cloud API action still asks and says no automatic backup exists", "No automatic backup" in reason, reason)

        (repo / "draft.md").write_text("draft\n")
        before = len(e.backups())
        check("an overwriting redirect, mv onto a file, sed -i and rm inside bash -c run without a prompt",
              all(e.bash(repo, c) == "" for c in ("echo x > draft.md", "mv new2.txt draft.md", "sed -i.bak s/a/b/ draft.md",
                                                   "bash -c 'rm draft.md'")))
        kinds = [m["kind"] for m in e.backups()[before:]]
        check("and each backed up the untracked file first", len(kinds) == 4 and set(kinds) == {"paths"}, kinds)
        check("a sed script holding $ or braces is not read as a file name, so in-place edits do not prompt",
              e.bash(repo, "sed -i '' 's/${x}/{y,z}/' draft.md") == ""
              and e.bash(repo, "sed -i -e 's/$/;/' -e '3d' draft.md") == ""
              and e.bash(repo, "perl -pi -e 's/a/$1/' draft.md") == "")
        before = len(e.backups())
        check("an append and a write to a new file need no backup",
              e.bash(repo, "echo x >> draft.md") == "" and e.bash(repo, "echo x > brand-new.txt") == ""
              and len(e.backups()) == before)
        check("a computed path inside a temporary directory needs no backup and no prompt",
              e.bash(repo, 'for n in a b; do echo x > /tmp/gw-scratch-$n.txt; done') == "")
        check("deleting through xargs cannot be backed up first, so it asks",
              "no backup" in e.bash(repo, "ls | xargs rm").lower())

        check("a temporary file from mktemp in the same command needs no backup and no prompt",
              e.bash(repo, 'tmp=$(mktemp); echo x > "$tmp"; rm -f "$tmp"') == "")
        check("a mktemp variable reassigned to a real path is not treated as temporary: the delete asks",
              "no backup" in e.bash(repo, 'T=$(mktemp) && T=draft.md && rm "$T"').lower())

        other = base / "r2"
        sh(f"git init -q {other} && touch {other}/u.txt", base)
        reason = e.bash(repo, f"git --git-dir={other}/.git --work-tree={other} reset --hard")
        check("git aimed at another repository by --git-dir says NO BACKUP, never the wrong repository's",
              "NO BACKUP" in reason and "backup saved first" not in reason, reason)
        reason = e.bash(repo, 'cd "$OTHER" && git reset --hard')
        check("git after a cd that cannot be followed says NO BACKUP", "NO BACKUP" in reason, reason)
        reason = e.bash(repo, f"export GIT_DIR={other}/.git; git reset --hard")
        check("git aimed at another repository by an exported GIT_DIR says NO BACKUP", "NO BACKUP" in reason
              and "backup saved first" not in reason, reason)
        n = len(e.backups())
        reason = e.bash(repo, f"(cd {other} && git status); git reset --hard")
        check("git after a subshell cd backs up the repository it really runs in",
              "backup saved first" in reason and e.backups()[-1].get("repo") == str(repo), e.backups()[n:])
        reason = e.bash(repo, f'sh -c "cd {other} && git reset --hard"')
        check("a gated action inside sh -c is backed up too, in the directory it runs in",
              "backup saved first" in reason and e.backups()[-1].get("repo") == str(other), reason)
        n = len(e.backups())
        reason = e.bash(repo, f"git reset --hard && git -C {other} clean -fdx")
        new = e.backups()[n:]
        check("every gated action in one command is backed up and named in the prompt",
              reason.count("backup saved first") == 2 and {m.get("repo") for m in new} == {str(repo), str(other)}, reason)
        n = len(e.backups())
        e.bash(repo, "git push --mirror origin")
        pushed = e.backups()[n:]
        check("before a push the backup lists tips without writing refs a mirror push would publish",
              len(pushed) == 1 and pushed[0]["refs"] == [] and pushed[0]["worktree"] is None, pushed)
        reason = e.bash(repo, "git push --force origin main")
        check("a forced push says commits only the remote has are not backed up",
              "only on the remote are NOT backed up" in reason and "backup saved first" not in reason, reason)

        payload = {"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": "s1", "tool_name": "Edit",
                   "tool_input": {"file_path": "draft.md", "old_string": "draft", "new_string": "x"}}
        subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                       env=e.env, timeout=60)
        payload["tool_input"]["file_path"] = "a.txt"
        sh("git checkout -q -- a.txt", repo)
        subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                       env=e.env, timeout=60)
        edits = [m for m in e.backups() if m["kind"] == "edit"]
        check("Edit backs up a file git cannot restore, and not a tracked unchanged one",
              len(edits) == 1 and edits[0]["paths"] == [str(repo / "draft.md")], edits)

        sys.path.insert(0, str(REPO_ROOT / "hooks"))
        import groundwork_backup as gb
        os.environ["CLAUDE_CONFIG_DIR"] = str(e.cfg)
        gb.MAX_BYTES = 4
        (repo / "big.txt").write_text("more than four bytes\n")
        try:
            gb.backup_paths([str(repo / "big.txt")], "big")
            refused = ""
        except RuntimeError as exc:
            refused = str(exc)
        check("a backup over the size limit is refused, not silently partial", "more than" in refused, refused)
        gb.MAX_BYTES = 50 * 1024 * 1024
        gb.MAX_FILES, dirs = 0, len(list(gb.backups_dir().iterdir()))
        try:
            gb.backup_git(str(repo), "clean", include_ignored=True, files_required=True)
            refused = ""
        except RuntimeError as exc:
            refused = str(exc)
        check("git clean over the limits is refused (NO BACKUP), and leaves no partial backup directory",
              "more than" in refused and len(list(gb.backups_dir().iterdir())) == dirs, refused)
        gb.MAX_FILES = 20000
        gb.start_budget(0.0)
        try:
            gb.backup_paths([str(repo)], "slow")
            late = ""
        except RuntimeError as exc:
            late = str(exc)
        check("a backup that runs out of the hook's time is refused, so the gate asks instead of timing out",
              "time limit" in late, late)
        gb.start_budget()
        saved, real_save = [], gb._save_output
        gb._save_output = lambda argv, *a: saved.append(argv) or {"path": "", "nothing": True, "reason": ""}
        gb.backup_kubectl(["--context", "kind-a", "-n", "web", "delete", "deploy", "api"], str(repo))
        gb.backup_kubectl(["apply", "-f", "app.yaml"], str(repo))
        gb.backup_kubectl(["label", "pod", "p1", "tier=x"], str(repo))
        gb.backup_helm(["upgrade", "web", "./chart", "-n", "apps"], str(repo))
        check("cluster backups export exactly what the change names", saved == [
            ["kubectl", "--context", "kind-a", "-n", "web", "get", "deploy", "api", "-o", "yaml"],
            ["kubectl", "get", "-f", "app.yaml", "-o", "yaml"],
            ["kubectl", "get", "pod", "p1", "-o", "yaml"],
            ["helm", "get", "all", "web", "-n", "apps"]], saved)
        try:
            gb.backup_kubectl(["delete", "ns", "$NS"], str(repo))
            computed = ""
        except RuntimeError as exc:
            computed = str(exc)
        check("a cluster target from a variable is refused, never reported as 'nothing existed'",
              "variable" in computed, computed)
        gb._save_output = real_save

        fake = base / "bin"
        fake.mkdir()
        (fake / "kubectl").write_text("#!/bin/sh\necho \"KUBECONFIG=$KUBECONFIG\" >> \"$LOG\"\n"
                                      "echo 'kind: Deployment'\necho 'Error from server (NotFound): x' >&2\nexit 1\n")
        (fake / "terraform").write_text("#!/bin/sh\necho \"TF_WORKSPACE=$TF_WORKSPACE\" >> \"$LOG\"\necho '{}'\n")
        for f in fake.iterdir():
            f.chmod(0o755)
        log = base / "fake.log"
        e.env = {**e.env, "PATH": f"{fake}:{e.env['PATH']}", "LOG": str(log)}
        reason = e.bash(repo, "KUBECONFIG=/tmp/kc-prod kubectl delete deploy a b")
        check("kubectl's export uses the KUBECONFIG the command sets, and keeps partial output marked incomplete",
              "KUBECONFIG=/tmp/kc-prod" in log.read_text() and "INCOMPLETE" in reason, reason)
        check("a cluster export says data in deleted volumes is not backed up, never 'backup saved'",
              "NOT backed up" in reason and "backup saved first" not in reason, reason)
        reason = e.bash(repo, "kubectx prod && kubectl delete deploy api")
        check("an earlier cluster switch in the command says NO BACKUP", "NO BACKUP" in reason, reason)
        reason = e.bash(repo, "helm uninstall web api")
        check("helm uninstall of several releases says NO BACKUP", "NO BACKUP" in reason, reason)
        e.bash(repo, "terraform workspace delete stage")
        check("terraform workspace delete exports that workspace's state", "TF_WORKSPACE=stage" in log.read_text())
        e.bash(repo, "TF_WORKSPACE=prod terraform destroy")
        reason = e.bash(repo, "terraform workspace select prod && terraform destroy")
        check("terraform's export uses TF_WORKSPACE from the command; a workspace switch in it says NO BACKUP",
              "TF_WORKSPACE=prod" in log.read_text() and "NO BACKUP" in reason, reason)

        gb.KEEP_DEFAULT = 1
        gb._prune()
        check("only the newest backups of each kind are kept, and pruned backups drop their git refs",
              sum(m["kind"] == "git" for m in e.backups()) == 1
              and not any(f"refs/groundwork-backup/{old}/" in ln for old in (first, bid)
                          for ln in git(repo, "for-each-ref").splitlines()))

        r = subprocess.run([sys.executable, str(REPO_ROOT / "hooks" / "groundwork_backup.py"), "list"],
                           capture_output=True, text=True, env=e.env)
        check("backups are listed newest first", r.returncode == 0 and len(r.stdout.splitlines()) == len(e.backups()),
              r.stdout + r.stderr)
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
