#!/usr/bin/env python3
"""groundwork-inventory — generate docs/inventory.json from the files actually in the repository.

Every entry is derived from a file on disk (docstring, front matter, JSON manifest, settings wiring), or, for
items that do not exist yet, from the OpenSpec task list, where they are marked `planned`. Nothing is
hand-written, so counts in the architecture document and the dashboard cannot drift from the code.

Commands
  (default)       write docs/inventory.json and rewrite the generated sections of docs/PLATFORM-ARCHITECTURE.md
  --check         exit 1 when docs/inventory.json or a generated doc section is stale, or when documentation
                  drifts: an owned CLI subcommand or flag the owning doc never names, a hooks/ or scripts/ file or a
                  component directory README.md and docs/ARCHITECTURE.md never name, or no "## Unreleased" in
                  CHANGELOG.md; write nothing
  --installed     print what is installed on this machine (~/.claude/settings.json and
                  ~/.claude/plugins/installed_plugins.json): names only, never values; write nothing
  --stdout        print the inventory JSON instead of writing it
  --root PATH     repository to scan (default: this script's repository)

--root executes that checkout's scripts/merge_settings.py (to read the real hook wiring), so point it only at
a trusted checkout.

The output is deterministic: no timestamps, no absolute paths, sorted keys and entries, so --check compares
byte for byte. Optional folders (gateway/, plugins/, intelligence/, workflows/, docs/capabilities.json, policy/)
are scanned when present and skipped when absent.
"""
import argparse
import ast
import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

SCHEMA = 1
INVENTORY_REL = "docs/inventory.json"
DOC_REL = "docs/PLATFORM-ARCHITECTURE.md"
TASKS_REL = "openspec/changes/cloudops-platform-mvp/tasks.md"
ENGINE_REL = "hooks/groundwork_engine.py"
MAX_PURPOSE = 220

LAYERS = {1: "Native Claude Code", 2: "Governance", 3: "Gateway", 4: "Intelligence", 5: "Workflows", 6: "Observability"}
KIND_LAYER = {
    "capability": 1, "rule": 2, "playbook": 2, "hook": 2, "hook_library": 2, "policy": 2, "engine": 2,
    "mcp_server": 3, "gateway_operation": 3, "pattern": 4, "plugin": 5, "command": 5, "skill": 5, "agent": 5,
    "workflow_definition": 5, "routine": 5, "demo": 5, "telemetry_output": 6, "cli_subcommand": 6, "script": 6, "doc": 6,
}
KIND_TITLES = {
    "hook": "Hooks", "hook_library": "Hook libraries", "rule": "Rules", "playbook": "Playbooks", "skill": "Skills",
    "command": "Slash commands", "agent": "Agents", "plugin": "Plugins", "mcp_server": "MCP servers",
    "gateway_operation": "Gateway operations", "pattern": "Patterns", "capability": "Native capabilities",
    "policy": "Policy", "routine": "Routines", "telemetry_output": "Telemetry and runtime state",
    "cli_subcommand": "CLI subcommands", "workflow_definition": "Workflow definitions", "engine": "State engine",
    "script": "Scripts", "demo": "Demo assets", "doc": "Generated documents",
}
HOOK_INPUT = "Claude Code hook event JSON on stdin"
EXTERNAL_CMDS = ("git", "openspec", "claude", "kubectl", "gh", "launchctl", "terraform", "helm", "flux", "osascript")


# ------------------------------------------------------------------------------------------------ helpers
def rel(root: Path, p: Path) -> str:
    return p.relative_to(root).as_posix()


def read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def clip(text: str, limit: int = MAX_PURPOSE) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def front_matter(text: str) -> dict:
    """Flat `key: value` pairs from a leading `---` block (no YAML dependency; nested keys are ignored)."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    out = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z][\w-]*)\s*:\s*(.*)$", line)
        if m and m.group(2).strip():
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def md_purpose(text: str) -> str:
    """Front matter description, else the `## Goal` paragraph, else the first heading."""
    fm = front_matter(text)
    if fm.get("description"):
        return clip(fm["description"])
    m = re.search(r"^##\s+Goal\s*\n+(.+)", text, re.M)
    if m:
        return clip(m.group(1))
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return clip(m.group(1)) if m else ""


def parse_py(text: str):
    """ast.parse without SyntaxWarnings from the scanned file leaking onto stderr."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(text)


def py_doc(text: str) -> str:
    try:
        doc = ast.get_docstring(parse_py(text)) or ""
    except SyntaxError:
        doc = ""
    first = doc.strip().split("\n\n")[0]
    return clip(first)


def py_imports(text: str, siblings: set) -> list:
    try:
        tree = parse_py(text)
    except SyntaxError:
        return []
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return sorted(n for n in names if n in siblings)


def external_cmds(text: str) -> list:
    return sorted({c for c in EXTERNAL_CMDS if re.search(r'\[\s*"' + re.escape(c) + r'"', text)})


def entry(kind: str, name: str, **kw) -> dict:
    e = {
        "id": f"{kind}:{name}", "kind": kind, "name": name, "layer": KIND_LAYER.get(kind, 6),
        "purpose": "", "source": "", "installed_scope": "repo only", "origin": "Groundwork", "trigger": "",
        "inputs": [], "outputs": [], "dependencies": [], "permissions": [], "consumers": [],
        "status": "implemented", "evidence": "",
    }
    e.update(kw)
    for k in ("inputs", "outputs", "dependencies", "permissions", "consumers"):
        e[k] = sorted(set(e[k]))
    return e


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------------------------------------ install map
def install_map(root: Path) -> list:
    """(source glob, destination) pairs parsed from install.sh `cp "$HERE/..." "$CLAUDE_DIR/..."` lines."""
    pairs = []
    for line in read(root / "install.sh").splitlines():
        line = line.strip()
        if not line.startswith("cp "):
            continue
        srcs = re.findall(r'"\$HERE"?/([^"\s]+)"?', line)
        dest = re.findall(r'"\$CLAUDE_DIR/([^"]+)"', line)
        if srcs and dest:
            for s in srcs:
                pairs.append((s.strip('"'), "~/.claude/" + dest[-1].rstrip("/")))
    return pairs


