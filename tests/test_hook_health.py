#!/usr/bin/env python3
"""Hook runtime health: Python 3.9 compatibility, pinned interpreter, fail-closed mandatory controls, and the
health check that reports hooks which cannot run.

Deterministic, no model calls. Run: python3 tests/test_hook_health.py   (or: python3 -m pytest tests -q)
"""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOKS = REPO / "hooks"
SCRIPTS = REPO / "scripts"
PY39 = "/usr/bin/python3"

_FAILURES = []
PASS = FAIL = 0


def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {str(detail)[:600]}")


def finish():
    if _FAILURES:
        raise AssertionError("\n".join(_FAILURES))


def _pipe_annotations(tree):
    for node in ast.walk(tree):
        anns = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            anns = [x.annotation for x in a.posonlyargs + a.args + a.kwonlyargs + [y for y in (a.vararg, a.kwarg) if y]]
            anns.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            anns = [node.annotation]
        for ann in anns:
            if ann is not None and any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr) for n in ast.walk(ann)):
                return True
    return False


def _has_future(tree):
    return any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
               for n in tree.body)


def _py_version(py):
    try:
        r = subprocess.run([py, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], capture_output=True, text=True)
        return tuple(int(x) for x in r.stdout.split(".")) if r.returncode == 0 else None
    except OSError:
        return None


def merge_env(cfg: Path, py: str) -> dict:
    return dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), GROUNDWORK_PYTHON=py, HOME=os.environ.get("HOME", ""))


ROOTS = {}  # command string prefix -> plugin root, so run_cmd sets CLAUDE_PLUGIN_ROOT as Claude Code does


