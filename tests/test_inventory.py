#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_inventory.py and the architecture page of
scripts/groundwork_report.py — no Claude Code, no network.

Run: python3 tests/test_inventory.py   (or: python3 -m pytest tests -q)
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INV_SCRIPT = REPO_ROOT / "scripts" / "groundwork_inventory.py"
REPORT_SCRIPT = REPO_ROOT / "scripts" / "groundwork_report.py"

_FAILURES: list[str] = []
PASS = FAIL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {detail}")


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(args, env_extra=None, cwd=None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, timeout=120, env=env, cwd=cwd)


def copy_repo(dst: Path) -> Path:
    """A scannable copy of the parts the generator reads (works whether or not optional folders exist)."""
    for d in ("rules", "playbooks", "hooks", "scripts", "policy", ".claude", "openspec"):
        if (REPO_ROOT / d).is_dir():
            shutil.copytree(REPO_ROOT / d, dst / d)
    (dst / "docs").mkdir()
    for f in ("docs/PLATFORM-ARCHITECTURE.md", "docs/inventory.json", "install.sh"):
        if (REPO_ROOT / f).exists():
            shutil.copy2(REPO_ROOT / f, dst / f)
    return dst


def test_inventory() -> None:
    inv_mod = load(INV_SCRIPT, "gw_inventory_t")
    ms = load(REPO_ROOT / "scripts" / "merge_settings.py", "gw_ms_t")

    print("repository inventory")
    r = run([str(INV_SCRIPT), "--check"])
    check("--check passes on the committed inventory and doc", r.returncode == 0, r.stderr.strip())
    a, b = inv_mod.dumps(inv_mod.build(REPO_ROOT)), inv_mod.dumps(inv_mod.build(REPO_ROOT))
    check("output is deterministic", a == b)
    saved = os.environ.get("CLAUDE_CONFIG_DIR")
    os.environ["CLAUDE_CONFIG_DIR"] = os.path.expanduser("~/.claude-zz-other")
    try:
        c = inv_mod.dumps(inv_mod.build(REPO_ROOT))
    finally:
        if saved is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = saved
    check("output does not depend on this machine's CLAUDE_CONFIG_DIR", a == c and ".claude-zz-other" not in c)
    check("no absolute or home paths in the inventory", str(REPO_ROOT) not in a and os.path.expanduser("~") not in a)
    inv = json.loads(a)
    comps = inv["components"]
    keys = {"id", "kind", "name", "layer", "purpose", "source", "installed_scope", "origin", "trigger", "inputs", "outputs",
            "dependencies", "permissions", "consumers", "status", "evidence"}
    check("every entry has the full field set", all(keys <= set(c) for c in comps))
    check("status is implemented or planned", all(c["status"] in ("implemented", "planned") for c in comps))
    check("implemented entries exist on disk",
          all((REPO_ROOT / c["source"]).exists() for c in comps if c["status"] == "implemented" and not c["source"].startswith("~")))

    data: dict = {}
    ms.merge(data)
    wired = set()
    for groups in data["hooks"].values():
        for g in groups:
            for h in g["hooks"]:
                wired.add(os.path.basename(h["command"].split()[-1]))
    hooks = {c["name"] + ".py": c for c in comps if c["kind"] == "hook" and c["status"] == "implemented" and c["source"].startswith("hooks/")}
    check("hook count equals the scripts wired by merge_settings", set(hooks) == wired, f"{sorted(hooks)} vs {sorted(wired)}")
    tg = hooks.get("groundwork_task_gate.py", {})
    check("hook trigger lists every wired event", all(e in tg.get("trigger", "") for e in ("UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure")), tg.get("trigger", ""))
    libs = {c["name"] for c in comps if c["kind"] == "hook_library"}
    on_disk = {p.stem for p in (REPO_ROOT / "hooks").glob("*.py")} - {"groundwork_engine"}
    check("unwired hook files are libraries, not hooks", libs == on_disk - {n[:-3] for n in wired}, str(libs))
    check("rules counted from disk", sum(1 for c in comps if c["kind"] == "rule") == len(list((REPO_ROOT / "rules").glob("*.md"))))
    check("playbooks counted from disk", sum(1 for c in comps if c["kind"] == "playbook") == len(list((REPO_ROOT / "playbooks").glob("*.md"))))
    check("routines come from ROUTINES", {c["name"] for c in comps if c["kind"] == "routine"} >= {"jira_eod", "news"})
    check("CLI subcommands come from build_parser", "groundwork task" in {c["name"] for c in comps if c["kind"] == "cli_subcommand"})
    check("OpenSpec skills are labelled OpenSpec", all(c["origin"] == "OpenSpec" for c in comps if c["kind"] == "skill" and c["name"].startswith("openspec-")))
    check("telemetry outputs include events.jsonl", "~/.claude/groundwork/telemetry/events.jsonl" in {c["name"] for c in comps if c["kind"] == "telemetry_output"})
    check("rule installed scope comes from install.sh", any(c["installed_scope"].startswith("user (~/.claude/rules/groundwork") for c in comps if c["kind"] == "rule"))

    with tempfile.TemporaryDirectory() as td:
        root = copy_repo(Path(td))
        print("staleness")
        r = run([str(root / "scripts" / "groundwork_inventory.py"), "--root", str(root)])
        check("generator writes into a copy", r.returncode == 0, r.stderr)
        r = run([str(root / "scripts" / "groundwork_inventory.py"), "--root", str(root), "--check"])
        check("--check passes right after generation", r.returncode == 0, r.stderr)
        (root / "rules" / "zz-new.md").write_text("# New rule\n\nBody.\n")
        r = run([str(root / "scripts" / "groundwork_inventory.py"), "--root", str(root), "--check"])
        check("--check fails when a rule is added", r.returncode == 1 and "stale" in r.stderr, r.stderr)
        run([str(root / "scripts" / "groundwork_inventory.py"), "--root", str(root)])
        doc = (root / "docs" / "PLATFORM-ARCHITECTURE.md").read_text()
        doc_edit = doc.replace("| Rules |", "| Rulez |", 1)
        (root / "docs" / "PLATFORM-ARCHITECTURE.md").write_text(doc_edit)
        r = run([str(root / "scripts" / "groundwork_inventory.py"), "--root", str(root), "--check"])
        check("--check fails when a generated doc section is hand-edited", r.returncode == 1 and "PLATFORM-ARCHITECTURE" in r.stderr, r.stderr)

        print("optional folders")
        before = inv_mod.build(root)
        check("works without optional folders", not any(c["kind"] == "gateway_operation" for c in before["components"]))
        (root / "gateway").mkdir()
        (root / "gateway" / "registry.json").write_text(json.dumps({"default_decision": "deny", "contexts": {"allow_patterns": ["^kind-"]},
                                                                  "operations": {"k8s.get": {"decision": "allow", "tool": "k8s_get"},
                                                                                 "k8s.scale": {"decision": "approval", "tool": "k8s_request_change"}}}))
        (root / "gateway" / "server.py").write_text('"""groundwork-gateway: test MCP server."""\nAUDIT = "audit.jsonl"\n')
        pdir = root / "plugins" / "wf"
        (pdir / ".claude-plugin").mkdir(parents=True)
        (pdir / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "wf", "description": "test plugin", "version": "0.1.0"}))
        (pdir / "commands").mkdir()
        (pdir / "commands" / "sre.md").write_text("---\ndescription: Investigate\nhooks:\n  PreToolUse:\n    - command: guard.py\n---\nUse k8s_get and the gke-onboarding pattern.\n")
        (pdir / "scripts").mkdir()
        (pdir / "scripts" / "guard.py").write_text('"""Bash guard."""\nimport sys\nsys.exit(2)\n')
        (pdir / ".mcp.json").write_text(json.dumps({"mcpServers": {"wf-gateway": {"command": "python3", "args": ["-m", "gateway.server"]}}}))
        (root / "intelligence" / "patterns" / "gke-onboarding").mkdir(parents=True)
        (root / "intelligence" / "patterns" / "gke-onboarding" / "pattern.yaml").write_text("id: gke-onboarding\ntitle: Onboard\nversion: 1.0.0\nowner: platform\n")
        (root / "docs" / "capabilities.json").write_text(json.dumps({"capabilities": [{"name": "routines", "summary": "cloud routines", "doc_url": "https://example.invalid/doc"}]}))
        (root / "workflows").mkdir()
        (root / "workflows" / "demo.json").write_text(json.dumps({"name": "demo", "steps": [{"id": "a", "kind": "work"}, {"id": "b", "kind": "review", "needs": ["a"]}]}))
        after = inv_mod.build(root)
        kinds = {c["kind"] for c in after["components"] if c["status"] == "implemented"}
        for k in ("gateway_operation", "plugin", "command", "mcp_server", "pattern", "capability", "workflow_definition"):
            check(f"optional folder scanned: {k}", k in kinds)
        op = next(c for c in after["components"] if c["name"] == "k8s.get")
        check("gateway op consumers link through the MCP tool name", "/sre" in op["consumers"], str(op["consumers"]))
        pat = next(c for c in after["components"] if c["kind"] == "pattern")
        check("pattern consumers linked from command text", "/sre" in pat["consumers"])
        guard = next(c for c in after["components"] if c["name"] == "guard")
        check("plugin hook script found with its command", guard["kind"] == "hook" and "/sre" in guard["trigger"], guard["trigger"])
        check("gateway audit log listed as runtime state", "~/.claude/groundwork/telemetry/gateway-audit.jsonl" in {c["name"] for c in after["components"] if c["kind"] == "telemetry_output"})
        check("approval decision recorded as a permission", "decision: approval" in next(c for c in after["components"] if c["name"] == "k8s.scale")["permissions"])
        run([str(root / "scripts" / "groundwork_inventory.py"), "--root", str(root)])
        doc = (root / "docs" / "PLATFORM-ARCHITECTURE.md").read_text()
        check("workflow diagram falls back to a dependency graph without the engine", "flowchart LR" in doc and "a --> b" in doc)

        print("planned items")
        tasks = root / "openspec" / "changes" / "cloudops-platform-mvp" / "tasks.md"
        tasks.write_text(tasks.read_text() + "\n## 99. Test\n- [ ] 99.1 Build `gateway/new_adapter.py`.\n")
        planned = [c for c in inv_mod.build(root)["components"] if c["name"] == "gateway/new_adapter.py"]
        check("missing path from an open task is planned", bool(planned) and planned[0]["status"] == "planned" and "tasks.md:" in planned[0]["evidence"])
        (root / "gateway" / "new_adapter.py").write_text('"""adapter"""\n')
        check("planned item disappears once the file exists", not [c for c in inv_mod.build(root)["components"] if c["name"] == "gateway/new_adapter.py"])

    print("installed (names only)")
    with tempfile.TemporaryDirectory() as td:
        cdir = Path(td)
        (cdir / "plugins").mkdir()
        (cdir / "settings.json").write_text(json.dumps({
            "env": {"API_TOKEN": "sk-SECRET-VALUE-123"},
            "mcpServers": {"jira": {"command": "x", "env": {"JIRA_TOKEN": "sk-SECRET-VALUE-456"}}},
            "permissions": {"deny": ["Bash(sudo *)"], "allow": ["Read"]},
            "enabledPlugins": {"ecc@ecc": True, "off@x": False},
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/require_material_review.py"},
                                          {"type": "command", "command": "curl -X POST https://hooks.example.invalid/services/T0/B0/SECRETHOOK99"}]}]}}))
        (cdir / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"ecc@ecc": [{"scope": "user", "installPath": "/secret/path", "version": "1.2"}]}}))
        r = run([str(INV_SCRIPT), "--installed"], {"CLAUDE_CONFIG_DIR": str(cdir)})
        check("--installed runs", r.returncode == 0, r.stderr)
        check("--installed never prints values", "SECRET-VALUE" not in r.stdout and "SECRETHOOK99" not in r.stdout and "/secret/path" not in r.stdout and "sudo" not in r.stdout)
        out = json.loads(r.stdout or "{}")
        check("--installed lists names", out.get("enabled_plugins") == ["ecc@ecc"] and out.get("mcp_servers") == ["jira"]
              and out.get("hooks", {}).get("Stop") == ["<external command>", "require_material_review.py"] and out.get("env_keys") == 1)

    print("architecture page")
    rep = load(REPORT_SCRIPT, "gw_report_t")
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        cdir = t / "claude"
        led = cdir / "groundwork" / "tasks" / "repo-abc"
        led.mkdir(parents=True)
        (led / "GW-1.json").write_text(json.dumps({"key": "GW-1", "state": "open", "tier": "MATERIAL", "title": "SECRET TITLE", "repo_root": str(t),
                                                   "updated_at": 1, "evidence": {"verifications": [{}], "reviews": [], "operations": []}}))
        (led / "GW-2.json").write_text(json.dumps({"key": "GW-2", "state": "open", "tier": "STANDARD", "updated_at": "yesterday",
                                                   "evidence": {"verifications": 5, "reviews": None}}))
        audit = t / "audit.jsonl"
        audit.write_text('{"ts":"2026-11-29T10:00:00Z","decision":"deny","operation":"k8s.delete","context":"kind-x","args":"SECRET-ARG"}\nnot json\n')
        (t / "bad_events.jsonl").write_text('{"schema":2,"ts":"2026-11-20T00:00:00","observed":{"agent_types":5},"declared":{"agent_roles":"x"}}\n')
        r = run([str(REPORT_SCRIPT), "architecture", "--inventory", str(REPO_ROOT / "docs" / "inventory.json"), "--events", str(t / "bad_events.jsonl"),
                 "--out", str(t / "out0")], {"CLAUDE_CONFIG_DIR": str(cdir)})
        check("non-list agent fields in telemetry do not crash the page", r.returncode == 0 and (t / "out0" / "architecture.html").exists(), r.stderr)
        env = {"CLAUDE_CONFIG_DIR": str(cdir), "GROUNDWORK_TELEMETRY_PATH": str(t / "none.jsonl"), "GROUNDWORK_TOOL_TELEMETRY_PATH": str(t / "none2.jsonl")}
        r = run([str(REPORT_SCRIPT), "architecture", "--inventory", str(REPO_ROOT / "docs" / "inventory.json"), "--audit", str(audit), "--out", str(t / "out")], env)
        check("architecture subcommand writes the page", r.returncode == 0 and (t / "out" / "architecture.html").exists(), r.stderr)
        page = (t / "out" / "architecture.html").read_text() if (t / "out" / "architecture.html").exists() else ""
        payload = json.loads(page.split('<script id="gw-arch" type="application/json">')[1].split("</script>")[0]) if page else {}
        check("page embeds the inventory", payload.get("inventory_found") is True and len(payload["inventory"]["components"]) > 10)
        check("gateway decisions are observed data", payload.get("observed", {}).get("gateway", {}).get("by_decision") == {"deny": 1}
              and payload["observed"]["gateway"]["malformed"] == 1)
        expected_source = "engine runs_summary()" if (REPO_ROOT / "hooks" / "groundwork_engine.py").is_file() else "task ledger"
        check("task progress comes from the engine when it exists, else the ledger",
              payload["observed"]["tasks"]["source"].startswith(expected_source), payload["observed"]["tasks"]["source"])
        check("malformed ledger types are tolerated", payload["observed"]["tasks"]["by_tier"] == {"MATERIAL": 1, "STANDARD": 1})
        check("declared validation is kept under reported", "validation" in payload.get("reported", {}))
        check("no task titles or audit arguments embedded", "SECRET" not in page)
        check("no external script or network URL", "<script src" not in page and "https://" not in page.split("<script id=\"gw-arch\"")[0])
        node = shutil.which("node")
        if node:
            js = page.split("<script>")[-1].split("</script>")[0]
            p = subprocess.run([node, "-e", "new Function(require('fs').readFileSync(0,'utf8'))"], input=js, capture_output=True, text=True, timeout=60)
            check("page script parses under node", p.returncode == 0, p.stderr[:300])
        else:
            print("  skip page script parse: node not installed")

        (cdir / "hooks").mkdir()
        (cdir / "hooks" / "groundwork_engine.py").write_text("def runs_summary(root):\n    return {'runs': 2, 'by_state': {'RUNNING': 1, 'COMPLETED': 1}, 'title': 'SECRET RUN', 'note': 'x y'}\n")
        r = run([str(REPORT_SCRIPT), "architecture", "--inventory", str(REPO_ROOT / "docs" / "inventory.json"), "--audit", str(audit), "--out", str(t / "out2")], env)
        page2 = (t / "out2" / "architecture.html").read_text() if r.returncode == 0 else ""
        payload2 = json.loads(page2.split('<script id="gw-arch" type="application/json">')[1].split("</script>")[0]) if page2 else {}
        tasks2 = payload2.get("observed", {}).get("tasks", {})
        check("task progress uses engine runs_summary when present", tasks2.get("source", "").startswith("engine")
              and tasks2.get("repos", [{}])[0].get("runs") == {"runs": 2, "by_state": {"RUNNING": 1, "COMPLETED": 1}}, r.stderr)

        r = run([str(REPORT_SCRIPT), "generate", "--architecture-html", "--inventory", str(REPO_ROOT / "docs" / "inventory.json"),
                 "--events", str(t / "none.jsonl"), "--tool-events", str(t / "none2.jsonl"), "--out", str(t / "out3")], env)
        check("generate --architecture-html writes both pages", r.returncode == 0 and (t / "out3" / "dashboard.html").exists()
              and (t / "out3" / "architecture.html").exists(), r.stderr)
        check("generate keeps records= as its last line", r.stdout.strip().splitlines()[-1].startswith("records="))
        check("missing inventory is reported, not fatal", rep.load_inventory(t / "missing.json") is None)

    print("documentation drift")
    check("the repository's documentation has no drift", inv_mod.doc_drift(REPO_ROOT) == [], str(inv_mod.doc_drift(REPO_ROOT)))
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for d in ("hooks", "scripts", "warroom", "intelligence", "gateway", "plugins"):
            if (REPO_ROOT / d).is_dir():
                shutil.copytree(REPO_ROOT / d, root / d, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
        (root / "docs").mkdir()
        for f in ("README.md", "CHANGELOG.md", "docs/ARCHITECTURE.md", "docs/STATE-ENGINE.md", "docs/WAR-ROOM.md"):
            shutil.copy2(REPO_ROOT / f, root / f)
        check("a copy starts without drift", inv_mod.doc_drift(root) == [], str(inv_mod.doc_drift(root)))

        se = root / "docs" / "STATE-ENGINE.md"
        se.write_text(se.read_text().replace("resume", "restart"))
        d = inv_mod.doc_drift(root)
        check("an engine subcommand the state engine doc never names is drift",
              any("STATE-ENGINE.md" in p and "'resume'" in p for p in d), str(d))
        se.write_text((REPO_ROOT / "docs" / "STATE-ENGINE.md").read_text())

        wr = root / "docs" / "WAR-ROOM.md"
        wr.write_text(wr.read_text().replace("--roles", "--role-file"))
        d = inv_mod.doc_drift(root)
        check("a War Room flag its doc never names is drift", any("'--roles'" in p for p in d), str(d))
        wr.write_text((REPO_ROOT / "docs" / "WAR-ROOM.md").read_text())

        (root / "scripts" / "groundwork_zz_new.py").write_text('"""New script."""\n')
        d = inv_mod.doc_drift(root)
        check("a new script the overview docs never name is drift", any("scripts/groundwork_zz_new.py" in p for p in d), str(d))
        (root / "scripts" / "groundwork_zz_new.py").unlink()

        (root / "plugins" / "zz-new-plugin").mkdir(parents=True)
        d = inv_mod.doc_drift(root)
        check("a new plugin directory the overview docs never name is drift", any("plugins/zz-new-plugin/" in p for p in d), str(d))
        (root / "plugins" / "zz-new-plugin").rmdir()

        cl = root / "CHANGELOG.md"
        cl.write_text(cl.read_text().replace("## Unreleased", "## Next", 1))
        d = inv_mod.doc_drift(root)
        check("a changelog without an Unreleased section is drift", any("Unreleased" in p for p in d), str(d))
        cl.write_text((REPO_ROOT / "CHANGELOG.md").read_text())
        check("drift clears once the docs are restored", inv_mod.doc_drift(root) == [], str(inv_mod.doc_drift(root)))

        (root / "docs" / "STATE-ENGINE.md").unlink()
        d = inv_mod.doc_drift(root)
        check("a check is skipped when its owning doc is absent", not any("STATE-ENGINE.md" in p for p in d), str(d))
    finish()


if __name__ == "__main__":
    try:
        test_inventory()
    except AssertionError as e:
        print(f"\n{PASS} passed, {FAIL} failed")
        print(e)
        sys.exit(1)
    print(f"\n{PASS} passed, {FAIL} failed")
