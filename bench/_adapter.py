"""The few helpers the benchmark needs, vendored from the parked orchestrator adapter (tag
archive/bench/vanilla-vs-groundwork, groundwork_orchestrator/claude_adapter.py). The read fence is unchanged; edit it
only together with the canary, because the canary proves what it does.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time

# The file tools (Read, Grep, Glob) refuse paths outside the working directory in every permission mode.
READ_FENCE = {"permissions": {"blockReadsOutsideWorkingDirectories": True}}
TERM_GRACE_S = 10


def claude_bin() -> str | None:
    return shutil.which(os.environ.get("GROUNDWORK_CLAUDE_BIN", "claude"))


def terminate(proc: subprocess.Popen) -> None:
    """SIGTERM the process group this runner started, then SIGKILL while any member is left; always reap the leader,
    so no zombie keeps its pid (an unreaped leader also makes macOS answer EPERM for the whole group)."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        deadline = time.monotonic() + TERM_GRACE_S
        gone = False
        while time.monotonic() < deadline:
            proc.poll()
            try:
                os.killpg(proc.pid, 0)
            except (ProcessLookupError, PermissionError):
                gone = True
                break
            time.sleep(0.1)
        if gone:
            break
    try:
        proc.wait(timeout=TERM_GRACE_S)
    except subprocess.TimeoutExpired:
        pass
