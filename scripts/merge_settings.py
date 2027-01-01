#!/usr/bin/env python3
"""Merge Groundwork's required settings.json entries into an existing Claude Code
settings file, without touching anything else the user has configured.

Idempotent: safe to run repeatedly (on install, update, or re-run). Never overwrites
the file wholesale — only adds/updates the specific keys Groundwork owns:
  - hooks.PreToolUse / hooks.Stop / hooks.SessionStart / hooks.PostToolUse /
    hooks.PostToolUseFailure / hooks.UserPromptSubmit / hooks.Notification:
    appends Groundwork's twenty hook entries (ten hook scripts;
    groundwork_telemetry.py is registered three times — Stop for its per-turn
    record, PostToolUse/PostToolUseFailure for its per-tool-call record —
    groundwork_task_gate.py four times, see TASK_GATE_EVENTS,
    groundwork_reply_check.py twice, see REPLY_CHECK_EVENTS, and
    groundwork_brief.py three times, see BRIEF_EVENTS, and
    groundwork_autopilot.py three times, see AUTOPILOT_EVENTS) if not already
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
  - outputStyle: set to Groundwork's "Evidence First" style (output-styles/evidence-first.md, installed by
    install.sh) ONLY if the key is entirely absent, or if it still holds a value an earlier
    Groundwork install set (the sidecar below proves it) — a user's own outputStyle (any
    value Groundwork did not set) is never touched.

outputStyle ownership: unlike statusLine (Groundwork's own absolute script path, which a
user could not plausibly set independently), a style name such as "Evidence First" (or the
built-in "Concise" that Groundwork 2.6 set) is one a user could reasonably have selected
before ever installing Groundwork. Value-equality alone (the pattern every other key here uses) cannot tell
"the user already had Concise" from "Groundwork set Concise" — so whenever merge() sets
outputStyle because the key was absent, a small sidecar file next to settings.json
(<settings.json>.groundwork-owned.json) records that Groundwork made that specific write.
unmerge_settings.py only removes outputStyle when this sidecar confirms Groundwork set it
AND the current value still matches — never from value-equality alone. This is not a
general settings-ownership framework: it exists for this one collision-prone key.

Usage: python3 merge_settings.py [--agent-teams] [path to settings.json]
       (default path: ~/.claude/settings.json)
"""
from __future__ import annotations
import json
import os
import re
import shlex
import stat
import sys
from pathlib import Path

MIN_PYTHON = (3, 10)


def hook_python() -> str:
    """The interpreter written into every hook command: $GROUNDWORK_PYTHON when set (install.sh sets it to the
    `python3` it checked), else the interpreter running this script. Claude Code runs hook commands through `sh -c`
    with its own PATH, where a bare `python3` can be an older system Python, so the command names it absolutely."""
    return os.environ.get("GROUNDWORK_PYTHON") or sys.executable


def config_prefix() -> str:
    """How hook commands name the config directory: `~/.claude` for the default one, else the quoted absolute path
    of $CLAUDE_CONFIG_DIR, so an install into another config directory runs its own hooks."""
    cdir = os.environ.get("CLAUDE_CONFIG_DIR")
    if not cdir or os.path.realpath(os.path.expanduser(cdir)) == os.path.realpath(os.path.expanduser("~/.claude")):
        return "~/.claude"
    return shlex.quote(os.path.abspath(os.path.expanduser(cdir)))


PY = shlex.quote(hook_python())
P = config_prefix()
# The mandatory controls run through groundwork_guard.py, which blocks when a control prints output that is not a
# JSON object (onFailure "block" does not cover malformed output with exit 0, and does not apply on Stop).
GUARD = f"{PY} {P}/hooks/groundwork_guard.py"
PUSH_CMD = f"{GUARD} {P}/hooks/block_protected_push.py"
# The Stop review gate cannot use onFailure (Claude Code ignores it on Stop), so a hook that fails to run is turned
# into a block decision by the shell.
REVIEW_FALLBACK = (" || { rc=$?; printf '{\"decision\":\"block\",\"reason\":\"Groundwork review gate "
                   "(require_material_review.py) failed to run (exit %s), so finishing is blocked. Run groundwork "
                   "doctor and fix the hook, then finish.\"}\\n' \"$rc\"; }")
