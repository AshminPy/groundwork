#!/usr/bin/env python3
"""Runs a mandatory PreToolUse control and blocks the tool call when the control's output is not a JSON object.

Claude Code treats PreToolUse output that is not JSON, printed with exit 0, as no decision, and onFailure "block"
does not cover that case, so a control that prints malformed output would let the tool call through. This runner
passes the hook input to the control unchanged and:
  - exit 0 with empty output: no decision (exit 0, nothing printed);
  - exit 0 with a JSON object: the object is printed unchanged;
  - exit 0 with anything else: exit 2, which blocks the tool call, with the reason on stderr;
  - any other exit: the same exit code (2 blocks; other codes are blocked by onFailure "block").

With --stop (the Stop review gate, where onFailure does not apply), output that is not a JSON object is replaced
by a block decision with exit 0; a non-zero exit is kept for the shell fallback in the registered command.

Usage: groundwork_guard.py [--stop] CONTROL_SCRIPT
"""
from __future__ import annotations

import json
import os
import subprocess
import sys


def main(argv: list[str]) -> int:
    stop = len(argv) > 1 and argv[1] == "--stop"
    args = argv[2:] if stop else argv[1:]
    if len(args) != 1:
        print("Groundwork guard: usage groundwork_guard.py [--stop] CONTROL_SCRIPT; blocking.", file=sys.stderr)
        return 2
    control = args[0]
    name = os.path.basename(control)
    try:
        env = {k: v for k, v in os.environ.items() if k != "GROUNDWORK_GUARD_ACK"}
        proc = subprocess.run([sys.executable, control], stdin=sys.stdin, stdout=subprocess.PIPE, env=env)
    except OSError as exc:
        print(f"Groundwork control {name} could not start ({exc}); the tool call is blocked.", file=sys.stderr)
        return 2
    if proc.returncode != 0:
        return proc.returncode if proc.returncode > 0 else 1
    try:
        out = proc.stdout.decode("utf-8")
        text = out.strip()
        valid = not text or isinstance(json.loads(text), dict)
    except ValueError:
        valid = False
    if not valid:
        if stop:
            print(json.dumps({"decision": "block", "reason": f"Groundwork control {name} printed output that is not "
                              "a JSON object, so finishing is blocked. Run groundwork doctor and fix the hook."}))
            return 0
        print(f"Groundwork control {name} printed output that is not a JSON object, so the tool call is blocked. "
              "Run groundwork doctor and fix the hook.", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(proc.stdout)
    sys.stdout.flush()
    return 0


def acknowledge() -> None:
    """Write the launcher's one-time token back, proving that Python ran this guard to a decision."""
    path, _, token = os.environ.get("GROUNDWORK_GUARD_ACK", "").rpartition(":")
    if path and token:
        try:
            with open(path, "w") as fh:
                fh.write(token)
        except OSError:
            pass


if __name__ == "__main__":
    code = main(sys.argv)
    acknowledge()
    sys.exit(code)
