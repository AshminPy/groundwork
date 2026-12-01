#!/usr/bin/env python3
"""Groundwork central policy: the company base (policy/groundwork-policy.json) plus an optional personal layer
(policy.personal.json beside the installed policy) hold the permission rules Groundwork installs. The personal layer
only adds rules and approvals and never reaches managed settings.

  deny      never runs (also staged for managed settings, which no other settings level can override)
  ask       runs only after the owner approves (native backup; the task gate is the parser-based check)
  allow     everything else runs: the bare `Bash` rule, plus read-only commands because auto mode ignores a bare
            `Bash` allow
  approved  hooks (by script file name) and plugins (name@marketplace) outside Groundwork that the owner accepts;
            doctor reports only the ones not listed

Commands (all take --policy PATH and --settings PATH):
  show      print the policy
  doctor    read-only drift report; exit 0 when there is no drift, 1 otherwise (--summary: one line)
  apply     add missing policy rules to the settings file; --prune also removes Bash allow/ask rules the policy
            does not list, and --include-deny extends that to deny rules (a backup is written first); non-Bash
            rules and hooks are never removed
  managed   stage a managed-settings file whose permissions.deny keeps every existing managed deny rule and adds
            the company base's, with permissions.disableBypassPermissionsMode "disable" (other keys are kept), and
            print the sudo command that installs it; never writes the system path itself

Spec: openspec/changes/gw-2-add-central-groundwork-policy-one/.
"""
import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LISTS = ("deny", "ask", "allow")
RULE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]*(\(.+\))?$", re.S)
LOCK_SWITCHES = ("allowManagedHooksOnly", "allowManagedPermissionRulesOnly")
# code.claude.com/docs/en/permissions: a managed "disable" here cannot be overridden by any other level.
BYPASS_KEY, BYPASS_VALUE = "disableBypassPermissionsMode", "disable"
# Hook scripts merge_settings.py registers; tests/test_policy.py checks these match its command constants exactly.
GROUNDWORK_HOOK_FILES = frozenset({
    "block_protected_push.py", "require_material_review.py", "groundwork_session_snapshot.py",
    "groundwork_telemetry.py", "groundwork_task_gate.py", "groundwork_reply_check.py", "groundwork_brief.py",
})
DEFAULT_CONFIG_DIR = "~/.claude"


