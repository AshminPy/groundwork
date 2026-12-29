#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_discovery.py: schema versioning, merging the same
work from several sources, keeping uncertain matches apart, stable repeated refresh, failed-source
reporting and selection. Synthetic fixtures; every state file lives in a temporary directory.

Run: python3 tests/test_groundwork_discovery.py   (or: python3 -m pytest tests -q)
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "groundwork_discovery.py"

_FAILURES: list[str] = []
PASS = FAIL = 0


def check(name: str, condition: bool, detail="") -> None:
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


spec = importlib.util.spec_from_file_location("gw_discovery", SCRIPT)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)

SITE = "tracker.example.test"
ISSUE = d.jira_id(SITE, 1001)
ISSUE2 = d.jira_id(SITE, 1002)
KEY = d.jira_key(SITE, "DEMO-1")
PR = d.pr_id("git.example.test", "acme/widgets", 7)
NOTE = d.note_id("Tasks/demo-1.md")
GW = d.groundwork_id("widgets", "DEMO-1")
RUN = d.run_id("widgets-stack", "r1")


def ok(source, *records, **extra):
    return {"source": source, "ok": True, "complete": True, "records": list(records), **extra}


def down(source):
    return {"source": source, "ok": False, "error": "sign-in expired"}


def rec(identity, title="", **extra):
    return {"id": identity, "title": title, **extra}


def same_work():
    return [
        ok("jira", rec(ISSUE, "Rotate the widget certificate", aliases=[KEY])),
        ok("github", rec(PR, "Rotate cert", links=[KEY], revision="abc")),
        ok("obsidian", rec(NOTE, "demo note", links=[PR], next_action="old step", state="old")),
        ok("groundwork", rec(GW, "DEMO-1", links=[ISSUE], next_action="run tests")),
        ok("spacelift", rec(RUN, "plan run", links=[PR], state="finished")),
    ]


def fresh() -> Path:
    return Path(tempfile.mkdtemp()) / "discovery" / "projection.json"


def refused(path) -> bool:
    before = path.read_bytes()
    for call in (lambda: d.load(path), lambda: d.view(path), lambda: d.refresh([ok("jira")], path)):
        try:
            call()
            return False
        except d.ProjectionError:
            pass
    return path.read_bytes() == before


def test_schema_version() -> None:
    path = fresh()
    d.refresh([], path)
    check("new file carries the schema version", json.loads(path.read_text())["schema"] == d.SCHEMA)
    good = json.loads(path.read_text())
    for bad in (2, 0, "1", True, 1.0, None):
        path.write_text(json.dumps(dict(good, schema=bad)))
        check(f"schema {bad!r} refused and left untouched", refused(path))
    for label, text in (("corrupt", "{"), ("list", "[]"), ("missing section", '{"schema": 1}')):
        path.write_text(text)
        check(f"{label} file refused and left untouched", refused(path))
    finish()


def test_merge_same_work() -> None:
    path = fresh()
    d.refresh(same_work(), path)
    tasks = d.view(path)["tasks"]
    check("five sources consolidate into one task", len(tasks) == 1, tasks)
    check("all source links kept", {s["id"] for s in tasks[0]["sources"]} == {ISSUE, PR, NOTE, GW, RUN})
    check("live sources win over the note", tasks[0]["next_action"] == "run tests" and tasks[0]["state"] == "finished")
    check("nothing flagged", tasks[0]["uncertain"] == [])
    finish()


