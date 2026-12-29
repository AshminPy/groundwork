#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_day.py — a fake clock and a temporary config dir; no network.

Run: python3 tests/test_groundwork_day.py   (or: python3 -m pytest tests -q)
"""
import contextlib
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "groundwork_day.py"

_spec = importlib.util.spec_from_file_location("gw_day", SCRIPT)
day = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(day)
gt = day.gt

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


@contextlib.contextmanager
def sandbox(config: dict | None = None):
    """A throwaway config dir and repository root; restores CLAUDE_CONFIG_DIR."""
    before = os.environ.get("CLAUDE_CONFIG_DIR")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["CLAUDE_CONFIG_DIR"] = str(Path(tmp) / "claude")
        if config is not None:
            day.config_path().parent.mkdir(parents=True)
            day.config_path().write_text(json.dumps(config))
        root = Path(tmp) / "repo"
        root.mkdir()
        try:
            yield str(root.resolve())
        finally:
            if before is None:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = before


def at(date: str, clock: str, zone: str = "America/Toronto") -> float:
    return dt.datetime.fromisoformat(f"{date}T{clock}").replace(tzinfo=ZoneInfo(zone)).timestamp()


MON = "2026-12-28"
SAT = "2027-01-02"


def records() -> list[str]:
    return sorted(p.name for p in day.day_dir().glob("*.json"))


def make_task(root: str, key: str, **fields) -> None:
    gt.save_task(root, {"key": key, "title": f"title {key}", "state": gt.OPEN, "created_at": 1.0, **fields})


def test_window_and_missed_day() -> None:
    print("window, cutoff and the not-started day")
    with sandbox():
        for clock, phase in (("06:59:59", "before_window"), ("07:00:00", "ready"), ("14:59:59", "ready"),
                             ("15:00:00", "not_started"), ("23:00:00", "not_started")):
            got = day.status(at(MON, clock))["phase"]
            check(f"{clock} with no click is {phase}", got == phase, got)
        early = day.start_workday(at(MON, "06:59:59"))
        check("a click before the window starts nothing", not early["ok"] and not early["created"])
        late = day.start_workday(at(MON, "15:00:00"))
        check("a click at the cutoff starts nothing", not late["ok"] and late["phase"] == "not_started", late)
        weekend = day.start_workday(at(SAT, "09:00"))
        check("a click on a non-workday starts nothing", weekend["phase"] == "non_workday" and not weekend["ok"])
        check("no record was written", records() == [], records())
        out = day.report(at("2026-12-29", "09:00"), MON)
        check("the missed day is reported later as not started, with nothing done",
              out["phase"] == "not_started" and out["final"] and not any(out["tasks"].values()), out)
        check("reporting a missed day writes no record", records() == [])
    finish()


def test_double_click() -> None:
    print("repeated and concurrent clicks")
    with sandbox():
        first = day.start_workday(at(MON, "08:00"))
        second = day.start_workday(at(MON, "08:00:01"))
        check("first click creates the day", first["created"] and first["ok"])
        check("second click creates nothing", second["ok"] and not second["created"])
        check("the start time is the first click", second["record"]["started_at"] == at(MON, "08:00"))
        check("one record", records() == [f"{MON}.json"], records())
    with sandbox():
        code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('d',sys.argv[1]);"
                "d=importlib.util.module_from_spec(s);s.loader.exec_module(d);"
                "print(int(d.start_workday(float(sys.argv[2]))['created']))")
        procs = [subprocess.Popen([sys.executable, "-c", code, str(SCRIPT), str(at(MON, "08:00"))],
                                  stdout=subprocess.PIPE, text=True) for _ in range(8)]
        created = [p.communicate(timeout=60)[0].strip() for p in procs]
        check("eight simultaneous clicks create exactly one day", sorted(created) == ["0"] * 7 + ["1"], created)
    finish()


def test_sleep_wake() -> None:
    print("sleep and wake")
    with sandbox() as root:
        make_task(root, "GW-1")
        day.start_workday(at(MON, "07:05"))
        check("task added", day.track(root, "GW-1", at(MON, "07:10"))[0])
        woke = day.status(at(MON, "13:00"))
        check("waking inside the window finds the same day", woke["phase"] == "active", woke)
        day.track(root, "GW-1", at(MON, "13:00"))
        again = day.start_workday(at(MON, "13:01"))
        check("waking does not duplicate the day or the task",
              not again["created"] and len(again["record"]["tasks"]) == 1, again)
        ok, why = day.track(root, "GW-1", at(MON, "15:00"))
        check("nothing is added from the cutoff on", not ok and "closed" in why, why)
        out = day.report(at("2026-12-29", "09:00"), MON)
        check("a report made after sleeping past the cutoff says when it was read",
              out["final"] and out["generated_at"] == at("2026-12-29", "09:00")
              and out["cutoff_at"] == at(MON, "15:00"), out)
        check("the next morning is a new day, not a catch-up",
              day.status(at("2026-12-29", "09:00"))["phase"] == "ready" and records() == [f"{MON}.json"])
    finish()


def test_report_categories() -> None:
    print("five report categories")
    with sandbox() as root:
        make_task(root, "GW-1", state=gt.COMPLETE)
        make_task(root, "GW-2", state=gt.COMPLETE)
        make_task(root, "GW-3")
        make_task(root, "GW-4", blockers=[{"reason": "no VPN"}])
        make_task(root, "GW-5")
        make_task(root, "GW-6", state=gt.CANCELLED)
        make_task(root, "GW-7", state=gt.COMPLETE)
        day.start_workday(at(MON, "08:00"))
        for n in range(1, 8):
            day.track(root, f"GW-{n}", at(MON, "08:01"))
        day.mark(MON, root, "GW-1", writeback="done")
        day.mark(MON, root, "GW-2", writeback="pending")
        day.mark(MON, root, "GW-3", waiting="deploy approval")
        day.mark(MON, root, "GW-4", waiting="review")
        interim = day.report(at(MON, "12:00"))
        check("before the cutoff the report is interim and not saved",
              not interim["final"] and day.status(at(MON, "12:00"))["record"]["report"] is None)
        out = day.report(at(MON, "15:00"))
        got = {c: [i["key"] for i in items] for c, items in out["tasks"].items()}
        want = {"completed": ["GW-1"], "documentation_pending": ["GW-2", "GW-7"], "waiting": ["GW-3"],
                "blocked": ["GW-4"], "deferred": ["GW-5", "GW-6"]}
        check("each task is in the right category; unconfirmed writeback is not completed", got == want, got)
        check("a pending deploy is left open in the ledger", gt.load_task(root, "GW-3")["state"] == gt.OPEN)
        make_task(root, "GW-3", state=gt.COMPLETE)
        day.mark(MON, root, "GW-3", waiting=None, writeback="done")
        check("the cutoff checkpoint does not change afterwards", day.report(at(MON, "18:00")) == out)
    with sandbox() as root:
        make_task(root, "GW-1")
        day.start_workday(at(MON, "08:00"))
        day.track(root, "GW-1", at(MON, "08:01"))
        gt.task_file(root, "GW-1").write_text("{")
        out = day.report(at(MON, "15:00"))
        check("an unreadable task is shown as blocked, never completed",
              [i["key"] for i in out["tasks"]["blocked"]] == ["GW-1"], out)
        check("an unknown task is not tracked", not day.track(root, "GW-9", at(MON, "09:00"))[0])
        check("a bad writeback value is refused", not day.mark(MON, root, "GW-1", writeback="yes")[0])
    finish()


def test_configuration() -> None:
    print("configured days, hours and time zone")
    cfg = {"workday": {"timezone": "Asia/Kolkata", "days": ["sat"], "start": "10:00", "end": "11:00"}}
    with sandbox(cfg):
        check("configured day and zone are used",
              day.start_workday(at(SAT, "10:30", "Asia/Kolkata"))["created"])
    with sandbox(cfg):
        check("a day outside the list is refused",
              day.status(at(MON, "10:30", "Asia/Kolkata"))["phase"] == "non_workday")
    with sandbox({"profile": "minimal"}):
        check("no workday block uses the defaults", day.load_window() == (day.DEFAULT_WINDOW, []))
    for bad in ({"timezone": "Mars/Base"}, {"days": []}, {"start": "7am"}, {"start": "16:00"}, {"ends": "15:00"}):
        with sandbox({"workday": bad}):
            out = day.start_workday(at(MON, "09:00"))
            check(f"{bad} refuses to start", out["phase"] == "invalid_config" and not out["ok"] and records() == [], out)
    with sandbox({}):
        day.config_path().write_text("{broken")
        check("a corrupt config file refuses to start", day.start_workday(at(MON, "09:00"))["phase"] == "invalid_config")
    with sandbox():
        day.start_workday(at(MON, "09:00"))
        day.config_path().write_text(json.dumps({"workday": {"timezone": "Pacific/Auckland"}}))
        again = day.start_workday(at(MON, "09:30"))
        check("changing the zone mid-day does not start a second day",
              not again["created"] and records() == [f"{MON}.json"], again)
    with sandbox():
        check("summer time: 07:00 Toronto is 11:00 UTC",
              day.status(dt.datetime(2026, 7, 6, 11, 0, tzinfo=dt.timezone.utc).timestamp())["phase"] == "ready")
    finish()


def test_damaged_record_and_cli() -> None:
    print("damaged record and command line")
    with sandbox():
        day.start_workday(at(MON, "09:00"))
        path = day.day_dir() / f"{MON}.json"
        path.write_text("{")
        out = day.start_workday(at(MON, "09:05"))
        check("a damaged record is not overwritten",
              out["phase"] == "record_unreadable" and not out["created"] and path.read_text() == "{", out)
        check("a damaged record from an earlier day does not block the next one",
              day.start_workday(at("2026-12-29", "09:00"))["created"])
        done = subprocess.run([sys.executable, str(SCRIPT), "report", "--date", "../x"],
                              capture_output=True, text=True, timeout=60)
        check("a bad --date is refused", done.returncode == 2, done.stderr)
    with sandbox({"workday": {"days": []}}):
        done = subprocess.run([sys.executable, str(SCRIPT), "start"], capture_output=True, text=True, timeout=60)
        check("start exits 1 and prints the problem",
              done.returncode == 1 and json.loads(done.stdout)["problems"], done.stdout + done.stderr)
    finish()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    bad = 0
    for t in tests:
        try:
            t()
        except AssertionError:
            bad += 1
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if bad or FAIL else 0)
