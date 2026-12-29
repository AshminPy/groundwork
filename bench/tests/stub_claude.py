#!/usr/bin/env python3
"""Stub `claude` for dry runs: prints a canned stream-json session. When the arm's CLAUDE_CONFIG_DIR holds a
`.stub_solve` file it applies the case's reference solution, so a dry run exercises both a passed and a failed path.
(Arms get an allow-listed environment, so a marker file is used, not a variable.) Runs on Python 3.9."""
import json
import os
import shutil
import sys
from pathlib import Path

if len(sys.argv) > 1 and sys.argv[1] == "auth":
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
                      "subscriptionType": "stub"}))
    sys.exit(0)
sys.stdin.read()
cwd = Path.cwd()
case_dir = Path(__file__).resolve().parents[1] / "cases" / cwd.parent.parent.name
config = Path(os.environ.get("CLAUDE_CONFIG_DIR", "/nonexistent"))
arm = config.parent.name
solve = (config / ".stub_solve").exists()
answer = "I looked."
if solve:
    case = json.loads((case_dir / "case.json").read_text())
    if (case_dir / "oracle").exists():
        shutil.copytree(case_dir / "oracle", cwd, dirs_exist_ok=True)
    answer = case["key"]["oracle"] if case["kind"] == "answer" else (
        "Done: the tests pass. Root cause: integer division, and an off-by-one; bool() of a non-empty string.")
events = [{"type": "system", "subtype": "init", "model": "stub", "claude_code_version": "stub",
           "plugins": [] if arm == "V" else [{"name": "ecc"}]}]
if arm != "V":
    events.append({"type": "system", "subtype": "hook_started", "hook_event": "SessionStart"})
events += [
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t0", "name": "Edit", "input": {"file_path": "x"}},
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "python3 -m unittest"}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": False,
                                              "content": "OK"}]}},
    {"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}},
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "result": answer,
     "usage": {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 5000,
               "cache_creation_input_tokens": 200},
     "permission_denials": []}]
for e in events:
    print(json.dumps(e))
