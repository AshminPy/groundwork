#!/usr/bin/env python3
"""Groundwork Autopilot controller for the pr-feedback workflow (docs/AUTOPILOT.md).

Groundwork owns the Autopilot state, eligibility, dispatch decisions and leases; a client (Herdr) only sends typed
requests and opens the session tab that `next` describes. Sessions are native interactive Claude Code sessions in
auto permission mode, in an isolated Claude profile ($CLAUDE_CONFIG_DIR, never ~/.claude).

Files, under $CLAUDE_CONFIG_DIR/groundwork/autopilot/:
  state.json    owner state, enrollment, dispatch offers, blocked workflows, metrics (written only by this CLI)
  leases.json   one lease per opened tab, plus what the hook observed per workflow (session id, permission prompt)
  events.jsonl  append-only event log
Every read-modify-write runs under the existing global workflow lock; every CLI verb that changes state also holds
this module's dispatch lock, so two `next` calls never hand out the same launch.

Workflows are created and resumed only through the workflow CLI (groundwork_workflows.py), run as a subprocess.

Also the hook for Notification (permission_prompt), PostToolUse and PostToolUseFailure: in an Autopilot session
(GROUNDWORK_AUTOPILOT=1, GROUNDWORK_WORKFLOW=<id>) it records a pending permission prompt and clears it on the next
tool result. Outside an Autopilot session it exits at once. It never blocks and never prints.

Standard library only. CLI: python3 groundwork_autopilot.py --help
"""
from __future__ import annotations
import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__" and sys.argv[1:2] == ["hook"] and os.environ.get("GROUNDWORK_AUTOPILOT") != "1":
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_tasks as gt  # noqa: E402
import groundwork_workflows as gwf  # noqa: E402
from groundwork_health import registered as registered_hooks  # noqa: E402

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

INTERFACE_VERSION = 1
SCHEMA = 1
STATES = ("stopped", "running", "paused")
LEASE_ACTIVITY = 20 * 60      # a released lease stays live while its transcript changed this recently
RESUME_INTERVAL = 10 * 60     # at most one resume launch per workflow in this window
MAX_RESUMES = 3               # resume launches before a workflow is blocked for the owner
OFFER_TTL = RESUME_INTERVAL   # a launch offer not confirmed by `launched` within this window has lapsed
DISCOVERY_INTERVAL = 5 * 60   # an enrolled pull request is checked for new feedback at most this often
MAX_WRITERS = 1
MAX_ENROLLED = 20
MAX_RESULTS = 20
MAX_EVENTS_FIELD = 200
WORKFLOW_TIMEOUT = 120
AUTH_TIMEOUT = 20
OWNER_WAIT = ("awaiting_plan_approval", "needs_decision")
HALTED = ("cancelled", "failed")  # an Autopilot workflow that ended this way stops discovery for its PR
STEP_NAMES = ("investigating", "plan approved", "fixing", "verifying", "published", "completed")
STEP_OF_STATE = {"queued": 0, "investigating": 1, "awaiting_plan_approval": 1, "needs_decision": 1, "fixing": 3,
                 "verifying": 4, "awaiting_approval": 4, "publishing": 4, "partial": 4, "completed": 6}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TAB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
LAUNCH_ENV_KEYS = ("CLAUDE_CONFIG_DIR", "GROUNDWORK_AUTOPILOT", "GROUNDWORK_WORKFLOW")
FORBIDDEN_ENV = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
SESSION_ENV = ("CLAUDECODE", "GROUNDWORK_AUTOPILOT", "GROUNDWORK_WORKFLOW")  # set inside a Claude session
FORBIDDEN_ARGS = ("--permission-prompt-tool", "--dangerously-skip-permissions", "--allowedTools", "--settings")
# Keys a session could write into its own worktree settings to widen its permissions or load extra code.
WORKTREE_FORBIDDEN_KEYS = ("hooks", "enabledPlugins", "extraKnownMarketplaces", "env", "apiKeyHelper")
MANDATORY_PRETOOLUSE = ("block_protected_push.py", "groundwork_task_gate.py")
WORKFLOWS_PY = Path(__file__).resolve().parent / "groundwork_workflows.py"

Reject = gwf.Reject


# ---------------------------------------------------------------------------------------------- basics


def now() -> float:
    return time.time()


def iso(ts) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clip(text, n: int = MAX_EVENTS_FIELD) -> str:
    return CONTROL_RE.sub(" ", str(text or ""))[:n]


def adir() -> Path:
    """The Autopilot directory of the isolated profile; without one, where a read finds nothing to load."""
    profile = isolated_profile()
    return Path(profile if profile else gt.claude_dir()) / "groundwork" / "autopilot"


def home_profile() -> str:
    return os.path.realpath(os.path.expanduser("~/.claude"))


def _within_home_profile(path: str) -> bool:
    """Whether `path` is ~/.claude or lies inside it: by real path, case-folded (case-insensitive file systems), and
    by file identity of the path and each existing ancestor (hard links, other spellings)."""
    home = home_profile()
    real = os.path.realpath(path)
    folded, home_folded = real.casefold(), home.casefold()
    if folded == home_folded or folded.startswith(home_folded.rstrip(os.sep) + os.sep):
        return True
    if not os.path.exists(home):
        return False
    probe = real
    while True:
        with contextlib.suppress(OSError):
            if os.path.exists(probe) and os.path.samefile(probe, home):
                return True
        parent = os.path.dirname(probe)
        if parent == probe:
            return False
        probe = parent


def isolated_profile() -> str | None:
    """The real path of $CLAUDE_CONFIG_DIR when it is an absolute path that is neither ~/.claude nor inside it; else
    None. A relative or `~` value is refused: other Groundwork modules read the variable verbatim, so it would name a
    different directory for each working directory."""
    raw = os.environ.get("CLAUDE_CONFIG_DIR")
    if not raw or not os.path.isabs(raw) or "~" in Path(raw).parts:
        return None
    return None if _within_home_profile(raw) else os.path.realpath(raw)


def default_state() -> dict:
    return {"schema": SCHEMA, "state": "stopped", "enrolled": [], "workflows": [], "offers": {}, "blocked": {},
            "metrics": {"started": None, "stopped": None, "launches": 0, "owner_actions": 0}, "updated": None}


