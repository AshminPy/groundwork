#!/usr/bin/env python3
"""Groundwork core-layer decisions (openspec/changes/gw-2-8-core-layer-on-2-6/).

Library for groundwork_task_gate.py. Not registered as a hook. It decides; the gate emits. A check returns None or a
(decision, reason) pair, decision being "deny", "ask" or "log".

  - the session's active Task (the open task most recently bound to the session, in any repository);
  - file tools (Edit/Write/MultiEdit/NotebookEdit) wait for a valid Contract; exempt paths; git's own data asks;
  - Bash is never judged by its text (docs/adr/0002): while the Contract is incomplete, the Task repository's state is
    recorded before and after each Bash call, and a change is an Out-of-contract change the next reply must report
    (docs/adr/0003);
  - reviewers: a review subagent (subagent_type / agent_type matches review) writes no files, is launched only after
    the plan checks pass, and a review during which the repository changed does not count;
  - task CLI cancel asks every time; wrapped cancel/complete is denied;
  - risk raised after a call (also a failed one); plan checks recorded from executed commands.

Each piece has its own off switch, read only in the hook process (groundwork_tasks.piece_on): GROUNDWORK_CONTRACT,
GROUNDWORK_REVIEW, GROUNDWORK_RISK. A switched-off piece logs what it would have done to
$CLAUDE_CONFIG_DIR/groundwork/core-layer.log.

The shell parser lives in the gate; functions that read a command take `sh`, the gate module, and use only
split_segments, substitutions, checked_segments, unwrap_run, SHELLS, MAX_DEPTH, _shell_invocation, _xargs_command,
_task_cli, under, _fold, FILE_TOOLS, COMMAND_TOOLS from it. Standard library only.
"""
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_tasks as gt  # noqa: E402

REVIEW_RE = re.compile(r"(?<![a-zA-Z])review", re.I)
TASK_CLI_GUARDED = {"cancel", "complete", "archive"}
EXIT_CODE_RE = re.compile(r"\b[Ee]xit (?:code|status)[ :]+(\d{1,3})\b")
TEMP_DIRS = ("/tmp/", "/private/tmp/", "/var/tmp/", "/var/folders/", "/private/var/folders/")
CLAUDE_WRITABLE_STATE = ("investigations", "briefs", "contracts")
MAX_WATCH = 50


# ---------------------------------------------------------------------------------------------- log


def log(event: str, detail: str, command: str = "") -> None:
    """One JSON line per switched-off decision or recorded change, so nothing the core layer saw is hidden."""
    try:
        path = gt.claude_dir() / "groundwork" / "core-layer.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "detail": detail[:300],
                "command": " ".join(redact(command).split())[:200]}
        with open(path, "a") as fh:
            fh.write(json.dumps(line) + "\n")
        os.chmod(path, 0o600)
    except OSError:
        pass


def redact(text: str) -> str:
    """Token-like strings removed before a command is logged (inline rules: nothing is loaded from a writable path)."""
    text = re.sub(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", "<redacted>", text or "",
                  flags=re.S)
    text = re.sub(r"(?i)\b(bearer|basic|token)(\s+)[A-Za-z0-9._~+/=-]{8,}", r"\1\2<redacted>", text)
    text = re.sub(r"(?i)(--(?:password|passwd|with-token|token|secret|client-secret)(?:=|\s+))(\S+)",
                  r"\1<redacted>", text)
    text = re.sub(r"(--from-literal(?:=|\s+)[^=\s]+=)(\S+)", r"\1<redacted>", text)
    text = re.sub(r"((?:^|\s)-u\s*['\"]?[^:\s'\"]+:)([^\s'\"]+)", r"\1<redacted>", text)
    text = re.sub(r"((?:^|\s)-p)(?:\s+|(?=\S))(?!-)(\S+)", r"\1 <redacted>", text)  # -p <v> and -p<v>
    text = re.sub(r"(?i)((?:^|\s)-(?:k|pass|passin|passout)\s+)(\S+)", r"\1<redacted>", text)  # openssl
    text = re.sub(r"(?i)(\bconfigure\s+set\s+\S*(?:secret|key|token|password)\S*\s+)(\S+)", r"\1<redacted>", text)
    text = re.sub(r"(\bhtpasswd\b(?:\s+-\S+)*\s+-\S*b\S*\s+\S+\s+\S+\s+)(\S+)", r"\1<redacted>", text)
    text = re.sub(r"(?i)(_authToken\s*=\s*)(\S+)", r"\1<redacted>", text)
    text = re.sub(r"\b(?:hvs|hvb|hvr)\.[A-Za-z0-9_-]{20,}|\bs\.[A-Za-z0-9]{24}\b", "<redacted>", text)
    text = re.sub(r"(?i)\b([A-Za-z0-9_.-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)[A-Za-z0-9_.-]*"
                  r"\s*[:=]\s*)\S{3,}", r"\1<redacted>", text)
    text = re.sub(r"(?i)\b([a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+@", r"\1<redacted>@", text)
    return re.sub(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}\b|"
                  r"\bsk-[A-Za-z0-9_-]{20,}\b|\bxox[abposr]-[A-Za-z0-9-]{10,}\b|\bglpat-[A-Za-z0-9_-]{20,}\b|"
                  r"\bAIza[0-9A-Za-z_-]{35}\b|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
                  "<redacted>", text)