def install_hooks(cfg: Path, py: str) -> dict:
    """Install the way install.sh does: hook scripts into <cfg>/hooks, the plugin staged into
    <cfg>/groundwork/plugin with the interpreter pin, settings merged and the plugin enabled. Returns the plugin's
    hooks.json document, which has the same {"hooks": {event: [groups]}} shape the old settings entries had."""
    (cfg / "hooks").mkdir(parents=True)
    for f in HOOKS.glob("*.py"):
        shutil.copy(f, cfg / "hooks" / f.name)
    root = cfg / "groundwork" / "plugin"
    r = subprocess.run([sys.executable, str(SCRIPTS / "stage_plugin.py"), str(root)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    (cfg / "groundwork" / "PYTHON").write_text(py + "\n")
    r = subprocess.run([sys.executable, str(SCRIPTS / "merge_settings.py"), str(cfg / "settings.json")],
                       capture_output=True, text=True, env=merge_env(cfg, py))
    assert r.returncode == 0, r.stderr
    settings = json.loads((cfg / "settings.json").read_text())
    settings["enabledPlugins"] = {"groundwork@groundwork": True}
    (cfg / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    ROOTS["current"] = str(root)
    return json.loads((root / "hooks" / "hooks.json").read_text())


def entries(settings, event, needle):
    return [h for g in settings.get("hooks", {}).get(event, []) for h in g["hooks"] if needle in h["command"]]


def run_cmd(command, payload, cwd, env=None):
    env = dict(env or os.environ)
    if "CLAUDE_PLUGIN_ROOT" in command and "current" in ROOTS:
        env.setdefault("CLAUDE_PLUGIN_ROOT", ROOTS["current"])
    return subprocess.run(["sh", "-c", command], input=json.dumps(payload), capture_output=True, text=True,
                          cwd=cwd, env=env)


def test_python39_compat():
    print("Python 3.9 compatibility")
    for f in sorted(list(HOOKS.glob("*.py")) + list(SCRIPTS.glob("*.py"))):
        tree = ast.parse(f.read_text())
        if _pipe_annotations(tree):
            check(f"{f.parent.name}/{f.name}: `X | Y` annotations come with `from __future__ import annotations`",
                  _has_future(tree))
    if _py_version(PY39) != (3, 9):
        print(f"  skip runtime 3.9 import check: {PY39} is not Python 3.9 here")
        return
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, HOME=tmp, CLAUDE_CONFIG_DIR=os.path.join(tmp, ".claude"))
        for d in (HOOKS, SCRIPTS):
            for f in sorted(d.glob("*.py")):
                r = subprocess.run([PY39, "-c", f"import sys; sys.argv=['x']; sys.path.insert(0, {str(d)!r}); "
                                    f"import {f.stem}"], capture_output=True, text=True, env=env, cwd=tmp)
                check(f"{d.name}/{f.name} imports under Python 3.9", r.returncode == 0, r.stderr[-300:])


def test_plugin_hooks_and_merge():
    print("plugin hooks.json: launcher, fail-closed entries; merge_settings registers no hook; upgrade, unmerge")
    gen = subprocess.run([sys.executable, str(SCRIPTS / "merge_settings.py"), "--print-plugin-hooks"],
                         capture_output=True, text=True)
    committed = json.loads((HOOKS / "hooks.json").read_text())
    check("committed hooks/hooks.json equals `merge_settings.py --print-plugin-hooks`",
          gen.returncode == 0 and json.loads(gen.stdout) == committed, gen.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg dir"
        py = sys.executable
        s = install_hooks(cfg, py)
        cmds = [h["command"] for ev in s["hooks"].values() for g in ev for h in g["hooks"]]
        run = '"${CLAUDE_PLUGIN_ROOT}/hooks/groundwork_run.sh" '
        check("every plugin hook command starts with the pinned-interpreter launcher",
              len(cmds) == 19 and all(c.startswith(run) for c in cmds), cmds[:2])
        check("every hook script is reached in <config dir>/hooks through the plugin root",
              all('"${CLAUDE_PLUGIN_ROOT}/../../hooks/' in c for c in cmds) and not any("~/.claude" in c for c in cmds),
              cmds[:2])
        check("the reply-format check is not registered", not any("groundwork_reply_check.py" in c for c in cmds))
        push = entries(s, "PreToolUse", "block_protected_push.py")
        gate = entries(s, "PreToolUse", "groundwork_task_gate.py")
        review = entries(s, "Stop", "require_material_review.py")
        guard = '"${CLAUDE_PLUGIN_ROOT}/../../hooks/groundwork_guard.py"'
        check("PreToolUse push guard fails closed (onFailure block)", len(push) == 1 and push[0].get("onFailure") == "block")
        check("PreToolUse task gate fails closed (onFailure block)", len(gate) == 1 and gate[0].get("onFailure") == "block")
        check("PreToolUse push guard and task gate run through groundwork_guard.py",
              len(push) == 1 and len(gate) == 1 and all(f"{run}{guard} " in h["command"] for h in push + gate),
              [h["command"] for h in push + gate])
        other_gate = [h["command"] for ev in ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure")
                      for h in entries(s, ev, "groundwork_task_gate.py")]
        check("task gate's other events do not use the guard",
              len(other_gate) == 3 and not any("groundwork_guard.py" in c for c in other_gate), other_gate)
        check("Stop review gate runs through groundwork_guard.py --stop",
              len(review) == 1 and f"{guard} --stop " in review[0]["command"], review)
        check("Stop review gate has the block fallback", len(review) == 1 and '"decision":"block"' in review[0]["command"])
        check("advisory entries carry no onFailure",
              all("onFailure" not in h for ev, groups in s["hooks"].items() for g in groups for h in g["hooks"]
                  if not (ev == "PreToolUse" and ("push" in h["command"] or "task_gate" in h["command"]))))
        check("health check registered on SessionStart", len(entries(s, "SessionStart", "groundwork_health.py\" --session-start")) == 1)
        settings = json.loads((cfg / "settings.json").read_text())
        check("merge writes no hook entry into settings.json", "hooks" not in settings, settings.get("hooks"))
        check("merge no longer sets an ECC plugin option", "ecc@ecc" not in settings.get("pluginConfigs", {}))
        check("statusLine names the pinned interpreter and this config dir (M0 L7)",
              settings.get("statusLine", {}).get("command") == f"{py} '{cfg}'/groundwork/bin/groundwork_statusline.py",
              settings.get("statusLine"))

        # idempotent
        before = (cfg / "settings.json").read_text()
        subprocess.run([sys.executable, str(SCRIPTS / "merge_settings.py"), str(cfg / "settings.json")],
                       capture_output=True, text=True, env=merge_env(cfg, py))
        check("second merge changes nothing", (cfg / "settings.json").read_text() == before)

        # upgrade from a 2.6.0 install and from an M0 install: every Groundwork entry removed, user hook kept
        m0_push = f"{py} {cfg}/hooks/groundwork_guard.py {cfg}/hooks/block_protected_push.py"
        legacy = Path(tmp) / "legacy.json"
        legacy.write_text(json.dumps({"statusLine": {"type": "command", "command": "python3 ~/.claude/groundwork/bin/groundwork_statusline.py"},
                                      "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/block_protected_push.py"}]},
                           {"matcher": "Bash", "hooks": [{"type": "command", "command": m0_push, "onFailure": "block"}]},
                           {"matcher": "", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/groundwork_task_gate.py"}]},
                           {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-own-guard.sh"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/require_material_review.py"}]},
                     {"hooks": [{"type": "command", "command": f"{py} {cfg}/hooks/groundwork_reply_check.py"}]}],
            "UserPromptExpansion": [{"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/groundwork_task_gate.py"}]}]}}))
        r = subprocess.run([sys.executable, str(SCRIPTS / "merge_settings.py"), str(legacy)], capture_output=True,
                           text=True, env=merge_env(cfg, py))
        u = json.loads(legacy.read_text())
        ucmds = [h["command"] for ev in u.get("hooks", {}).values() for g in ev for h in g["hooks"]]
        check("upgrade: only the user's hook remains (2.6.0 and M0 entries removed)", ucmds == ["my-own-guard.sh"], ucmds)
        check("upgrade: the change list names each removed entry", r.stdout.count("the Groundwork plugin registers it") == 6, r.stdout)
        check("upgrade: the earlier shared statusLine is replaced by this profile's",
              u.get("statusLine", {}).get("command", "").endswith(f"'{cfg}'/groundwork/bin/groundwork_statusline.py"), u.get("statusLine"))

        # unmerge removes Groundwork forms, keeps the user's hook
        u["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/groundwork_brief.py"}]}]
        legacy.write_text(json.dumps(u))
        subprocess.run([sys.executable, str(SCRIPTS / "unmerge_settings.py"), str(legacy)], capture_output=True,
                       text=True, env=merge_env(cfg, py))
        left = json.loads(legacy.read_text())
        lcmds = [h["command"] for ev in left.get("hooks", {}).values() for g in ev for h in g["hooks"]]
        check("unmerge: only the user's hook remains", lcmds == ["my-own-guard.sh"], lcmds)
        check("unmerge: Groundwork statusLine removed", "statusLine" not in left, left.get("statusLine"))