def default_leases() -> dict:
    return {"schema": SCHEMA, "leases": [], "sessions": {}, "permission": {}}


def _load(path: Path, default: dict) -> dict:
    """The JSON object at `path`, or `default` when the file does not exist. Unreadable files fail closed."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return default
    except OSError:
        raise Reject("state_unreadable", f"{path} cannot be read; repair or remove it.")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise Reject("state_unreadable", f"{path} is not a Groundwork Autopilot file; repair or remove it.")
    merged = dict(default)
    merged.update(data)
    return merged


def _ensure_dir() -> Path:
    if isolated_profile() is None:
        raise Reject("profile_required", "CLAUDE_CONFIG_DIR must name a dedicated Autopilot profile; nothing was "
                     "written.")
    d = adir()
    if _within_home_profile(str(d)):
        raise Reject("profile_required", f"{d} resolves into ~/.claude; nothing was written.")
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    expected = os.path.join(isolated_profile(), "groundwork", "autopilot")
    if _within_home_profile(os.path.realpath(d)) or os.path.realpath(d) != expected or d.is_symlink():
        raise Reject("profile_required", f"{d} is not a plain directory inside the Autopilot profile; nothing was "
                     "written.")
    with contextlib.suppress(OSError):
        os.chmod(d, 0o700)
    return d


def _save(path: Path, data: dict) -> None:
    _ensure_dir()
    gt._write_json(path, data)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def load_state() -> dict:
    return _load(adir() / "state.json", default_state())


def load_leases() -> dict:
    return _load(adir() / "leases.json", default_leases())


def update(name: str, fn) -> dict:
    """Locked load -> fn(doc) -> save of state.json or leases.json; returns the saved document."""
    path = adir() / name
    default = default_state() if name == "state.json" else default_leases()
    with gwf.global_lock():
        doc = _load(path, default)
        fn(doc)
        if name == "state.json":
            doc["updated"] = now()
        _save(path, doc)
    return doc


def log_event(name: str, **fields) -> None:
    _ensure_dir()
    line = json.dumps({"ts": iso(now()), "event": name, **{k: v for k, v in fields.items() if v is not None}},
                      sort_keys=True)
    fd = os.open(adir() / "events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0),
                 0o600)
    try:
        os.write(fd, (line + "\n").encode())
    finally:
        os.close(fd)


@contextlib.contextmanager
def dispatch_lock():
    """Serialises every state-changing Autopilot verb (held across `next`, which runs workflow subprocesses, so it is
    a separate lock from the global workflow lock those subprocesses take)."""
    d = _ensure_dir()
    fh = os.fdopen(os.open(d / ".dispatch.lock", os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0),
                           0o600), "a")
    try:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


# ---------------------------------------------------------------------------------------------- configuration


def autopilot_config() -> dict:
    """workflows.pr-feedback.autopilot of config.json: disposable_repos (lower-case owner/name), max_writers,
    real_work. A missing file or section is an empty allowlist; a malformed one fails closed the same way."""
    out = {"disposable_repos": [], "max_writers": MAX_WRITERS, "real_work": False, "problems": []}
    try:
        data = json.loads((gt.claude_dir() / "groundwork" / "config.json").read_text())
        section = data["workflows"][gwf.WORKFLOW].get("autopilot", {})
    except FileNotFoundError:
        return out
    except Exception:
        out["problems"].append("config.json has no readable workflows.pr-feedback section.")
        return out
    if not isinstance(section, dict):
        out["problems"].append("workflows.pr-feedback.autopilot is not an object.")
        return out
    repos = section.get("disposable_repos", [])
    if not isinstance(repos, list) or not all(isinstance(r, str) and gwf.REPO_NAME.match(r) for r in repos):
        out["problems"].append("workflows.pr-feedback.autopilot.disposable_repos must list owner/name strings.")
    else:
        out["disposable_repos"] = sorted({r.lower() for r in repos})
    mw = section.get("max_writers", MAX_WRITERS)
    if mw != MAX_WRITERS:
        out["problems"].append(f"warning: max_writers {mw!r} is not supported in this release; using {MAX_WRITERS}.")
    if section.get("real_work"):
        out["problems"].append("warning: autopilot.real_work is set, but real-work Autopilot is not available in "
                               "this release; only disposable repositories run.")
    return out


# ---------------------------------------------------------------------------------------------- preflight


def auth_method(profile: str) -> tuple[str | None, str | None]:
    """(authMethod, problem) from `claude auth status` run in `profile`, without any credential variable."""
    env = {k: v for k, v in os.environ.items() if k not in FORBIDDEN_ENV}
    env["CLAUDE_CONFIG_DIR"] = profile
    try:
        r = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=AUTH_TIMEOUT,
                           env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"`claude auth status` could not run ({type(exc).__name__})."
    if r.returncode != 0:
        return None, "`claude auth status` reports no signed-in account in the Autopilot profile; run /login there."
    try:
        method = json.loads(r.stdout).get("authMethod")
    except (ValueError, AttributeError):
        return None, "`claude auth status` printed no readable JSON."
    return (str(method) if method is not None else None), None


def _settings_files(profile: str, worktrees: list[str]) -> list[tuple[Path, bool]]:
    """(settings file, whether it lies in a worktree an Autopilot session can write)."""
    files = [(Path(profile) / "settings.json", False)]
    for wt in worktrees:
        files += [(Path(wt) / ".claude" / "settings.json", True), (Path(wt) / ".claude" / "settings.local.json", True)]
    return files


def _worktree_widening(data: dict) -> list[str]:
    found = [k for k in WORKTREE_FORBIDDEN_KEYS if data.get(k)]
    perms = data.get("permissions")
    if isinstance(perms, dict):
        found += [f"permissions.{k}" for k in ("allow", "defaultMode", "additionalDirectories") if perms.get(k)]
    elif perms:
        found.append("permissions")
    return found


def preflight(state: dict) -> dict:
    """The six launch checks of docs/AUTOPILOT.md. A problem starting with "warning:" does not block."""
    problems: list[str] = []
    profile = isolated_profile()
    # 1. isolated profile with Groundwork and both mandatory PreToolUse hooks
    if profile is None:
        problems.append("CLAUDE_CONFIG_DIR must be set to a dedicated Autopilot profile, not ~/.claude.")
    else:
        if not (Path(profile) / "groundwork" / "VERSION").is_file():
            problems.append(f"Groundwork is not installed in {profile} (run install.sh with CLAUDE_CONFIG_DIR set).")
        try:
            settings = json.loads((Path(profile) / "settings.json").read_text())
            entries = registered_hooks(settings if isinstance(settings, dict) else {})
        except (OSError, ValueError):
            entries = []
            problems.append(f"{profile}/settings.json cannot be read.")
        for script in MANDATORY_PRETOOLUSE:
            if not any(e["event"] == "PreToolUse" and e["script"] == script and e["onFailure"] == "block"
                       for e in entries):
                problems.append(f"The mandatory PreToolUse hook {script} is not registered to fail closed in the "
                                "Autopilot profile.")
    # 2. and 3. no loaded settings file disables hooks or adds a PermissionRequest hook; worktree settings add no
    # hooks, permissions, plugins or environment (a session can write them for its next launch)
    worktrees = [e["worktree"] for e in state.get("enrolled", [])]
    for f, in_worktree in _settings_files(profile or home_profile(), worktrees):
        try:
            text = f.read_text()
        except FileNotFoundError:
            continue
        except OSError:
            problems.append(f"{f} cannot be read.")
            continue
        try:
            data = json.loads(text)
        except ValueError:
            problems.append(f"{f} is not valid JSON.")
            continue
        if not isinstance(data, dict):
            problems.append(f"{f} is not a JSON object.")
            continue
        if data.get("disableAllHooks"):
            problems.append(f"{f} sets disableAllHooks.")
        hooks = data.get("hooks")
        if (isinstance(hooks, dict) and hooks.get("PermissionRequest")) or (hooks and not isinstance(hooks, dict)):
            problems.append(f"{f} registers a PermissionRequest hook; Groundwork registers none.")
        if in_worktree:
            widening = _worktree_widening(data)
            if widening:
                problems.append(f"{f} sets {', '.join(widening)}; worktree settings of an Autopilot repository must "
                                "not add hooks, permissions, plugins or environment.")
    # 4. no credential variables; a /login profile
    for var in FORBIDDEN_ENV:
        if os.environ.get(var):
            problems.append(f"{var} is set in the environment; Autopilot sessions must use the profile's /login.")
    if profile is not None:
        method, problem = auth_method(profile)
        if problem:
            problems.append(problem)
        elif method != "claude.ai":
            problems.append(f"The Autopilot profile signs in with {method!r}; it must be a /login (claude.ai) profile.")
    # 5. disposable repositories only
    cfg = autopilot_config()
    problems += cfg["problems"]
    for e in state.get("enrolled", []):
        if e["repo"].lower() not in cfg["disposable_repos"]:
            problems.append(f"{e['repo']} is not in workflows.pr-feedback.autopilot.disposable_repos.")
    # 6. plugin mods: reported, not blocking for disposable repositories
    if profile is not None:
        plugins = Path(profile) / "plugins"
        if plugins.is_dir() and any(plugins.iterdir()):
            problems.append("warning: plugins are installed in the Autopilot profile; real work would be blocked.")
    return {"ok": not [p for p in problems if not p.startswith("warning:")], "problems": problems}


def check_launch(launch: dict) -> None:
    """The launch object is one of the two allowed shapes with exactly the three environment keys."""
    argv, env = launch.get("argv"), launch.get("env")
    new = argv == ["claude", "--permission-mode", "auto"]
    resumed = (isinstance(argv, list) and len(argv) == 5 and argv[:2] == ["claude", "--resume"]
               and isinstance(argv[2], str) and bool(UUID_RE.match(argv[2])) and argv[3:] == ["--permission-mode", "auto"])
    if not (new or resumed) or any(a in FORBIDDEN_ARGS for a in argv or []):
        raise Reject("launch_invalid", "The launch argv is not an allowed shape.")
    if not isinstance(env, dict) or tuple(sorted(env)) != tuple(sorted(LAUNCH_ENV_KEYS)):
        raise Reject("launch_invalid", "The launch environment must have exactly the three Autopilot keys.")
    if env["CLAUDE_CONFIG_DIR"] != isolated_profile() or env["GROUNDWORK_AUTOPILOT"] != "1" \
            or not isinstance(env["GROUNDWORK_WORKFLOW"], str) or not gt.KEY_SAFE.match(env["GROUNDWORK_WORKFLOW"]):
        raise Reject("launch_invalid", "The launch environment values are not the isolated profile and a workflow id.")
    if resumed and launch.get("task"):
        raise Reject("launch_invalid", "A resumed session gets no task text.")
    if not isinstance(launch.get("cwd"), str) or not os.path.isabs(launch["cwd"]):
        raise Reject("launch_invalid", "The launch cwd is not an absolute path.")


# ---------------------------------------------------------------------------------------------- workflow CLI


def run_workflow(args: list[str], request: dict | None = None) -> tuple[int, dict]:
    """One call of the workflow CLI: (exit code, JSON object)."""
    try:
        r = subprocess.run([sys.executable, str(WORKFLOWS_PY), *args],
                           input=json.dumps(request) if request is not None else "", capture_output=True, text=True,
                           timeout=WORKFLOW_TIMEOUT)
        out = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise Reject("workflow_unavailable", f"The workflow CLI did not answer `{args[0]}`.")
    if not isinstance(out, dict):
        raise Reject("workflow_unavailable", f"The workflow CLI answered `{args[0]}` with no JSON object.")
    return r.returncode, out


def workflow_projections(refs: list[str]) -> dict[str, dict]:
    """ref -> the workflow's projection, for every workflow the workflow CLI still knows. Workflow ids are unique only
    within one repository's ledger, so a workflow is matched by its id and its worktree."""
    out: dict[str, dict] = {}
    if not refs:
        return out
    code, data = run_workflow(["list", "--all", "--json"])
    if code == 0:
        for wf in data.get("workflows", []):
            session = wf.get("session") if isinstance(wf, dict) and isinstance(wf.get("session"), dict) else {}
            if isinstance(wf.get("id"), str) and isinstance(session.get("cwd"), str):
                r = make_ref(wf["id"], session["cwd"])
                if r in refs and r not in out:
                    out[r] = wf
    for r in refs:
        if r not in out:
            wid, wt = split_ref(r)
            code, data = run_workflow(["status", wid, "--worktree", wt, "--json"])
            if code == 0 and isinstance(data.get("workflow"), dict):
                out[r] = data["workflow"]
    return out


