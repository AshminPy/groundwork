#!/usr/bin/env python3
"""Automatic backups taken by the task gate before an irreversible local action.

  Git work      `git stash create` (tracked changes, index and work tree) and every branch, remote-tracking and stash
                tip go into repo.bundle (only commits no remote-tracking branch has; nothing stays under refs/);
                untracked files (and ignored files for `git clean -x`/`-X`) go into files.tar.gz.
  Local files   files a command deletes or overwrites (rm, find -delete, `>`, mv/cp onto a file, sed -i, truncate,
                dd of=, tee, git checkout/restore/rm of a path) and files Edit/Write change, when git cannot restore
                them (untracked, ignored or modified files, nested repositories), go into files.tar.gz.
  Remote        `kubectl get -o yaml`, `helm get all` or `terraform state pull` before a gated cluster or state change.

Each backup is a directory under $CLAUDE_CONFIG_DIR/groundwork/backups/<id>/ holding manifest.json and RESTORE.txt
with the exact commands that bring the data back. Backups are bounded (MAX_BYTES, MAX_FILES); a backup that cannot be
completed says so, and the caller asks the person instead of proceeding silently. The newest KEEP backups are kept.

  python3 groundwork_backup.py list          newest first
  python3 groundwork_backup.py show <id>     manifest and restore commands
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import time
from pathlib import Path

MAX_BYTES = 50 * 1024 * 1024
MAX_FILES = 20000
MAX_REFS = 2000
KEEP = {"edit": 200}  # newest backups kept per kind; any other kind keeps KEEP_DEFAULT
KEEP_DEFAULT = 50
BUDGET = 7.0  # seconds for all backups of one hook call: inside the gate's 10 s hook timeout
DEADLINE = [0.0]


def start_budget(seconds: float = BUDGET) -> None:
    DEADLINE[0] = time.monotonic() + seconds


def time_left() -> float:
    """Seconds left for this hook call's backups; raises when the budget is spent."""
    if not DEADLINE[0]:
        start_budget()
    left = DEADLINE[0] - time.monotonic()
    if left <= 0.2:
        raise RuntimeError("the backup did not finish within the hook's time limit")
    return left
REF_ROOT = "refs/groundwork-backup"


def backups_dir() -> Path:
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    return base / "groundwork" / "backups"


def _git(repo: str, *args: str, check: bool = True) -> str:
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=time_left())
    if check and out.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {out.stderr.strip()[:200]}")
    return out.stdout


def _new_dir(reason: str) -> tuple[str, Path]:
    slug = re.sub(r"[^a-z0-9]+", "-", reason.lower()).strip("-")[:40] or "backup"
    root = backups_dir()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for n in range(100):
        bid = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-{n}-{slug}"
        try:
            (root / bid).mkdir(mode=0o700)
            return bid, root / bid
        except FileExistsError:
            continue
    raise RuntimeError("no free backup directory name")


def _collect(paths: list[str]) -> tuple[list[str], str | None]:
    """Every file, symlink and directory under `paths`, or a reason the set is too large to back up."""
    files, total = [], 0

    def entries(p):
        yield p
        if os.path.isdir(p) and not os.path.islink(p):
            for root, dirs, names in os.walk(p):
                yield from (os.path.join(root, d) for d in dirs if os.path.islink(os.path.join(root, d)))
                yield from (os.path.join(root, n) for n in names)

    for p in paths:
        if not os.path.lexists(p):
            continue
        for e in entries(p):  # limits are checked while walking, so a huge tree stops early
            if len(files) % 500 == 0:
                time_left()
            files.append(e)
            if os.path.isfile(e) and not os.path.islink(e):
                total += os.path.getsize(e)
            if len(files) > MAX_FILES or total > MAX_BYTES:
                return [], (f"more than {MAX_FILES} files" if len(files) > MAX_FILES
                            else f"more than {MAX_BYTES // (1024 * 1024)} MB")
    return files, None


