#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_discovery_spacelift.py over synthetic run lists.

Run: python3 tests/test_groundwork_discovery_spacelift.py
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("gw_space", REPO_ROOT / "scripts" / "groundwork_discovery_spacelift.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
d = s.gd

PASS = FAIL = 0
SHA, OTHER = "a" * 40, "b" * 40
PR = d.pr_id("github.com", "acme/widgets", 7)
PR2 = d.pr_id("github.com", "acme/widgets", 8)
PRS = [{"id": PR, "commits": [SHA]}]


def check(name, condition, detail=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(condition), FAIL + (not condition)
    print(f"  {'ok  ' if condition else 'FAIL'} {name}  {'' if condition else detail}")


def run(identity="R1", commit=SHA):
    return {"id": identity, "type": "PROPOSED", "state": "FINISHED", "createdAt": 1, "commit": {"hash": commit}}


def test_commit_join():
    out = s.read({"widgets-stack": json.dumps([run(), run("R2", OTHER)])}, prs=PRS, host="acme.app.spacelift.io")
    record = out["records"][0] if out["records"] else {}
    check("only the linked run", out["ok"] and out["complete"] and len(out["records"]) == 1, out)
    check("identity and link", record.get("id") == d.run_id("widgets-stack", "R1") and record.get("links") == [PR])
    check("url", record.get("url") == "https://acme.app.spacelift.io/stack/widgets-stack/run/R1", record)


def test_wanted_and_shared_commit():
    out = s.read({"st": [run("R2", OTHER)]}, wanted=[d.run_id("st", "R2")])
    check("wanted run reported", len(out["records"]) == 1 and out["records"][0]["links"] == [], out)
    out = s.read({"st": [run()]}, prs=PRS + [{"id": PR2, "commits": [SHA]}])
    record = out["records"][0]
    check("shared commit is a mention", record["links"] == [] and record["mentions"] == [PR, PR2], record)


def test_partial_and_failed():
    out = s.read({"st": [run()]}, prs=PRS, max_results=1)
    check("full page is partial", out["ok"] and not out["complete"] and "cut short" in out["error"], out)
    out = s.read({"st": [run()], "down": None}, prs=PRS)
    check("one stack failed is partial", out["ok"] and not out["complete"] and len(out["records"]) == 1, out)
    for name, outputs in (("none", None), ("empty", {}), ("failed", {"st": None}), ("text", {"st": "Error: no"}),
                          ("object", {"st": {}}), ("bad stack", {"a b": []})):
        out = s.read(outputs)
        check(f"{name} is a failed read", out["ok"] is False and out["records"] == [] and out["error"], out)


def test_malformed():
    bad = [None, {}, run(commit="abc"), run(identity="a/b"), {**run(), "commit": "x"}]
    out = s.read({"st": [run()] + bad}, prs=PRS + [None, {"id": 3}], wanted=None)
    check("malformed skipped and counted",
          len(out["records"]) == 1 and not out["complete"] and "5 malformed" in out["error"], out)


def test_merges_with_pr():
    path = Path(tempfile.mkdtemp()) / "discovery" / "projection.json"
    github = {"source": "github", "ok": True, "complete": True, "records": [{"id": PR, "title": "x"}]}
    d.refresh([github, s.read({"st": [run()]}, prs=PRS)], path)
    tasks = d.view(path)["tasks"]
    check("one task with both sources", len(tasks) == 1 and len(tasks[0]["sources"]) == 2, tasks)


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