def installed_scope(path_rel: str, pairs: list) -> str:
    for src, dest in pairs:
        if fnmatch.fnmatch(path_rel, src) or path_rel == src:
            return f"user ({dest})"
    if path_rel.startswith(".claude/"):
        return "project (.claude/, loaded when Claude Code opens this repo)"
    if path_rel.startswith("plugins/"):
        return "plugin (installed through the Claude Code plugin marketplace)"
    return "repo only"


# ------------------------------------------------------------------------------------------------ scanners
def hook_wiring(root: Path) -> dict:
    """{command basename: [Event(matcher), ...]} from the real merge_settings.merge() applied to an empty dict."""
    ms = root / "scripts" / "merge_settings.py"
    if not ms.exists():
        return {}
    mod = load_module(ms, "gw_inv_merge_settings")
    data: dict = {}
    mod.merge(data)
    wiring: dict = {}
    for event, groups in sorted(data.get("hooks", {}).items()):
        for g in groups:
            for h in g.get("hooks", []):
                parts = str(h.get("command", "")).split()
                base = os.path.basename(parts[-1]) if parts else "?"
                matcher = g.get("matcher")
                label = event if matcher is None else f"{event}(matcher={matcher!r})"
                wiring.setdefault(base, []).append(label)
    return wiring


NOT_STATE = ("bin", "playbooks", "VERSION")  # installed program copies, not runtime state


def runtime_paths(text: str) -> list:
    """Runtime files a module reads or writes under <config dir>/groundwork/ (path segments joined with `/`)."""
    out = set()
    for m in re.finditer(r'"groundwork"((?:\s*/\s*"[^"]+")+)', text):
        parts = re.findall(r'"([^"]+)"', m.group(1))
        if parts[0] in NOT_STATE:
            continue
        out.add("~/.claude/groundwork/" + "/".join(parts))
    return sorted(out)


def hook_effects(text: str) -> list:
    eff = []
    if "permissionDecision" in text:
        eff.append("allow / ask / deny decision on the tool call")
    if re.search(r'"decision"\s*:\s*"block"', text):
        eff.append("can block the turn from finishing")
    if "additionalContext" in text:
        eff.append("context injected into the session")
    return eff


def scan_hooks(root: Path, pairs: list) -> list:
    hooks_dir = root / "hooks"
    if not hooks_dir.is_dir():
        return []
    wiring = hook_wiring(root)
    files = sorted(hooks_dir.glob("*.py"))
    siblings = {f.stem for f in files}
    out = []
    for f in files:
        if f.name == "groundwork_engine.py":
            continue  # reported as kind "engine"
        text = read(f)
        r = rel(root, f)
        deps = py_imports(text, siblings) + external_cmds(text)
        events = wiring.get(f.name, [])
        common = dict(purpose=py_doc(text), source=r, installed_scope=installed_scope(r, pairs), dependencies=deps,
                      outputs=runtime_paths(text) + hook_effects(text))
        if events:
            out.append(entry("hook", f.stem, trigger="; ".join(events), inputs=[HOOK_INPUT],
                             permissions=["runs as the engineer, no extra credential"],
                             evidence=f"{r}; wired in scripts/merge_settings.py merge()", **common))
        else:
            out.append(entry("hook_library", f.stem, trigger="imported by other hooks or the groundwork CLI",
                             evidence=f"{r}; not registered by scripts/merge_settings.py", **common))
    return out


def scan_md_dir(root: Path, d: str, kind: str, pairs: list, origin: str = "Groundwork", trigger: str = "") -> list:
    base = root / d
    if not base.is_dir():
        return []
    out = []
    for f in sorted(base.glob("*.md")):
        if f.name.upper() == "README.MD":
            continue
        text = read(f)
        r = rel(root, f)
        out.append(entry(kind, f.stem, purpose=md_purpose(text), source=r, installed_scope=installed_scope(r, pairs),
                         origin=origin, trigger=trigger, evidence=r))
    return out


def md_origin(fm: dict, path_rel: str) -> str:
    author = (fm.get("author") or "").lower()
    if "openspec" in author or "/opsx/" in path_rel or "/openspec-" in path_rel:
        return "OpenSpec"
    return "Groundwork"


def scan_skills_commands(root: Path, pairs: list) -> list:
    out = []
    skill_files = sorted(root.glob(".claude/skills/*/SKILL.md")) + sorted(root.glob("plugins/*/skills/*/SKILL.md"))
    for f in skill_files:
        text = read(f)
        fm = front_matter(text)
        r = rel(root, f)
        name = fm.get("name") or f.parent.name
        meta_author = re.search(r"^\s+author:\s*(\S+)", text, re.M)
        if meta_author:
            fm.setdefault("author", meta_author.group(1))
        perms = [f"allowed-tools: {fm['allowed-tools']}"] if fm.get("allowed-tools") else []
        out.append(entry("skill", name, purpose=md_purpose(text), source=r, installed_scope=installed_scope(r, pairs),
                         origin=md_origin(fm, r), trigger="model-invoked when the description matches, or by name",
                         permissions=perms, evidence=r))
    cmd_files = sorted(root.glob(".claude/commands/**/*.md")) + sorted(root.glob("plugins/*/commands/**/*.md"))
    for f in cmd_files:
        text = read(f)
        fm = front_matter(text)
        r = rel(root, f)
        parts = Path(r).parts
        cmd_root = parts.index("commands")
        name = "/" + ":".join(list(parts[cmd_root + 1:-1]) + [f.stem])
        perms = [f"allowed-tools: {fm['allowed-tools']}"] if fm.get("allowed-tools") else []
        out.append(entry("command", name, purpose=md_purpose(text), source=r, installed_scope=installed_scope(r, pairs),
                         origin=md_origin(fm, r), trigger=f"engineer types {name}", permissions=perms, evidence=r))
    return out


