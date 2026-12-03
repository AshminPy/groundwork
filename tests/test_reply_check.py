#!/usr/bin/env python3
"""Deterministic checks for hooks/groundwork_reply_check.py — no Claude Code needed.

Since 2.8.0 (openspec/changes/gw-2-8-core-layer/) the hook no longer checks the reply format; it checks claims against
the session's own tool output, citations against the repositories the session worked in, and contract requirement
changes. tests/test_core_layer_scenarios.py replays the full sequence; this file covers the parts in isolation.

Run: python3 tests/test_reply_check.py   (or: python3 -m pytest tests -q)
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK = REPO_ROOT / "hooks" / "groundwork_reply_check.py"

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


def load_module():
    sys.path.insert(0, str(HOOK.parent))
    spec = importlib.util.spec_from_file_location("groundwork_reply_check", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SESSION = "s-reply-check"
_BOUND: dict = {}
_TMP = tempfile.TemporaryDirectory(prefix="gw-reply-check-")


def bound_config(cfg: str | None = None) -> str:
    """A config directory in which SESSION has an open Task bound to it: since 2.8 only Task sessions are
    claim-checked (Requests and untracked sessions never are)."""
    cfg = cfg or str(Path(_TMP.name) / "cfg")
    if cfg not in _BOUND:
        repo = Path(_TMP.name) / f"repo-{len(_BOUND)}"
        git_env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": os.devnull, "CLAUDE_CONFIG_DIR": cfg}
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=git_env)
        for session in (SESSION, "s1"):
            subprocess.run(["python3", str(REPO_ROOT / "hooks" / "groundwork_task_gate.py")], check=True,
                           env=git_env, capture_output=True, text=True, input=json.dumps({
                               "hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": session,
                               "prompt": "COR-990: add the fixture config for the reply check"}))
        _BOUND[cfg] = str(repo)
    return cfg


def record_test_pass(cfg: str | None = None) -> None:
    """A passing test run recorded by the task gate on the fixture Task's current code (since 2.8 a "tests pass"
    claim needs one, by fingerprint)."""
    cfg = bound_config(cfg)
    env = {**os.environ, "CLAUDE_CONFIG_DIR": cfg, "GIT_CONFIG_GLOBAL": os.devnull}
    for event in ("PreToolUse", "PostToolUse"):
        subprocess.run(["python3", str(REPO_ROOT / "hooks" / "groundwork_task_gate.py")], env=env, capture_output=True,
                       text=True, input=json.dumps({"hook_event_name": event, "cwd": _BOUND[cfg], "session_id": SESSION,
                                                    "tool_name": "Bash", "tool_use_id": "rc-test",
                                                    "tool_input": {"command": "python3 -m pytest -q"},
                                                    "tool_response": {"stdout": "3 passed"}}))


def run(payload, env_extra=None, raw=None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("GROUNDWORK_REPLY_CHECK", None)
    env.update(env_extra or {})
    env["CLAUDE_CONFIG_DIR"] = bound_config(env_extra.get("CLAUDE_CONFIG_DIR") if env_extra else None)
    if raw is None and isinstance(payload, dict):
        payload = {"session_id": SESSION, **payload}
    return subprocess.run(["python3", str(HOOK)], input=raw if raw is not None else json.dumps(payload),
                          capture_output=True, text=True, timeout=30, env=env)


def transcript(tmp: Path, tool_names, name="t.jsonl") -> Path:
    lines = [{"type": "user", "message": {"role": "user", "content": "do the thing"}}]
    for tool in tool_names:
        lines.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": {}}]}})
        lines.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}})
    p = tmp / name
    p.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
    return p


META = "`Harness metadata · Groundwork 2.8.0 · IMPLEMENT · single agent · evidence: repo · validation: verified`"
EVID = "**Evidence**\n- `hooks/parser.py:42` — the new empty-input branch\n\n"
FULL = "Complete. The parser now accepts empty input.\n\n" + EVID + META


def test_find_claims() -> None:
    m = load_module()
    print("find_claims")
    kinds = lambda text: [k for k, _ in m.find_claims(text)]  # noqa: E731
    check("pushed", kinds("Committed and pushed to origin.") == ["pushed"])
    check("tests pass", kinds("All tests pass.") == ["tests pass"])
    check("the tests are green", kinds("The tests are green now.") == ["tests pass"])
    check("plan succeeded", kinds("Terraform plan succeeded with 2 to add.") == ["plan ran"])
    check("merged", kinds("PR #12 was merged into main.") == ["merged"])
    for text in ("Not pushed yet.", "I have not pushed the branch.", "Nothing was pushed.", "It will be pushed after review.",
                 "Once merged into main, deploy it.", "If the tests pass, merge it.", "Tests should pass after this.",
                 "Run `git push` now.", "```\ngit push  # pushed\n```", "The settings are merged by merge_settings.py.",
                 "This branch has not been merged."):
        check(f"not an affirmative claim: {text!r}", kinds(text) == [], str(m.find_claims(text)))
    finish()


def test_session_events_and_dirs() -> None:
    m = load_module()
    print("session_events / command_dirs")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        p = tmp / "t.jsonl"
        lines = [{"type": "user", "message": {"content": "first"}},
                 {"type": "assistant", "cwd": "/w", "message": {"content": [
                     {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "pytest -q"}}]}},
                 {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a",
                                                           "content": [{"type": "text", "text": "1 failed"}],
                                                           "is_error": True}]}},
                 {"type": "user", "message": {"content": "second"}},
                 {"type": "assistant", "cwd": "/w", "message": {"content": [
                     {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "pytest -q"}}]}},
                 {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b", "content": "ok"}]}}]
        p.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
        ev = m.session_events(str(p))
        check("tool calls in order with their result and turn",
              [(e["ok"], e["turn"], e["output"]) for e in ev] == [(False, 1, "1 failed"), (True, 2, "ok")], str(ev))
        check("an unreadable transcript gives no events", m.session_events(str(tmp / "missing.jsonl")) == [])
    check("cd and git -C targets are directories the command works in",
          m.command_dirs("cd /a/b && git -C ../c status", "/w") == ["/w", "/a/b", "/a/c"])
    check("an unsplittable command gives only its cwd", m.command_dirs("echo 'unterminated", "/w") == ["/w"])
    finish()


def context_of(r: subprocess.CompletedProcess) -> str:
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_prompt_hook() -> None:
    print("UserPromptSubmit")
    with tempfile.TemporaryDirectory() as d:
        env = {"CLAUDE_CONFIG_DIR": str(Path(d))}
        r = run({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": "debug this crash in the parser"}, env)
        check("prompt hook exits 0 and adds no reminder or playbook", r.returncode == 0 and r.stdout.strip() == "",
              r.stdout + r.stderr)
        r = run({"hook_event_name": "UserPromptSubmit", "prompt": "/compact"}, env)
        check("slash command: no output", r.returncode == 0 and r.stdout.strip() == "", r.stdout)
    finish()


def test_stop_hook() -> None:
    print("Stop")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        base = {"hook_event_name": "Stop", "transcript_path": str(transcript(tmp, ["Bash"])), "stop_hook_active": False,
                "cwd": str(tmp)}
        r = run({**base, "last_assistant_message": "Read the logs; the proxy restarts at 02:00."})
        check("a reply with no claim and no citation: no output (format is not checked)", r.stdout.strip() == "", r.stdout)
        r = run({**base, "last_assistant_message": "Done."})
        check("\"Done.\" in a session that edited no code needs no test evidence (2.8)", r.stdout.strip() == "",
              r.stdout)
        r = run({**base, "last_assistant_message": "Done. All tests pass and the branch is pushed."})
        out = json.loads(r.stdout) if r.stdout.strip() else {}
        check("claims without session evidence are asked once (block)", out.get("decision") == "block", r.stdout)
        check("reason names each claim and the evidence it needs",
              all(w in out.get("reason", "") for w in ("tests pass", "pushed", "git push", "test command")),
              out.get("reason", ""))
        r = run({**base, "stop_hook_active": True, "last_assistant_message": "All tests pass."})
        check("never asks again when stop_hook_active", r.returncode == 0 and r.stdout.strip() == "", r.stdout)
        chat = transcript(tmp, [], name="chat.jsonl")
        r = run({**base, "transcript_path": str(chat), "last_assistant_message": "Sure, here is the answer."})
        check("chat turn (no tools) with no claim untouched", r.stdout.strip() == "", r.stdout)
        r = run({**base, "transcript_path": str(chat), "last_assistant_message": "All tests pass."})
        check("a claim in a turn with no tools is still checked against the session", '"block"' in r.stdout, r.stdout)
        code = tmp / "code"
        code.mkdir()
        subprocess.run(["git", "init", "-q", str(code)], check=True)
        earlier = tmp / "earlier.jsonl"
        earlier.write_text("\n".join(json.dumps(x) for x in [
            {"type": "user", "message": {"content": "run the tests"}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "a", "name": "Edit",
                                                           "input": {"file_path": str(code / "x.py")}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": "ok"}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "b", "name": "Bash",
                                                           "input": {"command": "python3 -m pytest -q"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b", "content": "3 passed"}]}},
            {"type": "user", "message": {"content": "did they pass?"}}]) + "\n")
        record_test_pass()
        r = run({**base, "transcript_path": str(earlier), "last_assistant_message": "Yes, all tests pass."})
        check("a no-tool turn's claim is supported by a passing test earlier in the session, after the last edit",
              r.stdout.strip() == "", r.stdout)
        later = tmp / "later.jsonl"
        later.write_text(earlier.read_text().replace(
            '{"type": "user", "message": {"content": "did they pass?"}}',
            json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "c", "name": "Edit",
                                                                      "input": {"file_path": str(code / "y.py")}}]}}) +
            "\n" +
            json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "c",
                                                                 "content": "ok"}]}}) + "\n" +
            '{"type": "user", "message": {"content": "did they pass?"}}'))
        r = run({**base, "transcript_path": str(later), "last_assistant_message": "Yes, all tests pass."})
        check("a passing test before a later edit does not support \"tests pass\"", '"block"' in r.stdout, r.stdout)
        r = run({**base, "transcript_path": str(tmp / "missing.jsonl"), "last_assistant_message": "All tests pass."})
        check("unreadable transcript: fail open", r.returncode == 0 and r.stdout.strip() == "", r.stdout)
        r = run({**base, "last_assistant_message": "All tests pass."}, {"GROUNDWORK_REPLY_CHECK": "off"})
        check("kill switch disables the check", r.stdout.strip() == "", r.stdout)
        r = run({**base, "hook_event_name": "SubagentStop", "last_assistant_message": "All tests pass."})
        check("SubagentStop ignored", r.stdout.strip() == "", r.stdout)
        r = run(None, raw="not json")
        check("bad stdin: exit 0, no output", r.returncode == 0 and r.stdout.strip() == "", r.stderr)
        r = run({k: v for k, v in base.items()})
        check("missing last_assistant_message: fail open (no request)", r.returncode == 0 and r.stdout.strip() == "", r.stdout)
    finish()


def test_stop_without_transcript() -> None:
    """Sessions that are not saved (claude -p --no-session-persistence, some CI and SDK runs) have no transcript.
    The turn's tool use then comes from Groundwork's per-tool-call telemetry since the prompt was submitted; with no
    transcript there is no session evidence, so a claim is asked about."""
    print("Stop without a transcript")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        events = tmp / "tool_events.jsonl"
        env = {"CLAUDE_CONFIG_DIR": str(tmp / "cfg"), "GROUNDWORK_TOOL_TELEMETRY_PATH": str(events)}

        def tool(sid, ts):
            with events.open("a") as f:
                f.write(json.dumps({"schema": 1, "ts": ts, "session_id": sid, "tool": "Read", "category": "builtin",
                                    "success": True}) + "\n")
        import time as _t
        missing = str(tmp / "never-written.jsonl")
        stop = {"hook_event_name": "Stop", "session_id": "s1", "transcript_path": missing, "stop_hook_active": False,
                "last_assistant_message": "All tests pass."}
        r = run(stop, env)
        check("no prompt marker yet: fail open (no output)", r.returncode == 0 and r.stdout.strip() == "", r.stdout)
        run({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": "read the config"}, env)
        now = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime())
        tool("s1", "2000-01-01T00:00:00Z")   # an older turn's tool call
        tool("other", now)                   # another session's tool call
        r = run(stop, env)
        check("no tool call by this session since the prompt: chat turn, untouched", r.stdout.strip() == "", r.stdout)
        tool("s1", now)
        r = run(stop, env)
        out = json.loads(r.stdout) if r.stdout.strip() else {}
        check("a tool call since the prompt and an unsupported claim: asked once", out.get("decision") == "block", r.stdout)
        r = run({**stop, "last_assistant_message": "Read the config."}, env)
        check("no claim: no output", r.stdout.strip() == "", r.stdout)
        r = run({**stop, "stop_hook_active": True}, env)
        check("never asks twice (stop_hook_active)", r.stdout.strip() == "", r.stdout)
        run({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": "/compact"}, env)
        check("a slash command still marks the turn start", (tmp / "cfg").exists())
    finish()


if __name__ == "__main__":
    for fn in (test_find_claims, test_session_events_and_dirs, test_prompt_hook, test_stop_hook,
               test_stop_without_transcript):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