def test_uncertain_stays_separate() -> None:
    title = "Rotate the widget certificate"
    cases = {
        "same title": [ok("jira", rec(ISSUE, title)), ok("github", rec(PR, title))],
        "mention": [ok("jira", rec(ISSUE, aliases=[KEY])), ok("github", rec(PR, mentions=[KEY]))],
        "one PR for two issues": [ok("jira", rec(ISSUE), rec(ISSUE2)), ok("github", rec(PR, links=[ISSUE, ISSUE2]))],
        "two issues linking one PR": [ok("jira", rec(ISSUE, links=[PR]), rec(ISSUE2, links=[PR])), ok("github", rec(PR))],
        "issue linked to issue": [ok("jira", rec(ISSUE, links=[ISSUE2]), rec(ISSUE2))],
        "ambiguous alias": [ok("jira", rec(ISSUE, aliases=[KEY]), rec(ISSUE2, aliases=[KEY])),
                            ok("github", rec(PR, links=[KEY]))],
        "indirect chain": [ok("jira", rec(ISSUE), rec(ISSUE2)), ok("github", rec(PR, links=[ISSUE])),
                           ok("obsidian", rec(NOTE, links=[PR, "run:s/x"])),
                           ok("spacelift", rec(RUN, links=["run:s/x", ISSUE2]))],
    }
    for label, results in cases.items():
        path = fresh()
        d.refresh(results, path)
        tasks = d.view(path)["tasks"]
        count = sum(len(r["records"]) for r in results)
        check(f"{label}: nothing merged", len(tasks) == count, tasks)
        check(f"{label}: flagged", any(t["uncertain"] for t in tasks), tasks)
    path = fresh()
    d.refresh([ok("jira", rec(ISSUE, "Update"), rec(ISSUE2, "Update"))], path)
    check("short generic title is not a match", not any(t["uncertain"] for t in d.view(path)["tasks"]))
    path = fresh()
    d.refresh([ok("github", rec(PR, links=[ISSUE])), ok("obsidian", rec(NOTE, links=[ISSUE]))], path)
    check("two records linking one unread issue merge", len(d.view(path)["tasks"]) == 1)
    finish()


def test_repeated_refresh() -> None:
    path = fresh()
    first = d.refresh(same_work(), path, now="2026-01-01T00:00:00Z")
    before = d.load(path)
    second = d.refresh(same_work(), path, now="2026-01-02T00:00:00Z")
    after = d.load(path)
    check("first refresh reports the new records", len(first["new"]) == 5)
    check("second refresh adds and changes nothing", second == {"new": [], "changed": []}, second)
    check("same tasks and ids", [t["id"] for t in before["tasks"]] == [t["id"] for t in after["tasks"]])
    check("same record set", set(before["records"]) == set(after["records"]))
    third = d.refresh([ok("github", rec(PR, "Rotate cert", links=[KEY], revision="def"))], path)
    check("changed revision reported once", third == {"new": [], "changed": [PR]}, third)
    path = fresh()
    d.refresh([ok("obsidian", rec(NOTE, links=[ISSUE]))], path)
    task_id = d.view(path)["tasks"][0]["id"]
    d.select(task_id, path)
    d.refresh([ok("jira", rec(ISSUE, "Arrived later"))], path)
    task = d.view(path)["tasks"]
    check("id and selection survive a later merge", len(task) == 1 and task[0]["id"] == task_id and task[0]["selected"], task)
    path = fresh()
    d.refresh([ok("jira", rec(ISSUE, "One"), rec(ISSUE, "One"))], path)
    check("duplicate record within one read counted once", len(d.view(path)["tasks"]) == 1)
    finish()


def test_failed_source() -> None:
    path = fresh()
    d.refresh(same_work(), path, now="2026-01-01T00:00:00Z")
    d.refresh([down("jira"), ok("github", rec(PR, "Rotate cert", links=[KEY], revision="abc"))],
              path, now="2026-01-02T00:00:00Z")
    out = d.view(path)
    jira = out["sources"]["jira"]
    check("failed source is stale with last success and error",
          (jira["state"], jira["last_success"], jira["error"]) == ("stale", "2026-01-01T00:00:00Z", "sign-in expired"), jira)
    check("stale count is the last known, not zero", jira["count"] == 1, jira)
    check("known task kept and marked", len(out["tasks"]) == 1 and out["tasks"][0]["stale_sources"] == ["jira"], out["tasks"])
    check("other source stays ok", out["sources"]["github"]["state"] == "ok")

    path = fresh()
    check("unread source has no count", d.view(path)["sources"]["jira"]["count"] is None)
    d.refresh([down("jira")], path)
    jira = d.view(path)["sources"]["jira"]
    check("never-successful source is unavailable, not zero", (jira["state"], jira["count"]) == ("unavailable", None), jira)
    d.refresh([ok("jira")], path)
    check("a successful empty read is a real zero", d.view(path)["sources"]["jira"]["count"] == 0)
    d.refresh([down("jira")], path)
    jira = d.view(path)["sources"]["jira"]
    check("failure after an empty read still shows no zero", (jira["state"], jira["count"]) == ("stale", None), jira)
    d.refresh([ok("jira", complete=False)], path)
    jira = d.view(path)["sources"]["jira"]
    check("partial empty read is not zero", (jira["state"], jira["count"]) == ("partial", None), jira)
    finish()