def is_active(wf: dict) -> bool:
    return wf.get("state") not in gwf.TERMINAL


def make_ref(wid: str, worktree: str) -> str:
    """The controller's identity of a workflow: its id and the real path of its worktree."""
    return f"{wid}@{os.path.realpath(worktree)}"


def split_ref(ref: str) -> tuple[str, str]:
    wid, _, wt = ref.partition("@")
    return wid, wt


# ---------------------------------------------------------------------------------------------- leases


def transcript_path(session_id: str | None, recorded: str | None) -> Path | None:
    """The transcript of a session: the path the hook recorded when it lies under this profile's projects/, else
    the file named by the session id there."""
    root = os.path.realpath(Path(isolated_profile() or gt.claude_dir()) / "projects")
    if recorded:
        real = os.path.realpath(recorded)
        if real.startswith(root + os.sep) and real.endswith(".jsonl") and os.path.isfile(real):
            return Path(real)
    if session_id and UUID_RE.match(session_id):
        for p in Path(root).glob(f"*/{session_id}.jsonl"):
            return p
    return None


def _session_of(ref: str, lease: dict | None, leases: dict) -> tuple[str | None, str | None]:
    seen = leases.get("sessions", {}).get(ref) or {}
    known = [l.get("session_id") for l in leases.get("leases", []) if l.get("ref") == ref and l.get("session_id")]
    sid = (lease or {}).get("session_id") or seen.get("session_id") or (known[-1] if known else None)
    return sid, seen.get("transcript") if seen.get("session_id") == sid else None