def scan_agents(root: Path, pairs: list) -> list:
    out = []
    for f in sorted(root.glob(".claude/agents/*.md")) + sorted(root.glob("plugins/*/agents/*.md")):
        text = read(f)
        fm = front_matter(text)
        r = rel(root, f)
        perms = [f"tools: {fm['tools']}"] if fm.get("tools") else []
        out.append(entry("agent", fm.get("name") or f.stem, purpose=md_purpose(text), source=r,
                         installed_scope=installed_scope(r, pairs), trigger="spawned through the Agent tool",
                         permissions=perms, evidence=r))
    return out


def scan_plugin_hooks(root: Path) -> list:
    """Scripts under plugins/*/scripts that a plugin command registers as a hook in its front matter."""
    out = []
    for f in sorted(root.glob("plugins/*/scripts/*.py")):
        text = read(f)
        r = rel(root, f)
        users = []
        for cmd in sorted(f.parent.parent.glob("commands/**/*.md")):
            ctext = read(cmd)
            if f.name in ctext:
                ev = re.search(r"^hooks:\s*\n\s+(\w+):", ctext, re.M)
                users.append(f"/{cmd.stem} ({ev.group(1) if ev else 'hook'})")
        out.append(entry("hook" if users else "script", f.stem, purpose=py_doc(text), source=r, installed_scope="plugin",
                         trigger=("registered by " + ", ".join(users)) if users else "plugin helper script",
                         inputs=[HOOK_INPUT] if users else [], outputs=["exit 2 blocks the tool call"] if "exit 2" in text or "exit(2)" in text else [],
                         consumers=[u.split(" ")[0] for u in users], evidence=r))
    return out


def load_json(p: Path):
    try:
        return json.loads(read(p))
    except (ValueError, TypeError):
        return None


def scan_plugins_mcp(root: Path) -> list:
    out = []
    for f in sorted(root.glob("plugins/*/.claude-plugin/plugin.json")):
        data = load_json(f) or {}
        r = rel(root, f)
        pdir = f.parent.parent
        contents = [d for d in ("commands", "skills", "agents", "hooks", "scripts") if (pdir / d).is_dir()]
        if (pdir / ".mcp.json").exists():
            contents.append(".mcp.json")
        out.append(entry("plugin", data.get("name") or pdir.name, purpose=clip(data.get("description", "")), source=r,
                         installed_scope="plugin (installed through the Claude Code plugin marketplace)",
                         trigger="loaded at session start when enabled", outputs=[f"provides {c}" for c in contents],
                         evidence=f"{r}; version {data.get('version', '?')}"))
    mcp_files = sorted(root.glob("plugins/*/.mcp.json")) + ([root / ".mcp.json"] if (root / ".mcp.json").exists() else [])
    for f in mcp_files:
        data = load_json(f) or {}
        servers = data.get("mcpServers", data) if isinstance(data, dict) else {}
        r = rel(root, f)
        for name, cfg in sorted(servers.items()):
            if not isinstance(cfg, dict):
                continue
            cmd = " ".join(str(x) for x in [cfg.get("command", "")] + list(cfg.get("args", []))).strip()
            out.append(entry("mcp_server", name, purpose=f"MCP server declared in {r}", source=r,
                             installed_scope="plugin" if r.startswith("plugins/") else "project (.mcp.json)",
                             trigger="started by Claude Code over stdio when the plugin or project loads",
                             dependencies=[cmd] if cmd else [], evidence=r))
    srv = root / "gateway" / "server.py"
    if srv.exists() and not any(e["name"] == "groundwork-gateway" for e in out if e["kind"] == "mcp_server"):
        r = rel(root, srv)
        out.append(entry("mcp_server", "groundwork-gateway", purpose=py_doc(read(srv)), source=r,
                         trigger="started by Claude Code over stdio", evidence=r))
    reg = load_json(root / "gateway" / "registry.json")
    if isinstance(reg, dict):
        ops = reg.get("operations", {})
        if isinstance(ops, dict):
            for name, op in sorted(ops.items()):
                op = op if isinstance(op, dict) else {}
                decision = str(op.get("decision", reg.get("default_decision", "deny")))
                out.append(entry("gateway_operation", name,
                                 purpose=clip(op.get("description") or f"{name} through the gateway ({decision})"),
                                 source="gateway/registry.json", trigger=f"MCP tool {op.get('tool', '?')}",
                                 permissions=[f"decision: {decision}"], dependencies=["kubectl"] if name.startswith("k8s.") else [],
                                 outputs=["~/.claude/groundwork/telemetry/gateway-audit.jsonl"],
                                 evidence="gateway/registry.json operations"))
        out.append(entry("policy", "gateway default decision", purpose=f"unknown operations get '{reg.get('default_decision', 'deny')}'",
                         source="gateway/registry.json", trigger="every gateway call",
                         permissions=[f"context allow patterns: {', '.join((reg.get('contexts') or {}).get('allow_patterns', []))}"],
                         evidence="gateway/registry.json default_decision, contexts"))
    return out


