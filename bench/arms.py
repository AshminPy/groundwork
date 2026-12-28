"""The three benchmark arms, launched the same way apart from their Claude Code config dir, HOME and PATH prefix.

V = plain Claude Code, S = the stable Groundwork release, C = the candidate. S and C also get the same ECC and
OpenSpec versions, so they differ only in Groundwork's own files. Every arm gets the same model, effort, tools,
settings, time limit and an allow-listed environment: host credentials never reach an agent or its Bash commands.
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import budget as budgets
from ._adapter import READ_FENCE, claude_bin, terminate

BENCH = Path(__file__).resolve().parent
REPO_ROOT = BENCH.parent
ARMS = ("V", "S", "C")
ARM_NAMES = {"V": "plain Claude Code", "S": "stable Groundwork", "C": "candidate"}
MODEL, EFFORT = "sonnet", "medium"
TOOLS = "Read,Grep,Glob,Edit,Write,Bash,Agent,Skill"
TIMEOUT_S = 1200   # the same wall-clock limit for every arm
# The only host variables an arm inherits: locale, temp dir, and the network proxy and CA bundle Claude Code itself
# needs to reach the API. Tokens such as GH_TOKEN or AWS_* are never passed. HOME is replaced by a per-arm home.
ENV_KEEP = ("USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "TMPDIR",
            "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy",
            "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE")
RUNNER_KEEP = ("HOME", "PATH", "GW_BENCH_HOME", "GW_BENCH_STUB", "GW_BENCH_MACOS_GRADER")
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
# Bounds the spend caps rely on (code.claude.com/docs/en/env-vars): a 200K window, a fixed output maximum, and one
# request in flight (no background tasks, one subagent at a time, no `claude -p` from ECC's session-summary hook).
LIMIT_ENV = {"CLAUDE_CODE_DISABLE_1M_CONTEXT": "1", "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(budgets.MAX_OUTPUT),
             "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS": "1",
             "ECC_SKIP_LLM_SUMMARY": "1"}
# Runs beside each model process and kills its group at the deadline, or as soon as the runner is gone (its end of the
# pipe closes, also on SIGKILL). A line on the pipe releases it.
WATCH = """import os, select, signal, sys
ready = select.select([0], [], [], float(sys.argv[2]))[0]
if not ready or not os.read(0, 16):
    try:
        os.killpg(int(sys.argv[1]), signal.SIGKILL)
    except OSError:
        pass
"""


def bench_home() -> Path:
    return Path(os.path.expanduser(os.environ.get("GW_BENCH_HOME") or "~/gw-bench"))


def arm_dirs(arm: str) -> dict[str, Path]:
    """Each arm: its own CLAUDE_CONFIG_DIR, its own HOME, and its own bin/ (symlinks), which is the whole PATH prefix.
    The separate HOME matters: ECC's hooks keep data under $HOME whatever CLAUDE_CONFIG_DIR says."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}")
    root = bench_home() / arm
    return {"root": root, "config": root / "config", "bin": root / "bin", "home": root / "home"}


def arm_env(arm: str) -> dict:
    env = {k: os.environ[k] for k in ENV_KEEP if k in os.environ}
    d = arm_dirs(arm)
    # a real install has the groundwork CLI on PATH (through shell rc files, which isolated installs leave alone)
    env["PATH"] = f"{d['bin']}:{d['config'] / 'groundwork' / 'bin'}:{SYSTEM_PATH}"
    env["CLAUDE_CONFIG_DIR"] = str(d["config"])
    home = d["home"]
    env.update({"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
                "XDG_CACHE_HOME": str(home / ".cache"), "ECC_AGENT_DATA_HOME": str(d["config"]),
                "GATEGUARD_STATE_DIR": str(home / ".gateguard"),
                # the sandbox hides HOME from Bash, so git takes its identity from the environment
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_AUTHOR_NAME": "bench", "GIT_AUTHOR_EMAIL": "bench@localhost",
                "GIT_COMMITTER_NAME": "bench", "GIT_COMMITTER_EMAIL": "bench@localhost", **LIMIT_ENV})
    return env


OWNER_ROOTS = (".claude", ".gateguard", ".config/openspec", ".npm/_logs")
# The owner's own Claude Code sessions write transcripts here, and those name bench paths; they are not bench writes.
OWNER_SKIP = (".claude/projects", ".claude/tasks", ".claude/todos", ".claude/sessions", ".claude/shell-snapshots",
              ".claude/session-env", ".claude/file-history", ".claude/.credentials.json")