def last_activity(ref: str, lease: dict | None, leases: dict) -> float | None:
    sid, recorded = _session_of(ref, lease, leases)
    path = transcript_path(sid, recorded)
    with contextlib.suppress(OSError):
        if path:
            return path.stat().st_mtime
    return None


def latest_lease(ref: str, leases: dict) -> dict | None:
    mine = [l for l in leases.get("leases", []) if l.get("ref") == ref]
    return mine[-1] if mine else None


def lease_live(ref: str, lease: dict | None, leases: dict, t: float) -> bool:
    if not lease:
        return False
    if lease.get("released") is None:
        return True
    act = last_activity(ref, lease, leases)
    return act is not None and t - act < LEASE_ACTIVITY


def pending_offer(state: dict, ref: str, t: float) -> dict | None:
    """The last launch offer of a workflow while no tab was reported for it. It never lapses by time: a tab that may
    be running holds the writer slot until `launched` or `released` reports it, the owner re-enrolls the pull
    request, or the workflow ends."""
    offers = state.get("offers", {}).get(ref) or []
    last = offers[-1] if offers else None
    if last and not last.get("acked") and not last.get("abandoned"):
        return last
    return None


def unconfirmed(state: dict, ref: str, t: float) -> str | None:
    """The blocker text for an offer not confirmed within OFFER_TTL."""
    offer = pending_offer(state, ref, t)
    if offer and t - float(offer["at"]) >= OFFER_TTL:
        return (f"Launch not confirmed: no tab was reported for {split_ref(ref)[0]}. It holds the writer slot until "
                "the tab is reported (launched or released), the pull request is re-enrolled, or the workflow is "
                "cancelled.")
    return None


def session_recent(ref: str, leases: dict, t: float) -> bool:
    """Whether the hook saw a session of the workflow working recently, with or without a recorded lease."""
    seen = leases.get("sessions", {}).get(ref) or {}
    if seen.get("seen") and t - float(seen["seen"]) < LEASE_ACTIVITY:
        return True
    act = last_activity(ref, None, leases)
    return act is not None and t - act < LEASE_ACTIVITY


def holds_slot(state: dict, leases: dict, ref: str, t: float) -> bool:
    return bool(lease_live(ref, latest_lease(ref, leases), leases, t) or pending_offer(state, ref, t)
                or session_recent(ref, leases, t))


# ---------------------------------------------------------------------------------------------- requests


def _request(req, keys: set[str], optional: set[str] = frozenset()) -> dict:
    if not isinstance(req, dict):
        raise Reject("bad_request", "The request is not a JSON object.")
    if not keys <= set(req) or set(req) - keys - set(optional):
        raise Reject("bad_request", f"The request must have exactly: {', '.join(sorted(keys | set(optional)))}.")
    if req.get("interface") != INTERFACE_VERSION:
        raise Reject("bad_request", "The request must have interface 1.")
    return req


def _pr_fields(req: dict) -> tuple[str, str, int]:
    host, repo, number = req.get("host"), req.get("repo"), req.get("number")
    if not isinstance(host, str) or not gwf.HOST_RE.match(host):
        raise Reject("bad_request", "host is not a hostname.")
    if not isinstance(repo, str) or not gwf.REPO_NAME.match(repo) or ".." in repo:
        raise Reject("bad_request", "repo must be owner/name.")
    if type(number) is not int or not 0 < number < 10**10:
        raise Reject("bad_request", "number must be a positive integer.")
    return host.lower(), repo, number


def _wid(value) -> str:
    if not isinstance(value, str) or not gt.KEY_SAFE.match(value):
        raise Reject("bad_request", "workflow is not a workflow id.")
    return value


def _require_profile() -> None:
    """Every state-changing verb runs only in an isolated profile, so nothing is ever written under ~/.claude."""
    if isolated_profile() is None:
        raise Reject("profile_required", "CLAUDE_CONFIG_DIR must name a dedicated Autopilot profile, not ~/.claude; "
                     "nothing was changed.")


def _require_owner_process() -> None:
    """A tripwire behind the task gate: owner-only verbs refuse to run inside a Claude Code session."""
    found = [v for v in SESSION_ENV if os.environ.get(v)]
    if found:
        raise Reject("owner_only", f"This command is the owner's and cannot run inside a Claude session "
                     f"({', '.join(found)} is set); nothing was changed.")


def _owner_action(state: dict) -> None:
    state["metrics"]["owner_actions"] = int(state["metrics"].get("owner_actions") or 0) + 1


