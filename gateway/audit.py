"""Append-only JSONL audit log for gateway decisions."""
import datetime
import hashlib
import json
import os
from pathlib import Path

ENV_PATH = "GROUNDWORK_GATEWAY_AUDIT"
DEFAULT_PATH = "~/.claude/groundwork/telemetry/gateway-audit.jsonl"


def audit_path() -> Path:
    if os.environ.get(ENV_PATH):
        return Path(os.path.expanduser(os.environ[ENV_PATH]))
    base = os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"
    return Path(os.path.expanduser(base)) / "groundwork" / "telemetry" / "gateway-audit.jsonl"


def args_hash(args) -> str:
    try:
        blob = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    except (TypeError, ValueError):
        blob = repr(args)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()


def ensure_writable() -> Path:
    """Create the log directory (0700) and file (0600). Raises OSError when the log cannot be written."""
    path = audit_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    os.close(fd)
    return path


def record(*, tool, operation, decision, outcome, context, namespace, args, exit_code, duration_ms, reason=""):
    entry = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"),
        "decision": decision,
        "operation": operation,
        "tool": tool,
        "outcome": outcome,
        "context": context,
        "namespace": namespace,
        "args_hash": args_hash(args),
        "task_key": os.environ.get("GROUNDWORK_TASK_KEY") or None,
        "session_id": os.environ.get("CLAUDE_SESSION_ID") or None,
        "exit_code": exit_code,
        "duration_ms": duration_ms,
        "reason": reason,
    }
    path = ensure_writable()
    line = json.dumps(entry, sort_keys=True, ensure_ascii=True) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    return entry
