#!/usr/bin/env python3
"""Merge Groundwork's required settings.json entries into an existing Claude Code
settings file, without touching anything else the user has configured.

Idempotent: safe to run repeatedly (on install, update, or re-run). Never overwrites
the file wholesale — only adds/updates the specific keys Groundwork owns:
  - hooks.PreToolUse / hooks.Stop / hooks.SessionStart / hooks.PostToolUse /
    hooks.PostToolUseFailure / hooks.UserPromptSubmit:
    appends Groundwork's sixteen hook entries (seven hook scripts;
    groundwork_telemetry.py is registered three times — Stop for its per-turn
    record, PostToolUse/PostToolUseFailure for its per-tool-call record —
    groundwork_task_gate.py four times, see TASK_GATE_EVENTS,
    groundwork_reply_check.py twice, see REPLY_CHECK_EVENTS, and
    groundwork_brief.py four times, see BRIEF_EVENTS) if not already
    present (matched by command string, so re-running never duplicates). A task-gate
    entry left by an older install under an event no longer listed is removed.
  - permissions.deny: adds Groundwork's destructive-command deny patterns, skipping
    any already present.
  - env.GATEGUARD_EXEMPT_GLOBS / env.NODE_USE_SYSTEM_CA: set only if the user hasn't
    already set that specific key to something else (never clobbers a user override).
  - env.CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS: ONLY with --agent-teams, and only if
    the key is absent (Agent Teams are experimental and change how ordinary
    delegation behaves — see docs/en/agent-teams — so they are opt-in, never silent).
  - pluginConfigs["ecc@ecc"].options.hook_profile: set to "standard" only if unset.
  - statusLine: set to Groundwork's statusline script ONLY if the key is entirely
    absent — a user's own configured statusLine is never touched or replaced.
  - outputStyle: set to the built-in "Concise" style ONLY if the key is entirely
    absent — a user's own configured outputStyle (any value) is never touched.

outputStyle ownership: unlike statusLine (Groundwork's own absolute script path, which a
user could not plausibly set independently), "Concise" is a plain built-in Claude Code
style name a user could reasonably have already selected before ever installing
Groundwork. Value-equality alone (the pattern every other key here uses) cannot tell
"the user already had Concise" from "Groundwork set Concise" — so whenever merge() sets
outputStyle because the key was absent, a small sidecar file next to settings.json
(<settings.json>.groundwork-owned.json) records that Groundwork made that specific write.
unmerge_settings.py only removes outputStyle when this sidecar confirms Groundwork set it
AND the current value still matches — never from value-equality alone. This is not a
general settings-ownership framework: it exists for this one collision-prone key.

Usage: python3 merge_settings.py [--agent-teams] [path to settings.json]
       (default path: ~/.claude/settings.json)
"""
import json
import os
import stat
import sys
from pathlib import Path

def config_prefix() -> str:
    """How hook commands name the config directory: `~/.claude` for the default one, else the quoted absolute path
    of $CLAUDE_CONFIG_DIR, so an install into another config directory runs its own hooks."""
    import shlex
    cdir = os.environ.get("CLAUDE_CONFIG_DIR")
    if not cdir or os.path.realpath(os.path.expanduser(cdir)) == os.path.realpath(os.path.expanduser("~/.claude")):
        return "~/.claude"
    return shlex.quote(os.path.abspath(os.path.expanduser(cdir)))