def command_shape(cmd: str) -> str:
    """A command with no argument values, for the task ledger and for what Claude is told: each program, its
    subcommands (up to two plain words right after it) and its flags; every other argument and every flag value is
    replaced by <redacted>. A secret in any position therefore never reaches the ledger."""
    shapes = []
    for seg in re.split(r"(&&|\|\||;|\|)", cmd or ""):
        if seg in ("&&", "||", ";", "|"):
            shapes.append(seg)
            continue
        try:
            argv = shlex.split(seg)
        except ValueError:
            argv = seg.split()
        while argv and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
            argv = argv[1:]
        if not argv:
            continue
        out, subs = [os.path.basename(argv[0])], 0
        for a in argv[1:]:
            if a.startswith("-"):
                flag = a.split("=", 1)[0]
                if "=" in a or (len(a) > 2 and not a.startswith("--")):
                    flag = (flag if "=" in a else a[:2]) + "<redacted>"
                out.append(flag)
            elif subs < 2 and re.match(r"^[a-z][a-z0-9-]{0,30}$", a) and len(out) == 1 + subs:
                out.append(a)
                subs += 1
            else:
                out.append("<redacted>")
        shapes.append(" ".join(out))
    return " ".join(shapes)


# ---------------------------------------------------------------------------------------------- paths


def under_any(sh, path: str, roots) -> bool:
    return any(sh.under(path, Path(str(r).rstrip("/") or "/")) for r in roots)


def git_admin_path(path: str) -> bool:
    """Inside git's own data: any `.git` directory or `.git` file (a worktree's pointer), a worktree's or submodule's
    git dir wherever it lives, or a bare repository. A hook or config written there runs code later."""
    real = os.path.realpath(path)
    if ".git" in [p.casefold() for p in Path(real).parts]:
        return True
    d = Path(real)
    while not d.is_dir():
        if d == d.parent:
            return False
        d = d.parent
    dirs = gt.git(d, "rev-parse", "--path-format=absolute", "--absolute-git-dir", "--git-common-dir") or ""
    for g in [x.strip() for x in dirs.splitlines() if x.strip()]:
        g = os.path.realpath(g)
        if real == g or real.startswith(g.rstrip(os.sep) + os.sep):
            return True
    return False


def is_scratch(sh, path: str, data: dict) -> bool:
    """The session's scratchpad, or a temporary directory, when outside any git work tree, outside the config dir and
    outside git's own data."""
    if gt.repo_root(path) is not None or in_any_worktree(path) or sh.under(path, gt.claude_dir()) or \
            git_admin_path(path):
        return False
    if data.get("scratchpad_dir") and under_any(sh, path, [str(data["scratchpad_dir"])]):
        return True
    return under_any(sh, path, TEMP_DIRS)


def obsidian_vault(path: str) -> bool:
    """Inside an Obsidian vault (a `.obsidian` folder in an ancestor) that is not inside a git work tree."""
    p = Path(os.path.realpath(path))
    for d in [p] + list(p.parents):
        if (d / ".obsidian").is_dir():
            return gt.repo_root(path) is None and not in_any_worktree(path)
    return False


def in_change_dir(path: str, root: str, change: Path) -> bool:
    """`path`, as written, is inside the Task's OpenSpec change folder, no component from the repository root to it
    is a symbolic link (a link would let the folder stand for any other part of the repository), and an existing
    target has no other hard link."""
    p, real_root = Path(os.path.abspath(path)), os.path.realpath(root)
    # the ancestor of the path, as written, that is the repository root (only the root itself is resolved)
    r = next((a for a in p.parents if os.path.realpath(a) == real_root), None)
    try:
        c_rel = Path(os.path.abspath(str(change))).relative_to(Path(os.path.abspath(root)))
    except ValueError:
        try:
            c_rel = Path(os.path.abspath(str(change))).relative_to(Path(real_root))
        except ValueError:
            return False
    if r is None:
        return False
    try:
        rel = p.relative_to(r / c_rel)
    except ValueError:
        return False
    cur = r
    for part in list(c_rel.parts) + list(rel.parts):
        cur = cur / part
        if os.path.islink(cur):
            return False
    try:
        st = os.lstat(p)
        if not os.path.isdir(p) and st.st_nlink != 1:
            return False
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def in_any_worktree(path: str) -> bool:
    """A `.git` entry (directory or file, valid or not) in the path or any parent: the path may belong to a work tree
    even when git cannot open it, so an exemption decided by "git found no repository" never applies."""
    p = Path(os.path.realpath(path))
    return any(os.path.lexists(d / ".git") for d in [p] + list(p.parents))