def test_launcher():
    print("hooks/groundwork_run.sh: starts the pinned interpreter, refuses a bad pin")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        install_hooks(cfg, sys.executable)
        launcher = cfg / "groundwork" / "plugin" / "hooks" / "groundwork_run.sh"
        pin = cfg / "groundwork" / "PYTHON"
        probe = Path(tmp) / "probe.py"
        probe.write_text("import sys; print(sys.executable, *sys.argv[1:])\n")

        def run():
            return subprocess.run([str(launcher), str(probe), "a b"], capture_output=True, text=True)

        r = run()
        check("staged launcher is executable and runs the script with the pinned interpreter and its arguments",
              r.returncode == 0 and r.stdout.strip() == f"{sys.executable} a b", (r.returncode, r.stdout, r.stderr))
        for label, body, needle in (("missing", None, "is missing"), ("empty", "", "is empty"),
                                    ("relative", "python3\n", "not an absolute path"),
                                    ("not executable", "/nonexistent/python3\n", "is not executable")):
            if body is None:
                pin.unlink()
            else:
                pin.write_text(body)
            r = run()
            check(f"pin {label}: exit 1 with the reason, script not run",
                  r.returncode == 1 and needle in r.stderr and r.stdout == "", (r.returncode, r.stdout, r.stderr))
        pin.write_text(sys.executable + "\n")
        r = subprocess.run([str(launcher)], capture_output=True, text=True)
        check("no script named: exit 1", r.returncode == 1, r)