def config_prefix() -> str:
    """Config directory as written into hook commands: `~/.claude` by default, else the absolute CLAUDE_CONFIG_DIR."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    if not configured:
        return DEFAULT_CONFIG_DIR
    path = os.path.abspath(os.path.expanduser(configured))
    if path == os.path.abspath(os.path.expanduser(DEFAULT_CONFIG_DIR)):
        return DEFAULT_CONFIG_DIR
    return shlex.quote(path)


CONFIG_PREFIX = config_prefix()
GROUNDWORK_HOOK_COMMANDS = frozenset(f"python3 {CONFIG_PREFIX}/hooks/{name}" for name in GROUNDWORK_HOOK_FILES)
# A Groundwork hook still naming the default config directory is Groundwork's own script, not a foreign hook.
KNOWN_HOOK_COMMANDS = GROUNDWORK_HOOK_COMMANDS | frozenset(
    f"python3 {DEFAULT_CONFIG_DIR}/hooks/{name}" for name in GROUNDWORK_HOOK_FILES)
# The ten deny rules Groundwork 2.6 added without an ownership record; unmerge removes these as 2.6 did.
LEGACY_DENY = (
    "Bash(sudo *)", "Bash(rm -rf /*)", "Bash(rm -rf ~*)", "Bash(chmod -R 777 *)", "Bash(chmod 777 *)",
    "Bash(git push --force*)", "Bash(git push -f *)", "Bash(dd *)", "Bash(mkfs*)", "Bash(diskutil erase*)",
)
SHELL_META = re.compile(r"[;&|`<>\n]|\$\(")
INTERPRETERS = frozenset({"bash", "sh", "zsh", "python3", "python", "node"})
# The only expansions an approved hook path may start with (doctor reports a settings env that sets HOME).
HOME_PREFIXES = ("$HOME/", "${HOME}/", "~/")
SAFE_WORD = re.compile(r"^[A-Za-z0-9_./@%+:,=-]+$")


class PolicyError(Exception):
    pass


def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))


def default_policy_path() -> Path:
    """Repository layout (scripts/ next to policy/) first, then the installed layout (groundwork/bin/ next to
    groundwork/policy.json)."""
    env = os.environ.get("GROUNDWORK_POLICY")
    if env:
        return Path(env)
    repo = HERE.parent / "policy" / "groundwork-policy.json"
    return repo if repo.is_file() else HERE.parent / "policy.json"


def managed_settings_path() -> Path:
    env = os.environ.get("GROUNDWORK_MANAGED_SETTINGS")
    if env:
        return Path(env)
    if sys.platform == "darwin":
        return Path("/Library/Application Support/ClaudeCode/managed-settings.json")
    return Path("/etc/claude-code/managed-settings.json")


def default_personal_path() -> Path:
    """The optional personal layer: rules and approved extensions one engineer adds on top of the company base."""
    env = os.environ.get("GROUNDWORK_POLICY_PERSONAL")
    return Path(env) if env else claude_dir() / "groundwork" / "policy.personal.json"


def read_layer(path: Path) -> dict:
    """Parse and validate one policy file: {deny, ask, allow, hooks, plugins}."""
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        raise PolicyError(f"policy file not found: {path}")
    except (OSError, ValueError) as e:
        raise PolicyError(f"policy file unreadable: {path}: {e}")
    if not isinstance(data, dict):
        raise PolicyError(f"policy must be a JSON object: {path}")
    layer: dict = {}
    for name in LISTS:
        rules = data.get(name, [])
        if not isinstance(rules, list):
            raise PolicyError(f"policy '{name}' must be a list: {path}")
        for rule in rules:
            if not isinstance(rule, str) or not rule.strip() or not RULE_RE.match(rule):
                raise PolicyError(f"policy '{name}' has an invalid rule: {rule!r} ({path})")
        layer[name] = list(rules)
    approved = data.get("approved", {})
    if not isinstance(approved, dict) or set(approved) - {"hooks", "plugins"}:
        raise PolicyError(f"policy 'approved' must be an object with only 'hooks' and 'plugins': {path}")
    for key in ("hooks", "plugins"):
        items = approved.get(key, [])
        if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() and "/" not in x for x in items):
            raise PolicyError(f"policy 'approved.{key}' must be a list of names (no paths): {path}")
        layer[key] = list(items)
    return layer


CONFIG_DIR_RULE = re.compile(r"^(Read|Edit|Write)\(~/\.claude/(.+)\)$")


def config_dir_pattern() -> str | None:
    """The permission-rule path prefix for a non-default CLAUDE_CONFIG_DIR: `~/x` under the home directory, else the
    `//abs` absolute form (code.claude.com/docs/en/permissions, "How path patterns match"); None for ~/.claude."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    if not configured:
        return None
    path = os.path.realpath(os.path.expanduser(configured))
    home = os.path.realpath(os.path.expanduser("~"))
    if path == os.path.realpath(os.path.expanduser(DEFAULT_CONFIG_DIR)):
        return None
    if path.startswith(home + os.sep):
        return "~/" + os.path.relpath(path, home)
    return "/" + path


def config_dir_rules(rules: list[str]) -> list[str]:
    """For each file rule naming ~/.claude/..., the same rule for the configured config directory, so a credential
    deny follows CLAUDE_CONFIG_DIR."""
    prefix = config_dir_pattern()
    if not prefix:
        return []
    out = []
    for rule in rules:
        m = CONFIG_DIR_RULE.match(rule)
        if m:
            out.append(f"{m.group(1)}({prefix}/{m.group(2)})")
    return out


