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


def install_hooks(cfg: Path, py: str) -> dict:
    """Copy the hooks into a config dir and merge settings the way install.sh does; return settings."""
    (cfg / "hooks").mkdir(parents=True)
    for f in HOOKS.glob("*.py"):
        shutil.copy(f, cfg / "hooks" / f.name)
    r = subprocess.run([sys.executable, str(SCRIPTS / "merge_settings.py"), str(cfg / "settings.json")],
                       capture_output=True, text=True, env=merge_env(cfg, py))
    assert r.returncode == 0, r.stderr
    return json.loads((cfg / "settings.json").read_text())


def entries(settings, event, needle):
    return [h for g in settings["hooks"].get(event, []) for h in g["hooks"] if needle in h["command"]]


def run_cmd(command, payload, cwd, env=None):
    return subprocess.run(["sh", "-c", command], input=json.dumps(payload), capture_output=True, text=True,
                          cwd=cwd, env=env or dict(os.environ))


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


def test_merge_pins_and_fails_closed():
    print("merge_settings: pinned interpreter, config prefix, fail-closed entries, upgrade, unmerge")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg dir"
        py = sys.executable
        s = install_hooks(cfg, py)
        cmds = [h["command"] for ev in s["hooks"].values() for g in ev for h in g["hooks"]]
        quoted_cfg = "'" + str(cfg) + "'"
        check("every hook command starts with the pinned interpreter", all(c.startswith(py + " ") for c in cmds), cmds[:2])
        check("every hook command names this config dir, not ~/.claude",
              all(f"{quoted_cfg}/hooks/" in c for c in cmds) and not any("~/.claude" in c for c in cmds), cmds[:2])
        push = entries(s, "PreToolUse", "block_protected_push.py")
        gate = entries(s, "PreToolUse", "groundwork_task_gate.py")
        review = entries(s, "Stop", "require_material_review.py")
        check("PreToolUse push guard fails closed (onFailure block)", len(push) == 1 and push[0].get("onFailure") == "block")
        check("PreToolUse task gate fails closed (onFailure block)", len(gate) == 1 and gate[0].get("onFailure") == "block")
        check("PreToolUse push guard and task gate run through groundwork_guard.py",
              len(push) == 1 and len(gate) == 1
              and all(f"/hooks/groundwork_guard.py {quoted_cfg}/hooks/" in h["command"] for h in push + gate),
              [h["command"] for h in push + gate])
        other_gate = [h["command"] for ev in ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure")
                      for h in entries(s, ev, "groundwork_task_gate.py")]
        check("task gate's other events do not use the guard",
              len(other_gate) == 3 and not any("groundwork_guard.py" in c for c in other_gate), other_gate)
        check("Stop review gate runs through groundwork_guard.py --stop",
              len(review) == 1 and f"/hooks/groundwork_guard.py --stop {quoted_cfg}/hooks/require_material_review.py"
              in review[0]["command"], review)
        check("Stop review gate has the block fallback", len(review) == 1 and '"decision":"block"' in review[0]["command"])
        check("advisory entries carry no onFailure",
              all("onFailure" not in h for ev, groups in s["hooks"].items() for g in groups for h in g["hooks"]
                  if not (ev == "PreToolUse" and ("push" in h["command"] or "task_gate" in h["command"]))))
        check("health check registered on SessionStart", len(entries(s, "SessionStart", "groundwork_health.py --session-start")) == 1)

        # idempotent
        before = (cfg / "settings.json").read_text()
        subprocess.run([sys.executable, str(SCRIPTS / "merge_settings.py"), str(cfg / "settings.json")],
                       capture_output=True, text=True, env=merge_env(cfg, py))
        check("second merge changes nothing", (cfg / "settings.json").read_text() == before)

        # upgrade from a 2.6.0 install: bare python3, ~/.claude, no onFailure; unrelated user hook kept
        legacy = Path(tmp) / "legacy.json"
        legacy.write_text(json.dumps({"hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/block_protected_push.py"}]},
                           {"matcher": "", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/groundwork_task_gate.py"}]},
                           {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-own-guard.sh"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/require_material_review.py"}]}],
            "UserPromptExpansion": [{"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/groundwork_task_gate.py"}]}]}}))
        subprocess.run([sys.executable, str(SCRIPTS / "merge_settings.py"), str(legacy)], capture_output=True,
                       text=True, env=merge_env(cfg, py))
        u = json.loads(legacy.read_text())
        ucmds = [h["command"] for ev in u["hooks"].values() for g in ev for h in g["hooks"]]
        check("upgrade: no bare-python3 Groundwork entry left", not any(c.startswith("python3 ") for c in ucmds), ucmds)
        check("upgrade: retired UserPromptExpansion entry removed", "UserPromptExpansion" not in u["hooks"])
        check("upgrade: unrelated user hook kept", "my-own-guard.sh" in ucmds)
        check("upgrade: mandatory entries fail closed",
              entries(u, "PreToolUse", "block_protected_push.py")[0].get("onFailure") == "block"
              and len(entries(u, "PreToolUse", "groundwork_task_gate.py")) == 1)
        check("upgrade: unguarded mandatory entries replaced by guarded ones, no duplicates",
              [("groundwork_guard.py" in h["command"]) for h in entries(u, "PreToolUse", "block_protected_push.py")
               + entries(u, "PreToolUse", "groundwork_task_gate.py")] == [True, True])

        # unmerge removes current and legacy forms, keeps the user's hook
        u["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/groundwork_brief.py"}]})
        legacy.write_text(json.dumps(u))
        subprocess.run([sys.executable, str(SCRIPTS / "unmerge_settings.py"), str(legacy)], capture_output=True,
                       text=True, env=merge_env(cfg, py))
        left = json.loads(legacy.read_text()).get("hooks", {})
        lcmds = [h["command"] for ev in left.values() for g in ev for h in g["hooks"]]
        check("unmerge: only the user's hook remains", lcmds == ["my-own-guard.sh"], lcmds)