def test_fail_closed_at_runtime():
    print("mandatory controls fail closed when they cannot run")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        s = install_hooks(cfg, sys.executable)
        work = Path(tmp) / "work"
        work.mkdir()
        pin = cfg / "groundwork" / "PYTHON"
        review = entries(s, "Stop", "require_material_review.py")[0]["command"]
        push = entries(s, "PreToolUse", "block_protected_push.py")[0]["command"]
        pre_in = {"hook_event_name": "PreToolUse", "cwd": str(work), "tool_name": "Bash", "tool_input": {"command": "ls"}}
        for label, body in (("a missing interpreter", "/nonexistent/python3\n"), ("a missing pin", None)):
            if body is None:
                pin.unlink()
            else:
                pin.write_text(body)
            r = run_cmd(review, {"hook_event_name": "Stop", "cwd": str(work), "transcript_path": ""}, work)
            try:
                out = json.loads(r.stdout)
            except ValueError:
                out = {}
            check(f"Stop review gate with {label} prints a block decision (exit 0, stdout not blank)",
                  r.returncode == 0 and out.get("decision") == "block" and "exit 1" in out.get("reason", ""), r.stdout + r.stderr)
            r = run_cmd(push, pre_in, work)
            check(f"push guard with {label} exits non-zero, not 0 (onFailure \"block\" then blocks the call)",
                  r.returncode not in (0, 2) and "Groundwork" in r.stderr, (r.returncode, r.stderr[-200:]))
        pin.write_text(sys.executable + "\n")

        # a pinned executable that is not Python exits 0 without running anything; the launcher must not take that
        # as an allow for a mandatory control
        fake = shutil.which("true") or "/usr/bin/true"
        pin.write_text(fake + "\n")
        r = run_cmd(push, {**pre_in, "tool_input": {"command": "git push --force origin HEAD:main"}}, work)
        check("push guard with a non-Python pin (true) exits 2 and names the cause (was exit 0, the push allowed)",
              r.returncode == 2 and "did not run the mandatory control block_protected_push.py" in r.stderr,
              (r.returncode, r.stderr[-300:]))
        gate_cmd = entries(s, "PreToolUse", "groundwork_task_gate.py")[0]["command"]
        r = run_cmd(gate_cmd, pre_in, work)
        check("task gate with a non-Python pin exits 2", r.returncode == 2 and "groundwork_task_gate.py" in r.stderr,
              (r.returncode, r.stderr[-300:]))
        r = run_cmd(review, {"hook_event_name": "Stop", "cwd": str(work), "transcript_path": ""}, work)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("Stop review gate with a non-Python pin prints a block decision",
              r.returncode == 0 and out.get("decision") == "block" and "exit 2" in out.get("reason", ""), r.stdout + r.stderr)
        r = subprocess.run([sys.executable, str(cfg / "hooks" / "groundwork_health.py"), "--config-dir", str(cfg)],
                           capture_output=True, text=True)
        check("doctor names a non-Python pin (exit 1, no traceback)",
              r.returncode == 1 and "is not Python" in r.stdout and "Traceback" not in r.stderr, r.stdout + r.stderr[-300:])
        # a non-Python pin that prints its arguments must not leave text in front of the Stop fallback's decision
        pin.write_text("/bin/echo\n")
        r = run_cmd(review, {"hook_event_name": "Stop", "cwd": str(work), "transcript_path": ""}, work)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("Stop review gate with an echo pin: stdout is exactly one block decision",
              r.returncode == 0 and out.get("decision") == "block", r.stdout + r.stderr)
        r = run_cmd(push, pre_in, work)
        check("push guard with an echo pin exits 2 with nothing on stdout",
              r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout, r.stderr[-200:]))
        pin.write_text(sys.executable + "\n")
        r = run_cmd(push, pre_in, work)
        check("push guard with the Python pin and a harmless command: exit 0, no output (the token check passes)",
              r.returncode == 0 and r.stdout.strip() == "", (r.returncode, r.stdout, r.stderr[-300:]))

        # a broken sibling module makes the task gate fail (Claude Code then blocks, onFailure "block")
        (cfg / "hooks" / "groundwork_tasks.py").write_text("raise ImportError('simulated broken install')\n")
        gate = entries(s, "PreToolUse", "groundwork_task_gate.py")[0]["command"]
        r = run_cmd(gate, {"hook_event_name": "PreToolUse", "cwd": str(work), "tool_name": "Bash",
                           "tool_input": {"command": "true"}}, work)
        check("task gate with a broken groundwork_tasks module exits non-zero (was exit 0, no gate)",
              r.returncode not in (0, 2) and "simulated broken install" in r.stderr, (r.returncode, r.stderr[-300:]))

        # the review gate itself raising, and a broken module it imports, both reach the Stop block fallback
        review_ok = entries(s, "Stop", "require_material_review.py")[0]["command"]
        stop_in = {"hook_event_name": "Stop", "cwd": str(work), "transcript_path": ""}
        for label, target, body in (
                ("review gate raising inside Python", "require_material_review.py", "raise RuntimeError('simulated crash')\n"),
                ("a broken groundwork_shared module", "groundwork_shared.py", "raise ImportError('simulated broken install')\n")):
            saved = (cfg / "hooks" / target).read_text()
            (cfg / "hooks" / target).write_text(body)
            r = run_cmd(review_ok, stop_in, work)
            (cfg / "hooks" / target).write_text(saved)
            try:
                out = json.loads(r.stdout)
            except ValueError:
                out = {}
            check(f"Stop review gate with {label} prints a block decision",
                  r.returncode == 0 and out.get("decision") == "block" and "exit 1" in out.get("reason", ""), r.stdout + r.stderr)

    print("review gate fails closed once a complete change exists")
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        ch = repo / "openspec" / "changes" / "demo"
        ch.mkdir(parents=True)
        (ch / "tasks.md").write_text("- [x] done\n")
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(repo / "cfg")}
        r = subprocess.run([sys.executable, str(HOOKS / "require_material_review.py")], capture_output=True, text=True,
                           env=env, input=json.dumps({"cwd": str(repo), "session_id": "s1"}))
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("a complete change no task records blocks the stop (ledger has no evidence for it)",
              out.get("decision") == "block" and "no Groundwork task records them" in out.get("reason", ""), r.stdout)
        r = subprocess.run([sys.executable, str(HOOKS / "require_material_review.py")], capture_output=True, text=True,
                           env=env, input=json.dumps({"cwd": str(repo), "session_id": "s1", "stop_hook_active": True}))
        check("the repeated stop is allowed (no stop loop; D6)", r.returncode == 0 and not r.stdout.strip(), r.stdout)