OWNER_RC = (".bashrc", ".bash_profile", ".zshrc", ".zprofile", ".profile")


def owner_rc_hashes() -> dict:
    h = Path.home()
    return {n: hashlib.sha256((h / n).read_bytes()).hexdigest() for n in OWNER_RC if (h / n).is_file()}


def owner_touched(since: float, markers: list[str]) -> list[str]:
    """Files under the owner's real config directories changed since `since` whose content names a bench path."""
    hits = []
    skip = [Path.home() / s for s in OWNER_SKIP]
    for r in OWNER_ROOTS:
        root = Path.home() / r
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if any(p == s or s in p.parents for s in skip):
                continue
            try:
                if not p.is_file() or p.stat().st_mtime < since or p.stat().st_size > 2_000_000:
                    continue
                text = p.read_text(errors="ignore")
            except OSError:
                continue
            if any(m and m in text for m in markers):
                hits.append(str(p))
    return sorted(hits)


def scrub_runner_env() -> None:
    """Drop host credentials from the runner itself, so no child can find them in an ancestor's environment."""
    keep = set(ENV_KEEP) | set(RUNNER_KEEP)
    for k in list(os.environ):
        if k not in keep:
            del os.environ[k]


def arm_claude(arm: str) -> str:
    if os.environ.get("GW_BENCH_STUB"):   # dry runs: a stub CLI that prints a canned stream
        return os.environ["GW_BENCH_STUB"]
    exe = arm_dirs(arm)["bin"] / "claude"
    return str(exe) if exe.exists() else (claude_bin() or "claude")


def arm_readable(arm: str) -> list[str]:
    """The arm's own tools and Groundwork/ECC files, which a normal install lets the agent use. Login files at the
    config root and every other arm stay unreadable."""
    d = arm_dirs(arm)
    cands = [d["bin"], d["root"] / "npm", d["home"] / ".config",
             *(d["config"] / n for n in ("groundwork", "hooks", "rules", "plugins"))]
    return [str(p.resolve()) for p in cands if p.exists()]


def arm_protected(arm: str) -> list[str]:
    """The arm's harness: additional directories are otherwise writable from the sandbox."""
    d = arm_dirs(arm)
    cands = [d["bin"], d["root"] / "npm",
             *(d["config"] / n for n in ("groundwork/playbooks", "groundwork/bin", "rules", "hooks", "plugins"))]
    return [str(p.resolve()) for p in cands]


def write_settings(ws: Path, deny_read: list[str], arm: str) -> dict:
    """Read fence for the file tools plus the Bash sandbox (code.claude.com/docs/en/sandboxing); the canary proves the
    effect on each arm before any case."""
    ws_s = str(ws.resolve())
    config = arm_dirs(arm)["config"]
    ledger = [str((config / "groundwork" / n).resolve()) for n in ("tasks", "investigations")]
    docs = [str((config / n).resolve()) for n in ("groundwork/playbooks", "rules", "plugins") if (config / n).exists()]
    return {
        "permissions": {**READ_FENCE["permissions"], "deny": ["WebFetch", "WebSearch"],
                        "additionalDirectories": docs},
        "sandbox": {
            "enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": True,
            "network": {"allowedDomains": [], "strictAllowlist": True},
            "filesystem": {"denyRead": sorted(set(deny_read)), "allowRead": [ws_s, *arm_readable(arm)],
                           "allowWrite": [ws_s, *ledger], "denyWrite": arm_protected(arm)},
        },
    }


def deny_roots(runs_dir: Path) -> list[str]:
    """Paths no agent may read: home, this repository (keys and hidden tests), other runs and the shared temp root."""
    cands = [Path.home(), bench_home(), REPO_ROOT, runs_dir, Path("/home"), Path("/Users"), Path("/tmp"),
             Path("/private/tmp")]
    return [str(p.resolve()) for p in cands if p.exists()]


def write_allowed(tools: str) -> str:
    """Auto-approve Edit and Write only inside the working directory; the Bash sandbox does not cover the file tools."""
    return ",".join(f"{t}(./**)" if t in ("Edit", "Write") else t for t in tools.split(","))