REVIEW_CMD = f"{GUARD} --stop {P}/hooks/require_material_review.py{REVIEW_FALLBACK}"
SNAPSHOT_CMD = f"{PY} {P}/hooks/groundwork_session_snapshot.py"
HEALTH_CMD = f"{PY} {P}/hooks/groundwork_health.py --session-start"
TELEMETRY_CMD = f"{PY} {P}/hooks/groundwork_telemetry.py"
USAGE_CMD = f"{PY} {P}/hooks/groundwork_usage.py"  # per-request token usage
# Task tracking (openspec/changes/add-task-lifecycle-gate/): one script on four events. UserPromptSubmit records the
# task; PreToolUse asks the owner before a sensitive action (matcher "" so a new tool cannot slip past); PostToolUse
# and PostToolUseFailure record evidence. Older installs also registered UserPromptExpansion; merge removes it.
TASK_GATE_CMD = f"{PY} {P}/hooks/groundwork_task_gate.py"
TASK_GATE_GUARDED_CMD = f"{GUARD} {P}/hooks/groundwork_task_gate.py"  # its PreToolUse entry
TASK_GATE_EVENTS = (  # (event, matcher, timeout seconds, status message)
    ("UserPromptSubmit", None, 30, "Groundwork task intake..."),
    ("PreToolUse", "", 10, "Groundwork authorization check..."),
    ("PostToolUse", "", 20, "Groundwork task evidence..."),
    ("PostToolUseFailure", "Bash", 20, "Groundwork task evidence..."),
)
RETIRED_TASK_GATE_EVENTS = ("UserPromptExpansion",)
# Reply format check (feature 6 of openspec/changes/core-evidence-continuity): a format reminder at prompt time and
# a once-only check of the final reply at Stop.
REPLY_CHECK_CMD = f"{PY} {P}/hooks/groundwork_reply_check.py"
REPLY_CHECK_EVENTS = (  # (event, timeout seconds, status message)
    ("UserPromptSubmit", 5, "Groundwork reply format reminder..."),
    ("Stop", 10, "Checking Groundwork reply format..."),
)
# Per-task brief (feature 3 of openspec/changes/core-evidence-continuity): reload at session start, snapshot before
# compaction and after tool-using turns, and one request per session for Goal/Next step.
BRIEF_CMD = f"{PY} {P}/hooks/groundwork_brief.py"
BRIEF_EVENTS = (  # (event, timeout seconds, status message)
    ("SessionStart", 10, "Loading Groundwork task brief..."),
    ("PreCompact", 10, "Saving Groundwork task brief..."),
    ("Stop", 10, "Updating Groundwork task brief..."),
)
# Autopilot session hook (docs/AUTOPILOT.md): records a pending permission prompt of an Autopilot session and clears
# it on the next tool result; exits at once outside an Autopilot session (GROUNDWORK_AUTOPILOT unset).
AUTOPILOT_CMD = f"{PY} {P}/hooks/groundwork_autopilot.py hook"
AUTOPILOT_EVENTS = (  # (event, matcher, timeout seconds, status message)
    ("Notification", "permission_prompt", 5, "Groundwork Autopilot status..."),
    ("PostToolUse", "", 5, "Groundwork Autopilot status..."),
    ("PostToolUseFailure", "", 5, "Groundwork Autopilot status..."),
)
STATUSLINE_CMD = "python3 ~/.claude/groundwork/bin/groundwork_statusline.py"
STATUSLINE_VALUE = {"type": "command", "command": STATUSLINE_CMD}
# Built-in Claude Code output style (code.claude.com/docs/en/output-styles) that leads with the
# result and drops preamble/narration/recaps, while keeping full detail for anything needed to act
# safely (errors, failing tests, security warnings, destructive-action confirmations). Case-sensitive.
OUTPUT_STYLE_VALUE = "Evidence First"  # the `name:` in output-styles/evidence-first.md
# Values earlier Groundwork releases set; replaced on upgrade only when the sidecar proves Groundwork set them.
LEGACY_OUTPUT_STYLE_VALUES = ("Concise",)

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


def hook_entry(command: str, status_message: str, matcher: str | None = None, timeout: int | None = None,
               on_failure: str | None = None) -> dict:
    entry = {"type": "command", "command": command, "statusMessage": status_message}
    if timeout is not None:
        entry["timeout"] = timeout
    if on_failure is not None:
        entry["onFailure"] = on_failure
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


GROUNDWORK_HOOK_SCRIPTS = ("block_protected_push.py", "require_material_review.py", "groundwork_session_snapshot.py",
                           "groundwork_health.py", "groundwork_telemetry.py", "groundwork_task_gate.py",
                           "groundwork_reply_check.py", "groundwork_brief.py", "groundwork_usage.py",
                           "groundwork_autopilot.py")
_GROUNDWORK_SCRIPT_RE = re.compile(r"/hooks/(" + "|".join(re.escape(n) for n in GROUNDWORK_HOOK_SCRIPTS)
                                   + r")(?=[\s'\"]|$)")


def groundwork_script(command) -> str | None:
    """The Groundwork hook script a hook command runs, whatever interpreter or config prefix it was written with."""
    m = _GROUNDWORK_SCRIPT_RE.search(command) if isinstance(command, str) else None
    return m.group(1) if m else None