def test_health_check():
    print("health check")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        install_hooks(cfg, sys.executable)
        health = str(cfg / "hooks" / "groundwork_health.py")
        hooks_json = cfg / "groundwork" / "plugin" / "hooks" / "hooks.json"
        settings_path = cfg / "settings.json"

        def doctor(env=None):
            return subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True,
                                  env=env)

        r = doctor()
        check("healthy install: exit 0 and every entry ran", r.returncode == 0 and "ran cleanly" in r.stdout, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, health, "--session-start"], capture_output=True, text=True, input="{}",
                           env=dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg)))
        check("healthy install: SessionStart prints nothing", r.returncode == 0 and r.stdout.strip() == "", r.stdout)
        real = {k: Path(tmp) / f"real-{k.lower()}.jsonl" for k in
                ("GROUNDWORK_TELEMETRY_PATH", "GROUNDWORK_TOOL_TELEMETRY_PATH", "GROUNDWORK_USAGE_PATH")}
        r = doctor(dict(os.environ, **{k: str(v) for k, v in real.items()}))
        check("probes write nothing to telemetry path overrides from the environment",
              r.returncode == 0 and not any(v.exists() for v in real.values()), [str(v) for v in real.values() if v.exists()])
        push_py = cfg / "hooks" / "block_protected_push.py"
        saved = push_py.read_text()
        for label, body in (("not JSON", "print('hello')\n"), ("invalid JSON", "print('{not json')\n")):
            push_py.write_text(body)
            r = doctor()
            check(f"reports a PreToolUse control that prints {label} (the guard blocks it)",
                  r.returncode == 1 and "block_protected_push.py" in r.stdout and "not a JSON object" in r.stdout,
                  r.stdout)
        push_py.write_text(saved)

        h0 = json.loads(hooks_json.read_text())
        guard = '"${CLAUDE_PLUGIN_ROOT}/../../hooks/groundwork_guard.py" '
        unguarded = json.loads(json.dumps(h0))
        for g in unguarded["hooks"]["PreToolUse"]:
            for h in g["hooks"]:
                h["command"] = h["command"].replace(guard, "")
        hooks_json.write_text(json.dumps(unguarded))
        r = doctor()
        check("reports a mandatory PreToolUse control not run through the guard",
              r.returncode == 1 and r.stdout.count("not run through groundwork_guard.py") == 2, r.stdout)
        for g in unguarded["hooks"]["Stop"]:
            for h in g["hooks"]:
                h["command"] = h["command"].replace(guard + "--stop ", "")
        hooks_json.write_text(json.dumps(unguarded))
        r = doctor()
        check("reports the Stop review gate not run through the guard",
              r.returncode == 1 and "Stop require_material_review.py: malformed output is not blocked" in r.stdout,
              r.stdout)

        h = json.loads(json.dumps(h0))
        for g in h["hooks"]["PreToolUse"]:
            for e in g["hooks"]:
                e.pop("onFailure", None)
        hooks_json.write_text(json.dumps(h))
        (cfg / "groundwork" / "PYTHON").write_text("/nonexistent/python3\n")
        r = doctor()
        check("broken install: exit 1", r.returncode == 1, r.stdout)
        check("reports a mandatory control that does not fail closed", "does not fail closed" in r.stdout, r.stdout)
        check("reports a pinned interpreter that does not run", "/nonexistent/python3" in r.stdout and "does not run" in r.stdout, r.stdout)
        r = subprocess.run([sys.executable, health, "--session-start"], capture_output=True, text=True, input="{}",
                           env=dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg)))
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("broken install: SessionStart warns the user (systemMessage) and Claude, exit 0",
              r.returncode == 0 and "problem" in out.get("systemMessage", "")
              and "additionalContext" in out.get("hookSpecificOutput", {}), r.stdout)

        h["hooks"]["Stop"] = [g for g in h["hooks"]["Stop"] if "require_material_review" not in g["hooks"][0]["command"]]
        hooks_json.write_text(json.dumps(h))
        (cfg / "groundwork" / "PYTHON").write_text("python3\n")
        r = doctor()
        check("reports an unregistered mandatory control", "require_material_review.py is not registered" in r.stdout, r.stdout)
        check("reports an unpinned interpreter", "not an absolute path" in r.stdout, r.stdout)
        hooks_json.write_text(json.dumps(h0))
        (cfg / "groundwork" / "PYTHON").write_text(sys.executable + "\n")
        check("restored install is healthy again (precondition for the cases below)", doctor().returncode == 0)

        s0 = json.loads(settings_path.read_text())
        s = dict(s0, enabledPlugins={"groundwork@groundwork": False})
        settings_path.write_text(json.dumps(s))
        r = doctor()
        check("reports the plugin installed but disabled (its hooks do not run)",
              r.returncode == 1 and "is not enabled" in r.stdout and "is not registered" in r.stdout, r.stdout)
        dup = json.loads(json.dumps(s0))
        dup["hooks"] = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "onFailure": "block",
            "command": f"{sys.executable} {cfg}/hooks/groundwork_guard.py {cfg}/hooks/block_protected_push.py"}]}]}
        settings_path.write_text(json.dumps(dup))
        r = doctor()
        check("reports a Groundwork hook registered in both the plugin and settings.json",
              r.returncode == 1 and "PreToolUse block_protected_push.py: registered twice" in r.stdout, r.stdout)
        settings_path.write_text(json.dumps(s0))
        plugin = cfg / "groundwork" / "plugin"
        plugin.rename(cfg / "groundwork" / "plugin.moved")
        r = doctor()
        check("reports the plugin not staged", r.returncode == 1 and "is not staged" in r.stdout, r.stdout)
        (cfg / "groundwork" / "plugin.moved").rename(plugin)
        check("restored again: healthy", doctor().returncode == 0)


