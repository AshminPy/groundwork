#!/usr/bin/env python3
"""Tests for usage telemetry (C7) in 3.0.0-rc.2 (openspec/changes/gw-2-groundwork-3-0-0-rc/): task and model
attribution of telemetry records, compaction counts per task, per-turn usage totals deduplicated by turn id, and the
read-only context inventory. A value Groundwork does not observe stays UNKNOWN.
Run: python3 tests/test_usage_telemetry.py   (or: python3 -m pytest tests -q)
Hooks and the CLI are driven as Claude Code drives them (JSON on stdin) against a temporary CLAUDE_CONFIG_DIR.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import HOOKS, Env, gt, make_repo  # noqa: E402
from test_authority import material  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []
TELEMETRY = HOOKS / "groundwork_telemetry.py"
BRIEF = HOOKS / "groundwork_brief.py"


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


def tele(e: Env, *args: str, stdin: dict | None = None, env: dict | None = None, cwd: Path | None = None):
    return subprocess.run([sys.executable, str(TELEMETRY), *args], input=json.dumps(stdin) if stdin else "",
                          capture_output=True, text=True, timeout=60, env={**e.env, **(env or {})},
                          cwd=str(cwd or e.cfg))


def records(path: Path) -> list:
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def turn(e: Env, repo: Path, turn_id: str, session: str = "s1", **over):
    payload = {"session": session, "turn": turn_id, "agent": "", "cwd": str(repo), "model": "claude-opus-5-5",
               "input_tokens": 100, "output_tokens": 20, "cache_creation_input_tokens": 5,
               "cache_read_input_tokens": 1000, "duration_ms": 1200, **over}
    return tele(e, "turn-usage", json.dumps(payload))


def test_attribution_and_compactions() -> None:
    print("C7: tool records name the task; model and effort only when present; compactions per task")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        material(e, repo, "COR-900")
        tools = e.cfg / "groundwork" / "telemetry" / "tool_events.jsonl"
        base = {"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": "s1", "tool_name": "Read",
                "tool_input": {"file_path": "x"}, "tool_response": {}}
        tele(e, stdin=base)
        rec = records(tools)[-1]
        check("a tool record names the session's task", rec.get("task") == "COR-900", str(rec))
        check("negative: no model or effort in the payload -> none recorded (UNKNOWN)",
              "model" not in rec and "effort" not in rec, str(rec))
        tele(e, stdin={**base, "model": "claude-opus-5-5", "effort": {"level": "medium"}})
        rec = records(tools)[-1]
        check("model and effort are recorded when the payload carries them",
              rec.get("model") == "claude-opus-5-5" and rec.get("effort") == "medium", str(rec))
        tele(e, stdin={**base, "session_id": "s-unbound", "cwd": str(tmp)})
        rec = records(tools)[-1]
        check("outside a repository the record has no task", "task" not in rec, str(rec))
        check("tool records still never store tool input", "file_path" not in json.dumps(records(tools)))

        t0 = e.task(repo, "COR-900")
        check("an rc.2 task starts with a compaction count of zero", t0.get("compactions") == [], str(t0.get("compactions")))
        for trig in ("auto", "manual"):
            subprocess.run([sys.executable, str(BRIEF)], input=json.dumps(
                {"hook_event_name": "PreCompact", "cwd": str(repo), "session_id": "s1", "trigger": trig}),
                capture_output=True, text=True, timeout=60, env=e.env)
        comp = e.task(repo, "COR-900").get("compactions") or []
        check("PreCompact counts against the session's task with its trigger",
              [c.get("trigger") for c in comp] == ["auto", "manual"], str(comp))
        m = e._with_cfg(lambda: gt.task_metrics(e.task(repo, "COR-900")))
        check("task metrics report the compaction count from the ledger",
              m["compactions"] == {"value": 2, "source": "ledger"}, str(m["compactions"]))
        legacy = dict(t0)
        legacy.pop("compactions")
        m = e._with_cfg(lambda: gt.task_metrics(legacy))
        check("negative: an rc.1 record without the count stays unknown",
              m["compactions"] == {"value": None, "source": "unknown"}, str(m["compactions"]))
    finish()


def test_turn_usage() -> None:
    print("C7: per-turn totals, deduplicated by turn id, never summed with steps, occupancy kept apart")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        material(e, repo, "COR-910")
        usage = e.cfg / "groundwork" / "telemetry" / "turn_usage.jsonl"
        m = e._with_cfg(lambda: gt.task_metrics(e.task(repo, "COR-910")))
        check("no turn records -> tokens UNKNOWN, not 0", m["tokens"] == {"value": None, "source": "unknown"},
              str(m["tokens"]))
        r1, r2 = turn(e, repo, "t1"), turn(e, repo, "t1")
        turn(e, repo, "t2", output_tokens=30)
        recs = records(usage)
        check("a repeated turn id is recorded once", len(recs) == 2 and r1.returncode == 0 and r2.returncode == 0
              and "duplicate" in r2.stdout, f"{len(recs)} {r2.stdout}")
        check("a turn record names the task and owner-only file", recs[0].get("task") == "COR-910"
              and (usage.stat().st_mode & 0o077) == 0, str(recs[0]))
        r = turn(e, repo, "t3", kind="step")
        check("negative: step usage is refused (it would double count turn totals)", r.returncode == 2
              and len(records(usage)) == 2, r.stderr)
        r = tele(e, "turn-usage", "{not json")
        check("negative: a malformed payload is refused", r.returncode == 2, r.stderr)
        r = turn(e, repo, "t4", input_tokens=-5)
        check("negative: a negative token count is refused", r.returncode == 2 and len(records(usage)) == 2, r.stderr)
        turn(e, repo, "t9", session="other-session", output_tokens=999)
        m = e._with_cfg(lambda: gt.task_metrics(e.task(repo, "COR-910")))
        tok = (m["tokens"] or {}).get("value") or {}
        check("task tokens sum the task's sessions' turns only", m["tokens"].get("source") == "turn_usage"
              and tok.get("turns") == 2 and tok.get("output_tokens") == 50 and tok.get("input_tokens") == 200
              and tok.get("cache_read_input_tokens") == 2000, str(m["tokens"]))
        check("  ... with no context occupancy mixed in", "ctx_pct" not in json.dumps(m["tokens"]))
        js = json.loads(e.cli(repo, "status", "COR-910", "--json").stdout)
        check("the status projection shows the same usage", (js.get("usage") or {}).get("output_tokens") == 50,
              str(js.get("usage")))
    finish()


def test_inventory() -> None:
    print("C7: read-only context inventory with the compaction window source")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        (e.cfg / "CLAUDE.md").write_text("# global\n" * 50)
        (e.cfg / "rules" / "groundwork").mkdir(parents=True)
        (e.cfg / "rules" / "groundwork" / "core.md").write_text("rule\n" * 20)
        (repo / "CLAUDE.md").write_text("# project\n")
        (e.cfg / "settings.json").write_text(json.dumps({
            "modelSettings": {"claude-opus-5-5": {"autoCompactWindow": "auto"}},
            "enabledPlugins": {"ecc@ecc": True, "off@x": False},
            "mcpServers": {"github": {"command": "gh-mcp", "env": {"TOKEN": "secret-value"}}}}))
        skills = e.cfg / "plugins" / "cache" / "ecc" / "ecc" / "2.2.1" / "skills" / "a"
        skills.mkdir(parents=True)
        (skills / "SKILL.md").write_text("x")
        (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"jira": {}}}))
        mem = e.cfg / "projects" / str(repo.resolve()).replace("/", "-").replace(".", "-") / "memory"
        mem.mkdir(parents=True)
        (mem / "MEMORY.md").write_text("- note\n")
        before = {p: p.stat().st_mtime_ns for p in e.cfg.rglob("*") if p.is_file()}
        r = tele(e, "inventory", "--json", cwd=repo)
        try:
            inv = json.loads(r.stdout)
        except ValueError:
            inv = {}
        names = [f.get("path", "") for f in inv.get("files", [])]
        check("the inventory lists global, rules and project instruction files",
              any(n.endswith("claude/CLAUDE.md") for n in names) and any(n.endswith("core.md") for n in names)
              and any(n.endswith(f"{repo.name}/CLAUDE.md") for n in names), str(names) + r.stderr)
        check("  ... with sizes and a labelled token estimate", all("bytes" in f for f in inv.get("files", []))
              and "estimate" in inv.get("token_estimate_method", ""), str(inv)[:300])
        check("enabled plugins are attributed with their skills (ECC included); disabled ones are not",
              [(p["name"], p["skills"]) for p in inv.get("plugins", [])] == [("ecc@ecc", 1)], str(inv.get("plugins")))
        check("MCP servers are listed by name only", inv.get("mcp_servers") == ["github", "jira"]
              and "secret-value" not in r.stdout, str(inv.get("mcp_servers")))
        check("project memory files are listed", any(f.get("kind") == "memory" for f in inv.get("files", [])),
              str(names))
        cw = inv.get("compaction_window") or {}
        check("the compaction window comes from settings.json modelSettings", cw.get("value") == "auto"
              and "modelSettings.claude-opus-5-5.autoCompactWindow" in cw.get("source", ""), str(cw))
        inv = json.loads(tele(e, "inventory", "--json", env={"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"},
                              cwd=repo).stdout or "{}")
        cw = inv.get("compaction_window") or {}
        check("the environment variable takes precedence", cw.get("value") == "300000"
              and "CLAUDE_CODE_AUTO_COMPACT_WINDOW" in cw.get("source", ""), str(cw))
        after = {p: p.stat().st_mtime_ns for p in e.cfg.rglob("*") if p.is_file()}
        check("the JSON inventory writes nothing", before == after,
              str(set(after) ^ set(before)) + str([p for p in before if before[p] != after.get(p)]))
        r = tele(e, "inventory", cwd=repo)
        reports = list((e.cfg / "groundwork" / "reports").glob("context-inventory-*.md"))
        text = reports[0].read_text() if reports else ""
        check("the text inventory writes one Markdown report and names it", r.returncode == 0 and len(reports) == 1
              and str(reports[0]) in r.stdout and "## MCP servers" in text and "ecc@ecc" in text
              and "## Compaction window" in text and (reports[0].stat().st_mode & 0o077) == 0, r.stdout[:300])
        check("  ... without MCP configuration values", "secret-value" not in text)
        changed = {p for p in after if p.stat().st_mtime_ns != after[p]}
        check("  ... and changes no other file", not changed, str(changed))
        e2 = dict(e.env)
        e2.pop("CLAUDE_CODE_AUTO_COMPACT_WINDOW", None)
        (e.cfg / "settings.json").write_text("{}")
        cw = json.loads(tele(e, "inventory", "--json", cwd=repo).stdout or "{}").get("compaction_window") or {}
        check("negative: nothing set -> the client default, value unknown", cw.get("value") is None
              and "default" in cw.get("source", ""), str(cw))
    cli = (HOOKS.parent / "scripts" / "groundwork_cli.py").read_text()
    check("`groundwork telemetry` dispatches to the installed telemetry script", '"telemetry"' in cli
          and "groundwork_telemetry.py" in cli)
    finish()


TESTS = (test_attribution_and_compactions, test_turn_usage, test_inventory)

if __name__ == "__main__":
    os.environ.pop("CLAUDE_CODE_AUTO_COMPACT_WINDOW", None)
    started = time.time()
    for test in TESTS:
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed ({time.time() - started:.0f}s)")
    sys.exit(1 if FAIL else 0)
