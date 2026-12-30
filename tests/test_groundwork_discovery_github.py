#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_discovery_github.py over synthetic collector payloads.

Run: python3 tests/test_groundwork_discovery_github.py
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("gw_github", REPO_ROOT / "scripts" / "groundwork_discovery_github.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
d = g.gd

PASS = FAIL = 0
NOW = 2_000_000_000.0
SITE = "tracker.example.test"
RUN_URL = "https://acme.app.spacelift.io/stack/widgets-stack/run/R1"


def check(name, condition, detail=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(condition), FAIL + (not condition)
    print(f"  {'ok  ' if condition else 'FAIL'} {name}  {'' if condition else detail}")


def row(number=7, **extra):
    return {"repo": "acme/widgets", "number": number, "title": "DEMO-1 rotate the certificate",
            "url": f"https://github.com/acme/widgets/pull/{number}", "draft": False,
            "updated": 1_999_999_000_000, "review": "", "checks": "ok", "branch": "feat/x",
            "runs": [], "unread": False, **extra}


def live(prs=(), reviews=(), **extra):
    return {"at": int(NOW * 1000) - 60_000, "problem": None, "more": False,
            "prs": list(prs), "reviews": list(reviews), **extra}


def read(payload, **extra):
    return g.read(payload, now=NOW, **extra)


def test_good_read():
    out = read(json.dumps(live([row(runs=[{"url": RUN_URL}])], [row(8, title="other")])), jira_site=SITE)
    records = {r["id"]: r for r in out["records"]}
    mine = records.get("pr:github.com/acme/widgets#7", {})
    check("complete read", out["ok"] and out["complete"] and out["error"] == "", out)
    check("state", mine.get("state") == "open; checks ok", mine)
    check("run url is an exact link", mine.get("links") == [d.run_id("widgets-stack", "R1")], mine)
    check("title key is a mention only", mine.get("mentions") == [d.jira_key(SITE, "DEMO-1")], mine)
    check("review request", "review requested" in records["pr:github.com/acme/widgets#8"]["state"])


def test_shared_run_is_not_a_link():
    out = read(live([row(runs=[{"url": RUN_URL}]), row(8, runs=[{"url": RUN_URL}])]))
    check("mention instead of link", all(r["links"] == [] and r["mentions"] for r in out["records"]), out)


def test_failed_and_stale():
    for name, payload in (("problem", live([row()], problem="Sign in needed")),
                          ("never read", live(at=0)), ("absurd time", live(at=10 ** 400)),
                          ("stale", live(at=int(NOW * 1000) - 3_600_000)),
                          ("bad json", "{"), ("not an object", "[]"), ("empty object", {}),
                          ("lists missing", {"at": int(NOW * 1000), "problem": None}), ("none", None)):
        out = read(payload)
        check(f"{name} is a failed read", out["ok"] is False and out["records"] == [] and out["error"], out)


def test_future_read_time():
    out = read(live([row()], at=int(NOW * 1000) + 3_600_000))
    check("future read time is a failed read", out["ok"] is False and out["records"] == [], out)
    out = read(live([row()], at=int(NOW * 1000) + 5_000))
    check("small clock difference accepted", out["ok"], out)


def test_partial():
    out = read(live([row()], more=True))
    check("cut list is partial", out["ok"] and not out["complete"], out)
    out = read(live([row(), None, row(number="9"), row(repo="x"), row(title=5)]))
    check("malformed rows skipped and counted",
          len(out["records"]) == 1 and not out["complete"] and "4 malformed" in out["error"], out)
    out = read(live([row(unread=True)]))
    check("unread checks noted, list still complete", out["complete"] and "1 pull request" in out["error"], out)


def test_refresh_keeps_known_on_failure():
    path = Path(tempfile.mkdtemp()) / "discovery" / "projection.json"
    d.refresh([read(live([row()]))], path)
    d.refresh([read(live(problem="GitHub did not answer in time"))], path)
    source = d.view(path)["sources"]["github"]
    check("stale, count kept", source["state"] == "stale" and source["count"] == 1, source)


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