# ---------------------------------------------------------------------------------------------- verbs


def set_state(req, action: str) -> dict:
    _request(req, {"interface", "action"})
    if req.get("action") != action:
        raise Reject("bad_request", f"The request action must be {action!r}.")
    if action == "start":
        _require_owner_process()
    _require_profile()
    with dispatch_lock():
        state = load_state()
        if action == "start":
            if state["state"] != "running":
                pf = preflight(state)
                if not pf["ok"]:
                    raise Reject("preflight_failed", "Autopilot cannot start: " + " ".join(pf["problems"]),
                                 problems=pf["problems"])
            target = "running"
        else:
            target = "paused" if action == "pause" else "stopped"
        before = state["state"]

        def apply(s):
            if action == "start" and s["state"] == "stopped":
                s["metrics"] = {"started": now(), "stopped": None, "launches": 0, "owner_actions": 0}
            if target == "stopped" and s["state"] != "stopped":
                s["metrics"]["stopped"] = now()
            elif target == "running":
                s["metrics"]["stopped"] = None
            s["state"] = target
            _owner_action(s)
        update("state.json", apply)
    log_event(action, before=before, after=target)
    return status()


def enroll(req) -> dict:
    _request(req, {"interface", "host", "repo", "number", "account", "worktree"})
    _require_owner_process()
    host, repo, number = _pr_fields(req)
    account, wt = req.get("account"), req.get("worktree")
    if not isinstance(account, str) or not gwf.LOGIN_RE.match(account):
        raise Reject("bad_request", "account is not a GitHub login.")
    if not isinstance(wt, str) or not os.path.isabs(wt) or "\0" in wt or len(wt) > 1024:
        raise Reject("bad_request", "worktree must be an absolute path.")
    wt = os.path.normpath(wt)
    _require_profile()
    if repo.lower() not in autopilot_config()["disposable_repos"]:
        raise Reject("repo_not_allowed", f"{repo} is not in workflows.pr-feedback.autopilot.disposable_repos; "
                     "real-work Autopilot is not available in this release.")
    verify_pull_request(host, repo, number, account, wt)
    key = f"{host}/{repo.lower()}#{number}"
    with dispatch_lock():
        state = load_state()
        existing = next((e for e in state["enrolled"] if e["key"] == key), None)
        if existing is None and len(state["enrolled"]) >= MAX_ENROLLED:
            raise Reject("too_many", f"At most {MAX_ENROLLED} pull requests can be enrolled.")

        def apply(s):
            old = next((e for e in s["enrolled"] if e["key"] == key), None) or {}
            keep = old.get("workflow") if old.get("worktree") == wt else None
            if old.get("workflow"):  # re-enrolling is the owner's way to clear a block or an unconfirmed launch
                ref = make_ref(old["workflow"], old["worktree"])
                s["blocked"].pop(ref, None)
                for o in s["offers"].get(ref, []):
                    if not o.get("acked"):
                        o["abandoned"] = True
            s["enrolled"] = [e for e in s["enrolled"] if e["key"] != key]
            s["enrolled"].append({"key": key, "host": host, "repo": repo, "number": number, "account": account,
                                  "worktree": wt, "workflow": keep, "eligible": old.get("eligible"), "checked": None,
                                  "halted": None, "error": None, "enrolled": now()})
            _owner_action(s)
        update("state.json", apply)
    log_event("enroll", pr=key)
    return status()


def verify_pull_request(host: str, repo: str, number: int, account: str, wt: str) -> None:
    """The identity checks of `workflow start`: configured owner and account, an open, own, non-fork pull request
    whose head branch is the worktree's branch, and a worktree whose origin is the pull request's repository."""
    cfg = gwf.config()
    if host not in cfg["hosts"] or repo.split("/")[0].lower() not in cfg["owners"]:
        raise Reject("owner_not_allowed", f"{host}/{repo.split('/')[0]} is not in the configured hosts and owners.")
    login = gwf.gh_login(host)
    if login.lower() != cfg["login"].lower() or login.lower() != account.lower():
        raise Reject("wrong_account", f"gh is signed in as {login}; the configuration and the request name "
                     f"{cfg['login']} and {account}.")
    root = gt.repo_root(wt) if os.path.isdir(wt) else None
    if not root or os.path.realpath(root) != os.path.realpath(wt):
        raise Reject("worktree_mismatch", "worktree is not the top level of a git work tree.")
    ident = gwf.origin_identity(root)
    if not ident or ident[0] != host or ident[1].lower() != repo.lower():
        raise Reject("worktree_mismatch", f"The origin remote of the worktree is not {host}/{repo}.")
    branch = (gt.git(root, "symbolic-ref", "--quiet", "--short", "HEAD") or "").strip()
    if not branch:
        raise Reject("branch_mismatch", "The worktree is on a detached HEAD.")
    data = gwf.gh_get(host, f"repos/{repo}/pulls/{number}", f"{repo}#{number}")
    gwf._check_pr(data, login, branch)


def unenroll(req) -> dict:
    _request(req, {"interface", "host", "repo", "number"})
    _require_owner_process()
    host, repo, number = _pr_fields(req)
    key = f"{host}/{repo.lower()}#{number}"
    _require_profile()
    with dispatch_lock():
        state = load_state()
        if not any(e["key"] == key for e in state["enrolled"]):
            raise Reject("not_enrolled", f"{repo}#{number} is not enrolled.")

        def apply(s):
            for e in s["enrolled"]:
                if e["key"] == key and e.get("workflow"):
                    for o in s["offers"].get(make_ref(e["workflow"], e["worktree"]), []):
                        if not o.get("acked"):
                            o["abandoned"] = True
            s["enrolled"] = [e for e in s["enrolled"] if e["key"] != key]
            _owner_action(s)
        update("state.json", apply)
    log_event("unenroll", pr=key)
    return status()


def _offered(state: dict, wid: str, t: float) -> str | None:
    """The one workflow with this id that has an unconfirmed offer (one writer: there is at most one)."""
    hits = [r for r in state["workflows"] if split_ref(r)[0] == wid and pending_offer(state, r, t)]
    return hits[0] if len(hits) == 1 else None