def test_absent_and_partial() -> None:
    path = fresh()
    d.refresh(same_work(), path)
    d.refresh([ok("jira", complete=False)], path)
    check("partial read marks nothing absent", d.load(path)["records"][ISSUE]["present"])
    d.refresh([ok("jira")], path)
    check("issue gone from the filter is kept", d.load(path)["records"][ISSUE]["present"] is False
          and len(d.view(path)["tasks"]) == 1)
    check("and reported for re-reading", d.tracked("jira", path) == [ISSUE])
    d.refresh([ok("github", rec(PR, links=[KEY])), ok("jira", rec("pr:wrong", "x"), "junk")], path)
    jira = d.view(path)["sources"]["jira"]
    check("malformed records make the read partial", jira["state"] == "partial" and "2 malformed" in jira["error"], jira)
    try:
        d.refresh([ok("teams")], path)
        check("unknown source rejected", False)
    except ValueError:
        check("unknown source rejected", True)
    d.refresh([ok("jira", rec(ISSUE, "a\x1b[31m\nb" + "x" * 900))], path)
    title = d.load(path)["records"][ISSUE]["title"]
    check("external text is stripped and capped", "\x1b" not in title and "\n" not in title and len(title) <= d.MAX_TEXT)
    finish()


def test_widely_shared_reasons_stay_linear() -> None:
    title = "Rotate the widget certificate"
    many = [d.pr_id("code.example.test", "acme/widgets", n) for n in range(800)]
    cases = {
        "same title": [ok("github", *[rec(i, title) for i in many])],
        "indirect chain": [ok("jira", rec(ISSUE), rec(ISSUE2)),
                           ok("github", *[rec(i, links=["run:s/x"]) for i in many]),
                           ok("obsidian", rec(NOTE, links=[ISSUE, "run:s/x"]),
                              rec("note:b", links=[ISSUE2, "run:s/x"]))],
        "ambiguous alias": [ok("jira", *[rec(d.jira_id(SITE, n), aliases=[KEY]) for n in range(400)]),
                            ok("github", *[rec(i, links=[KEY]) for i in many[:400]])],
    }
    for label, results in cases.items():
        path = fresh()
        d.refresh(results, path)
        size = path.stat().st_size
        check(f"{label}: 800 records stay under 1.5 MB", size < 1_500_000, size)
        flags = [t["uncertain"] for t in d.view(path)["tasks"] if t["uncertain"]]
        check(f"{label}: few entries per task", flags and max(map(len, flags)) <= 5, len(flags))
    path = fresh()
    d.refresh([ok("github", *[rec(i, title) for i in many[:7]])], path)
    entries = d.view(path)["tasks"][0]["uncertain"]
    check("group entry carries the count", entries == [{"task": "", "reason": "same title", "count": 6}], entries)
    finish()


def test_tracked_includes_unread_links() -> None:
    other = d.jira_key(SITE, "DEMO-9")
    path = fresh()
    d.refresh([ok("groundwork", rec(GW, links=[ISSUE, other, PR]))], path)
    found = d.tracked("jira", path)
    check("never-read issue and key are re-read", found == sorted([ISSUE, other]), found)
    check("never-read PR is re-read", d.tracked("github", path) == [PR])
    path = fresh()
    d.refresh([ok("github", rec(PR, links=[KEY]))], path)
    check("untracked item adds nothing", d.tracked("jira", path) == [])
    d.select(d.view(path)["tasks"][0]["id"], path)
    check("selected item's link is re-read", d.tracked("jira", path) == [KEY])
    finish()