def test_fail_closed_at_runtime():
    print("mandatory controls fail closed when they cannot run")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        s = install_hooks(cfg, sys.executable)
        work = Path(tmp) / "work"
        work.mkdir()
        broken = "/nonexistent/python3"
        review = entries(s, "Stop", "require_material_review.py")[0]["command"].replace(sys.executable, broken, 1)
        r = run_cmd(review, {"hook_event_name": "Stop", "cwd": str(work), "transcript_path": ""}, work)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("Stop review gate with a missing interpreter prints a block decision (exit 0, stdout not blank)",
              r.returncode == 0 and out.get("decision") == "block" and "exit 127" in out.get("reason", ""), r.stdout + r.stderr)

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
        r = subprocess.run([sys.executable, str(HOOKS / "require_material_review.py")], capture_output=True, text=True,
                           input=json.dumps({"cwd": str(repo), "transcript_path": str(repo / "missing.jsonl")}))
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("unreadable transcript with a complete change blocks (was fail open)",
              out.get("decision") == "block" and "transcript could not be read" in out.get("reason", ""), r.stdout)
        sys.path.insert(0, str(HOOKS))
        import require_material_review as rmr
        problem = rmr.pr_review_problem(str(repo / "missing.jsonl"), str(repo), "HEAD")
        check("PR review check with an unreadable commit or transcript reports a problem (was None, allow)",
              isinstance(problem, str) and problem, problem)