def launched(req) -> dict:
    _request(req, {"interface", "workflow", "tab"}, {"session_id"})
    wid, tab, sid = _wid(req.get("workflow")), req.get("tab"), req.get("session_id")
    if not isinstance(tab, str) or not TAB_RE.match(tab):
        raise Reject("bad_request", "tab is not a tab id.")
    if sid is not None and (not isinstance(sid, str) or not UUID_RE.match(sid)):
        raise Reject("bad_request", "session_id is not a session UUID.")
    _require_profile()
    with dispatch_lock():
        t = now()
        state, leases = load_state(), load_leases()
        ref = _offered(state, wid, t)
        if ref is None:
            raise Reject("no_offer", f"Groundwork has no unconfirmed launch offer for {wid}; nothing was recorded.")
        offer = pending_offer(state, ref, t)
        if lease_live(ref, latest_lease(ref, leases), leases, t):
            raise Reject("lease_live", f"{wid} already has a live session; a second one is not recorded.")
        if any(l.get("tab") == tab and l.get("released") is None for l in leases["leases"]):
            raise Reject("tab_in_use", f"Tab {tab} already holds a live lease.")

        def add(doc):
            doc["leases"].append({"workflow": wid, "ref": ref, "tab": tab, "session_id": sid, "launched": t,
                                  "released": None, "kind": offer["kind"]})
            doc["leases"] = doc["leases"][-200:]

        def ack(s):
            s["offers"][ref][-1]["acked"] = True
            s["metrics"]["launches"] = int(s["metrics"].get("launches") or 0) + 1
        update("leases.json", add)
        update("state.json", ack)
    log_event("launched", workflow=wid, tab=tab, kind=offer["kind"])
    return status()


def released(req) -> dict:
    _request(req, {"interface", "workflow", "tab"})
    wid, tab = _wid(req.get("workflow")), req.get("tab")
    if not isinstance(tab, str) or not TAB_RE.match(tab):
        raise Reject("bad_request", "tab is not a tab id.")
    _require_profile()
    with dispatch_lock():
        leases = load_leases()
        mine = [l for l in leases["leases"] if l.get("workflow") == wid and l.get("tab") == tab]
        if not mine:
            state = load_state()
            ref = _offered(state, wid, now())
            if ref is None:
                raise Reject("not_found", f"No lease of {wid} for tab {tab}.")

            def abandon(s):
                s["offers"][ref][-1]["abandoned"] = True
                s["offers"][ref][-1]["tab"] = tab
            update("state.json", abandon)
            log_event("released", workflow=wid, tab=tab, unconfirmed=True)
            return status()
        refs = {l.get("ref") for l in mine}

        def apply(doc):
            for l in doc["leases"]:
                if l.get("workflow") == wid and l.get("tab") == tab and l.get("released") is None:
                    l["released"] = now()
            for r in refs:
                doc["permission"].pop(r, None)
        if any(l.get("released") is None for l in mine):
            update("leases.json", apply)
            log_event("released", workflow=wid, tab=tab)
    return status()


# ---------------------------------------------------------------------------------------------- dispatch


def _none(reason: str) -> dict:
    return {"action": "none", "reason": reason}


def _new_launch(wid: str, launch: dict, resume_uuid: str | None = None, task: str | None = None) -> dict:
    profile = isolated_profile()
    argv = (["claude", "--resume", resume_uuid, "--permission-mode", "auto"] if resume_uuid
            else ["claude", "--permission-mode", "auto"])
    out = {"cwd": launch["cwd"], "argv": argv,
           "env": {"CLAUDE_CONFIG_DIR": profile, "GROUNDWORK_AUTOPILOT": "1", "GROUNDWORK_WORKFLOW": wid},
           "name": clip(launch.get("name") or f"Autopilot {wid}", 120),
           "task": "" if resume_uuid else str(task if task is not None else launch.get("task") or "")}
    check_launch(out)
    return out