def claude_notes(sh, path: str) -> bool:
    """Claude Code's own notes: auto-memory (<config>/projects/<project>/memory/) and plan-mode plans (<config>/plans/)."""
    cdir = gt.claude_dir()
    if sh.under(path, cdir / "plans"):
        return True
    if not sh.under(path, cdir / "projects"):
        return False
    rel = sh._fold(path)[len(sh._fold(str(cdir / "projects"))):].strip(os.sep).split(os.sep)
    return len(rel) >= 2 and rel[1] == "memory"


def contract_exempt_path(sh, path: str, data: dict, root: str | None, task: dict | None) -> bool:
    """Writes that never change the product: the contract and Claude's own notes (briefs, investigations, auto-memory,
    plan-mode plans), the scratchpad and temporary folders outside a repository, Obsidian vaults outside a repository,
    and the task's own OpenSpec plan. git's own data is never exempt."""
    if git_admin_path(path):
        return False
    if root and sh.under(path, Path(root)):
        # Inside the active Task's repository only the Task's own OpenSpec plan (a name Groundwork made and checks)
        # is exempt; nothing a planted `.git` or `.obsidian` makes look like scratch or a vault.
        return bool(task and task.get("change")) and in_change_dir(path, root, gt.change_dir(root, task))
    state = gt.claude_dir() / "groundwork"
    roots = [str(state / d) for d in CLAUDE_WRITABLE_STATE]
    return is_scratch(sh, path, data) or under_any(sh, path, roots) or claude_notes(sh, path) or obsidian_vault(path)


def doc_file(path: str) -> bool:
    """Documentation by the fingerprint's rule (Markdown and images under docs/, README.md files, CHANGELOG.md)."""
    root = gt.repo_root(path)
    if not root:
        return False
    try:
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root)).replace(os.sep, "/")
    except ValueError:
        return False
    return not rel.startswith("../") and gt._docs_only(rel)


# ---------------------------------------------------------------------------------------------- state


_WORKER_LOGGED: list = []  # one log line per hook process


def active(data: dict) -> tuple[str, dict] | None:
    """(repository root, task) of the session's active Task, wherever the call runs from; None for a Request-only
    session or a worker session."""
    session = str(data.get("session_id") or "")
    if not session:
        return None
    if os.environ.get("GROUNDWORK_WORKER") == "1":
        if not _WORKER_LOGGED:
            _WORKER_LOGGED.append(1)
            log("core layer skipped (GROUNDWORK_WORKER=1)", f"session {session[:12]}: {data.get('tool_name') or ''}")
        return None
    tasks = gt.session_tasks(session)
    return tasks[0] if tasks else None


def reviewer(data: dict) -> str | None:
    """The agent_type of a reviewer subagent making this call (hook input common field), else None."""
    agent_type = str(data.get("agent_type") or "")
    return agent_type if REVIEW_RE.search(agent_type) else None


def new_content(tool: str, ti: dict) -> str:
    if tool == "Write":
        return str(ti.get("content") or "")
    if tool == "Edit":
        return str(ti.get("new_string") or "")
    if tool == "MultiEdit":
        return "\n".join(str(e.get("new_string") or "") for e in ti.get("edits") or [] if isinstance(e, dict))
    if tool == "NotebookEdit":
        return str(ti.get("new_source") or "")
    return ""


def _target(ti: dict, cwd: str) -> str:
    target = str(ti.get("file_path") or ti.get("notebook_path") or "")
    return (target if os.path.isabs(target) else os.path.join(cwd, target)) if target else ""


def contract_incomplete(root: str, task: dict) -> bool:
    return gt.has_contract(root, task) and bool(gt.contract_problems(root, task))


# ---------------------------------------------------------------------------------------------- PreToolUse decisions