P = config_prefix()
# Every hook runs isolated (-I: no PYTHON* variables, no user site-packages, no script or current directory on the
# search path) and without site (-S: no site-packages, so no .pth file or sitecustomize runs at start-up). The hooks
# use the standard library only.
PY = "python3 -I -S"
PUSH_CMD = f"{PY} {P}/hooks/block_protected_push.py"
REVIEW_CMD = f"{PY} {P}/hooks/require_material_review.py"
SNAPSHOT_CMD = f"{PY} {P}/hooks/groundwork_session_snapshot.py"
TELEMETRY_CMD = f"{PY} {P}/hooks/groundwork_telemetry.py"
# Task tracking (openspec/changes/add-task-lifecycle-gate/): one script on four events. UserPromptSubmit records the
# task; PreToolUse asks the owner before a sensitive action (matcher "" so a new tool cannot slip past); PostToolUse
# and PostToolUseFailure record evidence. Older installs also registered UserPromptExpansion; merge removes it.
TASK_GATE_CMD = f"{PY} {P}/hooks/groundwork_task_gate.py"
TASK_GATE_EVENTS = (  # (event, matcher, timeout seconds, status message)
    ("UserPromptSubmit", None, 30, "Groundwork task intake..."),
    ("PreToolUse", "", 10, "Groundwork authorization check..."),
    ("PostToolUse", "", 20, "Groundwork task evidence..."),
    ("PostToolUseFailure", "Bash", 20, "Groundwork task evidence..."),
)
RETIRED_TASK_GATE_EVENTS = ("UserPromptExpansion",)
# Reply check (2.8): a turn marker at prompt time and a once-only check of the final reply's claims, citations and
# Out-of-contract changes at Stop.
REPLY_CHECK_CMD = f"{PY} {P}/hooks/groundwork_reply_check.py"
REPLY_CHECK_EVENTS = (  # (event, timeout seconds, status message)
    ("UserPromptSubmit", 5, "Groundwork turn marker..."),
    ("Stop", 10, "Checking Groundwork reply claims..."),
)
# Per-task brief: reload at session start or when a prompt names its task, snapshot before compaction and after
# tool-using turns, and one request per session for Goal/Next step.
BRIEF_CMD = f"{PY} {P}/hooks/groundwork_brief.py"
BRIEF_EVENTS = (  # (event, timeout seconds, status message)
    ("SessionStart", 10, "Loading Groundwork task brief..."),
    ("PreCompact", 10, "Saving Groundwork task brief..."),
    ("Stop", 10, "Updating Groundwork task brief..."),
    ("UserPromptSubmit", 10, "Loading Groundwork task brief..."),
)
STATUSLINE_CMD = f"{PY} {P}/groundwork/bin/groundwork_statusline.py"
STATUSLINE_VALUE = {"type": "command", "command": STATUSLINE_CMD}
# Built-in Claude Code output style (code.claude.com/docs/en/output-styles) that leads with the
# result and drops preamble/narration/recaps, while keeping full detail for anything needed to act
# safely (errors, failing tests, security warnings, destructive-action confirmations). Case-sensitive.
OUTPUT_STYLE_VALUE = "Concise"

GROUNDWORK_DENY = [
    "Bash(sudo *)",
    "Bash(rm -rf /*)",
    "Bash(rm -rf ~*)",
    "Bash(chmod -R 777 *)",
    "Bash(chmod 777 *)",
    "Bash(git push --force*)",
    "Bash(git push -f *)",
    "Bash(dd *)",
    "Bash(mkfs*)",
    "Bash(diskutil erase*)",
]

GROUNDWORK_ENV_DEFAULTS = {
    "GATEGUARD_EXEMPT_GLOBS": "**/*.md,**/*.txt,**/*.rst",
    # Works around a macOS/Node 22 hang where Node blocks at process exit loading
    # keychain CA certs (see docs/TROUBLESHOOTING.md). Harmless on Linux/Windows.
    "NODE_USE_SYSTEM_CA": "0",
}

AGENT_TEAMS_ENV = "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"
PROFILE_ENV = "GROUNDWORK_PROFILE"  # machine-specific label recorded by telemetry; set via --profile, never shipped


def write_atomic(path: Path, text: str) -> None:
    """Write via a temp file + os.replace so a crash mid-write never truncates settings.json. An existing file keeps
    its permission bits: the temp file is created with them before any content is written, so a settings.json the
    user restricted to 0600 (it can hold tokens in `env`) is never widened (2026-10-12 security scan, F13)."""
    tmp = path.with_name(path.name + ".groundwork.tmp")
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = None
    if mode is None:
        tmp.write_text(text)
    else:
        tmp.unlink(missing_ok=True)  # a temp file left by a crash keeps its old mode under O_CREAT
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w") as f:
            f.write(text)
    os.replace(tmp, path)


def ownership_path(settings_path: Path) -> Path:
    """Sidecar file path for the outputStyle-ownership record, colocated next to the settings
    file it tracks (never under CLAUDE_CONFIG_DIR/groundwork — that directory can be removed
    entirely before unmerge runs during uninstall, and a per-directory location would also let
    unrelated settings.json files share one record in tests). One settings.json, one sidecar."""
    return settings_path.with_name(settings_path.name + ".groundwork-owned.json")


