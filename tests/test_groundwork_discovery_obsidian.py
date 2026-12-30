#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_discovery_obsidian.py. Synthetic notes in temporary
folders only.

Run: python3 tests/test_groundwork_discovery_obsidian.py
"""
import importlib.util
import os
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("gw_obsidian", REPO_ROOT / "scripts" / "groundwork_discovery_obsidian.py")
o = importlib.util.module_from_spec(spec)
spec.loader.exec_module(o)
d = o.gd

PASS = FAIL = 0
SITE = "tracker.example.test"


def check(name, condition, detail=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(condition), FAIL + (not condition)
    print(f"  {'ok  ' if condition else 'FAIL'} {name}  {'' if condition else detail}")


def note(folder, name, status="in-progress", task="DEMO-1", body=""):
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'---\ntask_id: {task}\nstatus: "{status}"\n---\n{body}\n', encoding="utf-8")
    return path


def tmp():
    return Path(tempfile.mkdtemp()).resolve()


def test_pending_only():
    folder = tmp()
    body = "- [x] done step\n- [ ] run tests\nsee https://github.com/acme/widgets/pull/7\n"
    open_note = note(folder, "Tasks/Rotate Cert.md", body=body)
    note(folder, "Done.md", status="complete")
    (folder / "plain.md").write_text("no frontmatter\n- [ ] x\n")
    (folder / "other.txt").write_text("status: open")
    out = o.read([str(folder)], jira_site=SITE)
    record = out["records"][0] if out["records"] else {}
    check("one pending note", out["ok"] and out["complete"] and len(out["records"]) == 1, out)
    check("identity, title, state", record.get("id") == d.note_id(str(open_note))
          and record.get("title") == "Rotate Cert" and record.get("state") == "in-progress", record)
    check("next action", record.get("next_action") == "run tests", record)
    check("task id links", record.get("links") == [d.jira_key(SITE, "DEMO-1")], record)
    check("pr url is a mention", record.get("mentions") == [d.pr_id("github.com", "acme/widgets", 7)], record)


def test_symlinks_not_followed():
    folder, outside = tmp(), tmp()
    secret = note(outside, "Outside.md")
    os.symlink(secret, folder / "link.md")
    os.symlink(outside, folder / "linked-folder")
    out = o.read([str(folder)])
    check("nothing from outside", out["ok"] and out["records"] == [], out)


def test_failures_are_not_zero():
    vault = tmp()
    (vault / ".obsidian").mkdir()
    note(vault, "a.md")
    for name, folders in (("none configured", []), ("missing", [str(tmp() / "no")]),
                          ("relative", ["Tasks"]), ("vault root", [str(vault)]),
                          ("not a list", "x"), ("bad entry", [None])):
        out = o.read(folders)
        check(f"{name} is a failed read", out["ok"] is False and out["records"] == [] and out["error"], out)
    good = tmp()
    note(good, "a.md")
    out = o.read([str(good), str(good / "no")])
    check("one folder missing is partial", out["ok"] and not out["complete"] and len(out["records"]) == 1, out)


def test_bounds_and_malformed():
    folder = tmp()
    note(folder, "a.md")
    (folder / "big.md").write_bytes(b"x" * (o.MAX_BYTES + 1))
    (folder / "bytes.md").write_bytes(b"\xff\xfe\x00")
    (folder / "open.md").write_text("---\nstatus: open\n")
    out = o.read([str(folder)])
    check("skipped notes counted", len(out["records"]) == 1 and not out["complete"]
          and "3 unreadable" in out["error"], out)
    many = tmp()
    for i in range(3):
        note(many, f"n{i}.md")
    saved = o.MAX_FILES, o.MAX_ENTRIES
    try:
        o.MAX_FILES = 2
        out = o.read([str(many)])
        check("file limit", len(out["records"]) == 2 and not out["complete"] and "limit" in out["error"], out)
        o.MAX_FILES, o.MAX_ENTRIES = 500, 2
        out = o.read([str(many)])
        check("entry limit", not out["complete"] and "limit" in out["error"], out)
    finally:
        o.MAX_FILES, o.MAX_ENTRIES = saved


def test_blank_lines_read_in_bounded_time():
    folder = tmp()
    note(folder, "a.md", body="\n" * 40_000 + "end")
    start = time.monotonic()
    out = o.read([str(folder)])
    took = time.monotonic() - start
    check("under two seconds", took < 2, f"{took:.1f}s")
    check("read", len(out["records"]) == 1 and out["records"][0]["next_action"] == "", out)


def test_nested_vault_not_entered():
    folder = tmp()
    note(folder, "a.md")
    (folder / "inner" / ".obsidian").mkdir(parents=True)
    note(folder, "inner/b.md")
    note(folder, "inner/deeper/c.md")
    out = o.read([str(folder)])
    check("only the outer note", [r["title"] for r in out["records"]] == ["a"], out)
    check("reported as partial", not out["complete"] and "vault" in out["error"], out)


def test_projection_accepts_records():
    folder = tmp()
    note(folder, "a.md")
    path = tmp() / "discovery" / "projection.json"
    d.refresh([o.read([str(folder)], jira_site=SITE)], path)
    source = d.view(path)["sources"]["obsidian"]
    check("accepted", source["state"] == "ok" and source["count"] == 1, source)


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