def reviewer_decision(sh, data: dict, tool: str, ti: dict, cwd: str) -> tuple[str, str] | None:
    """A reviewer subagent writes no files except to the scratchpad. Its shell commands are not judged by their text;
    a review during which the repository changed does not count (review_finished)."""
    agent_type = reviewer(data)
    if agent_type is None or tool not in sh.FILE_TOOLS:
        return None
    path = _target(ti, cwd)
    if not path or not is_scratch(sh, path, data):
        return "deny", (f"Groundwork: this review subagent ({agent_type}) may not edit files: reviewers do not change "
                        "the working tree. Report the change you would make in the review instead (notes may go to "
                        "the scratchpad).")
    return None


def task_cli_uses(sh, cmd: str, depth: int = 0, wrapped: bool = False):
    """(subcommand, wrapped) for each task CLI call in `cmd`; wrapped when it runs inside `sh -c`, `eval`, `xargs`, a
    substitution, or with a computed argument. ("?", True) when the command cannot be parsed."""
    segs = sh.split_segments(cmd)
    if segs is None or depth > sh.MAX_DEPTH:
        yield "?", True
        return
    for body in sh.substitutions(cmd) or []:
        yield from task_cli_uses(sh, body, depth + 1, True)
    for _s, argv, _label in sh.checked_segments(segs, os.getcwd()):
        core = sh.unwrap_run(argv)
        if not core:
            continue
        name = os.path.basename(core[0])
        if sh._task_cli(core):
            args = core[2:]
            sub = next((a for a in args if not a.startswith("-")), "")
            yield sub, wrapped or any("$" in a or "`" in a for a in args)
        elif name in sh.SHELLS:
            kind, inner = sh._shell_invocation(core[1:])
            if kind == "c" and inner:
                yield from task_cli_uses(sh, inner, depth + 1, True)
        elif name == "eval":
            yield from task_cli_uses(sh, " ".join(core[1:]), depth + 1, True)
        elif name == "xargs" and sh._xargs_command(core[1:]):
            yield from task_cli_uses(sh, shlex.join(sh._xargs_command(core[1:])), depth + 1, True)


def task_cli_decision(sh, ti: dict) -> tuple[str, str] | None:
    """A plain `groundwork task cancel` asks the owner every time (cancelling lifts the contract gate); a cancel,
    complete or archive wrapped in a shell, eval, xargs, a substitution or computed arguments is denied."""
    cmd = ti.get("command")
    if not isinstance(cmd, str) or not re.search(r"groundwork|task", cmd):
        return None
    plain_cancel = False
    for sub, wrapped in task_cli_uses(sh, cmd):
        if wrapped and (sub in TASK_CLI_GUARDED or sub == "?" or not sub or "$" in sub):
            return "deny", ("Groundwork: a Groundwork task command is wrapped in a shell, eval, xargs, a substitution "
                            "or computed arguments, so what it does cannot be shown to the owner. Run it on its own, "
                            "written out.")
        plain_cancel = plain_cancel or sub == "cancel"
    if plain_cancel:
        return "ask", ("this cancels a tracked Groundwork task, which also lifts its task-contract gate. Only the owner "
                       "decides that, so this asks every time.")
    return None


def review_launch_decision(data: dict, tool: str, ti: dict) -> tuple[str, str] | None:
    """A reviewer subagent (subagent_type matches review) is launched only when the session's active task has a valid
    contract with at least one plan check, and every plan check passed on the current code."""
    if tool not in ("Agent", "Task") or not REVIEW_RE.search(str(ti.get("subagent_type") or "")):
        return None
    current = active(data)
    if not current or gt.gc is None:
        return None
    root, task = current
    if ti.get("run_in_background") and gt.piece_on("REVIEW"):
        return "deny", (f"Groundwork: a review of {task['key']} must run in the foreground: a background review "
                        "returns before it ends, so whether it changed the repository cannot be checked and its "
                        "result is not captured. Launch it again without run_in_background.")
    if not gt.has_contract(root, task):
        problems = []  # a task carried over from 2.6 (no contract file): the same rule as completion, none required
    else:
        problems = [f"task contract: {p}" for p in gt.contract_problems(root, task)]
        if not gt.plan_checks(root, task):
            problems.append("the contract plan has no step with a CHECK command, so nothing has been verified")
        problems += gt.plan_check_problems(root, task)
    problems += [f"unreported Out-of-contract change: {e.get('detail', '')}" for e in gt.unreported_out_of_contract(task)]
    if not problems:
        return None
    listed = "\n".join(f"  - {p}" for p in problems[:12])
    if not gt.piece_on("REVIEW"):
        return "log", f"review gate off (GROUNDWORK_REVIEW=off): {task['key']} contract or plan checks not ready"
    return "deny", (f"Groundwork: {task['key']} is not ready for review: its contract must validate and every plan "
                    f"check must pass on the current code, or a review would judge unverified work:\n{listed}")


