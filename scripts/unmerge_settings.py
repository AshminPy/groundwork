#!/usr/bin/env python3
"""Reverse of merge_settings.py — removes exactly the entries Groundwork's installer
added, leaving everything else in settings.json untouched. See merge_settings.py for
the list of keys this owns.

CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS is removed only when --agent-teams is passed AND
its value is "1" (the value the installer sets) — the installer cannot tell a value it
set from one the user set, so by default it leaves it alone and says so.

Known limitation (stateless by design — no Groundwork bookkeeping key is written into
settings.json): a value you had set yourself that equals what the installer sets is
removed on unmerge — a permissions.deny rule that is also one of Groundwork's rules
(e.g. "Bash(sudo *)"), an env default with the same value, or
pluginConfigs["ecc@ecc"].options.hook_profile == "standard". Re-add it afterwards if you
want to keep it. The merge side never duplicates or overwrites such a value.

outputStyle is the one exception to that stateless limitation: "Concise" is a plain
built-in style name a user could plausibly have already chosen before installing
Groundwork, unlike the other keys above (Groundwork's own absolute script paths and
deny/env values a user is unlikely to coincidentally duplicate). outputStyle is removed
only when the sidecar file merge_settings.py writes next to settings.json
(<settings.json>.groundwork-owned.json) confirms Groundwork itself set it AND the current
value still matches that record — never from value-equality alone. A pre-existing
outputStyle == "Concise" that predates Groundwork (no sidecar record) always survives
unmerge unchanged.

Usage: python3 unmerge_settings.py [--agent-teams] [path to settings.json]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge_settings import (  # noqa: E402  (must follow the sys.path insert)
    AGENT_TEAMS_ENV,
    PROFILE_ENV,
    LEGACY_DENY,
    GROUNDWORK_ENV_DEFAULTS,
    PUSH_CMD,
    REVIEW_CMD,
    SNAPSHOT_CMD,
    OUTPUT_STYLE_VALUE,
    STATUSLINE_VALUE,
    RETIRED_TASK_GATE_EVENTS,
    REPLY_CHECK_CMD,
    REPLY_CHECK_EVENTS,
    BRIEF_CMD,
    BRIEF_EVENTS,
    TASK_GATE_CMD,
    TASK_GATE_EVENTS,
    drop_command,
    drop_default_forms,
    TELEMETRY_CMD,
    ownership_path,
    parse_args,
    read_owned,
    write_atomic,
    write_owned,
)


def remove_hook(hooks: dict, event: str, target_command: str, removed: list) -> None:
    if drop_command(hooks, event, target_command):
        removed.append(f"hooks.{event}: {target_command}")


def unmerge(data: dict, agent_teams: bool = False, owns_output_style: bool = False,
            owned_rules: dict | None = None) -> list[str]:
    """Remove Groundwork-owned entries from a settings dict in place; return what was removed.
    owns_output_style defaults to False (no proof of ownership -> never delete) — the caller
    (main()) passes True only when the sidecar ownership record confirms Groundwork itself set
    outputStyle and the current value still matches it. owned_rules ({"ask": [...], "allow": [...]},
    from the same sidecar) names the ask/allow rules Groundwork added; only those are removed."""
    removed: list = drop_default_forms(data)

    hooks = data.get("hooks", {})
    remove_hook(hooks, "PreToolUse", PUSH_CMD, removed)
    remove_hook(hooks, "Stop", REVIEW_CMD, removed)
    remove_hook(hooks, "Stop", TELEMETRY_CMD, removed)
    remove_hook(hooks, "PostToolUse", TELEMETRY_CMD, removed)
    remove_hook(hooks, "PostToolUseFailure", TELEMETRY_CMD, removed)
    remove_hook(hooks, "SessionStart", SNAPSHOT_CMD, removed)
    for event, _matcher, _timeout, _message in TASK_GATE_EVENTS:
        remove_hook(hooks, event, TASK_GATE_CMD, removed)
    for event in RETIRED_TASK_GATE_EVENTS:
        remove_hook(hooks, event, TASK_GATE_CMD, removed)
    for event, _timeout, _message in REPLY_CHECK_EVENTS:
        remove_hook(hooks, event, REPLY_CHECK_CMD, removed)
    for event, _timeout, _message in BRIEF_EVENTS:
        remove_hook(hooks, event, BRIEF_CMD, removed)
    if "hooks" in data and not data["hooks"]:
        del data["hooks"]

    permissions = data.get("permissions", {})
    if not isinstance(permissions, dict):
        permissions = {}
    owned_rules = owned_rules if isinstance(owned_rules, dict) else {}

    def recorded(name: str) -> list[str]:
        value = owned_rules.get(name, [])
        return [r for r in value if isinstance(r, str)] if isinstance(value, list) else []

    # Deny: the rules this install recorded adding, plus the ten 2.6 rules that were added without a record.
    recorded_deny = recorded("deny")
    deny_targets = recorded_deny + [r for r in LEGACY_DENY if r not in recorded_deny]
    targets = {"deny": deny_targets, **{name: recorded(name) for name in ("ask", "allow")}}
    for name, rules in targets.items():
        current = permissions.get(name, [])
        if not isinstance(current, list):
            continue
        for rule in rules:
            if rule in current:
                current.remove(rule)
                removed.append(f"permissions.{name}: {rule}")
        if "permissions" in data and name in permissions and not current:
            del permissions[name]
    if "permissions" in data and not permissions:
        del data["permissions"]

    env = data.get("env", {})
    for key, value in GROUNDWORK_ENV_DEFAULTS.items():
        if env.get(key) == value:
            del env[key]
            removed.append(f"env.{key}")
    if PROFILE_ENV in env:  # Groundwork's own key, always removed with Groundwork
        del env[PROFILE_ENV]
        removed.append(f"env.{PROFILE_ENV}")
    if agent_teams and env.get(AGENT_TEAMS_ENV) == "1":
        del env[AGENT_TEAMS_ENV]
        removed.append(f"env.{AGENT_TEAMS_ENV}")
    if "env" in data and not env:
        del data["env"]

    if data.get("statusLine") == STATUSLINE_VALUE:
        del data["statusLine"]
        removed.append("statusLine")

    if owns_output_style and data.get("outputStyle") == OUTPUT_STYLE_VALUE:
        del data["outputStyle"]
        removed.append("outputStyle")

    plugin_configs = data.get("pluginConfigs", {})
    ecc = plugin_configs.get("ecc@ecc", {})
    options = ecc.get("options", {}) if isinstance(ecc, dict) else {}
    if options.get("hook_profile") == "standard":
        del options["hook_profile"]
        removed.append("pluginConfigs['ecc@ecc'].options.hook_profile")
    if isinstance(ecc, dict) and "options" in ecc and not options:
        del ecc["options"]
    if "ecc@ecc" in plugin_configs and not ecc:
        del plugin_configs["ecc@ecc"]
    if "pluginConfigs" in data and not plugin_configs:
        del data["pluginConfigs"]

    return removed


def main() -> None:
    agent_teams, path = parse_args(sys.argv[1:])
    if not path.exists():
        print(f"{path} does not exist — nothing to remove.")
        return

    data = json.loads(path.read_text().strip() or "{}")

    owned_path = ownership_path(path)
    owned = read_owned(owned_path)
    owns_output_style = "outputStyle" in owned and data.get("outputStyle") == owned["outputStyle"]
    removed = unmerge(data, agent_teams=agent_teams, owns_output_style=owns_output_style,
                      owned_rules=owned.get("rules") if isinstance(owned.get("rules"), dict) else {})

    write_atomic(path, json.dumps(data, indent=2) + "\n")

    if "rules" in owned:  # consumed above: the recorded rules were Groundwork's to remove
        del owned["rules"]
        write_owned(owned_path, owned)
    if "outputStyle" in owned:
        # The ownership record's job ends with this pass: either it was just consumed (removed
        # above), or the current value no longer matches it (the user changed it since install,
        # so it is now stale and no longer describes anything Groundwork controls). Either way,
        # forget it rather than leave a stale claim of ownership behind.
        del owned["outputStyle"]
        write_owned(owned_path, owned)

    if removed:
        print(f"Updated {path}:")
        for r in removed:
            print(f"  - {r}")
    else:
        print(f"No Groundwork entries found in {path}.")
    if not agent_teams and data.get("env", {}).get(AGENT_TEAMS_ENV) is not None:
        print(f"Left env.{AGENT_TEAMS_ENV} in place (pass --agent-teams to remove a value of \"1\").")


if __name__ == "__main__":
    main()