def test_untrusted_text() -> None:
    hidden = ["\x85", "\x9b", "\u061c", "\U000e0041", "\ud800", "\u202e", "\x1b"]
    path = fresh()
    d.refresh([ok("jira", rec(ISSUE, "a" + "b".join(hidden) + "c", state="x\ud800"))], path)
    record = d.load(path)["records"][ISSUE]
    text = record["title"] + record["state"]
    check("hidden characters stripped from text", not any(h in text for h in hidden), ascii(text))

    bad = [rec("pr:h/a#1" + h) for h in hidden]
    bad.append(rec("pr:h/" + "a" * 300))
    for field in ("aliases", "links", "mentions"):
        bad += [rec("pr:h/a#2", **{field: [v]}) for v in ("jira:x\x9b", "jira:" + "x" * 300, 5, "nocolon")]
        bad.append(rec("pr:h/a#3", **{field: [f"run:s/{n}" for n in range(101)]}))
    bad += [rec("pr:h/a#4", title={"a": 1}), rec("pr:h/a#5", revision=10 ** 5000)]
    for n, raw in enumerate(bad):
        path = fresh()
        try:
            d.refresh([ok("github", raw, rec(PR, "good"))], path)
            kept = set(d.load(path)["records"])
        except Exception as e:
            kept = repr(e)
        check(f"bad record {n} rejected alone", kept == {PR}, ascii(kept)[:200])

    urls = {"https://code.example.test/a": True, "HTTP://code.example.test": True, "javascript:alert(1)": False,
            "file:///etc/hosts": False, "data:text/html,x": False, "https://a b": False,
            "https://a\x9b": False, "https://" + "a" * 2000: False, "//code.example.test": False}
    for url, keep in urls.items():
        path = fresh()
        d.refresh([ok("github", rec(PR, url=url))], path)
        check(f"url {ascii(url)[:40]} {'kept' if keep else 'dropped'}",
              d.load(path)["records"][PR]["url"] == (url if keep else ""))
    finish()


def test_result_without_records_is_a_failure() -> None:
    for label, extra in (("missing", {}), ("null", {"records": None}), ("not a list", {"records": "x"})):
        path = fresh()
        d.refresh(same_work(), path)
        d.refresh([{"source": "jira", "ok": True, "complete": True, **extra}], path)
        jira = d.view(path)["sources"]["jira"]
        check(f"records {label}: stale, record still present",
              (jira["state"], jira["count"]) == ("stale", 1) and d.load(path)["records"][ISSUE]["present"], jira)
    finish()


def test_nested_corruption_refused() -> None:
    path = fresh()
    d.refresh(same_work(), path)
    good = path.read_text()
    edits = {
        "source status": lambda x: x["sources"].update(jira=[]),
        "source flag": lambda x: x["sources"]["jira"].pop("ok"),
        "record": lambda x: x["records"].update({ISSUE: "x"}),
        "record links": lambda x: x["records"][ISSUE].update(links=None),
        "record source": lambda x: x["records"][ISSUE].update(source="teams"),
        "task": lambda x: x["tasks"].append(None),
        "task sources": lambda x: x["tasks"][0].update(sources=[{}]),
        "task id map": lambda x: x["task_ids"].update({ISSUE: []}),
    }
    for label, edit in edits.items():
        data = json.loads(good)
        edit(data)
        path.write_text(json.dumps(data))
        try:
            result = refused(path)
        except Exception as e:
            result = False
            label += f" ({type(e).__name__})"
        check(f"corrupt {label} refused and left untouched", result)
    finish()


def test_selection_grants_no_write() -> None:
    path = fresh()
    d.refresh([ok("jira", rec(ISSUE, "One")), ok("github", rec(PR, "Two"))], path)
    check("nothing selected by refresh", not any(t["selected"] for t in d.view(path)["tasks"]))
    target = next(t for t in d.view(path)["tasks"] if t["sources"][0]["id"] == ISSUE)
    before = d.load(path)
    d.select(target["id"], path)
    after = d.load(path)
    check("only the selection changes", all(before[k] == after[k] for k in ("sources", "records", "task_ids")))
    chosen = [t for t in after["tasks"] if t["selected"]]
    check("one item selected", [t["id"] for t in chosen] == [target["id"]])
    check("no permission or task field appears", set(chosen[0]) == set(target) and chosen[0]["task_ref"] == "")
    check("no file beyond the projection and its lock",
          sorted(p.name for p in path.parent.iterdir()) == [".lock", "projection.json"])
    source = SCRIPT.read_text()
    check("module starts no process and opens no connection",
          not any(w in source for w in ("subprocess", "socket", "urllib", "http.client", "os.system")))
    d.deselect(target["id"], path)
    check("deselect", not any(t["selected"] for t in d.view(path)["tasks"]))
    try:
        d.select("d-nope", path)
        check("unknown id refused", False)
    except KeyError:
        check("unknown id refused", True)
    finish()


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            try:
                fn()
            except AssertionError:
                pass
            except Exception as e:
                check(f"{name} raised", False, repr(e)[:200])
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