def contract_decision(sh, data: dict, tool: str, ti: dict, cwd: str) -> tuple[str, str] | None:
    """File tools for the session's active Task wait for a valid Contract (exempt paths aside). A change that would
    raise the task's risk needs `Risk: high` in the contract first."""
    if tool not in sh.FILE_TOOLS:
        return None
    current = active(data)
    path = _target(ti, cwd)
    if not current or not path:
        return None
    root, task = current
    if contract_exempt_path(sh, path, data, root, task):
        return None
    if not gt.has_contract(root, task):
        return None  # a task carried over from 2.6 (no contract, not marked contract_required): as for completion
    reason = None if doc_file(path) or not gt.piece_on("RISK") else gt.retier_reason(new_content(tool, ti))
    problems = gt.contract_problems(root, task, "high" if reason else None)
    if not problems:
        gt.note_first_change(root, task["key"])
        return None
    if not gt.contract_gate_on():
        return "log", f"contract gate off (GROUNDWORK_CONTRACT=off): {task['key']} contract has {len(problems)} problem(s)"
    raised = (f" This change touches {reason}, which raises the task to MATERIAL with Risk: high; the contract must "
              "say `Risk: high` first.") if reason else ""
    listed = "\n".join(f"  - {p}" for p in problems[:12])
    more = f"\n  (+{len(problems) - 12} more)" if len(problems) > 12 else ""
    return "deny", (f"Groundwork: {task['key']} has no valid task contract yet, so this file change "
                    f"({tool} {os.path.basename(path)}) is not allowed.{raised} Fill the contract with the file tools "
                    f"at {gt.contract_path(root, task['key'])} (quoted requirements, answered questions, prior work, "
                    "verified inputs with evidence, and a plan whose steps each name the files they change, one CHECK "
                    f"command and an EXPECT result covering every requirement), then retry. Missing:\n{listed}{more}\n"
                    f"Check it: {gt.task_cli()} contract {task['key']}.")


def git_admin_decision(sh, tool: str, ti: dict, cwd: str) -> tuple[str, str] | None:
    """A file-tool write into git's own data asks the owner every time (the contract and reviewer checks before it
    already deny it in their states)."""
    if tool not in sh.FILE_TOOLS:
        return None
    path = _target(ti, cwd)
    if path and git_admin_path(path):
        return "ask", (f"this writes inside git's own data ({gt.clip(path, 120)}): a hook or configuration written there "
                       "runs code the next time git runs. Only the owner decides that, so this asks every time.")
    return None


def pre_tool(sh, data: dict, tool: str, ti: dict, cwd: str):
    """Every PreToolUse decision in order; the gate emits the first deny or ask, and a "log" lets the call go on."""
    for check in (lambda: reviewer_decision(sh, data, tool, ti, cwd),
                  lambda: task_cli_decision(sh, ti) if tool in sh.COMMAND_TOOLS else None,
                  lambda: review_launch_decision(data, tool, ti),
                  lambda: contract_decision(sh, data, tool, ti, cwd),
                  lambda: git_admin_decision(sh, tool, ti, cwd)):
        found = check()
        if found:
            yield found


# ---------------------------------------------------------------------------------------------- change detection


def _watch(root: str, key: str, field: str, call_id: str, state: str | None) -> None:
    def apply(t):
        w = dict(t.get(field) or {})
        if state is None:
            w.pop(call_id, None)
        else:
            w[call_id] = state
        t[field] = dict(list(w.items())[-MAX_WATCH:])
    gt.update_task(root, key, apply)


def records_signature(root: str, key: str, call_id: str, cwd: str = "") -> str:
    """What a shell command could change in Groundwork's own records to escape the checks: the task's state, tier,
    risk, OpenSpec change, bound sessions, plan-check and Out-of-contract records, this call's change watch, the
    contract, and Claude Code's settings (where GROUNDWORK_*=off would go)."""
    import hashlib
    t = gt.load_task(root, key) or {}
    ev = t.get("evidence") or {}
    sig = {"exists": bool(t), "state": t.get("state"), "tier": t.get("tier"), "risk": (t.get("risk") or {}).get("level"),
           "change": t.get("change"), "sessions": sorted(gt.task_sessions(t)) if t else [],
           "plan_checks": len(ev.get("plan_checks") or []), "ooc": len(t.get("out_of_contract") or []),
           "watch": call_id in (t.get("bash_watch") or {}), "required": bool(t.get("contract_required"))}
    files = [gt.contract_path(root, key), gt.claude_dir() / "settings.json", gt.claude_dir() / "settings.local.json"]
    # Project settings can set GROUNDWORK_*=off or hooks too: the session's project directory, the call's working
    # directory, the Task's repository and every folder above them (a session may be launched from a parent).
    dirs = set()
    for d in (root, cwd, os.environ.get("CLAUDE_PROJECT_DIR", "")):
        if d:
            p = Path(os.path.abspath(d))
            dirs |= {p, *p.parents}
    for d in sorted(dirs):
        files += [d / ".claude" / "settings.json", d / ".claude" / "settings.local.json"]
    for p in files:
        try:
            sig[str(p)] = hashlib.sha256(Path(p).read_bytes()).hexdigest()
        except OSError:
            sig[str(p)] = "-"
    return hashlib.sha256(json.dumps(sig, sort_keys=True).encode()).hexdigest()


