#!/usr/bin/env python3
"""Stand-in for the `claude` CLI in installer tests: the plugin and marketplace commands the installer runs.

State follows Claude Code 2.1.316 as observed on a sandboxed config directory: marketplaces and plugins are recorded
under <config dir>/plugins/ and in settings.json (`extraKnownMarketplaces`, `enabledPlugins`); adding or installing
twice exits 0; uninstalling or removing what is absent exits 1; removal leaves the emptied settings objects in place.
<config dir> is CLAUDE_CONFIG_DIR, else ~/.claude.

CLAUDE_STUB_LOG, when set, receives one line per invocation. CLAUDE_STUB_ECC=1 lists an enabled ecc@ecc plugin whose
hooks.json holds CLAUDE_STUB_ECC_HOOKS entries (default 3).
"""
import json
import os
import sys
from pathlib import Path

CFG = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
STATE = CFG / "plugins" / "stub_state.json"


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {"marketplaces": {}, "plugins": {}}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def edit_settings(key: str, name: str, value) -> None:
    path = CFG / "settings.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = {}
    container = data.setdefault(key, {})
    if value is None:
        container.pop(name, None)
    else:
        container[name] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def ecc_entry() -> dict:
    root = CFG / "plugins" / "stub_ecc"
    (root / "hooks").mkdir(parents=True, exist_ok=True)
    n = int(os.environ.get("CLAUDE_STUB_ECC_HOOKS", "3"))
    (root / "hooks" / "hooks.json").write_text(json.dumps(
        {"hooks": {"PreToolUse": [{"matcher": "", "hooks": [{"type": "command", "command": f"node ecc-{i}.js"}
                                                            for i in range(n)]}]}}))
    return {"id": "ecc@ecc", "version": "2.2.1", "scope": "user", "enabled": True, "installPath": str(root)}


def main(argv: list[str]) -> int:
    if os.environ.get("CLAUDE_STUB_LOG"):
        with open(os.environ["CLAUDE_STUB_LOG"], "a") as f:
            f.write(" ".join(argv) + "\n")
    if argv[:1] == ["--version"]:
        print("2.1.316 (Claude Code)")
        return 0
    if argv[:1] != ["plugin"]:
        return 0
    args = argv[1:]
    state = load_state()
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if args[:1] == ["list"]:
        plugins = [{"id": pid, "version": p["version"], "scope": "user", "enabled": True, "installPath": p["path"],
                    "readFromFolder": p["path"]} for pid, p in state["plugins"].items()]
        if os.environ.get("CLAUDE_STUB_ECC") == "1":
            plugins.append(ecc_entry())
        print(json.dumps(plugins, indent=2) if as_json else "\n".join(f"  > {p['id']}" for p in plugins))
        return 0
    if args[:2] == ["marketplace", "list"]:
        rows = [{"name": n, "source": "directory", "path": p} for n, p in state["marketplaces"].items()]
        print(json.dumps(rows, indent=2) if as_json else "\n".join(r["name"] for r in rows))
        return 0
    if args[:2] == ["marketplace", "add"] and len(args) >= 3:
        source = Path(args[2])
        try:
            name = json.loads((source / ".claude-plugin" / "marketplace.json").read_text())["name"]
        except (OSError, ValueError, KeyError):
            print(f"✘ Failed to add marketplace: no marketplace at {source}", file=sys.stderr)
            return 1
        if name in state["marketplaces"]:
            print(f"✔ Marketplace '{name}' already on disk — declared in user settings")
            return 0
        state["marketplaces"][name] = str(source)
        save_state(state)
        edit_settings("extraKnownMarketplaces", name, {"source": {"source": "directory", "path": str(source)}})
        print(f"✔ Successfully added marketplace: {name} (declared in user settings)")
        return 0
    if args[:2] == ["marketplace", "remove"] and len(args) >= 3:
        name = args[2]
        if name not in state["marketplaces"]:
            print(f"✘ Failed to remove marketplace: Marketplace '{name}' not found", file=sys.stderr)
            return 1
        del state["marketplaces"][name]
        save_state(state)
        edit_settings("extraKnownMarketplaces", name, None)
        print(f"✔ Successfully removed marketplace: {name}")
        return 0
    if args[:1] in (["install"], ["i"]) and len(args) >= 2:
        pid = args[1]
        plugin, _, market = pid.partition("@")
        if market not in state["marketplaces"]:
            print(f"✘ Failed to install plugin \"{pid}\": marketplace '{market}' not found", file=sys.stderr)
            return 1
        if pid in state["plugins"]:
            print(f"✔ Plugin \"{pid}\" is already installed (scope: user)")
            return 0
        folder = state["marketplaces"][market]
        version = json.loads((Path(folder) / ".claude-plugin" / "plugin.json").read_text()).get("version", "")
        state["plugins"][pid] = {"path": folder, "version": version}
        save_state(state)
        edit_settings("enabledPlugins", pid, True)
        print(f"✔ Successfully installed plugin: {pid} (scope: user)")
        return 0
    if args[:1] == ["uninstall"] and len(args) >= 2:
        pid = args[1]
        if pid not in state["plugins"]:
            print(f"✘ Failed to uninstall plugin \"{pid}\": Plugin \"{pid}\" not found in installed plugins",
                  file=sys.stderr)
            return 1
        del state["plugins"][pid]
        save_state(state)
        edit_settings("enabledPlugins", pid, None)
        print(f"✔ Successfully uninstalled plugin: {pid.partition('@')[0]} (scope: user)")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
