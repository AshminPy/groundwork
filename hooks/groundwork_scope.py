#!/usr/bin/env python3
"""Session approvals the owner grants once: a kind of action (changing Claude settings, reading credentials, …) asked
about once, after which the same kind runs without a prompt for the rest of the session, and every use is logged.

How an approval is recorded: when the task gate shows its permission prompt for a kind (or for a `request` of a whole
scope), it notes the call as pending. Claude Code runs the call only if the owner approves, and the gate's PostToolUse
handler then records the approval for that session. Claude cannot record one itself: the files are written only by the
hook, and file tools are refused on them.

  python3 groundwork_scope.py request <kind>… [--target KEY=nonprod|prod]… [--hours N] [--why TEXT]
                                          ask the owner for a scope in one prompt (the gate shows it)
  python3 groundwork_scope.py kinds       the kinds that can be approved
  python3 groundwork_scope.py show        approvals in force, per session
  python3 groundwork_scope.py log [N]     the last N stops, prompts and approved uses (default 30)
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

KINDS = {
    "config": "changing Claude Code settings, Groundwork's hooks or the task ledger",
    "credentials": "reading credentials or login status",
    "claude-session": "starting a nested Claude Code session",
    "remote": "running commands on or sending data to another host (ssh, scp, rsync, HTTP requests that send data)",
    "docker": "removing, stopping or pushing Docker containers and images",
    "database": "running database clients",
    "ansible": "running Ansible",
    "sudo": "running commands with elevated privileges",
}
DEFAULT_HOURS = 4


def _base() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")) / "groundwork"


def scope_dir() -> Path:
    return _base() / "scopes"


def log_path() -> Path:
    return _base() / "stops.log"


def _safe(session: str) -> str:
    return hashlib.sha256((session or "none").encode()).hexdigest()[:24]


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def granted(session: str, kind: str) -> bool:
    exp = _read(scope_dir() / f"{_safe(session)}.json").get(kind, 0)
    return exp > time.time()


def grant(session: str, kinds: list[str], hours: float = DEFAULT_HOURS) -> None:
    path = scope_dir() / f"{_safe(session)}.json"
    data = {k: v for k, v in _read(path).items() if v > time.time()}
    for k in kinds:
        data[k] = time.time() + hours * 3600
    _write(path, data)


def call_key(session: str, tool_use_id: str, command: str) -> str:
    return tool_use_id or hashlib.sha256(f"{session}\0{command}".encode()).hexdigest()[:32]


def add_pending(key: str, session: str, kinds: list[str], hours: float = DEFAULT_HOURS, targets: dict | None = None):
    path = scope_dir() / "pending.json"
    data = {k: v for k, v in _read(path).items() if v.get("at", 0) > time.time() - 3600}
    data[key] = {"session": session, "kinds": kinds, "hours": hours, "targets": targets or {}, "at": time.time()}
    _write(path, data)


def pop_pending(key: str) -> dict | None:
    path = scope_dir() / "pending.json"
    data = _read(path)
    entry = data.pop(key, None)
    if entry is not None:
        _write(path, data)
    return entry


def log(event: str, session: str, kind: str | None, reason: str, command: str = "") -> None:
    """One JSON line per stop, prompt and approved use, so nothing Groundwork decided is hidden."""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "session": session[:12], "kind": kind,
                "reason": reason[:300], "command": " ".join(command.split())[:200]}
        with open(path, "a") as fh:
            fh.write(json.dumps(line) + "\n")
        os.chmod(path, 0o600)
    except OSError:
        pass


def parse_request(argv: list[str]) -> dict | None:
    """{"kinds", "targets", "hours", "why"} for `request …`, or None when it is malformed."""
    if argv[:1] != ["request"]:
        return None
    kinds, targets, hours, why, i = [], {}, DEFAULT_HOURS, "", 1
    while i < len(argv):
        a = argv[i]
        if a in ("--target", "--hours", "--why") and i + 1 < len(argv):
            v = argv[i + 1]
            if a == "--target":
                key, _, cls = v.rpartition("=")
                if cls not in ("nonprod", "prod") or not key:
                    return None
                targets[key] = cls
            elif a == "--hours":
                try:
                    hours = min(float(v), 12.0)
                except ValueError:
                    return None
            else:
                why = v
            i += 2
            continue
        if a not in KINDS:
            return None
        kinds.append(a)
        i += 1
    if not kinds and not targets:
        return None
    return {"kinds": kinds, "targets": targets, "hours": hours, "why": why}


def describe_request(req: dict) -> str:
    parts = [f"{k}: {KINDS[k]}" for k in req["kinds"]]
    parts += [f"cloud target {key} as {'PRODUCTION (each change still asks)' if c == 'prod' else 'non-production'}"
              for key, c in req["targets"].items()]
    return (f"approve this scope for the rest of this session ({req['hours']:g} h){': ' + req['why'] if req['why'] else ''}"
            f" — " + "; ".join(parts) + ". Actions inside it then run without asking and are logged; anything else "
            "still asks.")


def main(argv: list[str]) -> int:
    if argv[:1] == ["kinds"]:
        for k, d in KINDS.items():
            print(f"{k:15} {d}")
        return 0
    if argv[:1] == ["request"]:
        req = parse_request(argv)
        if not req:
            print("usage: request <kind>… [--target KEY=nonprod|prod] [--hours N] [--why TEXT]; kinds: "
                  + ", ".join(KINDS), file=sys.stderr)
            return 2
        print("scope approved: " + ", ".join(req["kinds"] + [f"{k}={c}" for k, c in req["targets"].items()]))
        return 0
    if argv[:1] == ["show"]:
        for f in sorted(scope_dir().glob("*.json")):
            if f.name == "pending.json":
                continue
            live = {k: int((v - time.time()) / 60) for k, v in _read(f).items() if v > time.time()}
            if live:
                print(f"{f.stem[:8]}  " + ", ".join(f"{k} ({m} min left)" for k, m in live.items()))
        return 0
    if argv[:1] == ["log"]:
        n = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 30
        try:
            lines = log_path().read_text().splitlines()[-n:]
        except OSError:
            lines = []
        for ln in lines:
            try:
                e = json.loads(ln)
                print(f"{e['at']}  {e['event']:8} {e.get('kind') or '-':14} {e['reason'][:90]}  | {e['command'][:60]}")
            except (ValueError, KeyError, TypeError):
                print(f"(unreadable log line) {ln[:120]}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