def _sidecar_path(data: dict) -> Path:
    session = re.sub(r"[^A-Za-z0-9_-]", "_", str(data.get("session_id") or ""))[:64] or "none"
    return gt.claude_dir() / "groundwork" / "watch" / f"{session}.json"


def _sidecar(data: dict, call_id: str, entry: dict | None) -> dict | None:
    """Per-session record of each Bash call's before-state, kept outside the task ledger. With an entry: store it;
    without: remove and return the call's entry (None when it is missing or the file is unreadable)."""
    path = _sidecar_path(data)
    try:
        cur = json.loads(path.read_text()) if path.is_file() else {}
        if not isinstance(cur, dict):
            cur = {}
    except (OSError, ValueError):
        cur = {}
    found = cur.pop(call_id, None)
    if entry is not None:
        cur[call_id] = entry
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(list(cur.items())[-MAX_WATCH:])))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        pass
    return found if isinstance(found, dict) else None


def plain_task_cli(sh, cmd: str) -> bool:
    """The command is only Groundwork's task CLI (`groundwork task …` or python3 running the task CLI), every call
    written out and not wrapped in a shell, eval, xargs, a substitution or computed arguments."""
    segs = sh.split_segments(cmd)
    if not segs or sh.substitutions(cmd):
        return False
    for _s, argv, _label in sh.checked_segments(segs, os.getcwd()):
        core = sh.unwrap_run(argv)
        if core and core[0] == "cd" and len(core) == 2 and "$" not in core[1] and "`" not in core[1]:
            continue  # a literal `cd DIR &&` before the task CLI
        if not core or not sh._task_cli(core):
            return False
    uses = list(task_cli_uses(sh, cmd))
    return bool(uses) and not any(wrapped or sub in ("?", "") for sub, wrapped in uses)


def changed_summary(before: dict | None, after: dict | None) -> list[str]:
    """Paths whose status entry (status code, size, time) differs between two snapshots, new or gone: what the call
    changed, never files that were already changed and stayed the same."""
    if before is None or after is None:
        return []
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def records_after(sh, data: dict, entry: dict | None) -> list[str]:
    """After a Bash call in a tracked session: Groundwork's own records (ledger fields, the contract, settings) must not
    have changed during the call; a change is an Out-of-contract change. Hooks write those records only before and
    after a call, so a change in between came from the command (or a parallel call; see docs/CORE-LAYER.md).
    Groundwork's own task CLI, run plainly, is not a change."""
    call_id = str(data.get("tool_use_id") or "")
    if str(data.get("tool_name") or "") not in sh.COMMAND_TOOLS or not call_id:
        return []
    if entry is None:
        if active(data):
            log("before-snapshot missing", f"no record of the state before Bash call {call_id}",
                str((data.get("tool_input") or {}).get("command") or ""))
        return []
    root, key = str(entry.get("root") or ""), str(entry.get("key") or "")
    if not root or not gt.KEY_SAFE.match(key) or \
            records_signature(root, key, call_id, str(entry.get("cwd") or "")) == entry.get("records"):
        return []
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    if plain_task_cli(sh, cmd):
        return []
    detail = (f"Groundwork records changed by a shell command during {key}'s call (task ledger, contract or settings; "
              f"command: {gt.clip(redact(cmd), 120)})")
    if gt.load_task(root, key):
        gt.record_out_of_contract(root, key, detail)
    log("out-of-contract change", detail, cmd)
    return [f"Out-of-contract change: {detail}. Groundwork's records are changed only by Groundwork; tell the owner "
            "what the command changed and restore it."]


