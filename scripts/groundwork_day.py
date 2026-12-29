#!/usr/bin/env python3
"""The workday record: Start Workday, the work window and cutoff, and the end-of-day report.

Usage:
  groundwork_day.py status                  today's phase and record
  groundwork_day.py start                   start today's workday (safe to repeat)
  groundwork_day.py report [--date D]       five-category report; final once the cutoff has passed

The window is the optional top-level `workday` object in <config dir>/groundwork/config.json; missing keys take
DEFAULT_WINDOW. Records are <config dir>/groundwork/workday/<date>.json. Nothing here schedules, discovers or
dispatches work: a caller asks `status` whether the day is active before it starts anything.

Phases: non_workday, before_window, ready, active, closed, not_started, invalid_config, record_unreadable.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
# hooks/ is beside scripts/ in the repository, and beside groundwork/ in an installed config dir (groundwork/bin/).
for _hooks in (_HERE.parent / "hooks", _HERE.parent.parent / "hooks"):
    if (_hooks / "groundwork_tasks.py").is_file():
        sys.path.insert(0, str(_hooks))
        break

import groundwork_config as gcfg  # noqa: E402
import groundwork_tasks as gt  # noqa: E402

SCHEMA = 1
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_WINDOW = {"timezone": "America/Toronto", "days": list(WEEKDAYS[:5]), "start": "07:00", "end": "15:00"}
CATEGORIES = ("completed", "documentation_pending", "waiting", "blocked", "deferred")
WRITEBACK = ("pending", "done", "not_required")


# ---------------------------------------------------------------------------------------------- config


def config_path() -> Path:
    return gt.claude_dir() / "groundwork" / "config.json"


def load_window() -> tuple[dict | None, list[str]]:
    """(window, []) or (None, problems). A broken setting never falls back to the defaults."""
    path = config_path()
    raw = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None, [f"{path} is not a JSON object"]
        except Exception as e:
            return None, [f"{path} cannot be read: {e}"]
        raw = data.get("workday", {})
    if not isinstance(raw, dict):
        return None, ["workday must be an object"]
    window = {**DEFAULT_WINDOW, **raw}
    problems = [f"workday: unknown key '{k}'" for k in sorted(set(raw) - set(DEFAULT_WINDOW))]
    try:
        ZoneInfo(window["timezone"])
    except Exception:
        problems.append(f"workday.timezone: '{window['timezone']}' is not a known time zone")
    days = window["days"]
    if not isinstance(days, list) or not days or not all(d in WEEKDAYS for d in days):
        problems.append(f"workday.days must be a non-empty list from {list(WEEKDAYS)}")
    times_ok = True
    for key in ("start", "end"):
        if not isinstance(window[key], str) or not gcfg._TIME_RE.match(window[key]):
            problems.append(f"workday.{key}: '{window[key]}' is not HH:MM (24-hour)")
            times_ok = False
    if times_ok and window["start"] >= window["end"]:
        problems.append("workday.start must be earlier than workday.end")
    return (None, problems) if problems else (window, [])


def _local(ts: float, window: dict) -> dt.datetime:
    return dt.datetime.fromtimestamp(ts, ZoneInfo(window["timezone"]))


def _bounds(day: dt.date, window: dict) -> tuple[float, float]:
    zone = ZoneInfo(window["timezone"])
    return tuple(dt.datetime.combine(day, dt.time.fromisoformat(window[k]), zone).timestamp() for k in ("start", "end"))


# ---------------------------------------------------------------------------------------------- records


def day_dir() -> Path:
    return gt.claude_dir() / "groundwork" / "workday"


@contextlib.contextmanager
def _locked():
    """Serialise read-modify-write of the day records (two clicks must never make two days)."""
    d = day_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    fh = open(d / ".lock", "a")
    try:
        if gt.fcntl:
            gt.fcntl.flock(fh, gt.fcntl.LOCK_EX)
        yield
    finally:
        if gt.fcntl:
            gt.fcntl.flock(fh, gt.fcntl.LOCK_UN)
        fh.close()


def _record_path(date: str) -> Path:
    return day_dir() / f"{dt.date.fromisoformat(date).isoformat()}.json"


class Unreadable(Exception):
    pass


def _read(path: Path) -> dict | None:
    """None when there is no record. A damaged record raises: it must not be treated as a day not yet started."""
    if not path.exists() and not path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if path.is_symlink() or data["date"] != path.stem or not isinstance(data["tasks"], list) or "started_at" not in data:
            raise ValueError("unexpected content")
        float(data["start_at"]), float(data["end_at"])
    except Exception as e:
        raise Unreadable(f"{path} cannot be read: {e}") from None
    return data


def _running(now: float) -> dict | None:
    """A record whose window contains now, whatever its date (the configured time zone may have changed)."""
    for path in sorted(day_dir().glob("????-??-??.json"), reverse=True)[:3]:
        with contextlib.suppress(Unreadable):  # a damaged record of another date must not block today
            record = _read(path)
            if record and record["started_at"] <= now < record["end_at"]:
                return record
    return None


# ---------------------------------------------------------------------------------------------- day state


def status(now: float | None = None, date: str | None = None) -> dict:
    """The phase of `date` (default: today) as of now. Writes nothing."""
    now = gt.now() if now is None else now
    window, problems = load_window()
    try:
        record = None if date else _running(now)
        if record is None:
            if window is None and date is None:
                return {"phase": "invalid_config", "problems": problems, "date": None, "record": None}
            date = date or _local(now, window).date().isoformat()
            record = _read(_record_path(date))
    except Unreadable as e:
        return {"phase": "record_unreadable", "problems": [str(e)], "date": date, "record": None}
    if record:
        return {"phase": "active" if now < record["end_at"] else "closed", "problems": problems,
                "date": record["date"], "record": record}
    if window is None:
        return {"phase": "invalid_config", "problems": problems, "date": date, "record": None}
    day = dt.date.fromisoformat(date)
    start_at, end_at = _bounds(day, window)
    if WEEKDAYS[day.weekday()] not in window["days"]:
        phase = "non_workday"
    elif now < start_at:
        phase = "before_window"
    elif now < end_at:
        phase = "ready"
    else:
        phase = "not_started"
    return {"phase": phase, "problems": [], "date": date, "record": None}


def start_workday(now: float | None = None) -> dict:
    """Start today's workday. `created` is true for exactly one call per day: only that caller runs discovery.
    `ok` is true when a workday is active afterwards."""
    now = gt.now() if now is None else now
    with _locked():
        state = status(now)
        if state["phase"] != "ready":
            return {**state, "ok": state["phase"] == "active", "created": False}
        window, _ = load_window()
        start_at, end_at = _bounds(dt.date.fromisoformat(state["date"]), window)
        record = {"schema": SCHEMA, "date": state["date"], "window": window, "start_at": start_at, "end_at": end_at,
                  "started_at": now, "tasks": [], "report": None}
        gt._write_json(_record_path(state["date"]), record)
    return {"phase": "active", "problems": [], "date": state["date"], "record": record, "ok": True, "created": True}


def track(root: str, key: str, now: float | None = None) -> tuple[bool, str]:
    """Add a ledger task to the active day, once. Refused when no day is active."""
    now = gt.now() if now is None else now
    if gt.load_task(root, key) is None:
        return False, f"no task {key} in this repository's ledger"
    root = str(Path(root).resolve())
    with _locked():
        state = status(now)
        if state["phase"] != "active":
            return False, f"no active workday ({state['phase']}); {key} was not added"
        record = state["record"]
        if _entry(record, root, key) is None:
            record["tasks"].append({"root": root, "key": key, "added_at": now})
            gt._write_json(_record_path(record["date"]), record)
    return True, f"{key} is part of the workday {record['date']}"


def _entry(record: dict, root: str, key: str) -> dict | None:
    return next((t for t in record["tasks"] if t["root"] == root and t["key"] == key), None)


def mark(date: str, root: str, key: str, **facts) -> tuple[bool, str]:
    """Record what the ledger does not hold, for a tracked task: waiting="reason", deferred="reason",
    writeback="pending"|"done"|"not_required". None clears a fact. A final report does not change."""
    bad = set(facts) - {"waiting", "deferred", "writeback"}
    if bad or facts.get("writeback") not in (None, *WRITEBACK):
        return False, f"unknown fact or value: {sorted(bad) or facts['writeback']}"
    root = str(Path(root).resolve())
    with _locked():
        try:
            record = _read(_record_path(date))
        except Unreadable as e:
            return False, str(e)
        entry = _entry(record, root, key) if record else None
        if entry is None:
            return False, f"{key} is not part of the workday {date}"
        for name, value in facts.items():
            if value is None:
                entry.pop(name, None)
            else:
                entry[name] = gt.clip(value, 300)
        gt._write_json(_record_path(date), record)
    return True, f"{key}: updated"


# ---------------------------------------------------------------------------------------------- report


def classify(task: dict | None, entry: dict) -> tuple[str, str]:
    """(category, reason). Only a verified-complete task with confirmed writeback counts as completed."""
    if task is None:
        return "blocked", "the ledger record cannot be read"
    if task.get("state") == gt.COMPLETE:
        if entry.get("writeback") in ("done", "not_required"):
            return "completed", ""
        return "documentation_pending", "writeback not confirmed"
    if task.get("state") == gt.CANCELLED:
        return "deferred", "cancelled"
    if task.get("blockers"):
        return "blocked", gt.clip(task["blockers"][-1].get("reason"), 300)
    if entry.get("waiting"):
        return "waiting", entry["waiting"]
    return "deferred", entry.get("deferred") or "not finished"


def _build(state: dict, now: float) -> dict:
    record = state["record"]
    items = {c: [] for c in CATEGORIES}
    for entry in record["tasks"] if record else []:
        task = gt.load_task(entry["root"], entry["key"])
        category, reason = classify(task, entry)
        items[category].append({"key": entry["key"], "root": entry["root"],
                                "title": (task or {}).get("title", ""), "reason": reason})
    return {"date": state["date"], "phase": state["phase"], "final": state["phase"] in ("closed", "not_started"),
            "generated_at": now, "cutoff_at": record["end_at"] if record else None, "tasks": items}


def report(now: float | None = None, date: str | None = None) -> dict:
    """Interim while the day is active. The first report after the cutoff is saved as the day's checkpoint and
    returned unchanged from then on; `generated_at` says when the states were actually read."""
    now = gt.now() if now is None else now
    if date:
        dt.date.fromisoformat(date)
    with _locked():
        state = status(now, date)
        record = state["record"]
        if record and record.get("report"):
            return record["report"]
        if state["phase"] not in ("active", "closed", "not_started"):
            return {"date": state["date"], "phase": state["phase"], "problems": state["problems"], "final": False,
                    "generated_at": now, "cutoff_at": None, "tasks": {c: [] for c in CATEGORIES}}
        out = _build(state, now)
        if record and out["final"]:
            record["report"] = out
            gt._write_json(_record_path(record["date"]), record)
    return out


# ---------------------------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="today's phase and record")
    sub.add_parser("start", help="start today's workday")
    p_report = sub.add_parser("report", help="five-category report")
    p_report.add_argument("--date", type=lambda s: dt.date.fromisoformat(s).isoformat(), help="YYYY-MM-DD")
    args = ap.parse_args(argv)
    if args.cmd == "start":
        out = start_workday()
        code = 0 if out["ok"] else 1
    else:
        out = status() if args.cmd == "status" else report(date=args.date)
        code = 1 if out["phase"] in ("invalid_config", "record_unreadable") else 0
    print(json.dumps(out, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
