#!/usr/bin/env python3
"""Groundwork hook health: run every Groundwork hook command registered in settings.json the way Claude Code runs
it (`sh -c <command>`, JSON on stdin), with a harmless input, and report the ones that do not work.

A hook that cannot start, crashes or prints invalid JSON is otherwise easy to miss: Claude Code shows a short
"hook failed" notice and carries on. This check makes the state explicit:
  - every registered Groundwork hook command runs and exits 0 with empty or valid JSON output;
  - its interpreter is an absolute path to Python 3.10 or newer (a bare `python3` resolves through the session's
    PATH, which in the desktop app can be an older system Python);
  - the mandatory controls are registered and fail closed: the PreToolUse entries of block_protected_push.py and
    groundwork_task_gate.py carry onFailure "block", and the Stop entry of require_material_review.py has the shell
    fallback that turns a failure into a block decision;
  - the mandatory controls run through groundwork_guard.py, which blocks output that is not a JSON object.

Probes run in an empty temporary directory with CLAUDE_CONFIG_DIR pointed at another empty temporary directory, so
they record nothing in the real installation.

Usage:
  groundwork_health.py [--config-dir DIR] [--json]   report; exit 1 when a problem is found (used by doctor)
  groundwork_health.py --session-start               SessionStart hook: prints a warning for the user and Claude
                                                     only when a problem is found; always exits 0
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MIN_PYTHON = (3, 10)
SELF = "groundwork_health.py"
SCRIPTS = ("block_protected_push.py", "require_material_review.py", "groundwork_session_snapshot.py",
           "groundwork_telemetry.py", "groundwork_task_gate.py", "groundwork_reply_check.py", "groundwork_brief.py",
           "groundwork_usage.py",
           SELF)
# (event, script) -> how it must fail closed
MANDATORY = {("PreToolUse", "block_protected_push.py"): "onFailure",
             ("PreToolUse", "groundwork_task_gate.py"): "onFailure",
             ("Stop", "require_material_review.py"): "fallback"}
PROBE_TIMEOUT = 10


def script_of(command) -> str | None:
    if not isinstance(command, str):
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    for w in words[1:4]:  # [interpreter, guard, --stop, control]
        name = os.path.basename(w)
        if name in SCRIPTS and os.path.basename(os.path.dirname(w)) == "hooks":
            return name
    return None


def registered(settings: dict) -> list[dict]:
    out = []
    hooks = settings.get("hooks") if isinstance(settings.get("hooks"), dict) else {}
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            for h in group.get("hooks", []) if isinstance(group, dict) else []:
                script = script_of(h.get("command")) if isinstance(h, dict) else None
                if script:
                    out.append({"event": event, "script": script, "command": h["command"],
                                "onFailure": h.get("onFailure"), "timeout": h.get("timeout")})
    return out


def payload(event: str, cwd: str) -> dict:
    data = {"session_id": "groundwork-health", "transcript_path": "", "cwd": cwd, "hook_event_name": event}
    if event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
        data.update(tool_name="Bash", tool_input={"command": "true"}, tool_use_id="groundwork-health")
        if event == "PostToolUse":
            data["tool_response"] = {"stdout": "", "stderr": "", "interrupted": False}
        if event == "PostToolUseFailure":
            data["error"] = "groundwork health probe"
    elif event == "UserPromptSubmit":
        data["prompt"] = "groundwork health probe"
    elif event == "Stop":
        data.update(stop_hook_active=False, last_assistant_message="")
    elif event == "SessionStart":
        data["source"] = "startup"
    elif event == "PreCompact":
        data.update(trigger="manual", custom_instructions="")
    return data


def interpreter_problem(command: str, cache: dict) -> str | None:
    try:
        py = shlex.split(command)[0]
    except (ValueError, IndexError):
        return "the command cannot be parsed"
    if not os.path.isabs(os.path.expanduser(py)):
        return (f"the interpreter `{py}` is not an absolute path, so it depends on the session's PATH (the desktop "
                "app may find an older system Python); re-run setup.sh to pin it")
    if py not in cache:
        try:
            r = subprocess.run([os.path.expanduser(py), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                               capture_output=True, text=True, timeout=PROBE_TIMEOUT)
            cache[py] = r.stdout.strip() if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            cache[py] = None
    version = cache[py]
    if version is None:
        return f"the interpreter `{py}` does not run"
    if tuple(int(x) for x in version.split(".")) < MIN_PYTHON:
        return f"the interpreter `{py}` is Python {version}; Groundwork needs {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer"
    return None


def probe(entry: dict, cwd: str, env: dict) -> str | None:
    try:
        r = subprocess.run(["sh", "-c", entry["command"]], input=json.dumps(payload(entry["event"], cwd)),
                           capture_output=True, text=True, timeout=PROBE_TIMEOUT, cwd=cwd, env=env)
    except subprocess.TimeoutExpired:
        return f"timed out after {PROBE_TIMEOUT} s"
    except OSError as exc:
        return f"could not start ({exc})"
    err = " ".join(r.stderr.strip().splitlines()[-2:])[:300]
    if r.returncode != 0:
        return f"exited {r.returncode}" + (f": {err}" if err else "")
    out = r.stdout.strip()
    if out.startswith("{"):
        try:
            decision = json.loads(out)
        except ValueError:
            return "printed invalid JSON"
        if isinstance(decision, dict) and decision.get("decision") == "block":
            return "blocked a harmless probe: " + str(decision.get("reason", ""))[:300]
    elif out and entry["event"] == "PreToolUse":
        # Claude Code treats non-JSON PreToolUse output with exit 0 as no decision, so the tool call proceeds.
        return "printed output that is not JSON"
    return None


def check(config_dir: Path) -> dict:
    problems: list[str] = []
    settings_path = config_dir / "settings.json"
    try:
        settings = json.loads(settings_path.read_text())
    except (OSError, ValueError) as exc:
        return {"ok": False, "ran": 0, "problems": [f"{settings_path} cannot be read ({type(exc).__name__})"]}
    entries = registered(settings)
    present = {(e["event"], e["script"]) for e in entries}
    for key, how in MANDATORY.items():
        if key not in present:
            problems.append(f"mandatory control {key[1]} is not registered on {key[0]}")
    for e in entries:
        how = MANDATORY.get((e["event"], e["script"]))
        if how == "onFailure" and e["onFailure"] != "block":
            problems.append(f"{e['event']} {e['script']}: does not fail closed (onFailure is not \"block\")")
        if how and "/hooks/groundwork_guard.py" not in e["command"]:
            problems.append(f"{e['event']} {e['script']}: malformed output is not blocked (not run through "
                            "groundwork_guard.py)")
        if how == "fallback" and '"decision":"block"' not in e["command"].replace(" ", "").replace("\\", ""):
            problems.append(f"{e['event']} {e['script']}: does not fail closed (no block fallback on Stop)")
    cache: dict = {}
    for cmd in sorted({e["command"] for e in entries}):
        p = interpreter_problem(cmd, cache)
        if p:
            names = sorted({e["script"] for e in entries if e["command"] == cmd})
            problems.append(f"{', '.join(names)}: {p}")
    targets = [e for e in entries if e["script"] != SELF]
    with tempfile.TemporaryDirectory(prefix="groundwork-health-") as tmp:
        cwd = os.path.join(tmp, "work")
        cfg = os.path.join(tmp, "config")
        os.makedirs(cwd)
        os.makedirs(cfg)
        # File-path overrides are dropped so probe records land in the throwaway config dir.
        env = {k: v for k, v in os.environ.items() if not (k.startswith("GROUNDWORK_") and k.endswith("_PATH"))}
        env["CLAUDE_CONFIG_DIR"] = cfg
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda e: probe(e, cwd, env), targets))
    for e, p in zip(targets, results):
        if p:
            problems.append(f"{e['event']} {e['script']}: {p}")
    return {"ok": not problems, "ran": len(targets), "interpreters": cache, "problems": problems}


def default_config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))


def session_start() -> None:
    try:
        json.load(sys.stdin)
    except ValueError:
        pass
    try:
        report = check(default_config_dir())
    except Exception as exc:  # the health check itself must not break a session
        report = {"ok": False, "problems": [f"the health check failed ({type(exc).__name__}: {exc})"]}
    if report["ok"]:
        sys.exit(0)
    problems = report["problems"]
    summary = (f"Groundwork hook health: {len(problems)} problem(s). " + " | ".join(problems[:4])
               + (" | ..." if len(problems) > 4 else "") + " Run `groundwork doctor`.")
    print(json.dumps({"systemMessage": summary,
                      "hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": "[Groundwork] " + summary
                                             + " Mandatory controls that cannot run block the actions they guard."}}))
    sys.exit(0)


def main(argv: list[str]) -> int:
    if "--session-start" in argv:
        session_start()
    config_dir = default_config_dir()
    if "--config-dir" in argv:
        i = argv.index("--config-dir")
        if i + 1 >= len(argv):
            print("--config-dir needs a directory", file=sys.stderr)
            return 2
        config_dir = Path(os.path.expanduser(argv[i + 1]))
    report = check(config_dir)
    if "--json" in argv:
        print(json.dumps(report, indent=2))
    elif report["ok"]:
        interp = ", ".join(f"{k} ({v})" for k, v in report.get("interpreters", {}).items())
        print(f"{report['ran']} Groundwork hook entries ran cleanly under {interp}; mandatory controls fail closed")
    else:
        for p in report["problems"]:
            print(p)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