def load_policy(path: Path | None = None, personal: Path | None = None) -> dict:
    """The company base (required) plus the personal layer (optional: a missing file adds nothing, an invalid one is
    an error). The personal layer only adds rules and approvals; it cannot remove or move a base rule. Managed
    settings receive the base deny list only (base_deny)."""
    path = Path(path) if path else default_policy_path()
    personal = Path(personal) if personal else default_personal_path()
    layers = [(path, read_layer(path))]
    if personal.is_file() or personal.is_symlink():
        layers.append((personal, read_layer(personal)))
    merged: dict = {name: [] for name in (*LISTS, "hooks", "plugins")}
    seen: dict[str, str] = {}
    for _source, layer in layers:
        for name in LISTS:
            for rule in layer[name]:
                if rule in seen and seen[rule] != name:
                    raise PolicyError(f"rule {rule!r} is in both '{seen[rule]}' and '{name}'")
                if rule not in seen:
                    seen[rule] = name
                    merged[name].append(rule)
        for key in ("hooks", "plugins"):
            merged[key] += [x for x in layer[key] if x not in merged[key]]
    for name in LISTS:
        for rule in config_dir_rules(merged[name]):
            if rule in seen and seen[rule] != name:
                raise PolicyError(f"rule {rule!r} is in both '{seen[rule]}' and '{name}'")
            if rule not in seen:
                seen[rule] = name
                merged[name].append(rule)
    return {name: merged[name] for name in LISTS} | {
        "approved_hooks": merged["hooks"], "approved_plugins": merged["plugins"],
        "base_deny": list(layers[0][1]["deny"]), "path": str(path),
        "personal_path": str(personal) if len(layers) > 1 else None}


# ---- settings file helpers (shared with merge_settings.py / unmerge_settings.py) ----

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
    """Sidecar recording what Groundwork itself wrote into one settings.json (outputStyle, and the ask/allow rules
    it added because they were absent). Colocated with the settings file it tracks."""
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


def read_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text().strip()
    if not text:
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise PolicyError(f"settings file is not a JSON object: {path}")
    return data


def add_policy_rules(data: dict, policy: dict) -> tuple[list[str], dict]:
    """Add every missing policy rule to data['permissions'][list]. Returns (change lines, {list: rules added})."""
    changed: list[str] = []
    added: dict[str, list[str]] = {}
    perms = data.setdefault("permissions", {})
    if not isinstance(perms, dict):
        raise PolicyError("settings 'permissions' is not a JSON object; fix it by hand first")
    for name in LISTS:
        current = perms.setdefault(name, [])
        if not isinstance(current, list):
            raise PolicyError(f"settings 'permissions.{name}' is not a list; fix it by hand first")
        for rule in policy[name]:
            if rule not in current:
                current.append(rule)
                added.setdefault(name, []).append(rule)
                changed.append(f"permissions.{name}: {rule}")
    return changed, added


def record_added(owned: dict, added: dict) -> None:
    """Record the rules Groundwork added because they were absent, so unmerge removes only those."""
    rules = owned.setdefault("rules", {})
    for name in LISTS:
        for rule in added.get(name, []):
            if rule not in rules.setdefault(name, []):
                rules[name].append(rule)
    for name in list(rules):
        if not rules[name]:
            del rules[name]
    if not rules:
        owned.pop("rules", None)


def is_bash_rule(rule: str) -> bool:
    return rule == "Bash" or rule.startswith("Bash(")


def prune(data: dict, policy: dict, include_deny: bool = False) -> tuple[list[str], dict]:
    """Remove Bash rules the policy does not list from allow and ask (and deny only with include_deny, because
    removing a deny rule loosens security). Returns (change lines, {list: removed})."""
    changed: list[str] = []
    removed: dict[str, list[str]] = {}
    perms = data.get("permissions", {})
    for name in (LISTS if include_deny else ("ask", "allow")):
        current = perms.get(name)
        if not isinstance(current, list):
            continue
        keep = []
        for rule in current:
            if isinstance(rule, str) and is_bash_rule(rule) and rule not in policy[name]:
                removed.setdefault(name, []).append(rule)
                changed.append(f"permissions.{name}: removed {rule}")
            else:
                keep.append(rule)
        perms[name] = keep
    return changed, removed


# ---- doctor ----

