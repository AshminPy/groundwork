#!/usr/bin/env python3
"""`groundwork task guard`: a destructive local command cannot exceed the targets the owner approved. Library for
groundwork_tasks.py (the CLI) and groundwork_task_gate.py (the hook).

  guard prepare KEY -- CMD   resolves the exact targets, records their state, makes and checks a backup of anything
                             that exists nowhere else, and stores a pending operation; nothing is deleted
  guard run KEY ID           the hook asks the owner; then the state is compared again and only the recorded command
                             runs, once

No documented hook runs between the owner's answer and the command, so the second comparison is part of the command
itself. Only the forms in FORMS are accepted, with literal targets. A required backup cannot be skipped.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import tarfile
import time
from pathlib import Path

FORMS = ("rm -r PATH…, git worktree remove PATH, git worktree prune, git branch -D NAME…, git reset --hard [REV], "
         "git clean -f [-d] [-x], git checkout . / git restore ., git stash drop [stash@{N}] / clear, "
         "git push REMOTE --delete BRANCH")
PROTECTED_BRANCHES = {"main", "master", "production", "prod", "release"}
# Folders a build recreates; ignored files under one of these are not work.
GENERATED = {"node_modules", "build", "dist", "target", ".venv", "venv", ".terraform", "__pycache__", ".pytest_cache",
             ".mypy_cache", ".ruff_cache", ".tox", ".gradle", ".next", ".cache", "coverage", ".DS_Store"}
MAX_FILES, MAX_BYTES = 200_000, 2 * 1024 ** 3
GIT_TIMEOUT = 120
ID_RE = re.compile(r"^[0-9a-f]{12}$")
LITERAL = re.compile(r"^(?!~)[^$`*?\[\]{}!\n]+$")
STASH_REF = re.compile(r"^stash@\{\d+\}$")
REF_NAME = re.compile(r"^[A-Za-z0-9][\w./-]*$")


class Refused(Exception):
    """Why the operation is not prepared or not run."""


# ------------------------------------------------------------------------------------------ recognizing a command


def form(argv: list[str]) -> tuple[str, str, list[str]] | None:
    """(kind, `git -C` directory or "", operands) when argv is exactly one of FORMS with literal targets, else None."""
    if not argv:
        return None
    if os.path.basename(argv[0]) == "rm":
        flags = [a for a in argv[1:] if a.startswith("-") and a != "--"]
        paths = [a for a in argv[1:] if not a.startswith("-")]
        if not paths or not all(LITERAL.match(p) for p in paths):
            return None
        if not all(re.match(r"^-[rRfv]+$", f) or f in ("--recursive", "--force") for f in flags):
            return None
        return ("rm", "", paths) if any(re.search(r"[rR]", f) and f != "--force" for f in flags) else None
    if os.path.basename(argv[0]) != "git":
        return None
    rest, where = argv[1:], ""
    if rest[:1] == ["-C"] and len(rest) > 2 and LITERAL.match(rest[1]):
        where, rest = rest[1], rest[2:]
    if not rest:
        return None
    sub, args = rest[0], rest[1:]
    flags = [a for a in args if a.startswith("-")]
    words = [a for a in args if not a.startswith("-")]
    literal = all(LITERAL.match(w) for w in words)
    if sub == "worktree" and words[:1] == ["remove"] and len(words) == 2 and not flags and literal:
        return "worktree-remove", where, words[1:]
    if sub == "worktree" and words == ["prune"] and set(flags) <= {"-v", "--verbose"}:
        return "worktree-prune", where, []
    if sub == "branch" and flags == ["-D"] and words and literal:
        return "branch", where, words
    if sub == "reset" and flags == ["--hard"] and len(words) <= 1 and literal:
        return "reset", where, words
    if sub == "clean" and flags and not words and all(re.match(r"^-[fdx]+$", f) or f == "--force" for f in flags) and any(
            "f" in f for f in flags):
        return "clean", where, flags
    if sub in ("checkout", "restore") and words == ["."] and set(flags) <= {"--"}:
        return "discard", where, []
    if sub == "stash" and not flags and (words in (["drop"], ["clear"]) or (
            words[:1] == ["drop"] and len(words) == 2 and STASH_REF.match(words[1]))):
        return "stash", where, words
    if sub == "push" and literal:
        if set(flags) in ({"--delete"}, {"-d"}) and len(words) >= 2 and all(REF_NAME.match(w) for w in words):
            return "remote-branch", where, words
        if not flags and len(words) >= 2 and REF_NAME.match(words[0]) and all(
                w.startswith(":") and REF_NAME.match(w[1:]) for w in words[1:]):
            return "remote-branch", where, [words[0]] + [w[1:] for w in words[1:]]
    return None


# ------------------------------------------------------------------------------------------ state and what is at risk


def _git(where: str, *args: str, ok: tuple = (0,), timeout: float = GIT_TIMEOUT) -> str:
    try:
        r = subprocess.run(["git", "-C", where, "-c", "core.quotePath=false", *args], capture_output=True, text=True,
                           errors="surrogateescape", timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError) as exc:
        raise Refused(f"git {args[0]} could not be run ({type(exc).__name__})") from None
    if r.returncode not in ok:
        raise Refused(f"git {args[0]} failed: {' '.join(r.stderr.split())[:200]}")
    return r.stdout


def _top(where: str) -> str | None:
    with contextlib.suppress(Refused):
        return _git(where, "rev-parse", "--show-toplevel").rstrip("\n")
    return None


def _generated(path: str) -> bool:
    return any(part in GENERATED for part in path.split("/"))


def _walk(top: str) -> list[str]:
    """Every file, link and other non-folder at or under `top` (links are not followed)."""
    if os.path.islink(top) or not os.path.isdir(top):
        return [top]

    def unreadable(exc):
        raise Refused(f"{exc.filename} cannot be read")
    out = []
    for folder, dirs, files in os.walk(top, onerror=unreadable):
        out += [os.path.join(folder, f) for f in files]
        out += [os.path.join(folder, d) for d in dirs if os.path.islink(os.path.join(folder, d))]
        if len(out) > MAX_FILES:
            raise Refused(f"{top} holds more than {MAX_FILES} files")
    return sorted(out)


def _stamp(paths) -> list:
    """What identifies the current state of each path, without reading its content."""
    out = []
    for p in paths:
        st = os.lstat(p)
        out.append([p, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino])
    return out


def _folders(top: str) -> list[str]:
    return sorted(os.path.join(f, d) for f, dirs, _ in os.walk(top) for d in dirs) if os.path.isdir(top) else []


def _unsaved(top: str, paths: list[str] | None = None) -> list[str]:
    """Files Git does not hold at its latest commit: changed, staged, untracked, or ignored and not generated."""
    out = _git(top, "status", "--porcelain=v1", "-z", "--ignored", "--untracked-files=all", "--no-renames",
               *(["--", *paths] if paths else []))
    found = []
    for entry in filter(None, out.split("\0")):
        code, rel = entry[:2], entry[3:]
        full = os.path.join(top, rel)
        if code == "!!" and _generated(rel.rstrip("/")):
            continue
        if not os.path.lexists(full):
            continue  # already deleted in the work tree: Git's copy remains
        found += [f for f in _walk(full.rstrip("/")) if not (code == "!!" and _generated(os.path.relpath(f, top)))]
    return sorted(set(found))


def unsaved_in(path: str, timeout: float = 5) -> bool:
    """For the hook: whether a folder inside a repository holds files Git does not have. Unclear counts as yes."""
    if not os.path.lexists(path):
        return False
    top = _top(os.path.dirname(path))
    if not top:
        return False
    try:
        out = _git(top, "status", "--porcelain=v1", "-z", "--ignored", "--no-renames", "--", path, timeout=timeout)
    except Refused:
        return True
    return any(not (e[:2] == "!!" and _generated(e[3:].rstrip("/"))) for e in out.split("\0") if e)


def _only_here(where: str, oids: list[str], leaving: tuple = (), also: tuple = ()) -> list[str]:
    """The commits among `oids` that no branch or tag holds, not counting the branches in `leaving` and counting the
    commits in `also`."""
    keep = [*also, *(f"--exclude={name}" for name in leaving), "--branches", "--tags", "--remotes"]
    return [o for o in oids if _git(where, "rev-list", "--max-count=1", o, "--not", *keep).strip()]


class State:
    """What an operation would act on now. `digest` changes when any of it does."""

    def __init__(self, kind: str, command: list[str], cwd: str, where: str):
        self.kind, self.command, self.cwd, self.where = kind, command, cwd, where
        self.targets: list[str] = []   # shown to the owner
        self.identity: list = []       # compared before running
        self.files: list[str] = []     # backed up: files that exist nowhere else
        self.commits: list[str] = []   # backed up: commits that exist nowhere else
        self.patches: list[list[str]] = []  # backed up: output of git commands (staged content)
        self.external = False

    @property
    def digest(self) -> str:
        blob = json.dumps([self.kind, self.command, self.where, self.targets, self.identity, self.files, self.commits])
        return hashlib.sha256(blob.encode("utf-8", "surrogateescape")).hexdigest()


def state_of(argv: list[str], cwd: str) -> State:
    """The current state of a supported command, or Refused."""
    parsed = form(argv)
    if not parsed:
        raise Refused(f"only these forms are supported, with literal targets: {FORMS}. Run anything else as it is; "
                      "Groundwork then asks as usual")
    kind, chdir, operands = parsed
    cwd = os.path.realpath(cwd)
    where = os.path.realpath(os.path.join(cwd, chdir)) if chdir else cwd
    st = State(kind, argv, cwd, where)
    if kind == "rm":
        _rm(st, operands)
        return st
    top = _top(where)
    if not top:
        raise Refused(f"{where} is not in a Git repository")
    {"worktree-remove": _worktree_remove, "worktree-prune": _worktree_prune, "branch": _branch, "reset": _reset,
     "clean": _clean, "discard": _discard, "stash": _stash, "remote-branch": _remote_branch}[kind](st, top, operands)
    return st


def _rm(st: State, operands: list[str]) -> None:
    command = [st.command[0]] + [a for a in st.command[1:] if a.startswith("-") and a != "--"] + ["--"]
    home = os.path.realpath(os.path.expanduser("~"))
    config = os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    for word in operands:
        parent = os.path.realpath(os.path.join(st.cwd, os.path.dirname(word.rstrip("/")) or "."))
        name = os.path.basename(word.rstrip("/"))
        if name in ("", ".", ".."):
            raise Refused(f"{word} is not a plain target")
        path = os.path.join(parent, name)
        if not os.path.lexists(path):
            raise Refused(f"{path} does not exist")
        if any((base + "/").startswith(path.rstrip("/") + "/") for base in (home, st.cwd, config)):
            raise Refused(f"{path} is, or holds, the home, current or Claude Code settings folder")
        if os.path.islink(path) and word.endswith("/"):
            raise Refused(f"{word} is a link with a trailing slash, which deletes what it points at")
        files = _walk(path)
        st.targets.append(path)
        st.identity.append([_stamp([path]), _stamp(files), _folders(path)])
        command.append(path)
        inside = path if os.path.isdir(path) and not os.path.islink(path) else parent
        top = _top(parent)
        if path.endswith("/.git") or "/.git/" in path:
            st.files += files
        elif os.path.isdir(inside) and any(f.endswith("/.git") or "/.git/" in f for f in files):
            st.files += files  # it holds a repository of its own
        elif top:
            st.files += _unsaved(top, [os.path.relpath(path, top)])
        else:
            st.files += files
    st.command = command


def _in(top: str, path: str) -> bool:
    return path == top or path.startswith(top.rstrip("/") + "/")


def _worktree_remove(st: State, top: str, operands: list[str]) -> None:
    path = os.path.realpath(os.path.join(st.where, operands[0]))
    records = {}
    for block in _git(top, "worktree", "list", "--porcelain").strip().split("\n\n"):
        lines = block.split("\n")
        records[os.path.realpath(lines[0].removeprefix("worktree "))] = lines[1:]
    if path not in records or path == next(iter(records)):
        raise Refused(f"{path} is not a linked worktree of this repository")
    if not os.path.isdir(path):
        raise Refused(f"{path} no longer exists; its record is cleared by git worktree prune")
    if _in(path, st.cwd):
        raise Refused(f"the current folder is inside {path}")
    head = _git(path, "rev-parse", "HEAD").strip()
    files = _walk(path)
    st.targets = [path]
    st.identity = [records[path], head, _stamp(files)]
    st.files = _unsaved(path)
    if "detached" in records[path]:
        st.commits = _only_here(top, [head])


def _common(top: str) -> str:
    return os.path.realpath(_git(top, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))


def _worktree_prune(st: State, top: str, _operands: list[str]) -> None:
    r = subprocess.run(["git", "-C", top, "worktree", "prune", "-n", "-v"], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "LC_ALL": "C"})
    if r.returncode:
        raise Refused("git worktree prune -n failed")
    names = re.findall(r"^Removing worktrees/(.+?): ", r.stdout + r.stderr, re.MULTILINE)
    if not names:
        raise Refused("no worktree record would be cleared")
    admin = os.path.join(_common(top), "worktrees")
    for name in sorted(names):
        folder = os.path.join(admin, name)
        head = Path(folder, "HEAD").read_text(errors="replace").strip() if os.path.isfile(os.path.join(folder, "HEAD")) else ""
        st.targets.append(f"worktree record {name}" + (f" ({head.removeprefix('ref: refs/heads/')})" if head else ""))
        files = _walk(folder)
        st.identity.append([name, head, _stamp(files)])
        st.files += files  # its index and logs exist nowhere else
        if re.fullmatch(r"[0-9a-f]{40,64}", head):
            with contextlib.suppress(Refused):  # the commit itself may already be gone
                st.commits += _only_here(top, [head])


def _branch(st: State, top: str, operands: list[str]) -> None:
    refs = [f"refs/heads/{n}" for n in operands]
    for name, ref in zip(operands, refs):
        oid = _git(top, "rev-parse", "--verify", "--quiet", ref, ok=(0, 1)).strip()
        if not oid:
            raise Refused(f"there is no branch {name}")
        if name in PROTECTED_BRANCHES:
            raise Refused(f"{name} is a protected branch")
        st.targets.append(f"branch {name} at {oid[:12]}")
        st.identity.append([name, oid])
    st.commits = _only_here(top, [oid for _name, oid in st.identity], leaving=tuple(operands))


def _changes(top: str, scope: list[str]) -> list[str]:
    out = _git(top, "diff", "--name-only", "-z", "HEAD", "--", *scope) + _git(top, "diff", "--name-only", "-z", "--", *scope)
    return sorted({os.path.join(top, f) for f in out.split("\0") if f})


def _reset(st: State, top: str, operands: list[str]) -> None:
    head = _git(top, "rev-parse", "HEAD").strip()
    goal = _git(top, "rev-parse", "--verify", "--quiet", (operands[0] if operands else "HEAD") + "^{commit}", ok=(0, 1)).strip()
    if not goal:
        raise Refused(f"{operands[0]} is not a commit")
    branch = _git(top, "symbolic-ref", "--quiet", "HEAD", ok=(0, 1)).strip()
    changed = _changes(top, [])
    # files the other commit adds: an untracked file of that name is overwritten
    arriving = [os.path.join(top, f) for f in _git(top, "diff", "--name-only", "-z", "--diff-filter=A", head, goal).split("\0") if f]
    st.files = sorted({f for f in changed + arriving if os.path.lexists(f) and not os.path.isdir(f)})
    st.patches = [["diff", "--binary", "HEAD"], ["diff", "--binary", "--cached"]] if changed else []
    st.identity = [head, goal, branch, _stamp(st.files), [_git(top, *p) for p in st.patches]]
    st.targets = [f"{branch.removeprefix('refs/heads/') or 'HEAD'} from {head[:12]} to {goal[:12]}"] + \
        [f"changes in {os.path.relpath(f, top)}" for f in changed]
    if head != goal:
        st.commits = _only_here(top, [head], (branch.removeprefix("refs/heads/"),) if branch else (), (goal,))


def _clean(st: State, top: str, flags: list[str]) -> None:
    out = _git(st.where, "clean", "-n", *[f for f in flags if f not in ("-q",)])
    paths = []
    for line in out.splitlines():
        rel = line.removeprefix("Would remove ")
        if rel == line or rel.startswith('"'):
            raise Refused(f"git clean would do something Groundwork cannot list ({line[:80]})")
        paths.append(os.path.join(st.where, rel.rstrip("/")))
    if not paths:
        raise Refused("git clean would remove nothing")
    files = [f for p in paths for f in _walk(p)]
    st.targets, st.identity = paths, [_stamp(files)]
    st.files = _unsaved(top, [os.path.relpath(p, top) for p in paths])


def _discard(st: State, top: str, _operands: list[str]) -> None:
    scope = [os.path.relpath(st.where, top)]
    changed = _changes(top, scope)
    if not changed:
        raise Refused("there are no changes to discard")
    st.targets = changed
    st.files = [f for f in changed if os.path.lexists(f) and not os.path.isdir(f)]
    st.patches = [["diff", "--binary", "HEAD"], ["diff", "--binary", "--cached"]]
    st.identity = [_stamp(st.files), [_git(top, *p) for p in st.patches]]


def _stash(st: State, top: str, operands: list[str]) -> None:
    entries = [line.split(" ", 1) for line in _git(top, "stash", "list", "--format=%H %gs").splitlines()]
    if operands[0] == "drop":
        n = int(operands[1][7:-1]) if len(operands) > 1 else 0
        chosen = entries[n:n + 1]
    else:
        chosen = entries
    if not chosen:
        raise Refused("there is no such stash")
    st.targets = [f"stash {oid[:12]} {title}" for oid, title in chosen]
    st.identity = entries  # positions too: dropping another entry renumbers them
    st.commits = [oid for oid, _title in chosen]


def _remote_branch(st: State, top: str, operands: list[str]) -> None:
    remote, names = operands[0], [n.removeprefix("refs/heads/") for n in operands[1:]]
    st.external = True
    head = re.search(r"^ref: refs/heads/(\S+)\tHEAD", _git(top, "ls-remote", "--symref", remote, "HEAD"), re.MULTILINE)
    for name in names:
        if name in PROTECTED_BRANCHES or (head and head.group(1) == name):
            raise Refused(f"{name} is a protected branch")
        oid = _git(top, "ls-remote", remote, f"refs/heads/{name}").split("\t")[0].strip()
        if not oid:
            raise Refused(f"{remote} has no branch {name}")
        with contextlib.suppress(Refused):
            _git(top, "cat-file", "-e", f"{oid}^{{commit}}")
            st.commits.append(oid)
        if oid not in st.commits:
            _git(top, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", remote, oid)
            st.commits.append(oid)
        st.targets.append(f"branch {name} on {remote} at {oid[:12]}")
        st.identity.append([name, oid])


# ------------------------------------------------------------------------------------------ backup


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def back_up(st: State, folder: Path, op_id: str) -> dict | None:
    """Copy what exists nowhere else into `folder` and read it back. None when there is nothing to copy. Refused when
    it cannot be made or does not match."""
    if not (st.files or st.commits or st.patches):
        return None
    try:
        total = sum(os.lstat(f).st_size for f in st.files)
        if total > MAX_BYTES:
            raise Refused(f"the files to back up are larger than {MAX_BYTES // 1024 ** 3} GB")
        folder.mkdir(parents=True, mode=0o700)
        saved: dict = {"files": len(st.files), "commits": len(st.commits), "bytes": total, "sha": {}}
        if st.files:
            _tar(st.files, folder / "files.tar")
        for n, args in enumerate(st.patches):
            text = _git(_top(st.where) or st.where, *args).encode("utf-8", "surrogateescape")
            (folder / f"changes-{n}.patch").write_bytes(text)
            if (folder / f"changes-{n}.patch").read_bytes() != text:
                raise Refused("the backup does not match")
        if st.commits:
            _bundle(st.where, st.commits, folder / "commits.bundle", op_id)
        for p in sorted(folder.iterdir()):
            p.chmod(0o600)
            saved["sha"][p.name] = _sha(str(p))
        (folder / "manifest.json").write_text(json.dumps({"command": st.command, "cwd": st.cwd, "targets": st.targets,
                                                          "commits": st.commits, **saved}, indent=1))
        return {"path": str(folder), **saved}
    except (OSError, tarfile.TarError, subprocess.SubprocessError, UnicodeError) as exc:
        raise Refused(f"the backup could not be made ({type(exc).__name__}: {str(exc)[:120]})") from None


def _tar(files: list[str], dest: Path) -> None:
    sums = {}
    with tarfile.open(dest, "x") as tar:
        for f in files:
            st = os.lstat(f)
            if not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
                continue  # a socket or pipe has no content
            tar.add(f, arcname=f.lstrip("/"), recursive=False)
            sums[f.lstrip("/")] = os.readlink(f) if stat.S_ISLNK(st.st_mode) else _sha(f)
    with tarfile.open(dest) as tar:
        for member in tar.getmembers():
            if member.issym():
                got = member.linkname
            else:
                source = tar.extractfile(member)  # a hard link resolves to the file it repeats
                got = hashlib.sha256(source.read()).hexdigest() if source else None
            if sums.pop(member.name, None) != got:
                raise Refused(f"the backup of {member.name} does not match")
    if sums:
        raise Refused("the backup is incomplete")


def _bundle(where: str, oids: list[str], dest: Path, op_id: str) -> None:
    refs = {f"refs/groundwork/backup/{op_id}/{n}": oid for n, oid in enumerate(dict.fromkeys(oids))}
    try:
        for ref, oid in refs.items():
            _git(where, "update-ref", ref, oid)
        _git(where, "bundle", "create", str(dest), *refs, timeout=600)
        _git(where, "bundle", "verify", str(dest))
        heads = dict(reversed(line.split(" ", 1)) for line in _git(where, "bundle", "list-heads", str(dest)).splitlines())
        if heads != refs:
            raise Refused("the backup of the commits does not match")
    finally:
        for ref in refs:
            with contextlib.suppress(Refused):
                _git(where, "update-ref", "-d", ref)


# ------------------------------------------------------------------------------------------ pending operations


def pending_dir(tasks_root: Path) -> Path:
    return tasks_root / "_guard"


def load(tasks_root: Path, op_id: str) -> dict | None:
    if not ID_RE.match(op_id):
        return None
    try:
        rec = json.loads((pending_dir(tasks_root) / f"{op_id}.json").read_text())
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def _save(tasks_root: Path, rec: dict) -> None:
    folder = pending_dir(tasks_root)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{rec['id']}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(rec, indent=1))
    os.replace(tmp, folder / f"{rec['id']}.json")


def mark_asked(tasks_root: Path, op_id: str) -> None:
    rec = load(tasks_root, op_id)
    if rec:
        rec["asked"] = time.time()
        _save(tasks_root, rec)


def prepare(tasks_root: Path, config: Path, key: str, argv: list[str], cwd: str) -> dict:
    st = state_of(argv, cwd)
    op_id = secrets.token_hex(6)
    backup = back_up(st, config / "groundwork" / "backups" / key / op_id, op_id)
    if state_of(argv, cwd).digest != st.digest:
        raise Refused("the targets changed while they were being prepared")
    rec = {"id": op_id, "key": key, "argv": argv, "command": st.command, "cwd": st.cwd, "kind": st.kind,
           "where": st.where, "targets": st.targets, "digest": st.digest, "backup": backup, "external": st.external,
           "created": time.time(), "asked": None, "used": None}
    _save(tasks_root, rec)
    return rec


def run(tasks_root: Path, key: str, op_id: str, inside_claude: bool) -> int:
    """Run a prepared operation once, if nothing changed since. Returns the command's own exit status."""
    rec = load(tasks_root, op_id)
    if not rec or rec.get("key") != key:
        raise Refused(f"there is no prepared operation {op_id} for {key}")
    if rec.get("used"):
        raise Refused(f"{op_id} was already used; prepare the operation again")
    if inside_claude and not rec.get("asked"):
        raise Refused("the owner was not asked about this operation; run `guard run` as a plain command")
    lock = pending_dir(tasks_root) / f"{op_id}.lock"
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        raise Refused(f"{op_id} was already used; prepare the operation again") from None
    rec["used"] = time.time()
    _save(tasks_root, rec)
    if state_of(rec["argv"], rec["cwd"]).digest != rec["digest"]:
        raise Refused("the targets are not what the owner saw: something changed, appeared or vanished since. Nothing "
                      "was run; prepare the operation again")
    backup = rec.get("backup")
    if backup:
        for name, want in backup["sha"].items():
            path = os.path.join(backup["path"], name)
            if not os.path.isfile(path) or _sha(path) != want:
                raise Refused(f"the backup {path} is missing or changed. Nothing was run; prepare the operation again")
    return subprocess.run(rec["command"], cwd=rec["cwd"]).returncode


def shown(rec: dict) -> dict:
    """The prompt's facts for a prepared operation."""
    names = [t.removeprefix(rec["where"].rstrip("/") + "/") for t in rec["targets"]]
    backup = rec.get("backup")
    return {"action": " ".join(rec["argv"]), "where": rec["where"],
            "changes": f"{len(names)} target(s): " + ", ".join(names[:3]) + ("…" if len(names) > 3 else ""),
            "undo": f"backup at {backup['path']}" if backup else
            ("NO BACKUP NEEDED: nothing here exists only here" if not rec.get("external") else "NO BACKUP, cannot be undone"),
            "rule": "a destructive command needs your OK"}