def test_health_check():
    print("health check")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        install_hooks(cfg, sys.executable)
        health = str(cfg / "hooks" / "groundwork_health.py")
        r = subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True)
        check("healthy install: exit 0 and every entry ran", r.returncode == 0 and "ran cleanly" in r.stdout, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, health, "--session-start"], capture_output=True, text=True, input="{}",
                           env=dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg)))
        check("healthy install: SessionStart prints nothing", r.returncode == 0 and r.stdout.strip() == "", r.stdout)
        real = {k: Path(tmp) / f"real-{k.lower()}.jsonl" for k in
                ("GROUNDWORK_TELEMETRY_PATH", "GROUNDWORK_TOOL_TELEMETRY_PATH", "GROUNDWORK_USAGE_PATH")}
        r = subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True,
                           env=dict(os.environ, **{k: str(v) for k, v in real.items()}))
        check("probes write nothing to telemetry path overrides from the environment",
              r.returncode == 0 and not any(v.exists() for v in real.values()), [str(v) for v in real.values() if v.exists()])
        push_py = cfg / "hooks" / "block_protected_push.py"
        saved = push_py.read_text()
        for label, body in (("not JSON", "print('hello')\n"), ("invalid JSON", "print('{not json')\n")):
            push_py.write_text(body)
            r = subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True)
            check(f"reports a PreToolUse control that prints {label} (the guard blocks it)",
                  r.returncode == 1 and "block_protected_push.py" in r.stdout and "not a JSON object" in r.stdout,
                  r.stdout)
        push_py.write_text(saved)
        s0 = json.loads((cfg / "settings.json").read_text())
        unguarded = json.loads(json.dumps(s0))
        for g in unguarded["hooks"]["PreToolUse"]:
            for h in g["hooks"]:
                h["command"] = h["command"].replace(f"{cfg}/hooks/groundwork_guard.py ", "")
        (cfg / "settings.json").write_text(json.dumps(unguarded))
        r = subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True)
        check("reports a mandatory PreToolUse control not run through the guard",
              r.returncode == 1 and r.stdout.count("not run through groundwork_guard.py") == 2, r.stdout)
        for g in unguarded["hooks"]["Stop"]:
            for h in g["hooks"]:
                h["command"] = h["command"].replace(f"{cfg}/hooks/groundwork_guard.py --stop ", "")
        (cfg / "settings.json").write_text(json.dumps(unguarded))
        r = subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True)
        check("reports the Stop review gate not run through the guard",
              r.returncode == 1 and "Stop require_material_review.py: malformed output is not blocked" in r.stdout,
              r.stdout)
        (cfg / "settings.json").write_text(json.dumps(s0))

        s = json.loads((cfg / "settings.json").read_text())
        for g in s["hooks"]["PreToolUse"]:
            for h in g["hooks"]:
                h.pop("onFailure", None)
        for ev in s["hooks"].values():
            for g in ev:
                for h in g["hooks"]:
                    if "groundwork_brief.py" in h["command"]:
                        h["command"] = h["command"].replace(sys.executable, "/nonexistent/python3", 1)
        (cfg / "settings.json").write_text(json.dumps(s))
        r = subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True)
        check("broken install: exit 1", r.returncode == 1, r.stdout)
        check("reports a mandatory control that does not fail closed", "does not fail closed" in r.stdout, r.stdout)
        check("reports a hook whose interpreter does not run", "groundwork_brief.py" in r.stdout and "does not run" in r.stdout, r.stdout)
        r = subprocess.run([sys.executable, health, "--session-start"], capture_output=True, text=True, input="{}",
                           env=dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg)))
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {}
        check("broken install: SessionStart warns the user (systemMessage) and Claude, exit 0",
              r.returncode == 0 and "problem" in out.get("systemMessage", "")
              and "additionalContext" in out.get("hookSpecificOutput", {}), r.stdout)

        s["hooks"]["Stop"] = [g for g in s["hooks"]["Stop"] if "require_material_review" not in g["hooks"][0]["command"]]
        for ev in s["hooks"].values():
            for g in ev:
                for h in g["hooks"]:
                    h["command"] = h["command"].replace(sys.executable, "python3", 1)
        (cfg / "settings.json").write_text(json.dumps(s))
        r = subprocess.run([sys.executable, health, "--config-dir", str(cfg)], capture_output=True, text=True)
        check("reports an unregistered mandatory control", "require_material_review.py is not registered" in r.stdout, r.stdout)
        check("reports an unpinned interpreter", "not an absolute path" in r.stdout, r.stdout)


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
        new = stubs / "python3.12"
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
    test_merge_pins_and_fails_closed()
    test_guard_blocks_malformed_output()
    test_fail_closed_at_runtime()
    test_health_check()
    print(f"\n{PASS} passed, {FAIL} failed")
    finish()


if __name__ == "__main__":
    main()