def watch_before(sh, data: dict, tool: str, ti: dict) -> None:
    """Before a Bash call while the active Task's Contract is incomplete, and before a review launch: record the Task
    repository's state, so the call's after-event can tell whether anything changed (docs/adr/0003)."""
    call_id = str(data.get("tool_use_id") or "")
    current = active(data)
    if not current or not call_id:
        return
    root, task = current
    if tool in sh.COMMAND_TOOLS:
        incomplete = contract_incomplete(root, task)
        state = gt.repo_status(root) if incomplete else None
        if state is not None:
            _watch(root, task["key"], "bash_watch", call_id, state)
        _sidecar(data, call_id, {"root": root, "key": task["key"], "state": state,
                                 "entries": gt.status_entries(root) if incomplete else None,
                                 "cwd": str(data.get("cwd") or ""),
                                 "records": records_signature(root, task["key"], call_id, str(data.get("cwd") or ""))})
    elif tool in ("Agent", "Task") and REVIEW_RE.search(str(ti.get("subagent_type") or "")):
        state = gt.repo_status(root)
        if state is not None:
            _watch(root, task["key"], "review_watch", call_id, state)
            _sidecar(data, "review:" + call_id, {"root": root, "key": task["key"], "entries": gt.status_entries(root)})


def bash_after(sh, data: dict, entry: dict | None = None) -> list[str]:
    """After a Bash call watched by watch_before: a changed repository is an Out-of-contract change. It is logged on
    the task and the next reply must report it (explain or undo). The before-state comes from the task's watch, or
    from the per-session record when a command removed the watch or unbound the task."""
    tool = str(data.get("tool_name") or "")
    call_id = str(data.get("tool_use_id") or "")
    if tool not in sh.COMMAND_TOOLS or not call_id:
        return []
    current = active(data)
    if entry and entry.get("state") and gt.KEY_SAFE.match(str(entry.get("key") or "")):
        root = str(entry["root"])
        task = gt.load_task(root, entry["key"]) or {"key": entry["key"]}
    elif current:
        root, task = current
    else:
        return []
    before = (task.get("bash_watch") or {}).get(call_id) or (entry or {}).get("state")
    if before is None:
        return []
    _watch(root, task["key"], "bash_watch", call_id, None)
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    after = gt.repo_status(root)
    if after is None:
        log("after-snapshot unreadable", f"{task['key']}: the repository state after Bash call {call_id} could not be "
            "read; nothing is recorded", cmd)
        return []
    if after == before:
        return []
    paths = changed_summary((entry or {}).get("entries"), gt.status_entries(root))
    what = (", ".join(paths[:8]) + (f" (+{len(paths) - 8} more)" if len(paths) > 8 else "")) if paths else \
        "the checked-out commit, index flags or ignore rules"
    detail = (f"the repository changed during a shell command while {task['key']}'s contract was incomplete: {what} "
              f"(command: {gt.clip(redact(cmd), 120)})")
    if not gt.contract_gate_on():
        log("out-of-contract change (GROUNDWORK_CONTRACT=off)", detail, cmd)
        return []
    gt.record_out_of_contract(root, task["key"], detail, paths)
    log("out-of-contract change", detail, cmd)
    return [f"Out-of-contract change: {detail}. Tell the owner what this command changed and why, and undo that "
            "change unless they confirm it; replies are blocked until one reports it (naming a changed path or the "
            "out-of-contract change), even if it is undone."]


def review_finished(sh, data: dict) -> tuple[bool, str]:
    """After a review subagent call: (counts, note). A review during which the Task repository changed does not count;
    the owner is told (docs/adr/0003). A review that was not watched counts as before."""
    call_id = str(data.get("tool_use_id") or "")
    current = active(data)
    if not current or not call_id:
        return True, ""
    root, task = current
    before = (task.get("review_watch") or {}).get(call_id)
    if before is None:
        return True, ""
    _watch(root, task["key"], "review_watch", call_id, None)
    snap = _sidecar(data, "review:" + call_id, None) or {}
    after = gt.repo_status(root)
    if after is None:
        log("after-snapshot unreadable", f"{task['key']}: the repository state after review {call_id} could not be "
            "read; the review is not discounted")
        return True, ""
    if after == before:
        return True, ""
    paths = changed_summary(snap.get("entries"), gt.status_entries(root))
    changed = ", ".join(paths[:8]) if paths else "the checked-out commit, index flags or ignore rules"
    detail = f"the repository changed while a review of {task['key']} ran ({changed}), so that review does not count"
    if not gt.piece_on("REVIEW"):
        log("review changed the repository (GROUNDWORK_REVIEW=off)", detail)
        return True, ""
    gt.record_out_of_contract(root, task["key"], detail, paths)
    gt.update_task(root, task["key"], lambda t: t.__setitem__(
        "discounted_reviews", (list(t.get("discounted_reviews") or []) + [call_id])[-MAX_WATCH:]))
    log("review discounted", detail)
    return False, (f"Review not counted: {detail}. Tell the owner, undo what the review changed, and run a fresh "
                   "review that changes nothing.")