def desired_hooks() -> list:
    """Every Groundwork hook entry: (event, matcher, command, status message, timeout, onFailure). The PreToolUse
    entries of the mandatory controls carry onFailure "block" and run through groundwork_guard.py: a control that
    cannot start, crashes, times out or prints output that is not a JSON object blocks the tool call."""
    out = [
        ("PreToolUse", "Bash", PUSH_CMD, "Checking protected-branch push guard...", None, "block"),
        ("Stop", None, REVIEW_CMD, "Checking material-change review gate...", None, None),
        ("Stop", None, TELEMETRY_CMD, "Recording Groundwork task telemetry...", 10, None),
        ("Stop", None, USAGE_CMD, "Recording Groundwork token usage...", 30, None),
        # Per-tool-call telemetry: matcher "" (every tool) and a short timeout, so it never adds noticeable latency.
        ("PostToolUse", "", TELEMETRY_CMD, "Recording Groundwork tool-call telemetry...", 5, None),
        ("PostToolUseFailure", "", TELEMETRY_CMD, "Recording Groundwork tool-call telemetry...", 5, None),
        ("SessionStart", None, SNAPSHOT_CMD, "Building Groundwork project snapshot...", 10, None),
        ("SessionStart", None, HEALTH_CMD, "Checking Groundwork hook health...", 30, None),
    ]
    for event, matcher, timeout, message in TASK_GATE_EVENTS:
        if event == "PreToolUse":
            out.append((event, matcher, TASK_GATE_GUARDED_CMD, message, timeout, "block"))
        else:
            out.append((event, matcher, TASK_GATE_CMD, message, timeout, None))
    for event, timeout, message in REPLY_CHECK_EVENTS:
        out.append((event, None, REPLY_CHECK_CMD, message, timeout, None))
    for event, timeout, message in BRIEF_EVENTS:
        out.append((event, None, BRIEF_CMD, message, timeout, None))
    for event, matcher, timeout, message in AUTOPILOT_EVENTS:
        out.append((event, matcher, AUTOPILOT_CMD, message, timeout, None))
    return out


def has_entry(entries: list, command: str, on_failure: str | None) -> bool:
    return any(h.get("command") == command and h.get("onFailure") == on_failure
               for group in entries for h in group.get("hooks", []))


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


def merge(data: dict, agent_teams: bool = False, profile: str | None = None,
          owned_output_style: str | None = None) -> list[str]:
    """Apply Groundwork's additive merge to a settings dict in place; return the change list."""
    changed = []
    if profile:
        env0 = data.setdefault("env", {})
        if env0.get(PROFILE_ENV) != profile:
            env0[PROFILE_ENV] = profile
            changed.append(f"env.{PROFILE_ENV}={profile}")

    hooks = data.setdefault("hooks", {})
    wanted = desired_hooks()
    keep = {(event, cmd, of) for event, _m, cmd, _msg, _t, of in wanted}
    # Groundwork entries that differ from the current ones (an earlier interpreter, config prefix, event or failure
    # rule) are replaced, so an upgrade never leaves a hook that runs under bare `python3` or fails open.
    for event in list(hooks):
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        for group in groups:
            for h in list(group.get("hooks", [])):
                script = groundwork_script(h.get("command"))
                if script and (event, h.get("command"), h.get("onFailure")) not in keep:
                    group["hooks"].remove(h)
                    changed.append(f"hooks.{event}: replaced earlier {script} entry")
        hooks[event] = [g for g in groups if g.get("hooks")]
        if not hooks[event]:
            del hooks[event]
    for event, matcher, cmd, message, timeout, on_failure in wanted:
        groups = hooks.setdefault(event, [])
        if not has_entry(groups, cmd, on_failure):
            groups.append(hook_entry(cmd, message, matcher=matcher, timeout=timeout, on_failure=on_failure))
            changed.append(f"hooks.{event}: {groundwork_script(cmd)}")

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

    if "statusLine" not in data:
        data["statusLine"] = dict(STATUSLINE_VALUE)
        changed.append(f"statusLine={STATUSLINE_CMD}")

    if "outputStyle" not in data:
        data["outputStyle"] = OUTPUT_STYLE_VALUE
        changed.append(f"outputStyle={OUTPUT_STYLE_VALUE}")
    elif (owned_output_style is not None and data["outputStyle"] == owned_output_style
          and owned_output_style in LEGACY_OUTPUT_STYLE_VALUES):
        data["outputStyle"] = OUTPUT_STYLE_VALUE
        changed.append(f"outputStyle={OUTPUT_STYLE_VALUE} (was {owned_output_style}, set by an earlier Groundwork)")

    return changed


def main() -> None:
    agent_teams, path = parse_args(sys.argv[1:])
    path.parent.mkdir(parents=True, exist_ok=True)

    data = {}
    if path.exists():
        text = path.read_text().strip()
        if text:
            data = json.loads(text)

    owned_path = ownership_path(path)
    changed = merge(data, agent_teams=agent_teams, profile=PROFILE_OPT["value"],
                    owned_output_style=read_owned(owned_path).get("outputStyle"))
    write_atomic(path, json.dumps(data, indent=2) + "\n")

    if any(c.startswith("outputStyle=") for c in changed):
        # merge() just set outputStyle because the key was absent -> Groundwork owns this
        # write; record it so unmerge can later prove ownership instead of guessing from value.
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