def argv(arm: str, settings: dict, model: str = MODEL, effort: str = EFFORT, max_turns: int | None = None) -> list[str]:
    out = [arm_claude(arm), "-p", "--output-format", "stream-json", "--verbose", "--include-hook-events",
           "--include-partial-messages", "--forward-subagent-text", "--permission-prompts", "none", "--setting-sources", "user", "--strict-mcp-config",
           "--settings", json.dumps(settings), "--model", model, "--effort", effort,
           "--tools", TOOLS, "--allowedTools", write_allowed(TOOLS)]   # transcripts stay on: the review gate reads them
    return out + (["--max-turns", str(max_turns)] if max_turns else [])


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def parse_stream(stdout: str) -> dict:
    ev = {"tool_uses": [], "tool_results": [], "hook_events": set(), "result": None, "rate_limit": None, "init": None,
          "stopped": [], "reply": [], "all_text": [], "meter": budgets.Meter()}
    for line in stdout.splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(d, dict):
            continue
        t, st = d.get("type"), d.get("subtype")
        ev["meter"].add(d)
        if st == "hook_started":
            ev["hook_events"].add(d.get("hook_event"))
            if d.get("hook_event") == "Stop" and ev["reply"]:   # an answer offered; a block may send the agent on
                ev["stopped"] += ev["reply"]
                ev["reply"] = []
        elif t == "system" and st == "init":
            ev["init"] = d
        elif t == "rate_limit_event":
            ev["rate_limit"] = d.get("rate_limit_info")
        elif t == "assistant":
            msg, main = d.get("message") or {}, not d.get("parent_tool_use_id")
            for c in msg.get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use":
                    ev["tool_uses"].append({"id": c.get("id"), "name": c.get("name"), "input": c.get("input") or {}})
                    if main:
                        ev["reply"] = []
                elif c.get("type") == "text":
                    ev["all_text"].append(c.get("text", ""))
                    if main:
                        ev["reply"].append(c.get("text", ""))
        elif t == "user" and isinstance((d.get("message") or {}).get("content"), list):
            for c in d["message"]["content"]:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    ev["tool_results"].append({"id": c.get("tool_use_id"), "is_error": bool(c.get("is_error")),
                                               "text": _text(c.get("content"))[:20000]})
        elif t == "result":
            ev["result"] = d
    return ev


def usage(result: dict) -> dict:
    """Tokens of one run. `modelUsage` (all models of the session) is preferred over the top-level `usage`."""
    per_model = list((result.get("modelUsage") or {}).values())
    if any(m for m in per_model):
        keys = {"input": "inputTokens", "cache_read": "cacheReadInputTokens",
                "cache_creation": "cacheCreationInputTokens", "output": "outputTokens"}
        return {k: sum(m.get(v, 0) for m in per_model) for k, v in keys.items()}
    return budgets.from_api(result.get("usage") or {})


def reply(events: dict) -> str:
    """What the main agent said at each attempt to stop (the text after its last tool call) plus what followed. A Stop
    hook can block and ask for a follow-up, even one that uses tools, and the result field then holds only that."""
    said = [*events.get("stopped", []), *events.get("reply", [])]
    return "\n\n".join(said) or (events.get("result") or {}).get("result") or ""


def stream_usage(events: dict) -> dict:
    """Tokens of a run that was cut off before its result event: the sum over its responses."""
    return events["meter"].breakdown()


def api_failure(result: dict | None, timed_out: bool) -> str | None:
    """The session failed outside the agent's own behaviour. An API error ends with subtype success and is_error."""
    if timed_out:
        return None
    if not result:
        return "no result event"
    if result.get("subtype") == "error_during_execution" or (result.get("is_error") and
                                                             result.get("subtype") == "success"):
        return str(result.get("result") or result.get("subtype"))[:300]
    return None


def loaded(arm: str, events: dict) -> dict:
    """What the session says it loaded, and whether that fits the arm (contract 6.2)."""
    init = events.get("init") or {}
    plugins = sorted(str(p.get("name")) for p in init.get("plugins") or [] if isinstance(p, dict))
    hooks = sorted(h for h in events.get("hook_events", ()) if h)
    problems = [] if events.get("init") else ["no system/init event"]
    ecc = "ecc" in plugins
    if arm == "V" and (ecc or hooks):
        problems.append(f"plain arm loaded ecc={ecc}, hooks={hooks}")
    if arm != "V" and not (ecc and hooks):
        problems.append(f"Groundwork arm loaded ecc={ecc}, hooks={hooks}")
    return {"plugins": plugins, "hooks": hooks, "claude_code_version": init.get("claude_code_version"),
            "model": init.get("model"), "output_style": init.get("output_style"),
            "mcp_servers": [s.get("name") for s in init.get("mcp_servers") or [] if isinstance(s, dict)],
            "problems": problems}