# ---------------------------------------------------------------------------------------------- after the call


def retier_after(sh, data: dict) -> list[str]:
    """After a file-tool change ran, also when it failed part-way: new content that touches IAM, security groups,
    firewall or network resources raises the session's active task. Documentation files never raise it, and shell
    commands are never judged by their text (docs/adr/0002), so they never raise it."""
    tool = str(data.get("tool_name") or "")
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if str(data.get("hook_event_name") or "PostToolUse") not in ("PostToolUse", "PostToolUseFailure"):
        return []
    current = active(data)
    if not current:
        return []
    root, task = current
    if tool in sh.FILE_TOOLS:
        path = _target(ti, data.get("cwd") or os.getcwd())
        if not path or doc_file(path) or contract_exempt_path(sh, path, data, root, task):
            return []
        reason = gt.retier_reason(new_content(tool, ti))
    else:
        return []
    if reason and not gt.piece_on("RISK"):
        log("risk not raised (GROUNDWORK_RISK=off)", f"{task['key']}: the change touches {reason}",
            str(ti.get("command") or ti.get("file_path") or ""))
        return []
    if reason and gt.retier(root, task["key"], reason):
        return [f"{task['key']} is now MATERIAL with risk high: the change touches {reason}."]
    return []


def record_plan_checks(data: dict, cmd: str, ok: bool) -> list[str]:
    """A command that equals (whitespace-normalised) a plan step's CHECK in the contract of any open task bound to the
    session is recorded on that task with its result and the current fingerprint. Nothing is run here."""
    ran = " ".join(cmd.split())
    notes = []
    for root, task in gt.session_tasks(str(data.get("session_id") or "")):
        for step in gt.plan_checks(root, task):
            if step["check"] != ran:
                continue
            code = 0 if ok else None
            if not ok:
                m = EXIT_CODE_RE.search(str(data.get("error") or ""))
                code = int(m.group(1)) if m else None
            gt.record_plan_check(root, task["key"], step["id"], ran, ok, code)
            notes.append(f"{task['key']}: plan check {step['id']} recorded as {'PASSED' if ok else 'FAILED'} on the "
                         "current code.")
    return notes


def after_call(sh, data: dict) -> list[str]:
    """PostToolUse / PostToolUseFailure: risk from what changed, plan checks from a foreground Bash command (a
    background command has only started), and the Out-of-contract change check for a watched Bash call."""
    tool = str(data.get("tool_name") or "")
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    # The after-snapshots (records, then the repository) are taken before any write this hook makes.
    entry = _sidecar(data, str(data.get("tool_use_id") or ""), None) if tool in sh.COMMAND_TOOLS else None
    notes = records_after(sh, data, entry) if tool in sh.COMMAND_TOOLS else []
    if tool == "Bash" and isinstance(ti.get("command"), str):
        notes += bash_after(sh, data, entry)
    notes += retier_after(sh, data) if tool in sh.FILE_TOOLS else []
    if tool == "Bash" and isinstance(ti.get("command"), str):
        if not ti.get("run_in_background"):
            resp = data.get("tool_response") if isinstance(data.get("tool_response"), dict) else {}
            ok = str(data.get("hook_event_name") or "PostToolUse") == "PostToolUse" and not resp.get("interrupted")
            notes += record_plan_checks(data, ti["command"], ok)
            record_test_runs(data, ti["command"], ok)
    return notes


def record_test_runs(data: dict, cmd: str, ok: bool) -> None:
    """A test runner the command executed (the reply check's own matcher) is recorded on each task bound to the
    session with the fingerprint of the code it ran on."""
    try:
        import groundwork_reply_check as rc
        if not rc.real_test(cmd):
            return
    except Exception:
        return
    for root, task in gt.session_tasks(str(data.get("session_id") or "")):
        gt.record_test_run(root, task["key"], cmd, ok)


def intake_note(root: str, task: dict) -> str:
    """The context line a newly recorded Task gets about its Contract ("" without the contract module)."""
    if gt.gc is None:
        return ""
    return (f"\nBefore the first file change, fill the task contract {gt.contract_path(root, task['key'])} with the "
            "file tools: quote each requirement exactly, answer every open question with the owner, record the "
            "prior-work search and each verified input with its evidence, and write a plan whose steps each name their "
            "requirements, the files or directories they change, one CHECK command and the EXPECT result. Until it "
            "validates, file tools write only to notes, the contract and the scratchpad, and any repository change a "
            f"shell command makes is reported as an Out-of-contract change ({gt.task_cli()} contract {task['key']} "
            "lists what is missing). Running each CHECK command exactly as written records it; completion needs every "
            "check passing on the final code and no change outside the plan.")