def _tar(dest: Path, files: list[str]) -> None:
    """files.tar.gz in `dest`; on failure the whole backup directory is removed, so no partial backup is left."""
    try:
        fd = os.open(dest / "files.tar.gz", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
            for n, f in enumerate(files):
                if n % 200 == 0:
                    time_left()
                tar.add(f, arcname=os.path.abspath(f).lstrip("/"), recursive=False)
    except BaseException:
        _remove_dir(dest)
        raise


def _finish(bid: str, path: Path, manifest: dict) -> dict:
    manifest["id"] = bid
    manifest["path"] = str(path)
    manifest["created"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    (path / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (path / "RESTORE.txt").write_text("\n".join(manifest["restore"]) + "\n")
    try:
        _prune()
    except Exception:  # a prune problem never turns a saved backup into a failed one
        pass
    return manifest


def backup_paths(paths: list[str], reason: str, kind: str = "paths") -> dict:
    """Back up the files under `paths`. Returns the manifest; raises RuntimeError when no backup could be made."""
    existing = [os.path.abspath(os.path.expanduser(p)) for p in paths if os.path.lexists(os.path.expanduser(p))]
    if not existing:
        raise RuntimeError("none of the named paths exist")
    files, too_big = _collect(existing)
    if too_big:
        raise RuntimeError(f"the paths hold {too_big}")
    bid, path = _new_dir(reason)
    _tar(path, files)
    return _finish(bid, path, {"reason": reason, "kind": kind, "paths": existing, "files": len(files),
                               "restore": [f"tar -xzf {shlex.quote(str(path / 'files.tar.gz'))} -C /"
                                           "   # puts the saved files back at their paths, replacing current ones"]})


def _backup_git(repo: str, bid: str, path: Path, reason: str, include_ignored: bool, write_refs: bool,
                files_required: bool) -> dict:
    prefix = f"{REF_ROOT}/{bid}"
    restore, kept = [], []
    head = _git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).strip()
    branch = _git(repo, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
    stash = _git(repo, "stash", "create", check=False).strip() if write_refs else ""
    refs = [line.split(" ", 1) for line in _git(repo, "for-each-ref", "--format=%(objectname) %(refname)",
                                                 "refs/heads", "refs/remotes", "refs/tags").splitlines() if line]
    stashes = _git(repo, "stash", "list", "--format=%H", check=False).split()
    if len(refs) + len(stashes) > MAX_REFS:
        refs = [r for r in refs if r[1].startswith("refs/heads/")]
    updates = []
    if head:
        updates.append((f"{prefix}/HEAD", head))
    if stash:
        updates.append((f"{prefix}/worktree", stash))
    updates += [(f"{prefix}/{name[len('refs/'):]}", sha) for sha, name in refs]
    updates += [(f"{prefix}/stash/{i}", sha) for i, sha in enumerate(stashes)]
    bundle = None
    if updates and write_refs:
        bundle = _bundle(repo, path, prefix, updates)
        kept = [ref for ref, _ in updates] if bundle else []
    (path / "refs.txt").write_text("".join(f"{sha} {name}\n" for sha, name in refs)
                                   + (f"{head} HEAD ({branch or 'detached'})\n" if head else ""))
    q = shlex.quote(repo)
    restored = f"refs/groundwork-restore/{bid}"
    if bundle:
        restore.append(f"git -C {q} fetch {shlex.quote(str(bundle))} '{prefix}/*:{restored}/*'   # first: load the "
                       f"saved commits (delete {restored} when done)")
        if head:
            restore.append(f"git -C {q} reset --hard {restored}/HEAD   # only to undo a reset or history rewrite")
        if stash:
            restore.append(f"git -C {q} stash apply {restored}/worktree   # uncommitted changes to tracked files")
        restore.append(f"git -C {q} branch <name> {restored}/heads/<name>   # a deleted or moved branch")
        if stashes:
            restore.append(f"git -C {q} stash store -m restored {restored}/stash/<n>   # a dropped stash entry")
    else:
        restore.append(f"git -C {q} branch <branch> <sha>   # put a branch back from refs.txt (every tip listed "
                       "there is already on a remote-tracking branch or in the reflog)")
    listing = ["ls-files", "-z", "-o", "--exclude-standard"]
    names = [n for n in _git(repo, *listing).split("\0") if n]
    if include_ignored:
        names += [n for n in _git(repo, "ls-files", "-z", "-o", "-i", "--exclude-standard").split("\0") if n]
    files, too_big = _collect([os.path.join(repo, n) for n in names])
    note = None
    if too_big and files_required:
        raise RuntimeError(f"the untracked files it deletes hold {too_big}")
    if too_big:
        note = f"untracked files were not backed up: they hold {too_big}"
    elif files:
        _tar(path, files)
        restore.append(f"tar -xzf {shlex.quote(str(path / 'files.tar.gz'))} -C /   # untracked files")
    if bundle:
        restore.append("# the bundle holds only commits no remote-tracking branch had; it restores while those "
                       "remote-tracking commits are still in the repository")
    manifest = {"reason": reason, "kind": "git", "repo": repo, "branch": branch, "head": head,
                "worktree": stash or None, "refs": kept, "bundle": str(bundle) if bundle else None,
                "untracked_files": len(files), "push": not write_refs, "restore": restore}
    if note:
        manifest["incomplete"] = note
    return _finish(bid, path, manifest)


def _remove_dir(path: Path) -> None:
    for p in sorted(path.rglob("*"), reverse=True):
        p.unlink() if p.is_file() or p.is_symlink() else p.rmdir()
    path.rmdir()


def backup_git(cwd: str, reason: str, include_ignored: bool = False, write_refs: bool = True,
               files_required: bool = False) -> dict:
    """Back up uncommitted work and every branch tip of the repository at `cwd`. With write_refs False (before a
    push: `--mirror` would publish refs) the tips are only listed in refs.txt; they stay in the local reflogs.
    files_required (git clean): raise when the untracked files are over the limits. A failure leaves no directory."""
    repo = _git(cwd, "rev-parse", "--show-toplevel").strip()
    bid, path = _new_dir(reason)
    try:
        return _backup_git(repo, bid, path, reason, include_ignored, write_refs, files_required)
    except BaseException:
        if path.exists():
            _remove_dir(path)
        raise


def _bundle(repo: str, path: Path, prefix: str, updates: list[tuple[str, str]]) -> Path | None:
    """Commits the backup keeps (branch tips, the stash commit of uncommitted work) written to repo.bundle in the
    backup directory, holding only what no remote-tracking branch already has. The refs exist only while the bundle
    is written, so nothing stays under refs/ for a later `push --mirror` to publish. None when every commit is
    already on a remote-tracking branch (refs.txt then names them)."""
    run = lambda *a, **k: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True,
                                         timeout=time_left(), **k)
    out = run("update-ref", "--stdin", input="".join(f"update {ref} {sha}\n" for ref, sha in updates))
    if out.returncode != 0:
        raise RuntimeError(f"git update-ref failed: {out.stderr.strip()[:200]}")
    try:
        dest = path / "repo.bundle"
        out = run("bundle", "create", "-q", str(dest), f"--glob={prefix}", "--not", "--remotes")
        if out.returncode != 0:
            if "empty bundle" in out.stderr:
                return None
            raise RuntimeError(f"git bundle failed: {out.stderr.strip()[:200]}")
        os.chmod(dest, 0o600)
        return dest
    finally:
        subprocess.run(["git", "-C", repo, "update-ref", "--stdin"], capture_output=True, text=True, timeout=10,
                       input="".join(f"delete {ref}\n" for ref, _ in updates))


def _prune() -> None:
    root = backups_dir()
    try:
        dirs = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.name, reverse=True)
    except OSError:
        return
    seen: dict[str, int] = {}
    for old in dirs:
        try:
            manifest = json.loads((old / "manifest.json").read_text())
        except (OSError, ValueError):
            manifest = {}
        kind = manifest.get("kind", "")
        seen[kind] = seen.get(kind, 0) + 1
        if seen[kind] <= KEEP.get(kind, KEEP_DEFAULT):
            continue
        repo = manifest.get("repo")
        if repo and os.path.isdir(repo):
            refs = _git(repo, "for-each-ref", "--format=%(refname)", f"{REF_ROOT}/{old.name}", check=False).split()
            if refs:
                subprocess.run(["git", "-C", repo, "update-ref", "--stdin"], input="".join(f"delete {r}\n" for r in refs),
                               capture_output=True, text=True, timeout=time_left())
        for p in sorted(old.rglob("*"), reverse=True):
            p.unlink() if p.is_file() or p.is_symlink() else p.rmdir()
        old.rmdir()


def _computed(words: list[str]) -> None:
    bad = next((w for w in words if "$" in w or "`" in w), None)
    if bad:
        raise RuntimeError(f"{bad} comes from a variable or command output, so what it names cannot be exported first")


def _save_output(argv: list[str], cwd: str, reason: str, kind: str, filename: str, absent: str,
                 env: dict | None = None) -> dict:
    """Run a read-only export command and keep its output (mode 0600, never printed). `absent` is a regex every
    error line must match, with nothing on stdout, for the backup to report that nothing exists yet (a new object or
    release). Output with an error (some objects missing) is kept and marked incomplete."""
    try:
        out = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=time_left(),
                             env={**os.environ, **env} if env else None)
    except FileNotFoundError:
        raise RuntimeError(f"{argv[0]} is not installed")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{argv[0]} did not answer within the hook's time limit")
    lines = [ln.strip() for ln in out.stderr.decode(errors="replace").splitlines() if ln.strip()]
    incomplete = None
    if out.returncode != 0:
        if not out.stdout.strip():
            if absent and lines and all(re.search(absent, ln) for ln in lines):
                return {"kind": kind, "path": "", "nothing": True, "reason": reason}
            raise RuntimeError(f"{' '.join(argv[:3])} failed: {lines[-1][:160] if lines else out.returncode}")
        incomplete = f"the export also reported: {lines[-1][:160] if lines else 'exit ' + str(out.returncode)}"
    bid, path = _new_dir(reason)
    fd = os.open(path / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(out.stdout)
    manifest = {"reason": reason, "kind": kind, "cwd": cwd, "export": argv, "file": filename,
                "env": sorted(env or {}), "restore": [f"review {path / filename}, then re-create what is needed from it"]}
    if incomplete:
        manifest["incomplete"] = incomplete
    return _finish(bid, path, manifest)


KUBECTL_GLOBAL = {"--context", "--kubeconfig", "-n", "--namespace", "--cluster", "--user", "-s", "--server"}
KUBECTL_FILE = {"-f", "--filename", "-k", "--kustomize"}


def backup_kubectl(args: list[str], cwd: str, env: dict | None = None) -> dict:
    """`kubectl get ... -o yaml` of what a kubectl mutation names, before it runs, with the environment the command
    itself sets (KUBECONFIG)."""
    glob_flags, files, selector, ops, i = [], [], [], [], 0
    while i < len(args):
        a = args[i]
        flag, _, val = a.partition("=")
        if flag in KUBECTL_GLOBAL | KUBECTL_FILE | {"-l", "--selector"}:
            value = val if _ else (args[i + 1] if i + 1 < len(args) else "")
            i += 1 if _ else 2
            if flag in KUBECTL_FILE:
                files += [flag, value]
            elif flag in ("-l", "--selector"):
                selector += ["-l", value]
            else:
                glob_flags += [flag, value]
            continue
        if a in ("-A", "--all-namespaces"):
            glob_flags.append(a)
        elif not a.startswith("-"):
            ops.append(a)
        i += 1
    verb = ops[0] if ops else ""
    rest = ops[1:]
    if verb in ("rollout", "set") and rest:
        rest = rest[1:]  # the sub-verb: `rollout restart`, `set image`
    rest = [w for w in rest if "=" not in w and not w.endswith("-")]  # label/annotate values, image=…
    if files:
        target = files
    elif rest:
        target = rest + selector
    elif selector:
        raise RuntimeError("a selector without a resource type cannot be exported")
    else:
        raise RuntimeError("no resource named")
    _computed(glob_flags + target)
    return _save_output(["kubectl", *glob_flags, "get", *target, "-o", "yaml"], cwd, f"kubectl {verb}", "kubectl",
                        "objects.yaml", r"^Error from server \(NotFound\):", env)


def backup_helm(args: list[str], cwd: str, env: dict | None = None) -> dict:
    """`helm get all` of the release a helm upgrade/uninstall/rollback names."""
    flags, ops, i = [], [], 0
    while i < len(args):
        a = args[i]
        flag, eq, val = a.partition("=")
        if flag in ("-n", "--namespace", "--kube-context", "--kubeconfig"):
            flags += [flag, val if eq else (args[i + 1] if i + 1 < len(args) else "")]
            i += 1 if eq else 2
            continue
        if not a.startswith("-"):
            ops.append(a)
        i += 1
    if len(ops) < 2:
        raise RuntimeError("no release named")
    if ops[0] in ("uninstall", "delete", "del", "un") and len(ops) > 2:
        raise RuntimeError("several releases are named; uninstall them one at a time to back each up")
    _computed([ops[1], *flags])
    return _save_output(["helm", "get", "all", ops[1], *flags], cwd, f"helm {ops[0]} {ops[1]}", "helm",
                        "release.yaml", r"^Error: release: not found$", env)


def backup_terraform(args: list[str], cwd: str, env: dict | None = None, binary: str = "terraform") -> dict:
    """`terraform state pull` before a state-changing terraform command (the copy may hold secrets: mode 0600)."""
    chdir = [a for a in args if a.startswith("-chdir=")]
    _computed(chdir)
    words = [a for a in args if not a.startswith("-")]
    sub = words[0] if words else ""
    if words[:2] == ["workspace", "delete"] and len(words) > 2:
        _computed(words[2:3])
        env = {**(env or {}), "TF_WORKSPACE": words[2]}  # the state of the workspace being deleted
    return _save_output([binary, *chdir[:1], "state", "pull"], cwd, f"{binary} {sub}", "terraform",
                        "terraform.tfstate", "", env)


def describe(manifest: dict) -> str:
    """One line for a permission prompt."""
    if manifest.get("nothing"):
        return f"nothing existed yet to back up ({manifest['reason']})"
    if manifest.get("kind") in ("kubectl", "helm", "terraform"):
        return (f"configuration exported first: {manifest['path']} (see RESTORE.txt there)"
                + (f"; INCOMPLETE — {manifest['incomplete']}" if manifest.get("incomplete") else "")
                + "; data in deleted volumes, databases or cloud resources is NOT backed up")
    if manifest.get("push"):
        return (f"local branch tips listed first: {manifest['path']}; commits that exist only on the remote are NOT "
                "backed up (fetch first if they matter)")
    text = f"backup saved first: {manifest['path']} (restore: see RESTORE.txt there)"
    if manifest.get("incomplete"):
        text += f"; INCOMPLETE — {manifest['incomplete']}"
    return text


def main(argv: list[str]) -> int:
    root = backups_dir()
    if argv[:1] == ["list"]:
        for d in sorted((d for d in root.glob("*") if d.is_dir()), key=lambda d: d.name, reverse=True):
            try:
                m = json.loads((d / "manifest.json").read_text())
            except (OSError, ValueError):
                continue
            print(f"{d.name}  {m.get('kind')}  {m.get('repo') or ', '.join(m.get('paths', []))[:80]}")
        return 0
    if argv[:1] == ["show"] and len(argv) == 2 and "/" not in argv[1] and argv[1] not in (".", ".."):
        m = root / argv[1] / "manifest.json"
        if not m.is_file():
            print(f"no backup {argv[1]}", file=sys.stderr)
            return 1
        print(m.read_text())
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