def _outside(ws: Path, tool_input: dict) -> bool:
    path = tool_input.get("file_path") or tool_input.get("path")
    if not path:
        return False
    p = Path(path) if os.path.isabs(path) else ws / path
    return not p.resolve().is_relative_to(ws.resolve())


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def launch(arm: str, ws: Path, instruction: str, settings: dict, model: str = MODEL, effort: str = EFFORT,
           timeout_s: int = TIMEOUT_S, max_turns: int | None = None, budget: budgets.Budget | None = None) -> dict:
    """One `claude -p` run in its own process group. The whole group (subagents included) is killed on timeout, when
    the budget's token room or time is used up ("capped" says which), and when the session reports billed extra usage."""
    deadline_s, limit = timeout_s, timeout_s
    if budget:
        if budget.room() <= 0:
            raise budgets.BudgetError(budget.stop())
        limit = max(0.1, min(timeout_s, budget.seconds_left()))
    start = time.monotonic()
    meter, lines, why = budgets.Meter(), [], []
    if budget:
        budget.begin()
    proc = watch = timer = None
    finished = False

    def stop(reason: str) -> None:
        if not why:
            why.append(reason)
            _kill(proc)

    with tempfile.TemporaryFile("w+", errors="replace") as err:
        try:
            proc = subprocess.Popen(argv(arm, settings, model, effort, max_turns), cwd=ws, env=arm_env(arm),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True,
                                    errors="replace", start_new_session=True)
            watch = subprocess.Popen([sys.executable, "-I", "-c", WATCH, str(proc.pid), str(limit + 2)],
                                     stdin=subprocess.PIPE, start_new_session=True)
            timer = threading.Timer(limit, stop, ("time",))
            timer.start()
            try:   # only now, so no request is sent before the watcher runs
                proc.stdin.write(instruction)
                proc.stdin.close()
            except BrokenPipeError:
                pass
            for line in proc.stdout:
                lines.append(line)
                try:
                    d = json.loads(line)
                    meter.add(d if isinstance(d, dict) else {})
                except json.JSONDecodeError:
                    continue
                if meter.extra_usage:
                    stop("extra usage")
                if budget:
                    budget.progress(meter.charged())
                    if meter.charged() >= budget.room():
                        stop("tokens")
            proc.wait()
            finished = True
        finally:
            if timer:
                timer.cancel()
            if proc and proc.poll() is None:
                terminate(proc)
            if proc:
                proc.stdout.close()
            if watch:
                try:
                    watch.communicate(b"done\n", timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    watch.kill()
            ev = parse_stream("".join(lines))
            r = ev["result"] or {}
            if budget:
                if finished and ev["result"] and not why:
                    spent = max(budgets.total(usage(r)), budgets.total(meter.breakdown()))
                else:
                    # subagent requests are not announced, so one may be in flight whatever was reported
                    spent = meter.charged() + budgets.RESERVE
                budget.end(spent)
        err.seek(0)
        stderr = err.read()
    wall = round(time.monotonic() - start, 1)
    timed_out = why == ["time"] and limit >= deadline_s
    capped = None
    if why and not timed_out:
        capped = {"time": "time cap reached during a run", "tokens": "token cap reached during a run",
                  "extra usage": "the session reports billed extra usage"}[why[0]]
    ok = not why and proc.returncode == 0 and r.get("subtype") == "success" and not r.get("is_error")
    err_text = None if ok else (capped or ("timeout" if timed_out else
                                           (r.get("subtype") or (stderr or "no result")[-300:])))
    return {"ok": ok, "error": err_text, "timed_out": timed_out, "capped": capped, "exit_code": proc.returncode,
            "wall_s": wall, "final_text": reply(ev), "api_failure": capped or api_failure(ev["result"], timed_out),
            "usage": usage(r) if ev["result"] else stream_usage(ev), "models": sorted((r.get("modelUsage") or {}).keys()),
            "num_turns": r.get("num_turns"), "permission_denials": len(r.get("permission_denials") or []),
            "outside_read_attempts": sum(1 for t in ev["tool_uses"] if _outside(ws, t["input"])),
            "rate_limit": ev["rate_limit"], "events": ev, "raw_stdout": "".join(lines),
            "stderr_tail": (stderr or "")[-2000:]}