def test_guard_blocks_malformed_output():
    print("groundwork_guard.py: malformed output from a mandatory control blocks the tool call")
    guard = str(HOOKS / "groundwork_guard.py")
    with tempfile.TemporaryDirectory() as tmp:
        ctl = Path(tmp) / "control.py"

        def run(body, stdin="{}"):
            ctl.write_text(body + "\n")
            direct = subprocess.run([sys.executable, str(ctl)], input=stdin.encode(), capture_output=True)
            guarded = subprocess.run([sys.executable, guard, str(ctl)], input=stdin.encode(), capture_output=True)
            return direct, guarded

        for label, body in (("text that is not JSON", "print('hello')"),
                            ("truncated JSON", "import sys; sys.stdout.write('{\"hookSpecificOutput\":')"),
                            ("JSON that is not an object", "print('[]')"),
                            ("bytes that are not UTF-8", "import sys; sys.stdout.buffer.write(b'\\xff\\xfe')")):
            direct, r = run(body)
            # Precondition: the control itself exits 0 with output, so a block can only come from the guard.
            check(f"{label}: control alone exits 0 with output (precondition)",
                  direct.returncode == 0 and direct.stdout != b"", direct.stderr[-200:])
            check(f"{label}: guard exits 2 (blocks), prints nothing on stdout, gives the reason on stderr",
                  r.returncode == 2 and r.stdout == b"" and b"not a JSON object" in r.stderr, r)
        deny = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                  "permissionDecisionReason": "protected"}})
        _, r = run(f"print({deny!r})")
        check("a JSON decision passes through unchanged", r.returncode == 0 and json.loads(r.stdout) == json.loads(deny), r)
        _, r = run("pass")
        check("empty output: exit 0 and no decision", r.returncode == 0 and r.stdout == b"", r)
        _, r = run("import sys; print('denied here', file=sys.stderr); sys.exit(2)")
        check("control exit 2 kept, with its stderr", r.returncode == 2 and b"denied here" in r.stderr, r)
        _, r = run("raise SystemExit(1)")
        check("control exit 1 kept (onFailure blocks it)", r.returncode == 1, r)
        _, r = run("import json, sys; d = json.load(sys.stdin); print(json.dumps({'seen': d['tool_name']}))",
                   stdin=json.dumps({"tool_name": "Bash"}))
        check("hook input reaches the control unchanged", r.returncode == 0 and json.loads(r.stdout) == {"seen": "Bash"}, r)
        r = subprocess.run([sys.executable, guard, str(Path(tmp) / "missing.py")], input=b"{}", capture_output=True)
        check("a missing control does not exit 0", r.returncode != 0, r)
        r = subprocess.run([sys.executable, guard], input=b"{}", capture_output=True)
        check("no control named: exit 2", r.returncode == 2, r)

        def run_stop(body):
            ctl.write_text(body + "\n")
            return subprocess.run([sys.executable, guard, "--stop", str(ctl)], input=b"{}", capture_output=True)

        r = run_stop("print('{not json')")
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("--stop: malformed output becomes a block decision with exit 0",
              r.returncode == 0 and out.get("decision") == "block" and "not a JSON object" in out.get("reason", ""), r)
        r = run_stop("print('{\"decision\": \"block\", \"reason\": \"x\"}')")
        check("--stop: a JSON decision passes through unchanged",
              r.returncode == 0 and json.loads(r.stdout) == {"decision": "block", "reason": "x"}, r)
        r = run_stop("pass")
        check("--stop: empty output stays empty", r.returncode == 0 and r.stdout == b"", r)
        r = run_stop("raise SystemExit(1)")
        check("--stop: control exit 1 kept for the shell fallback", r.returncode == 1, r)

        cfg = Path(tmp) / "cfg"
        s = install_hooks(cfg, sys.executable)
        cmd = entries(s, "PreToolUse", "block_protected_push.py")[0]["command"]
        (cfg / "hooks" / "block_protected_push.py").write_text("print('{not json')\n")
        r = run_cmd(cmd, {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                          "tool_input": {"command": "ls"}}, tmp)
        check("registered push-guard command blocks (exit 2) when the control prints malformed output",
              r.returncode == 2 and r.stdout == "" and "block_protected_push.py" in r.stderr, (r.returncode, r.stderr))
        stop_cmd = entries(s, "Stop", "require_material_review.py")[0]["command"]
        for label, body in (("malformed output", "print('{not json')\n"), ("a crash", "raise SystemExit(1)\n")):
            (cfg / "hooks" / "require_material_review.py").write_text(body)
            r = run_cmd(stop_cmd, {"hook_event_name": "Stop", "stop_hook_active": False}, tmp)
            try:
                decision = json.loads(r.stdout).get("decision")
            except ValueError:
                decision = None
            check(f"registered Stop review gate prints a block decision on {label}",
                  r.returncode == 0 and decision == "block", (r.returncode, r.stdout, r.stderr))