def scalar_yaml(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([a-z_]+):\s*(\S.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"')
    return out


def scan_patterns(root: Path) -> list:
    out = []
    base = root / "intelligence" / "patterns"
    if not base.is_dir():
        return out
    files = sorted(set(base.rglob("*.yaml")) | set(base.rglob("*.yml")) | set(base.rglob("*.json")))
    for f in files:
        r = rel(root, f)
        data = load_json(f) if f.suffix == ".json" else scalar_yaml(read(f))
        data = data if isinstance(data, dict) else {}
        out.append(entry("pattern", str(data.get("id") or f.parent.name), purpose=clip(data.get("title", "")), source=r,
                         trigger="read by workflow commands when the pattern applies",
                         origin="company" if str(data.get("owner", "")).startswith("company") else "Groundwork",
                         status="implemented", evidence=f"{r}; version {data.get('version', '?')}, status {data.get('status', '?')}"))
    return out


def scan_capabilities(root: Path) -> list:
    data = load_json(root / "docs" / "capabilities.json")
    if data is None:
        return []
    items = data.get("capabilities", data) if isinstance(data, dict) else data
    if isinstance(items, dict):
        items = [dict(v, name=k) if isinstance(v, dict) else {"name": k} for k, v in items.items()]
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or it.get("id") or "?")
        status = str(it.get("integration_status") or it.get("status") or "documented")
        out.append(entry("capability", name, purpose=clip(it.get("summary") or it.get("description") or it.get("purpose") or ""),
                         source="docs/capabilities.json", origin="native", installed_scope="Claude Code product",
                         trigger=clip(it.get("trigger") or "native Claude Code feature", 80),
                         evidence=clip(it.get("doc_url") or it.get("official_doc") or it.get("evidence") or "docs/capabilities.json", 160),
                         permissions=[f"availability: {clip(it.get('availability') or it.get('available_here') or 'see registry', 60)}"]
                         + [f"integration: {clip(status, 60)}"]))
    return out


def scan_policy(root: Path) -> list:
    out = []
    ms = root / "scripts" / "merge_settings.py"
    if ms.exists():
        saved = os.environ.pop("CLAUDE_CONFIG_DIR", None)  # the inventory lists the default rules, not this machine's
        try:
            mod = load_module(ms, "gw_inv_merge_settings_p")
        finally:
            if saved is not None:
                os.environ["CLAUDE_CONFIG_DIR"] = saved
        for rule in getattr(mod, "GROUNDWORK_DENY", []):
            out.append(entry("policy", f"deny {rule}", purpose="destructive command denied by Claude Code permissions",
                             source="scripts/merge_settings.py", installed_scope="user (~/.claude/settings.json permissions.deny)",
                             trigger="every matching Bash tool call", permissions=["deny"],
                             evidence="scripts/merge_settings.py GROUNDWORK_DENY"))
    pol = root / "policy"
    if pol.is_dir():
        for f in sorted(p for p in pol.rglob("*") if p.is_file()):
            r = rel(root, f)
            out.append(entry("policy", f.stem, purpose=py_doc(read(f)) if f.suffix == ".py" else md_purpose(read(f)) if f.suffix == ".md" else f"policy file {f.name}",
                             source=r, trigger="install and policy checks", evidence=r))
    return out


def scan_routines(root: Path) -> list:
    f = root / "scripts" / "groundwork_routines.py"
    text = read(f)
    if not text:
        return []
    out = []
    for node in ast.walk(parse_py(text)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ROUTINES" for t in node.targets) and isinstance(node.value, ast.Dict):
            for k, v in zip(node.value.keys, node.value.values):
                spec = {}
                if isinstance(v, ast.Dict):
                    for kk, vv in zip(v.keys, v.values):
                        if isinstance(kk, ast.Constant) and isinstance(vv, ast.Constant):
                            spec[kk.value] = vv.value
                name = k.value
                out.append(entry("routine", name, purpose=f"scheduled headless `claude -p` routine ({'mutating' if spec.get('mutates') else 'read-only'})",
                                 source="scripts/groundwork_routines.py", installed_scope="user (~/.claude/groundwork/bin/)",
                                 trigger=f"launchd schedule (default {spec.get('default_schedule', '?')}) or `groundwork routines run {name}`",
                                 dependencies=["claude"], outputs=["~/.claude/groundwork/routines/results/" + name],
                                 permissions=["mutates" if spec.get("mutates") else "read-only", "--permission-mode dontAsk with an explicit allowlist"],
                                 evidence=f"scripts/groundwork_routines.py ROUTINES[{name!r}]"))
    return out


def scan_cli(root: Path) -> list:
    f = root / "scripts" / "groundwork_cli.py"
    text = read(f)
    if not text:
        return []
    out = []
    for node in ast.walk(parse_py(text)):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_parser" and node.args and isinstance(node.args[0], ast.Constant):
            help_text = next((k.value.value for k in node.keywords if k.arg == "help" and isinstance(k.value, ast.Constant)), "")
            name = node.args[0].value
            out.append(entry("cli_subcommand", f"groundwork {name}", purpose=clip(help_text), source="scripts/groundwork_cli.py",
                             installed_scope="user (~/.claude/groundwork/bin/groundwork)", trigger=f"engineer runs `groundwork {name}`",
                             evidence="scripts/groundwork_cli.py build_parser()"))
    return out


def scan_scripts(root: Path, pairs: list) -> list:
    out = []
    for f in sorted((root / "scripts").glob("*.py")):
        if f.name in ("groundwork_cli.py",):
            continue
        r = rel(root, f)
        text = read(f)
        out.append(entry("script", f.stem, purpose=py_doc(text), source=r, installed_scope=installed_scope(r, pairs),
                         trigger="run by install, by the groundwork CLI, by launchd, or by hand",
                         dependencies=external_cmds(text), outputs=runtime_paths(text), evidence=r))
    return out


def scan_telemetry(root: Path) -> list:
    writers: dict = {}
    for f in sorted(list((root / "hooks").glob("*.py")) + list((root / "scripts").glob("*.py"))):
        if f.name == "groundwork_inventory.py":
            continue
        for p in runtime_paths(read(f)):
            writers.setdefault(p, set()).add(rel(root, f))
    for f in sorted((root / "gateway").rglob("*.py")) if (root / "gateway").is_dir() else []:
        if "audit.jsonl" in read(f):
            writers.setdefault("~/.claude/groundwork/telemetry/gateway-audit.jsonl", set()).add(rel(root, f))
    out = []
    for p, srcs in sorted(writers.items()):
        out.append(entry("telemetry_output", p, purpose="runtime state on the engineer's machine (never in the repo)",
                         source=sorted(srcs)[0], installed_scope="runtime state (per engineer)",
                         trigger="written or read at runtime", dependencies=sorted(srcs), evidence="; ".join(sorted(srcs))))
    return out


def scan_workflows(root: Path) -> list:
    out = []
    for f in sorted((root / "workflows").glob("*.json")) if (root / "workflows").is_dir() else []:
        if f.name == "schema.json":
            continue
        data = load_json(f)
        data = data if isinstance(data, dict) else {}
        steps = data.get("steps") if isinstance(data.get("steps"), list) else []
        kinds = sorted({str(s.get("kind")) for s in steps if isinstance(s, dict) and s.get("kind")})
        roles = sorted({str(s.get("owner") or s.get("owner_role")) for s in steps if isinstance(s, dict) and (s.get("owner") or s.get("owner_role"))})
        r = rel(root, f)
        out.append(entry("workflow_definition", str(data.get("name") or f.stem),
                         purpose=clip(data.get("description") or data.get("title") or f"{len(steps)}-step workflow"),
                         source=r, trigger=f"`groundwork workflow start {data.get('name') or f.stem} --task KEY`",
                         dependencies=[ENGINE_REL], permissions=[f"step kinds: {', '.join(kinds) or 'none'}"],
                         outputs=["<ledger>/runs/<run_id>.json", "<ledger>/runs/<run_id>.transitions.jsonl"],
                         consumers=roles, evidence=f"{r}; {len(steps)} steps"))
    eng = root / ENGINE_REL
    if eng.exists():
        text = read(eng)
        out.append(entry("engine", "groundwork_engine", purpose=py_doc(text), source=ENGINE_REL,
                         installed_scope=installed_scope(ENGINE_REL, install_map(root)),
                         trigger="`groundwork workflow ...` and the task-gate hook", dependencies=py_imports(text, {p.stem for p in (root / "hooks").glob("*.py")}),
                         outputs=["<ledger>/runs/<run_id>.json", "<ledger>/runs/<run_id>.transitions.jsonl"], evidence=ENGINE_REL))
    return out


# ------------------------------------------------------------------------------------------------ planned items
PATH_TOKEN = re.compile(r"`([A-Za-z0-9_.][A-Za-z0-9_./*-]*)`")
PLANNED_ROOTS = ("gateway/", "hooks/", "plugins/", "workflows/", "intelligence/", "demo/", "docs/", "scripts/", "policy/", ".claude-plugin/")
SECTION_KIND = {"gateway": "mcp_server", "hooks/": "hook", "plugins/": "plugin", "workflows/": "workflow_definition",
                "intelligence/": "pattern", "demo/": "demo", "policy/": "policy", ".claude-plugin/": "plugin", "docs/": "doc"}
PLUGIN_RELATIVE = (".claude-plugin/plugin.json",)  # named inside a plugin layout, not at the repository root


def _exists(root: Path, token: str) -> bool:
    if "*" in token:
        base = token.split("*")[0].rstrip("/")
        return any(root.glob(token)) or (bool(base) and (root / base).is_dir() and token.endswith("/**"))
    return (root / token).exists()


def plan_sections(root: Path) -> list:
    """Per-section checkbox progress from the OpenSpec task list (what is planned, not what works)."""
    text = read(root / TASKS_REL)
    out, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^##\s+(\d+)\.\s+(.+)$", line)
        if m:
            cur = {"section": int(m.group(1)), "title": m.group(2).strip(), "done": 0, "total": 0}
            out.append(cur)
        elif cur and re.match(r"^\s*-\s*\[[ xX]\]", line):
            cur["total"] += 1
            cur["done"] += 1 if re.match(r"^\s*-\s*\[[xX]\]", line) else 0
    return [s for s in out if s["total"]]


def scan_planned(root: Path, existing_sources: set) -> list:
    text = read(root / TASKS_REL)
    if not text:
        return []
    seen, found, section = set(), [], ""
    for n, line in enumerate(text.splitlines(), 1):
        m = re.match(r"^##\s+(.+)$", line)
        if m:
            section = m.group(1).strip()
            continue
        if not (line.startswith("Owns:") or re.match(r"^\s*-\s*\[ \]", line)):
            continue
        for tok in PATH_TOKEN.findall(line):
            tok = tok.rstrip(".,").rstrip("/")
            if not tok.startswith(PLANNED_ROOTS) or tok in seen or tok.startswith("docs/images") or tok in PLUGIN_RELATIVE:
                continue
            seen.add(tok)
            if _exists(root, tok) or tok in existing_sources or tok in (INVENTORY_REL, DOC_REL):
                continue
            found.append((tok, n, section))
    out = []
    for tok, n, section in found:
        if tok.endswith("/**") and any(t != tok and t.startswith(tok[:-2]) for t, _, _ in found):
            continue  # a specific planned file under this folder already represents it
        kind = next((k for pre, k in SECTION_KIND.items() if tok.startswith(pre)), "script")
        if tok.startswith("hooks/") and "engine" in tok:
            kind = "engine"
        out.append(entry(kind, tok, purpose=clip(f"planned in: {section}", 160), source=tok, status="planned",
                         installed_scope="not installed", trigger="not built yet", evidence=f"{TASKS_REL}:{n}"))
    return out


# ------------------------------------------------------------------------------------------------ consumers
def link_consumers(root: Path, comps: list) -> None:
    """A workflow command or definition consumes a component when its source text names it."""
    wf_sources = [(c["name"], read(root / c["source"])) for c in comps
                  if c["status"] == "implemented" and (c["kind"] == "workflow_definition" or (c["kind"] == "command" and c["source"].startswith("plugins/")))]
    for c in comps:
        if c["kind"] in ("telemetry_output", "workflow_definition", "plugin") or c["status"] != "implemented":
            continue
        tokens = [c["name"].lstrip("/").split(":")[-1]]
        if c["kind"] == "gateway_operation" and c["trigger"].startswith("MCP tool "):
            tokens.append(c["trigger"][len("MCP tool "):])
        tokens = [t for t in tokens if len(t) >= 4]
        users = [w for w, text in wf_sources if w != c["name"]
                 and any(re.search(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", text) for t in tokens)]
        c["consumers"] = sorted(set(c["consumers"]) | set(users))
    for c in comps:
        if c["kind"] in ("hook", "rule"):
            c["consumers"] = sorted(set(c["consumers"]) | {"every Claude Code session"})


# ------------------------------------------------------------------------------------------------ build
def build(root: Path) -> dict:
    pairs = install_map(root)
    comps = []
    comps += scan_hooks(root, pairs)
    comps += scan_md_dir(root, "rules", "rule", pairs, trigger="loaded into every session by Claude Code (user rules)")
    comps += scan_md_dir(root, "playbooks", "playbook", pairs, trigger="read when task routing selects this category")
    comps += scan_skills_commands(root, pairs)
    comps += scan_agents(root, pairs)
    comps += scan_plugins_mcp(root)
    comps += scan_plugin_hooks(root)
    comps += scan_patterns(root)
    comps += scan_capabilities(root)
    comps += scan_policy(root)
    comps += scan_routines(root)
    comps += scan_cli(root)
    comps += scan_scripts(root, pairs)
    comps += scan_telemetry(root)
    comps += scan_workflows(root)
    comps += scan_planned(root, {c["source"] for c in comps})
    link_consumers(root, comps)
    comps.sort(key=lambda c: (c["layer"], c["kind"], c["status"], c["name"]))
    counts: dict = {}
    for c in comps:
        k = counts.setdefault(c["kind"], {"implemented": 0, "planned": 0})
        k[c["status"]] = k.get(c["status"], 0) + 1
    return {
        "schema": SCHEMA,
        "generator": "scripts/groundwork_inventory.py",
        "note": "Generated from repository files. Do not edit by hand; run python3 scripts/groundwork_inventory.py.",
        "layers": {str(k): v for k, v in LAYERS.items()},
        "counts": dict(sorted(counts.items())),
        "plan": plan_sections(root),
        "components": comps,
    }


def dumps(inv: dict) -> str:
    return json.dumps(inv, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ------------------------------------------------------------------------------------------------ doc sections
def md_cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def section_summary(inv: dict) -> str:
    lines = ["| Kind | Layer | Implemented | Planned |", "|---|---|---|---|"]
    for kind, c in sorted(inv["counts"].items(), key=lambda kv: (KIND_LAYER.get(kv[0], 6), kv[0])):
        lines.append(f"| {KIND_TITLES.get(kind, kind)} | {KIND_LAYER.get(kind, 6)} {LAYERS[KIND_LAYER.get(kind, 6)]} | {c.get('implemented', 0)} | {c.get('planned', 0)} |")
    if inv["plan"]:
        lines += ["", "OpenSpec plan progress (checkboxes in `" + TASKS_REL + "`; ticked means the plan says done, not that it was verified):", "",
                  "| Section | Done | Total |", "|---|---|---|"]
        lines += [f"| {s['section']}. {md_cell(s['title'])} | {s['done']} | {s['total']} |" for s in inv["plan"]]
    return "\n".join(lines)


def section_kind(inv: dict, kinds: tuple) -> str:
    rows = [c for c in inv["components"] if c["kind"] in kinds]
    if not rows:
        return "_None on disk yet._"
    lines = ["| Name | Status | Trigger | Purpose | Source |", "|---|---|---|---|---|"]
    for c in rows:
        lines.append(f"| `{md_cell(c['name'])}` | {c['status']} | {md_cell(clip(c['trigger'], 90))} | {md_cell(clip(c['purpose'], 140))} | `{md_cell(c['source'])}` |")
    return "\n".join(lines)


def _mermaid_id(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", s)


def fallback_dependency_graph(root: Path, defn: Path) -> str:
    data = load_json(defn)
    steps = data.get("steps", []) if isinstance(data, dict) else []
    lines = ["flowchart LR"]
    for s in steps:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        sid = _mermaid_id(str(s["id"]))
        lines.append(f'  {sid}["{s["id"]} ({s.get("kind", "?")})"]')
        for need in s.get("needs", []) or []:
            lines.append(f"  {_mermaid_id(str(need))} --> {sid}")
    return "\n".join(lines)


def engine_diagram(root: Path, name: str) -> tuple:
    """(mermaid text, provenance). Uses the engine's own `diagram` command; falls back to a dependency graph
    computed here from the definition's `needs`."""
    eng = root / ENGINE_REL
    if eng.exists():
        for argv in (["diagram", name], ["workflow", "diagram", name]):
            try:
                r = subprocess.run([sys.executable, str(eng), *argv], cwd=str(root), capture_output=True, text=True,
                                   timeout=20, stdin=subprocess.DEVNULL)
            except Exception:
                continue
            body = r.stdout.strip()
            body = re.sub(r"^```(?:mermaid)?\s*|\s*```$", "", body)
            if r.returncode == 0 and re.search(r"stateDiagram|flowchart|graph ", body):
                return body, f"`python3 {ENGINE_REL} {' '.join(argv)}`"
    return fallback_dependency_graph(root, root / "workflows" / f"{name}.json"), "dependency graph computed by the inventory generator from the definition's `needs` (engine diagram not available)"


def section_workflow_diagrams(root: Path, inv: dict) -> str:
    defs = [c for c in inv["components"] if c["kind"] == "workflow_definition" and c["status"] == "implemented"]
    if not defs:
        return "_No workflow definitions on disk yet (`workflows/*.json` is planned in section 9 of the OpenSpec tasks)._"
    out = []
    for c in defs:
        body, prov = engine_diagram(root, Path(c["source"]).stem)
        out.append(f"#### `{c['name']}`\n\nSource: `{c['source']}`; rendered by {prov}.\n\n```mermaid\n{body}\n```")
    return "\n\n".join(out)


# Folder descriptions are the only curated text in the generated sections; counts, layer colour and status
# are computed from the inventory. (folder, layer, what it contains, why it exists, when it runs, what depends on it)
FOLDER_ROLES = (
    ("rules", 2, "always-loaded rule files", "one engineering contract for every session", "every session start", "every playbook, hook and workflow"),
    ("playbooks", 2, "task-category playbooks", "consistent handling per kind of request", "when routing selects a category", "rules/task-routing.md, workflow commands"),
    ("hooks", 2, "hook scripts plus shared libraries", "deterministic enforcement the model cannot skip", "on Claude Code hook events", "settings.json wiring from scripts/merge_settings.py"),
    ("policy", 2, "central policy (deny list, company and personal layers)", "one policy for all engineers", "install and policy checks", "setup.sh, managed settings"),
    ("workflows", 5, "workflow definitions for the state engine", "explicit, resumable steps with gates", "groundwork workflow start", "hooks/groundwork_engine.py, plugin commands"),
    ("plugins", 5, "the groundwork-workflows plugin: commands and skills", "shared entry points for repeatable CloudOps work", "engineer types a slash command", "playbooks, gateway, patterns"),
    (".claude-plugin", 5, "marketplace manifest", "lets Claude Code install the plugin from this repository", "plugin install and update", "setup.sh"),
    ("intelligence", 4, "pattern schema and synthetic demo patterns", "approved patterns with source and limits", "read by workflow commands", "/dev-ops, scripts/groundwork_patterns.py"),
    ("gateway", 3, "MCP server, operation registry, adapters", "one audited, default-deny path to infrastructure", "Claude Code starts it over stdio", "/sre-agent, guard hook, audit log"),
    ("scripts", 6, "installer helpers, CLI, dashboard, routines, inventory", "install, operate and observe the platform", "install, CLI, launchd or by hand", "install.sh, setup.sh"),
    ("docs", 6, "architecture, inventory, operations docs", "one entry point that matches the code", "read by people; inventory regenerated on change", "README, dashboard"),
    ("tests", 6, "stdlib test files", "prove behaviour before merge", "before every commit and in CI", "release process"),
    ("openspec", 6, "change proposals, designs and task lists", "decision record and plan", "planning and review", "planned items in the inventory"),
    ("demo", 5, "kind cluster with a real fault, sample infra repo, runbook", "a repeatable five-minute demo", "on demand", "/sre-agent and /dev-ops demos"),
    (".claude", 1, "project skills and commands (OpenSpec)", "project-scoped capabilities for this repo", "when Claude Code opens this repo", "OpenSpec workflow"),
)


def section_repo_tree(root: Path, inv: dict) -> str:
    by_dir: dict = {}
    for c in inv["components"]:
        src = c["source"]
        if not src or src.startswith("~"):
            continue
        top = src.split("/")[0]
        b = by_dir.setdefault(top, {"implemented": 0, "planned": 0})
        b[c["status"]] += 1
    lines = ["```mermaid", "flowchart LR", '  repo["groundwork/ (source repository)"]']
    for folder, layer, *_ in FOLDER_ROLES:
        b = by_dir.get(folder, {"implemented": 0, "planned": 0})
        on_disk = (root / folder).exists()
        state = "on disk" if on_disk else "planned"
        nid = _mermaid_id("d_" + folder)
        lines.append(f'  repo --> {nid}["{folder}/<br/>{b["implemented"]} built, {b["planned"]} planned<br/>{state}"]:::L{layer}{"" if on_disk else "p"}')
    lines += ["  classDef L1 fill:#e7eaee,stroke:#5b6b7f", "  classDef L2 fill:#dceaf7,stroke:#2b6cb0", "  classDef L3 fill:#f7dedc,stroke:#c9463d",
              "  classDef L4 fill:#e9e2f5,stroke:#7c5cbf", "  classDef L5 fill:#dcf0e4,stroke:#2f8f5b", "  classDef L6 fill:#f6ead3,stroke:#c98a1b"]
    lines += [f"  classDef L{n}p fill:#ffffff,stroke-dasharray:4 3" for n in range(1, 7)]
    lines += ["```", "", "| Folder | Layer | Status | Contains | Why it exists | When it runs | What depends on it |", "|---|---|---|---|---|---|---|"]
    for folder, layer, what, why, when, deps in FOLDER_ROLES:
        b = by_dir.get(folder, {"implemented": 0, "planned": 0})
        state = f"on disk ({b['implemented']} components)" if (root / folder).exists() else f"planned ({b['planned']} items)"
        lines.append(f"| `{folder}/` | {layer} {LAYERS[layer]} | {state} | {what} | {why} | {when} | {deps} |")
    return "\n".join(lines)


def doc_sections(root: Path, inv: dict) -> dict:
    return {
        "summary": section_summary(inv),
        "repo-tree": section_repo_tree(root, inv),
        "governance": section_kind(inv, ("hook", "hook_library", "rule", "playbook", "policy", "engine")),
        "skills-commands": section_kind(inv, ("skill", "command", "agent", "plugin", "workflow_definition")),
        "gateway": section_kind(inv, ("mcp_server", "gateway_operation")),
        "intelligence": section_kind(inv, ("pattern", "capability")),
        "observability": section_kind(inv, ("routine", "cli_subcommand", "script", "telemetry_output")),
        "workflow-diagrams": section_workflow_diagrams(root, inv),
    }


def render_doc(text: str, sections: dict) -> str:
    for name, body in sections.items():
        pat = re.compile(r"(<!-- inventory:begin:" + re.escape(name) + r" -->).*?(<!-- inventory:end:" + re.escape(name) + r" -->)", re.S)
        text = pat.sub(lambda m: m.group(1) + "\n" + body + "\n" + m.group(2), text)
    return text


# ------------------------------------------------------------------------------------------------ installed (names only)
def hook_name(command: str) -> str:
    """A script file name when the command runs a .py/.sh script, else a constant: hook commands can carry
    URLs, tokens or arguments, so nothing else from the command string is ever printed."""
    for tok in reversed(command.split()):
        base = os.path.basename(tok.strip("'\""))
        if re.fullmatch(r"[A-Za-z0-9_.-]{1,80}\.(py|sh)", base):
            return base
    return "<external command>"


def installed(claude_dir: Path) -> dict:
    """What this machine has installed. Names only: no env values, no permission rule text, no paths with secrets."""
    out = {"settings_present": False, "hooks": {}, "enabled_plugins": [], "mcp_servers": [], "env_keys": 0,
           "permission_rules": {}, "installed_plugins": [], "agents": [], "skills": [], "groundwork_version": None}
    s = load_json(claude_dir / "settings.json")
    if isinstance(s, dict):
        out["settings_present"] = True
        for event, groups in sorted((s.get("hooks") or {}).items()):
            names = []
            for g in groups if isinstance(groups, list) else []:
                for h in (g.get("hooks") or []) if isinstance(g, dict) else []:
                    names.append(hook_name(str(h.get("command", ""))))
            out["hooks"][event] = sorted(names)
        ep = s.get("enabledPlugins") or {}
        out["enabled_plugins"] = sorted(k for k, v in ep.items() if v) if isinstance(ep, dict) else []
        out["mcp_servers"] = sorted((s.get("mcpServers") or {}).keys())
        out["env_keys"] = len(s.get("env") or {})
        perms = s.get("permissions") or {}
        out["permission_rules"] = {k: len(v) for k, v in sorted(perms.items()) if isinstance(v, list)}
    ip = load_json(claude_dir / "plugins" / "installed_plugins.json")
    if isinstance(ip, dict):
        for name, recs in sorted((ip.get("plugins") or {}).items()):
            recs = recs if isinstance(recs, list) else [recs]
            for r in recs:
                if isinstance(r, dict):
                    out["installed_plugins"].append({"name": name, "scope": str(r.get("scope", "?")), "version": str(r.get("version", "?"))})
    out["agents"] = sorted(p.stem for p in (claude_dir / "agents").glob("*.md")) if (claude_dir / "agents").is_dir() else []
    out["skills"] = sorted(p.parent.name for p in (claude_dir / "skills").glob("*/SKILL.md")) if (claude_dir / "skills").is_dir() else []
    try:
        out["groundwork_version"] = (claude_dir / "groundwork" / "VERSION").read_text().strip() or None
    except OSError:
        pass
    return out


# ------------------------------------------------------------------------------------------------ cli
DOC_OWNERS = (
    ("hooks/groundwork_engine.py", "docs/STATE-ENGINE.md", "subcommands"),
    ("hooks/groundwork_progress.py", "docs/STATE-ENGINE.md", "subcommands"),
    ("scripts/groundwork_knowledge.py", "intelligence/README.md", "subcommands"),
    ("warroom/server.py", "docs/WAR-ROOM.md", "flags"),
)
OVERVIEW_DOCS = ("README.md", "docs/ARCHITECTURE.md")
COMPONENT_DIRS = ("gateway", "warroom", "intelligence")
USAGE_CHOICES_RE = re.compile(r"\{([a-z][a-z0-9,-]*)\}")
LONG_FLAG_RE = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]*)")


def cli_surface(root: Path, rel_path: str, what: str) -> list:
    """Subcommand names, or long flags, read from the script's own --help output."""
    r = subprocess.run([sys.executable, str(root / rel_path), "--help"], cwd=str(root), capture_output=True, text=True,
                       timeout=30)
    if r.returncode != 0:
        raise RuntimeError(f"{rel_path} --help exited {r.returncode}")
    if what == "subcommands":
        m = USAGE_CHOICES_RE.search(r.stdout)
        return sorted(set(m.group(1).split(","))) if m else []
    return sorted(set(LONG_FLAG_RE.findall(r.stdout)) - {"--help"})


def doc_drift(root: Path) -> list:
    """Documentation that no longer matches the files on disk. A check runs only when its document exists."""
    problems = []
    for src, doc, what in DOC_OWNERS:
        if not (root / src).is_file() or not (root / doc).is_file():
            continue
        text = read(root / doc)
        try:
            names = cli_surface(root, src, what)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            problems.append(f"{src}: cannot read its {what} ({exc})")
            continue
        for name in names:
            if not re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text):
                problems.append(f"{doc}: does not mention {src} {what[:-1]} '{name}'")
    overview = [read(root / d) for d in OVERVIEW_DOCS if (root / d).is_file()]
    if overview:
        joined = "\n".join(overview)
        files = sorted(p for d in ("hooks", "scripts") for p in (root / d).glob("*.py"))
        for p in files:
            if p.name not in joined:
                problems.append(f"{' or '.join(OVERVIEW_DOCS)}: does not mention {rel(root, p)}")
        dirs = [d for d in COMPONENT_DIRS if (root / d).is_dir()]
        dirs += sorted(rel(root, p) for p in (root / "plugins").glob("*") if p.is_dir()) if (root / "plugins").is_dir() else []
        for d in dirs:
            if d + "/" not in joined:
                problems.append(f"{' or '.join(OVERVIEW_DOCS)}: does not mention component directory {d}/")
    changelog = root / "CHANGELOG.md"
    if changelog.is_file() and not re.search(r"^## Unreleased\s*$", read(changelog), re.MULTILINE):
        problems.append("CHANGELOG.md: has no '## Unreleased' section")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="groundwork-inventory", description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when docs/inventory.json or a generated doc section is stale")
    ap.add_argument("--installed", action="store_true", help="print installed names from ~/.claude (names only)")
    ap.add_argument("--stdout", action="store_true", help="print the inventory instead of writing it")
    ap.add_argument("--root", help="repository root (default: this script's repository)")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    if args.installed:
        cdir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
        print(json.dumps(installed(cdir), indent=2, sort_keys=True))
        return 0
    inv = build(root)
    text = dumps(inv)
    if args.stdout:
        sys.stdout.write(text)
        return 0
    inv_path, doc_path = root / INVENTORY_REL, root / DOC_REL
    doc_old = read(doc_path)
    doc_new = render_doc(doc_old, doc_sections(root, inv)) if doc_old else ""
    if args.check:
        stale = []
        if read(inv_path) != text:
            stale.append(INVENTORY_REL)
        if doc_old and doc_new != doc_old:
            stale.append(DOC_REL)
        drift = doc_drift(root)
        if stale:
            print("stale: " + ", ".join(stale) + " (run: python3 scripts/groundwork_inventory.py)", file=sys.stderr)
        for problem in drift:
            print("doc drift: " + problem, file=sys.stderr)
        if stale or drift:
            return 1
        print(f"inventory current: {len(inv['components'])} components; documentation mentions every command and component")
        return 0
    inv_path.parent.mkdir(parents=True, exist_ok=True)
    inv_path.write_text(text, encoding="utf-8")
    if doc_old and doc_new != doc_old:
        doc_path.write_text(doc_new, encoding="utf-8")
    summary = ", ".join(f"{k}={v.get('implemented', 0)}+{v.get('planned', 0)}p" for k, v in inv["counts"].items())
    print(f"wrote {INVENTORY_REL}: {len(inv['components'])} components ({summary})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
