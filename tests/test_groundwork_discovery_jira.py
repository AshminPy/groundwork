#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_discovery_jira.py over synthetic normalised results.

Run: python3 tests/test_groundwork_discovery_jira.py
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("gw_jira", REPO_ROOT / "scripts" / "groundwork_discovery_jira.py")
j = importlib.util.module_from_spec(spec)
spec.loader.exec_module(j)
d = j.gd

PASS = FAIL = 0
SITE = "tracker.example.test"


def check(name, condition, detail=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(condition), FAIL + (not condition)
    print(f"  {'ok  ' if condition else 'FAIL'} {name}  {'' if condition else detail}")


def issue(number=1):
    return {"id": str(1000 + number), "key": f"DEMO-{number}", "summary": "Rotate", "status": "Open",
            "updated": "2026-01-01", "url": f"https://{SITE}/browse/DEMO-{number}"}


def result(*issues, **extra):
    return {"site": SITE, "ok": True, "complete": True, "issues": list(issues), **extra}


def test_complete_read():
    out = j.read(json.dumps(result(issue(), total=1)))
    record = out["records"][0]
    check("complete", out["ok"] and out["complete"] and out["error"] == "", out)
    check("identity and alias", record["id"] == d.jira_id(SITE, 1001)
          and record["aliases"] == [d.jira_key(SITE, "DEMO-1")], record)


def test_partial_pagination():
    for name, extra in (("not complete", {"complete": False}), ("page token", {"next_page_token": "p2"}),
                        ("total not reached", {"total": 2}), ("bad total", {"total": "2"}),
                        ("complete missing", {"complete": None})):
        out = j.read(result(issue(), **extra))
        check(f"{name} is partial", out["ok"] and not out["complete"] and out["error"], out)
    out = j.read(result(issue(), total=2, tracked=[issue(2)]))
    check("tracked issues do not fill the total", not out["complete"] and len(out["records"]) == 2, out)


def test_absent_issue():
    path = Path(tempfile.mkdtemp()) / "discovery" / "projection.json"
    d.refresh([j.read(result(issue(), issue(2)))], path)
    d.refresh([j.read(result(issue(), complete=False))], path)
    present = {k: r["present"] for k, r in d.load(path)["records"].items()}
    check("partial read keeps it present", present[d.jira_id(SITE, 1002)] is True, present)
    d.refresh([j.read(result(issue()))], path)
    present = {k: r["present"] for k, r in d.load(path)["records"].items()}
    check("complete read marks it absent", present[d.jira_id(SITE, 1002)] is False, present)


def test_error_with_success_flags():
    path = Path(tempfile.mkdtemp()) / "discovery" / "projection.json"
    d.refresh([j.read(result(issue(), issue(2)))], path)
    out = j.read(result(issue(), error="sign-in expired"))
    check("an upstream error makes the read partial and keeps its reason",
          out["ok"] and not out["complete"] and "sign-in expired" in out["error"] and len(out["records"]) == 1, out)
    d.refresh([out], path)
    present = {k: r["present"] for k, r in d.load(path)["records"].items()}
    check("a tracked issue is not marked absent", present[d.jira_id(SITE, 1002)] is True, present)
    out = j.read(result(error={"status": 401}))
    check("a non-text error is partial too", not out["complete"] and out["error"], out)
    out = j.read(result(site=None, error="sign-in expired"))
    check("the reason is kept when the result is unusable",
          out["ok"] is False and out["error"] == "sign-in expired", out)


def test_failed_and_malformed():
    for name, payload in (("not ok", {"ok": False, "error": "sign-in expired"}), ("bad json", "nope"),
                          ("list", []), ("no site", {"ok": True, "issues": []}),
                          ("no issues", {"ok": True, "site": SITE}),
                          ("bad tracked", result(tracked={})), ("none", None)):
        out = j.read(payload)
        check(f"{name} is a failed read", out["ok"] is False and out["records"] == [] and out["error"], out)
    out = j.read(result(issue(), None, {"id": "x", "key": "DEMO-2"}, {"id": "5", "key": 7},
                        {"id": "6", "key": "DEMO-6", "summary": []}, {"id": 10 ** 30, "key": "DEMO-7"}))
    check("malformed skipped and counted",
          len(out["records"]) == 1 and not out["complete"] and "5 malformed" in out["error"], out)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            try:
                fn()
            except Exception as e:
                check(f"{name} raised", False, repr(e)[:200])
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