def read_owned(owned_path: Path) -> dict:
    if not owned_path.exists():
        return {}
    try:
        data = json.loads(owned_path.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_owned(owned_path: Path, owned: dict) -> None:
    """Empty record -> delete the sidecar entirely, so uninstall leaves no stray file behind."""
    if owned:
        write_atomic(owned_path, json.dumps(owned, indent=2) + "\n")
    elif owned_path.exists():
        owned_path.unlink()


def hook_entry(command: str, status_message: str, matcher: str | None = None, timeout: int | None = None) -> dict:
    entry = {"type": "command", "command": command, "statusMessage": status_message}
    if timeout is not None:
        entry["timeout"] = timeout
    hooks_block = {"hooks": [entry]}
    if matcher is not None:
        hooks_block["matcher"] = matcher
    return hooks_block


def has_command(entries: list, command: str) -> bool:
    for group in entries:
        for h in group.get("hooks", []):
            if h.get("command") == command:
                return True
    return False


def _older_forms(cmd: str) -> set[str]:
    """Earlier spellings of a command: plain `python3` instead of the isolated interpreter, and `~/.claude` instead of
    this install's config directory."""
    forms = {cmd, cmd.replace(PY, "python3", 1)}
    if P != "~/.claude":
        forms |= {f.replace(P, "~/.claude", 1) for f in forms}
    return forms - {cmd}


def legacy_commands() -> list[str]:
    """Groundwork's hook commands as an earlier install wrote them; merge replaces them with the current ones."""
    return sorted({f for c in (PUSH_CMD, REVIEW_CMD, SNAPSHOT_CMD, TELEMETRY_CMD, TASK_GATE_CMD, REPLY_CHECK_CMD,
                               BRIEF_CMD) for f in _older_forms(c)})


def drop_command(hooks: dict, event: str, command: str) -> bool:
    """Remove every entry running `command` under hooks[event]; drop emptied groups and an emptied event.
    Returns whether anything was removed."""
    groups = hooks.get(event)
    if not groups:
        return False
    new_groups = []
    found = False
    for group in groups:
        remaining = [h for h in group.get("hooks", []) if h.get("command") != command]
        if len(remaining) != len(group.get("hooks", [])):
            found = True
        if remaining:
            new_group = dict(group)
            new_group["hooks"] = remaining
            new_groups.append(new_group)
        # else: this group only ever contained our hook — drop the whole group
    if new_groups:
        hooks[event] = new_groups
    else:
        hooks.pop(event, None)
    return found


PROFILE_OPT: dict = {"value": None}


def parse_args(argv: list[str]) -> tuple[bool, Path]:
    agent_teams = False
    path = None
    it = iter(argv)
    for arg in it:
        if arg == "--agent-teams":
            agent_teams = True
        elif arg == "--profile":
            PROFILE_OPT["value"] = next(it, None) or ""
        elif arg.startswith("-"):
            raise SystemExit(f"unknown option: {arg}")
        elif path is not None:
            raise SystemExit(f"unexpected extra argument: {arg}")
        else:
            path = Path(arg)
    if path is None:
        path = Path(os.path.expanduser("~/.claude/settings.json"))
    return agent_teams, path


def merge(data: dict, agent_teams: bool = False, profile: str | None = None) -> list[str]:
    """Apply Groundwork's additive merge to a settings dict in place; return the change list."""
    changed = []
    if profile:
        env0 = data.setdefault("env", {})
        if env0.get(PROFILE_ENV) != profile:
            env0[PROFILE_ENV] = profile
            changed.append(f"env.{PROFILE_ENV}={profile}")

    hooks = data.setdefault("hooks", {})

    pre = hooks.setdefault("PreToolUse", [])
    if not has_command(pre, PUSH_CMD):
        pre.append(hook_entry(PUSH_CMD, "Checking protected-branch push guard...", matcher="Bash"))
        changed.append("hooks.PreToolUse: block_protected_push.py")

    stop = hooks.setdefault("Stop", [])
    if not has_command(stop, REVIEW_CMD):
        stop.append(hook_entry(REVIEW_CMD, "Checking material-change review gate..."))
        changed.append("hooks.Stop: require_material_review.py")
    if not has_command(stop, TELEMETRY_CMD):
        stop.append(hook_entry(TELEMETRY_CMD, "Recording Groundwork task telemetry...", timeout=10))
        changed.append("hooks.Stop: groundwork_telemetry.py")

    # Per-tool-call telemetry (Usage Telemetry, added alongside the per-turn Stop record above):
    # same script, same file, two more events — fires on every tool call, so matcher="" (every
    # tool) and a short timeout, since this must never add noticeable latency to a tool call.
    post = hooks.setdefault("PostToolUse", [])
    if not has_command(post, TELEMETRY_CMD):
        post.append(hook_entry(TELEMETRY_CMD, "Recording Groundwork tool-call telemetry...", matcher="", timeout=5))
        changed.append("hooks.PostToolUse: groundwork_telemetry.py")
    post_fail = hooks.setdefault("PostToolUseFailure", [])
    if not has_command(post_fail, TELEMETRY_CMD):
        post_fail.append(hook_entry(TELEMETRY_CMD, "Recording Groundwork tool-call telemetry...", matcher="", timeout=5))
        changed.append("hooks.PostToolUseFailure: groundwork_telemetry.py")

    start = hooks.setdefault("SessionStart", [])
    if not has_command(start, SNAPSHOT_CMD):
        start.append(hook_entry(SNAPSHOT_CMD, "Building Groundwork project snapshot...", timeout=10))
        changed.append("hooks.SessionStart: groundwork_session_snapshot.py")

    for event, matcher, timeout, message in TASK_GATE_EVENTS:
        groups = hooks.setdefault(event, [])
        if not has_command(groups, TASK_GATE_CMD):
            groups.append(hook_entry(TASK_GATE_CMD, message, matcher=matcher, timeout=timeout))
            changed.append(f"hooks.{event}: groundwork_task_gate.py")
    for event, timeout, message in REPLY_CHECK_EVENTS:
        groups = hooks.setdefault(event, [])
        if not has_command(groups, REPLY_CHECK_CMD):
            groups.append(hook_entry(REPLY_CHECK_CMD, message, timeout=timeout))
            changed.append(f"hooks.{event}: groundwork_reply_check.py")
    for event, timeout, message in BRIEF_EVENTS:
        groups = hooks.setdefault(event, [])
        if not has_command(groups, BRIEF_CMD):
            groups.append(hook_entry(BRIEF_CMD, message, timeout=timeout))
            changed.append(f"hooks.{event}: groundwork_brief.py")
    for event in RETIRED_TASK_GATE_EVENTS:
        if has_command(hooks.get(event, []), TASK_GATE_CMD):
            drop_command(hooks, event, TASK_GATE_CMD)
            changed.append(f"hooks.{event}: removed retired groundwork_task_gate.py entry")
    # An earlier install into this non-default config directory named `~/.claude` in its hook commands, so those
    # entries ran the default directory's hooks. They are replaced by the entries above.
    for cmd in legacy_commands():
        for event in list(hooks):
            if has_command(hooks.get(event, []), cmd):
                drop_command(hooks, event, cmd)
                changed.append(f"hooks.{event}: removed entry naming the default config directory ({cmd})")

    permissions = data.setdefault("permissions", {})
    deny = permissions.setdefault("deny", [])
    for rule in GROUNDWORK_DENY:
        if rule not in deny:
            deny.append(rule)
            changed.append(f"permissions.deny: {rule}")

    env = data.setdefault("env", {})
    for key, value in GROUNDWORK_ENV_DEFAULTS.items():
        if key not in env:
            env[key] = value
            changed.append(f"env.{key}={value}")
    if agent_teams and AGENT_TEAMS_ENV not in env:
        env[AGENT_TEAMS_ENV] = "1"
        changed.append(f"env.{AGENT_TEAMS_ENV}=1 (opt-in)")

    plugin_configs = data.setdefault("pluginConfigs", {})
    ecc_config = plugin_configs.setdefault("ecc@ecc", {}).setdefault("options", {})
    if "hook_profile" not in ecc_config:
        ecc_config["hook_profile"] = "standard"
        changed.append("pluginConfigs['ecc@ecc'].options.hook_profile=standard")

    if "statusLine" not in data or (isinstance(data["statusLine"], dict)
                                    and data["statusLine"].get("command") in _older_forms(STATUSLINE_CMD)):
        data["statusLine"] = dict(STATUSLINE_VALUE)
        changed.append(f"statusLine={STATUSLINE_CMD}")

    if "outputStyle" not in data:
        data["outputStyle"] = OUTPUT_STYLE_VALUE
        changed.append(f"outputStyle={OUTPUT_STYLE_VALUE}")

    return changed


def main() -> None:
    agent_teams, path = parse_args(sys.argv[1:])
    path.parent.mkdir(parents=True, exist_ok=True)

    data = {}
    if path.exists():
        text = path.read_text().strip()
        if text:
            data = json.loads(text)

    changed = merge(data, agent_teams=agent_teams, profile=PROFILE_OPT["value"])
    write_atomic(path, json.dumps(data, indent=2) + "\n")

    if any(c.startswith("outputStyle=") for c in changed):
        # merge() just set outputStyle because the key was absent -> Groundwork owns this
        # write; record it so unmerge can later prove ownership instead of guessing from value.
        owned_path = ownership_path(path)
        owned = read_owned(owned_path)
        owned["outputStyle"] = data["outputStyle"]
        write_owned(owned_path, owned)

    if changed:
        print(f"Updated {path}:")
        for c in changed:
            print(f"  + {c}")
    else:
        print(f"{path} already has all Groundwork entries — nothing to do.")


if __name__ == "__main__":
    main()