def test_uninstall_covers_installed_hooks():
    print("uninstall removes every hook file install copies")
    uninstall = (REPO / "uninstall.sh").read_text()
    for f in sorted(HOOKS.glob("*.py")):
        check(f"uninstall.sh removes hooks/{f.name} (install.sh copies hooks/*.py)",
              f'"$CLAUDE_DIR/hooks/{f.name}"' in uninstall)


def test_python_resolver():
    print("installer Python resolution (scripts/lib/python.sh)")
    with tempfile.TemporaryDirectory() as tmp:
        stubs = Path(tmp) / "bin"
        stubs.mkdir()
        old = stubs / "python3"  # stands in for a Python older than 3.10
        old.write_text("#!/bin/sh\nexit 1\n")
        new = stubs / "python3.19"  # newer than any real one beside it
        new.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n")
        for f in (old, new):
            f.chmod(0o755)
        lib = REPO / "scripts" / "lib" / "python.sh"
        script = (f'source "{lib}"; gw_use_python || exit 3; echo "$GROUNDWORK_PYTHON"; '
                  'python3 -c "import sys; print(sys.version_info >= (3, 10)); print(sys.executable)"; '
                  'echo "$GW_PY_SHIM_DIR"; gw_python_cleanup; [ -d "$GW_PY_SHIM_DIR" ] && echo kept || echo removed')
        env = {"PATH": f"{stubs}:/usr/bin:/bin", "HOME": tmp, "TMPDIR": tmp}
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
        lines = r.stdout.split()
        check("a too-old python3 first on PATH is skipped; a versioned python3.1x is chosen",
              r.returncode == 0 and lines[:1] == [str(new)], r.stdout + r.stderr)
        check("setup's own `python3` then runs the chosen interpreter, and sys.executable is the real one (not the wrapper)",
              lines[1:3] == ["True", sys.executable], r.stdout)
        check("the wrapper directory is removed by the shell that created it", lines[-1:] == ["removed"], r.stdout)
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                           env={**env, "GROUNDWORK_PYTHON": str(old)})
        check("a GROUNDWORK_PYTHON that does not qualify is skipped", r.stdout.split()[:1] == [str(new)], r.stdout)
        future = Path(tmp) / "future"
        future.mkdir()
        nxt = future / "python3.15"  # a release newer than any fixed list written today
        nxt.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n")
        nxt.chmod(0o755)
        r = subprocess.run(["/bin/bash", "-c", f'source "{lib}"; gw_resolve_python'], capture_output=True, text=True,
                           env={**env, "PATH": f"{stubs / 'only-old'}:{future}:/nonexistent"})
        check("a newer versioned python3.1x than 3.14 is found on PATH", r.stdout.strip() == str(nxt), r.stdout + r.stderr)
        inherited = (f'source "{lib}"; gw_use_python; d="$GW_PY_SHIM_DIR"; '
                     f'bash -c \'source "{lib}"; gw_use_python; gw_python_cleanup\'; [ -d "$d" ] && echo kept || echo removed; '
                     'gw_python_cleanup')
        r = subprocess.run(["bash", "-c", inherited], capture_output=True, text=True, env=env)
        check("a child script (install.sh under setup.sh) does not remove the parent's wrapper", r.stdout.strip() == "kept", r.stdout + r.stderr)


def main():
    test_python39_compat()
    test_python_resolver()
    test_uninstall_covers_installed_hooks()
    test_plugin_hooks_and_merge()
    test_launcher()
    test_guard_blocks_malformed_output()
    test_fail_closed_at_runtime()
    test_health_check()
    print(f"\n{PASS} passed, {FAIL} failed")
    finish()


if __name__ == "__main__":
    main()