def _hook_entries(data: dict):
    """(event, hook entry) for every hook entry in the settings, whatever its type."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            entries = group.get("hooks", []) if isinstance(group, dict) else []
            for h in entries if isinstance(entries, list) else [entries]:
                yield event, h


def _describe_hook(h) -> str:
    """Short text for a hook entry that is not a command hook (an http hook shows its URL)."""
    if not isinstance(h, dict):
        return f"malformed entry {str(h)[:60]}"
    kind = h.get("type", "?")
    detail = h.get("url") or h.get("prompt") or ""
    return f"type {kind} {str(detail)[:80]}".rstrip()


def approved_hook_name(command: str) -> str | None:
    """The script file name when the command is one plain invocation of a script in a `hooks/` directory
    (`[interpreter] path/hooks/<name> [args]`, no shell separators, redirects or command substitution); else None."""
    if SHELL_META.search(command):
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if words and words[0] in INTERPRETERS:
        words = words[1:]
    if not words:
        return None
    script = words[0]
    for home in HOME_PREFIXES:
        if script.startswith(home):
            script = script[len(home):]
            break
    # The script must be the first word: no environment assignment (X=…) and no option (-x, --opt=…) before it.
    # Every word is checked against a plain-character allowlist, so no expansion ($X, ${IFS}, globs) can change
    # what the shell runs.
    if (not SAFE_WORD.match(script) or "=" in script or script.startswith("-") or "/" not in script
            or Path(script).parent.name != "hooks" or not all(SAFE_WORD.match(w) for w in words[1:])):
        return None
    return Path(script).name


def is_groundwork_hook(command: str) -> bool:
    """Exactly one of the commands merge_settings.py registers, for this or the default config directory."""
    return command.strip() in KNOWN_HOOK_COMMANDS


def plugins_with_hooks(data: dict, cdir: Path) -> list[str]:
    plugins = data.get("enabledPlugins")
    enabled = [name for name, on in plugins.items() if on is True] if isinstance(plugins, dict) else []
    if not enabled:
        return []
    try:
        index = json.loads((cdir / "plugins" / "installed_plugins.json").read_text()).get("plugins", {})
    except (OSError, ValueError, AttributeError):
        index = {}
    if not isinstance(index, dict):
        index = {}
    found = []
    for name in enabled:
        for entry in index.get(name, []) if isinstance(index.get(name), list) else []:
            path = entry.get("installPath") if isinstance(entry, dict) else None
            root = Path(path) if isinstance(path, str) and path else None
            if not root or not root.is_dir():
                continue
            manifest = root / ".claude-plugin" / "plugin.json"
            declares = False
            try:
                declares = "hooks" in json.loads(manifest.read_text())
            except (OSError, ValueError, TypeError):
                pass
            if (root / "hooks" / "hooks.json").is_file() or declares:
                found.append(name)
                break
    return found


def doctor(policy: dict, settings_path: Path, managed_path: Path, cdir: Path) -> list[tuple[str, str]]:
    """(level, message) findings. Levels: DRIFT (counts toward exit 1), TODO (a pending owner step), OK."""
    out: list[tuple[str, str]] = []
    data = read_settings(settings_path)
    perms = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}
    for name in LISTS:
        current = perms.get(name) if isinstance(perms.get(name), list) else []
        for rule in policy[name]:
            if rule not in current:
                out.append(("DRIFT", f"settings {name}: missing policy rule {rule}"))
        for rule in current:
            if isinstance(rule, str) and is_bash_rule(rule) and rule not in policy[name]:
                out.append(("DRIFT", f"settings {name}: Bash rule outside the policy {rule}"))
    if perms.get("defaultMode") == "bypassPermissions":
        out.append(("DRIFT", "settings permissions.defaultMode is bypassPermissions (every prompt is skipped)"))
    if data.get("disableAllHooks") is True:
        out.append(("DRIFT", "settings disableAllHooks is true (the Groundwork gate does not run)"))
    if isinstance(data.get("env"), dict) and "HOME" in data["env"]:
        out.append(("DRIFT", "settings env sets HOME (it changes which hook scripts ~ and $HOME point to)"))
    approved_seen: set[str] = set()
    for event, h in _hook_entries(data):
        if not (isinstance(h, dict) and h.get("type", "command") == "command"
                and isinstance(h.get("command"), str) and h["command"].strip()):
            out.append(("DRIFT", f"hook that is not a Groundwork or approved command: {event} {_describe_hook(h)}"))
            continue
        command = h["command"]
        if is_groundwork_hook(command):
            continue
        name = approved_hook_name(command)
        if name and name in policy["approved_hooks"]:
            approved_seen.add(name)
        else:
            out.append(("DRIFT", f"hook outside Groundwork and not approved: {event} {command[:90]}"))
    for name in plugins_with_hooks(data, cdir):
        if name in policy["approved_plugins"]:
            approved_seen.add(name)
        else:
            out.append(("DRIFT", f"enabled plugin ships hooks and is not approved: {name}"))
    if approved_seen:
        out.append(("OK", "approved extensions in use: " + ", ".join(sorted(approved_seen))))
    if not managed_path.exists():
        out.append(("TODO", f"managed settings not installed at {managed_path} (deny rules apply from user settings "
                            "only); run: groundwork policy managed"))
    else:
        try:
            managed = json.loads(managed_path.read_text() or "{}")
        except (OSError, ValueError) as e:
            out.append(("DRIFT", f"managed settings unreadable: {managed_path}: {e}"))
        else:
            mperms = managed.get("permissions") if isinstance(managed, dict) else None
            deny = mperms.get("deny") if isinstance(mperms, dict) else None
            missing = [r for r in policy["base_deny"] if r not in (deny if isinstance(deny, list) else [])]
            if missing:
                out.append(("DRIFT", f"managed settings miss {len(missing)} policy deny rules; "
                                     "run: groundwork policy managed"))
            if not isinstance(mperms, dict) or mperms.get(BYPASS_KEY) != BYPASS_VALUE:
                out.append(("DRIFT", f"managed settings do not set permissions.{BYPASS_KEY}; "
                                     "run: groundwork policy managed"))
            for key in LOCK_SWITCHES:
                if isinstance(managed, dict) and managed.get(key):
                    out.append(("DRIFT", f"managed settings sets {key} (restricts Claude Code features)"))
    if not any(level != "OK" for level, _ in out):
        out.insert(0, ("OK", "settings and managed settings match the policy"))
    return out


# ---- commands ----

def cmd_show(args, policy) -> int:
    print(f"policy: {policy['path']}")
    print(f"personal layer: {policy['personal_path'] or 'none'}")
    for name in LISTS:
        print(f"\n{name} ({len(policy[name])})")
        for rule in policy[name]:
            print(f"  {rule}")
    for key in ("approved_hooks", "approved_plugins"):
        print(f"\n{key.replace('_', ' ')} ({len(policy[key])})")
        for item in policy[key]:
            print(f"  {item}")
    return 0


def cmd_doctor(args, policy) -> int:
    findings = doctor(policy, args.settings, managed_settings_path(), claude_dir())
    drift = sum(1 for level, _ in findings if level == "DRIFT")
    todo = sum(1 for level, _ in findings if level == "TODO")
    if args.summary:
        print(f"{drift} drift, {todo} pending" if drift or todo else "matches the policy")
    else:
        for level, msg in findings:
            print(f"{level:5}  {msg}")
        print(f"\n{drift} drift, {todo} pending (policy: {policy['path']})")
    return 1 if drift else 0


def cmd_apply(args, policy) -> int:
    path = args.settings
    data = read_settings(path)
    changed, added = add_policy_rules(data, policy)
    removed: dict = {}
    if args.prune:
        more, removed = prune(data, policy, include_deny=args.include_deny)
        changed += more
    if not changed:
        print(f"{path} already matches the policy rules — nothing to do.")
        return 0
    if path.exists():
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = path.with_name(f"{path.name}.bak-policy-{stamp}")
        shutil.copy2(path, backup)
        print(f"backup: {backup}")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps(data, indent=2) + "\n")
    owned_path = ownership_path(path)
    owned = read_owned(owned_path)
    rules = owned.setdefault("rules", {})
    for name, gone in removed.items():
        if name in rules:
            rules[name] = [r for r in rules[name] if r not in gone]
    record_added(owned, added)  # also drops emptied lists
    write_owned(owned_path, owned)
    print(f"Updated {path}:")
    for c in changed:
        print(f"  {'-' if ': removed ' in c else '+'} {c}")
    return 0


def cmd_managed(args, policy) -> int:
    target = managed_settings_path()
    current: dict = {}
    if target.exists():
        try:
            current = json.loads(target.read_text() or "{}")
        except (OSError, ValueError) as e:
            print(f"managed: cannot read {target}: {e}; nothing staged", file=sys.stderr)
            return 1
        if not isinstance(current, dict):
            print(f"managed: {target} is not a JSON object; nothing staged", file=sys.stderr)
            return 1
    staged = json.loads(json.dumps(current))
    if "permissions" in staged and not isinstance(staged["permissions"], dict):
        print(f"managed: {target} has a non-object 'permissions'; nothing staged", file=sys.stderr)
        return 1
    perms = staged.setdefault("permissions", {})
    existing = perms.get("deny", [])
    if not isinstance(existing, list):
        print(f"managed: {target} has a non-list 'permissions.deny'; nothing staged", file=sys.stderr)
        return 1
    # Keep every deny rule already there (an organisation's own), then add the company base's (never the personal
    # layer's), and turn off bypassPermissions mode.
    perms["deny"] = existing + [r for r in policy["base_deny"] if r not in existing]
    perms[BYPASS_KEY] = BYPASS_VALUE
    out = Path(args.out) if args.out else claude_dir() / "groundwork" / "managed-settings.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out, json.dumps(staged, indent=2) + "\n")
    os.chmod(out, 0o644)
    print(f"staged: {out} ({len(perms['deny'])} deny rules: {len(existing)} kept, "
          f"{len(perms['deny']) - len(existing)} from the policy)")
    print("install it yourself (needs your password; Claude cannot run sudo):")
    print(f"  sudo mkdir -p {shlex.quote(str(target.parent))} && "
          f"sudo install -m 0644 {shlex.quote(str(out))} {shlex.quote(str(target))}")
    print("remove it:")
    print(f"  sudo rm {shlex.quote(str(target))}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    def common(parser: argparse.ArgumentParser, default) -> None:
        parser.add_argument("--policy", type=Path, default=default, help="policy file (default: the installed policy)")
        parser.add_argument("--settings", type=Path, default=default,
                            help="settings.json (default: $CLAUDE_CONFIG_DIR/settings.json)")
    p = argparse.ArgumentParser(prog="groundwork policy", description="Groundwork central policy (deny / ask / allow).")
    common(p, None)
    shared = argparse.ArgumentParser(add_help=False)
    common(shared, argparse.SUPPRESS)  # accepted after the subcommand too, without overriding a value given before it
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="print the policy", parents=[shared]).set_defaults(func=cmd_show)
    d = sub.add_parser("doctor", help="read-only drift report", parents=[shared])
    d.add_argument("--summary", action="store_true", help="one line")
    d.set_defaults(func=cmd_doctor)
    a = sub.add_parser("apply", help="add missing policy rules to the settings file", parents=[shared])
    a.add_argument("--prune", action="store_true", help="also remove Bash allow/ask rules the policy does not list")
    a.add_argument("--include-deny", action="store_true",
                   help="with --prune, also remove Bash deny rules the policy does not list (loosens security)")
    a.set_defaults(func=cmd_apply)
    m = sub.add_parser("managed", help="stage the managed-settings file and print the sudo install command",
                       parents=[shared])
    m.add_argument("--out", default=None, help="staged file (default: $CLAUDE_CONFIG_DIR/groundwork/managed-settings.json)")
    m.set_defaults(func=cmd_managed)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.settings is None:
        args.settings = claude_dir() / "settings.json"
    try:
        policy = load_policy(args.policy)
        return args.func(args, policy)
    except PolicyError as e:
        print(f"policy: {e}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"policy: settings file is not valid JSON: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