def next_action() -> dict:
    if isolated_profile() is None:
        return _none("CLAUDE_CONFIG_DIR must name a dedicated Autopilot profile.")
    with dispatch_lock():
        t = now()
        state, leases = load_state(), load_leases()
        if state["state"] != "running":
            return _none(f"Autopilot is {state['state']}.")
        pf = preflight(state)
        if not pf["ok"]:
            return _none("Preflight failed: " + " ".join(pf["problems"]))
        refs = {make_ref(e["workflow"], e["worktree"]) for e in state["enrolled"] if e.get("workflow")}
        wfs = workflow_projections(sorted(refs | set(state["workflows"])))
        # A workflow whose record cannot be read keeps the slot while it may still have a session (fail closed).
        busy = [split_ref(r)[0] for r in state["workflows"]
                if (r not in wfs or is_active(wfs[r])) and holds_slot(state, leases, r, t)]
        if len(busy) >= MAX_WRITERS:
            return _none(f"The writer slot is busy ({', '.join(busy)}).")
        changes: dict[str, dict] = {}
        blocks: dict[str, dict] = {}
        decision, offer_kind, offer_ref, owner_wait = None, None, None, False
        for e in state["enrolled"]:
            wid = e.get("workflow")
            ref = make_ref(wid, e["worktree"]) if wid else None
            wf = wfs.get(ref) if ref else None
            if wf and is_active(wf):
                if ref in state["blocked"] or wf.get("state") in OWNER_WAIT:
                    owner_wait = True
                    continue
                offers = state["offers"].get(ref) or []
                resumes = sum(1 for o in offers if o.get("kind") == "resume")
                if offers and t - float(offers[-1]["at"]) < RESUME_INTERVAL:
                    continue
                if resumes >= MAX_RESUMES:
                    blocks[ref] = {"at": t, "reason": f"Needs owner: {MAX_RESUMES} resume launches did not finish "
                                   "the workflow."}
                    continue
                # Every recovery re-verifies worktree, branch, head and pull request through the workflow CLI.
                code, out = run_workflow(["resume", wid, "--worktree", e["worktree"], "--json"])
                if code != 0 or not isinstance(out.get("launch"), dict):
                    blocks[ref] = {"at": t, "reason": "Needs owner: resume was refused: " + clip(out.get("message"))}
                    continue
                if os.path.realpath(str(out["launch"].get("cwd"))) != os.path.realpath(e["worktree"]):
                    blocks[ref] = {"at": t, "reason": "Needs owner: the workflow worktree is not the enrolled one."}
                    continue
                sid, _ = _session_of(ref, latest_lease(ref, leases), leases)
                launch = _new_launch(wid, out["launch"], resume_uuid=sid if sid and UUID_RE.match(sid) else None)
                decision, offer_kind, offer_ref = ({"action": "launch", "workflow": wid, "pr": _pr(e),
                                                    "launch": launch}, "resume", ref)
                break
            if wf and wf.get("state") in HALTED:
                if e.get("halted") != wf["state"]:
                    changes[e["key"]] = {"halted": wf["state"]}
                continue
            if wid and wf is None:
                changes[e["key"]] = {"halted": "missing"}
                continue
            if e.get("halted"):
                continue
            if e.get("checked") and t - float(e["checked"]) < DISCOVERY_INTERVAL:
                continue
            request = {"interface": gwf.INTERFACE_VERSION, "workflow": gwf.WORKFLOW, "host": e["host"],
                       "repo": e["repo"], "number": e["number"], "account": e["account"], "worktree": e["worktree"],
                       "selection": gwf.ALL_ELIGIBLE, "origin": "autopilot"}
            code, out = run_workflow(["start", gwf.WORKFLOW, "--request", "-", "--json"], request)
            if code == 0 and isinstance(out.get("workflow"), dict) and isinstance(out.get("launch"), dict):
                new_id = _wid(out["workflow"].get("id"))
                if os.path.realpath(str(out["launch"].get("cwd"))) != os.path.realpath(e["worktree"]):
                    changes[e["key"]] = {"checked": t, "workflow": new_id, "error": "the new workflow's worktree is "
                                         "not the enrolled one"}
                    continue
                changes[e["key"]] = {"checked": t, "workflow": new_id, "eligible": len(out["workflow"].get("items", [])),
                                     "error": None}
                decision = {"action": "launch", "workflow": new_id, "pr": _pr(e),
                            "launch": _new_launch(new_id, out["launch"])}
                offer_kind, offer_ref = "new", make_ref(new_id, e["worktree"])
                break
            if out.get("code") == "nothing_to_address":
                changes[e["key"]] = {"checked": t, "eligible": 0, "error": None}
            else:
                changes[e["key"]] = {"checked": t, "error": clip(f"{out.get('code')}: {out.get('message')}")}

        if changes or blocks or decision:
            def apply(s):
                for en in s["enrolled"]:
                    en.update(changes.get(en["key"], {}))
                s["blocked"].update(blocks)
                if decision:
                    if offer_ref not in s["workflows"]:
                        s["workflows"].append(offer_ref)
                    s["offers"].setdefault(offer_ref, []).append({"at": t, "kind": offer_kind, "acked": False})
                    s["offers"][offer_ref] = s["offers"][offer_ref][-20:]
            update("state.json", apply)
        for ref, b in blocks.items():
            log_event("blocked", workflow=split_ref(ref)[0], reason=b["reason"])
        for key, c in changes.items():
            if "checked" in c:
                log_event("discovery", pr=key, eligible=c.get("eligible"), error=c.get("error"))
        if decision:
            log_event("offer", workflow=decision["workflow"], kind=offer_kind)
            return decision
        if owner_wait or blocks:
            return _none("Waiting for the owner.")
        return _none("Nothing eligible.")


def _pr(e: dict) -> dict:
    return {"host": e["host"], "repo": e["repo"], "number": e["number"], "key": e["key"]}


# ---------------------------------------------------------------------------------------------- projection


def steps(wf: dict) -> dict:
    done = STEP_OF_STATE.get(wf.get("state"), 0)
    pub = wf.get("publish") or {}
    if done < 6 and pub.get("pushed") and pub.get("replies_planned") and \
            pub.get("replies_posted") == pub.get("replies_planned"):
        done = 5
    return {"done": done, "total": len(STEP_NAMES)}


def _plan(ref: str) -> tuple[int, dict]:
    wid, wt = split_ref(ref)
    return run_workflow(["plan-show", wid, "--worktree", wt, "--json"])


def pending(ref: str, wf: dict, leases: dict) -> dict:
    perm = leases.get("permission", {}).get(ref)
    if perm:
        return {"kind": "permission", "revision": None, "summary": clip(perm.get("message") or
                                                                        "Claude is waiting for a permission prompt.")}
    if wf.get("state") == "awaiting_plan_approval":
        rev, summary = None, "A plan is waiting for the owner's decision."
        with contextlib.suppress(Reject):
            code, out = _plan(ref)
            if code == 0 and out.get("workflow_id", split_ref(ref)[0]) == split_ref(ref)[0]:
                rev = out.get("revision") if isinstance(out.get("revision"), str) else None
                first = next((ln.strip() for ln in str(out.get("text") or "").splitlines() if ln.strip()), "")
                summary = clip(first) or summary
        return {"kind": "plan", "revision": rev, "summary": summary}
    if wf.get("state") == "needs_decision":
        return {"kind": "decision", "revision": None,
                "summary": clip(wf.get("blocker") or wf.get("summary") or "An item needs the owner's decision.")}
    return {"kind": "none", "revision": None, "summary": ""}


def projection(state: dict, leases: dict, pf: dict, wfs: dict[str, dict]) -> dict:
    t = now()
    enrolled = [{"host": e["host"], "repo": e["repo"], "number": e["number"], "worktree": e["worktree"],
                 "workflow": e.get("workflow"), "eligible": e.get("eligible"), "checked": iso(e.get("checked"))}
                for e in state["enrolled"]]
    active, results = [], []
    for ref in state["workflows"]:
        wf = wfs.get(ref)
        if not wf:
            continue
        wid = split_ref(ref)[0]
        pr = f"{wf['pr']['repo']}#{wf['pr']['number']}"
        if is_active(wf):
            lease = latest_lease(ref, leases)
            lease_view = None
            if lease:
                act = last_activity(ref, lease, leases)
                lease_view = {"tab": lease.get("tab"), "session_id": _session_of(ref, lease, leases)[0],
                              "launched": iso(lease.get("launched")), "last_activity": iso(act),
                              "live": lease_live(ref, lease, leases, t)}
            blocked = state["blocked"].get(ref)
            active.append({"workflow": wid, "pr": pr, "state": wf.get("state"), "steps": steps(wf),
                           "lease": lease_view, "pending": pending(ref, wf, leases),
                           "blocker": (blocked or {}).get("reason") or unconfirmed(state, ref, t) or wf.get("blocker")})
        else:
            pub = wf.get("publish") or {}
            results.append({"workflow": wid, "pr": pr, "state": wf.get("state"),
                            "finished": iso(float(wf["updated"]) / 1000) if wf.get("updated") else None,
                            "summary": clip(wf.get("summary"), 300), "replies": int(pub.get("replies_posted") or 0),
                            "pushed": pub.get("commit") if pub.get("pushed") else None})
    results.sort(key=lambda r: r["finished"] or "", reverse=True)
    m = state["metrics"]
    started = m.get("started")
    elapsed = int((m.get("stopped") or t) - started) if started else 0
    return {"interface": INTERFACE_VERSION, "state": state["state"], "real_work_enabled": False,
            "preflight": pf, "max_writers": MAX_WRITERS, "enrolled": enrolled, "active": active,
            "results": results[:MAX_RESULTS],
            "metrics": {"started": iso(started), "launches": int(m.get("launches") or 0),
                        "owner_actions": int(m.get("owner_actions") or 0), "elapsed_s": max(0, elapsed)},
            "updated": iso(state.get("updated"))}


def status() -> dict:
    state, leases = load_state(), load_leases()
    wfs = workflow_projections(list(state["workflows"]))
    return projection(state, leases, preflight(state), wfs)


# ---------------------------------------------------------------------------------------------- hook


def _hook_ref(wid: str, cwd) -> str | None:
    """The tracked workflow with this id whose worktree contains the session's working directory; with nested
    worktrees, the innermost one."""
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return None
    here = os.path.realpath(cwd)
    hits = [ref for ref in load_state()["workflows"] if split_ref(ref)[0] == wid
            and (here == split_ref(ref)[1] or here.startswith(split_ref(ref)[1].rstrip(os.sep) + os.sep))]
    return max(hits, key=lambda r: len(split_ref(r)[1])) if hits else None


def hook(stdin_text: str) -> None:
    """Notification / PostToolUse / PostToolUseFailure in an Autopilot session; silent, never blocks."""
    if os.environ.get("GROUNDWORK_AUTOPILOT") != "1" or isolated_profile() is None or not adir().is_dir():
        return
    if _within_home_profile(os.path.realpath(adir())):
        return
    wid = os.environ.get("GROUNDWORK_WORKFLOW") or ""
    if not gt.KEY_SAFE.match(wid):
        return
    try:
        data = json.loads(stdin_text)
    except ValueError:
        return
    if not isinstance(data, dict):
        return
    ref = _hook_ref(wid, data.get("cwd"))
    if ref is None:
        return
    event = data.get("hook_event_name")
    sid = data.get("session_id") if isinstance(data.get("session_id"), str) and UUID_RE.match(data["session_id"]) \
        else None
    tp = data.get("transcript_path")
    found = transcript_path(sid, tp if isinstance(tp, str) else None) if sid else None
    transcript = str(found) if found else None
    t = now()
    leases = load_leases()
    lease = latest_lease(ref, leases)
    if sid and lease and lease.get("released") is None and lease.get("session_id") not in (None, sid):
        sid, transcript = None, None  # not the session Herdr reported for this tab
    seen = leases["sessions"].get(ref) or {}
    perm = leases["permission"].get(ref)
    set_perm = event == "Notification" and data.get("notification_type") == "permission_prompt"
    clear_perm = event in ("PostToolUse", "PostToolUseFailure") and perm is not None
    refresh = sid and (seen.get("session_id") != sid or seen.get("transcript") != transcript
                       or t - float(seen.get("seen") or 0) > 60)
    if not (set_perm or clear_perm or refresh):
        return

    def apply(doc):
        if sid:
            doc["sessions"][ref] = {"session_id": sid, "transcript": transcript, "seen": t}
        if set_perm:
            doc["permission"][ref] = {"since": t, "session_id": sid, "message": clip(data.get("message"))}
        elif clear_perm:
            doc["permission"].pop(ref, None)
    update("leases.json", apply)
    if set_perm:
        log_event("permission_pending", workflow=wid)
    elif clear_perm:
        log_event("permission_cleared", workflow=wid)


# ---------------------------------------------------------------------------------------------- CLI


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["hook"]:
        with contextlib.suppress(Exception):
            hook(sys.stdin.read())
        return 0
    p = argparse.ArgumentParser(prog="groundwork autopilot", description="Groundwork Autopilot for the pr-feedback "
                                "workflow (interface 1). Every command prints one JSON object.")
    sub = p.add_subparsers(dest="cmd")
    for name, helptext, needs in (
            ("status", "the Autopilot projection (read only)", False),
            ("start", "stopped/paused -> running, after the launch preflight", True),
            ("pause", "running -> paused: no new launches", True),
            ("stop", "-> stopped: no launches; open sessions are untouched", True),
            ("enroll", "add one pull request", True),
            ("unenroll", "remove one pull request", True),
            ("next", "the single next dispatch decision", False),
            ("launched", "record the lease of a tab the client opened", True),
            ("released", "mark a lease ended", True)):
        s = sub.add_parser(name, help=helptext)
        if needs:
            s.add_argument("--request", required=True, help="typed request (file or -)")
        if name == "status":
            s.add_argument("--refresh", action="store_true", help="accepted; status always reads current state")
        s.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 0
    try:
        req = gwf._read_request(a.request) if getattr(a, "request", None) else None
        if a.cmd == "status":
            out = status()
        elif a.cmd in ("start", "pause", "stop"):
            out = set_state(req, a.cmd)
        elif a.cmd == "enroll":
            out = enroll(req)
        elif a.cmd == "unenroll":
            out = unenroll(req)
        elif a.cmd == "next":
            out = next_action()
        elif a.cmd == "launched":
            out = launched(req)
        else:
            out = released(req)
    except Reject as exc:
        print(json.dumps({"interface": INTERFACE_VERSION, "ok": False, "code": exc.code, "message": exc.message,
                          **exc.extra}))
        return 2
    out.pop("interface", None)
    print(json.dumps({"interface": INTERFACE_VERSION, "ok": True, **out}, indent=None if a.json else 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
