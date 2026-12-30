#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_onboarding.py: run matching by merge commit and stack,
blocking changes, PR order, once-only external writes and restart.
Synthetic fixtures with the field sets of spacectl v1.10.0 source. Every state file lives in a temporary directory.

Run: python3 tests/test_onboarding.py   (or: python3 -m pytest tests -q)
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "groundwork_onboarding.py"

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


spec = importlib.util.spec_from_file_location("gw_onboarding", SCRIPT)
o = importlib.util.module_from_spec(spec)
spec.loader.exec_module(o)

TICKET = "jira:tracker.example.test/1001"
HEAD, HEAD2 = "a" * 40, "b" * 40
MERGE, MERGE2 = "c" * 40, "d" * 40
OTHER = "e" * 40
STEPS = [
    {"repo": "acme/infra", "stack": "infra-dev", "resources": ["google_storage_bucket"]},
    {"repo": "acme/apps", "stack": "apps-dev", "resources": ["kubernetes_namespace"]},
]


def observe(path, stack, runs, listed, max_results=100) -> None:
    o.observe(path, stack, runs, listed, max_results)


def refused(call) -> bool:
    try:
        call()
    except o.StateError:
        return True
    return False


def fresh(steps=None) -> Path:
    path = Path(tempfile.mkdtemp()) / "onboarding" / "t.json"
    o.start(path, TICKET, steps or STEPS)
    return path


def pr(index=0, head=HEAD, merge=None, number=7):
    repo = STEPS[index]["repo"]
    return {"number": number, "url": f"https://git.example.test/{repo}/pull/{number}", "headRefOid": head,
            "state": "MERGED" if merge else "OPEN", "mergeCommit": {"oid": merge} if merge else None}


def run(rid, commit=MERGE, state="FINISHED", created=1, add=0, changed=0, delete=0):
    """One entry of `spacectl stack run list -o json` (runsJSONQuery)."""
    return {"id": rid, "branch": "main", "canRetry": False, "comments": [],
            "commit": {"authorLogin": "dev", "authorName": "Dev", "hash": commit}, "createdAt": created,
            "delta": {"addCount": add, "changeCount": changed, "deleteCount": delete, "resources": 0},
            "driftDetection": False, "expired": False, "isMostRecent": True, "needsApproval": False,
            "state": state, "title": "change", "triggeredBy": ""}


def changes(*kinds, address="x.y"):
    """`spacectl stack changes` (runChangesData); no kinds means a run that changed nothing."""
    if not kinds:
        return []
    return [{"Resources": [{"Address": address, "PreviousAddress": "", "Metadata": {"Type": k}} for k in kinds]}]


def step(path, index=0):
    return o.status(path)["steps"][index]


def merged(path, index=0, merge=MERGE) -> None:
    o.record_pr(path, index, pr(index, merge=merge))


def deployed(path, index=0, merge=MERGE, rid="r1") -> None:
    merged(path, index, merge)
    observe(path, STEPS[index]["stack"], [run(rid, merge)], {rid: changes()})
    o.record_runtime(path, index, rid, True)


def test_done_only_with_all_evidence() -> None:
    path = fresh()
    check("nothing recorded is pending", o.status(path)["technical"] == "pending")
    o.record_pr(path, 0, pr())
    check("unmerged waits and says the plan is not read",
          step(path)["state"] == "pending" and "plan is not read" in step(path)["reason"], step(path))
    merged(path)
    check("merged without a run is pending", step(path)["state"] == "pending", step(path))
    observe(path, "infra-dev", [run("r1")], {"r1": changes()})
    check("applied without runtime check is pending", step(path)["reason"] == "runtime check not recorded")
    o.record_runtime(path, 0, "r1", True)
    check("step done", step(path)["state"] == "done", step(path))
    check("one of two steps is not verified", o.status(path)["technical"] == "pending")
    deployed(path, 1, MERGE2, "r2")
    check("all steps verified", o.status(path)["technical"] == "verified", o.status(path))
    finish()


def test_match_by_commit_and_stack() -> None:
    path = fresh()
    merged(path)
    observe(path, "infra-dev", [run("r1", OTHER)], {"r1": changes()})
    check("other commit does not match", step(path)["state"] == "pending")
    observe(path, "apps-dev", [run("r1")], {"r1": changes()})
    check("run of another stack does not match",
          step(path)["reason"] == "no tracked run for the merge commit", step(path))
    check("unknown stack refused", refused(lambda: observe(path, "nope", [], {})))
    observe(path, "infra-dev", [run("r1", MERGE[:12])], {})
    check("short commit hash is unreadable", step(path)["reason"] == "run list unreadable", step(path))
    finish()


def test_run_states() -> None:
    path = fresh()
    merged(path)
    for state in ("QUEUED", "UNCONFIRMED", "APPLYING", "SOMETHING_NEW"):
        observe(path, "infra-dev", [run("r1", state=state)], {"r1": changes()})
        check(f"{state} is pending", step(path)["state"] == "pending", step(path))
    for state in sorted(o.FAILED_STATES):
        observe(path, "infra-dev", [run("r1", state=state)], {"r1": changes()})
        check(f"{state} is blocked", step(path)["state"] == "blocked", step(path))
    both = {"r1": changes(), "r2": changes()}
    observe(path, "infra-dev", [run("r1", state="FAILED"), run("r2", created=2)], both)
    check("a later successful retry counts", step(path)["reason"] == "runtime check not recorded", step(path))
    observe(path, "infra-dev", [run("r2"), run("r3", state="FAILED", created=2)], {"r2": changes()})
    check("a later failed run wins", step(path)["state"] == "blocked", step(path))
    observe(path, "infra-dev", [run("r1"), run("r2")], both)
    check("latest run cannot be told", step(path)["state"] == "blocked", step(path))
    finish()


def test_unknown_data_never_passes() -> None:
    path = fresh()
    merged(path)
    bad = {
        "no run list": None,
        "error object": {"error": "not signed in"},
        "missing state": [{k: v for k, v in run("r1").items() if k != "state"}],
        "missing commit": [{k: v for k, v in run("r1").items() if k != "commit"}],
        "one bad entry": [run("r1"), {}],
        "duplicate run id": [run("r1"), run("r1")],
    }
    for label, runs in bad.items():
        observe(path, "infra-dev", runs, {"r1": changes()})
        check(f"{label} is pending", step(path)["reason"] == "run list unreadable", step(path))
    for label, listed in (("no change list", {}), ("change list not a list", {"r1": "1 to add"}),
                          ("null output", {"r1": None}), ("no Resources", {"r1": [{}]}),
                          ("null Resources", {"r1": [{"Resources": None}]}), ("none", None)):
        observe(path, "infra-dev", [run("r1")], listed)
        check(f"{label} is pending", step(path)["state"] == "pending", step(path))
    for label, delta in (("null delta", None), ("delta without deleteCount", {"addCount": 0, "changeCount": 0})):
        observe(path, "infra-dev", [dict(run("r1"), delta=delta)], {"r1": changes()})
        check(f"{label} is pending", "change counts" in step(path)["reason"], step(path))
    for label, pr_out in (("not a dict", None), ("other repo", pr(1)), ("no head", dict(pr(), headRefOid=""))):
        check(f"PR output refused: {label}", o.record_pr(path, 0, pr_out) is False)
    other = fresh()
    o.record_pr(other, 0, dict(pr(), state="MERGED", mergeCommit=None))
    check("merged without a merge commit is not merged", step(other)["state"] == "pending")
    observe(path, "infra-dev", [run("r1")], {"r1": [{"Resources": []}]})
    check("an explicit empty change list is a no-op apply", step(path)["reason"] == "runtime check not recorded")
    finish()


def test_blocking_changes() -> None:
    bucket = "google_storage_bucket"
    cases = {
        "delete count": (run("r1", delete=1), changes(bucket), "deletes or replaces"),
        "delete count without a list": (run("r1", delete=1), None, "deletes or replaces"),
        "counted but not listed": (run("r1", add=1), changes(), "change list is empty"),
        "approved create": (run("r1", add=1), changes(bucket), "cannot tell"),
        "approved update": (run("r1", changed=1), changes(bucket), "cannot tell"),
        "listed but not counted": (run("r1"), changes(bucket), "cannot tell"),
        "no type": (run("r1", add=1), changes(""), "unknown type"),
        "iam member": (run("r1", add=1), changes("google_project_iam_member"), "IAM or network"),
        "bucket iam": (run("r1", add=1), changes("google_storage_bucket_iam_binding"), "IAM or network"),
        "service account": (run("r1", add=1), changes("google_service_account"), "IAM or network"),
        "cluster role": (run("r1", add=1), changes("kubernetes_cluster_role_binding"), "IAM or network"),
        "firewall": (run("r1", add=1), changes("google_compute_firewall"), "IAM or network"),
        "unapproved type": (run("r1", add=1), changes("google_sql_database_instance"), "outside the approved"),
    }
    for label, (entry, listed, reason) in cases.items():
        for state in ("UNCONFIRMED", "FINISHED"):
            path = fresh()
            merged(path)
            observe(path, "infra-dev", [dict(entry, state=state)], {"r1": listed})
            check(f"{label} blocks ({state})",
                  step(path)["state"] == "blocked" and reason in step(path)["reason"], step(path))
    finish()


def test_finding_stays_for_its_commit() -> None:
    path = fresh()
    merged(path)
    observe(path, "infra-dev", [run("r1", delete=1)], {"r1": changes("google_storage_bucket")})
    observe(path, "infra-dev", [run("r1")], {"r1": changes()})
    check("a finding on the merge commit stays", step(path)["state"] == "blocked")
    observe(path, "infra-dev", None, None)
    check("unreadable data does not clear it", step(path)["state"] == "blocked")
    finish()


def test_earlier_run_with_unknown_changes() -> None:
    for state in ("FINISHED", "FAILED"):
        path = fresh()
        merged(path)
        runs = [run("r1", state=state), run("r2", created=2)]
        observe(path, "infra-dev", runs, {"r2": changes()})
        check(f"earlier {state} run without changes keeps it pending",
              step(path)["state"] == "pending" and "change list" in step(path)["reason"], step(path))
        observe(path, "infra-dev", [run("r2", created=2)], {"r2": changes()})
        check(f"dropping the {state} run from the list does not clear it",
              step(path)["state"] == "pending", step(path))
        observe(path, "infra-dev", runs, {"r1": changes(), "r2": changes()})
        check(f"reading the {state} run's changes clears it",
              step(path)["reason"] == "runtime check not recorded", step(path))
    finish()


def test_truncated_run_list() -> None:
    path = fresh()
    merged(path)
    newest = [run(f"n{i}", created=20 - i) for i in range(10)]
    listed = {r["id"]: changes() for r in newest}
    observe(path, "infra-dev", newest, listed, 10)
    check("a full page is pending", step(path)["state"] == "pending" and "truncated" in step(path)["reason"],
          step(path))
    check("runtime refused on a full page", refused(lambda: o.record_runtime(path, 0, "n0", True)))
    real = run("real", created=1, add=1, delete=1)
    observe(path, "infra-dev", newest + [real],
            dict(listed, real=changes("google_project_iam_member")), 50)
    check("the older deploy is found with a higher limit", step(path)["state"] == "blocked", step(path))
    for bad in (None, True, 0, "10"):
        check(f"max_results {bad!r} refused", refused(lambda: o.observe(path, "infra-dev", [], {}, bad)))
    try:
        o.observe(path, "infra-dev", [], {})
        check("max_results is required", False)
    except TypeError:
        check("max_results is required", True)
    finish()


def test_earlier_run_missing() -> None:
    path = fresh()
    merged(path)
    observe(path, "infra-dev", [run("q", state="QUEUED")], {"q": changes()})
    observe(path, "infra-dev", [run("r2", created=2)], {"r2": changes()})
    check("a run that vanished keeps it pending",
          step(path)["state"] == "pending" and "missing" in step(path)["reason"], step(path))
    observe(path, "infra-dev", [run("r2", created=2), run("q", state="DISCARDED")],
            {"r2": changes(), "q": changes()})
    check("seeing it again clears it", step(path)["reason"] == "runtime check not recorded", step(path))
    finish()


def test_drift_run_is_not_a_deploy() -> None:
    path = fresh()
    merged(path)
    drift = dict(run("d1"), driftDetection=True)
    observe(path, "infra-dev", [drift], {"d1": changes()})
    check("a drift run alone is pending", step(path)["reason"] == "no tracked run for the merge commit", step(path))
    for label, value in (("missing", None), ("text", "false")):
        observe(path, "infra-dev", [dict(run("r1"), driftDetection=value)], {"r1": changes()})
        check(f"{label} driftDetection is unreadable", step(path)["reason"] == "run list unreadable", step(path))
    other = fresh()
    merged(other)
    observe(other, "infra-dev", [run("r1"), dict(drift, createdAt=2, delta=dict(drift["delta"], deleteCount=1))],
            {"r1": changes(), "d1": changes()})
    check("findings of a drift run still block", step(other)["state"] == "blocked", step(other))
    finish()


def test_unfinished_sibling_run() -> None:
    path = fresh()
    merged(path)
    for state in ("QUEUED", "UNCONFIRMED", "APPLYING"):
        observe(path, "infra-dev", [run("r1", state=state), run("r2", created=2)],
                {"r1": changes(), "r2": changes()})
        check(f"an older {state} run keeps it pending",
              step(path)["state"] == "pending" and state in step(path)["reason"], step(path))
    finish()


def test_one_pr_per_step() -> None:
    path = fresh([STEPS[0], dict(STEPS[0], stack="infra-qa")])
    o.record_pr(path, 0, pr())
    before = path.read_bytes()
    check("same PR for a second step refused",
          refused(lambda: o.record_pr(path, 1, pr())) and path.read_bytes() == before)
    check("another number of the same repo accepted", o.record_pr(path, 1, pr(number=8)) is True)
    finish()


def test_runtime_and_new_run() -> None:
    path = fresh()
    merged(path)
    observe(path, "infra-dev", [run("r1")], {"r1": changes()})
    o.record_runtime(path, 0, "r1", "yes")
    check("only True is healthy", step(path)["reason"] == "runtime check failed", step(path))
    o.record_runtime(path, 0, "r1", True)
    observe(path, "infra-dev", [run("r1"), run("r2", created=2)], {"r1": changes(), "r2": changes()})
    check("a newer run needs its own runtime check", step(path)["reason"] == "runtime check not recorded")
    check("stale run id refused", refused(lambda: o.record_runtime(path, 0, "r1", True)))
    finish()


def test_ordered_prs() -> None:
    path = fresh()
    o.record_pr(path, 1, pr(1))
    check("second PR waits for the first", step(path, 1)["reason"] == "waiting for an earlier PR")
    merged(path, 1, MERGE2)
    check("out of order merge blocks", step(path, 1)["state"] == "blocked", step(path, 1))
    check("overall blocked", o.status(path)["technical"] == "blocked")
    path = fresh()
    check("another PR number refused", o.record_pr(path, 0, pr()) and
          refused(lambda: o.record_pr(path, 0, pr(number=8))))
    merged(path)
    o.record_pr(path, 0, pr(merge=OTHER))
    check("two merge commits block", step(path)["state"] == "blocked", step(path))
    check("bad step index refused", refused(lambda: o.record_pr(path, -1, pr())))
    finish()


def test_teams_once() -> None:
    path = fresh()
    check("shown pending before any post", step(path)["teams"] == "pending")
    check("no post without a verified PR", o.claim(path, "teams:0") is False)
    o.record_pr(path, 0, pr())
    check("first claim", o.claim(path, "teams:0") is True)
    check("restart does not claim again", o.claim(path, "teams:0") is False)
    view = o.status(path)
    check("unconfirmed post is pending and needs reconciling",
          view["steps"][0]["teams"] == "pending" and view["reconcile"] == ["teams:0"], view)
    check("empty receipt refused", refused(lambda: o.confirm(path, "teams:0", "  ")))
    o.release(path, "teams:0")
    check("claimable after a verified non-send", o.claim(path, "teams:0") is True)
    o.confirm(path, "teams:0", "message-1")
    o.confirm(path, "teams:0", "message-1")
    check("posted", step(path)["teams"] == "posted" and o.status(path)["reconcile"] == [])
    check("never posted twice", o.claim(path, "teams:0") is False and refused(lambda: o.release(path, "teams:0")))
    check("second receipt refused", refused(lambda: o.confirm(path, "teams:0", "message-2")))
    check("confirm without a claim refused", refused(lambda: o.confirm(path, "teams:1", "m")))
    check("unknown action refused", refused(lambda: o.claim(path, "merge:0")))
    finish()


def test_pr_creation_once() -> None:
    path = fresh()
    check("claim PR creation", o.claim(path, "create-pr:0") is True)
    check("not twice", o.claim(path, "create-pr:0") is False)
    o.record_pr(path, 1, pr(1))
    check("not when a PR already exists", o.claim(path, "create-pr:1") is False)
    finish()


def test_jira_writeback() -> None:
    path = fresh()
    check("pending from the start", o.status(path)["jira"] == "writeback pending")
    check("no writeback before verification", o.claim(path, "jira") is False and o.claim(path, "note") is False)
    deployed(path)
    deployed(path, 1, MERGE2, "r2")
    view = o.status(path)
    check("verified but not complete", view["technical"] == "verified" and view["jira"] == "writeback pending"
          and view["complete"] is False, view)
    check("claim once", o.claim(path, "jira") is True and o.claim(path, "jira") is False)
    check("claimed is still pending", o.status(path)["jira"] == "writeback pending")
    o.confirm(path, "jira", "comment-9")
    check("note still pending", o.status(path)["complete"] is False)
    o.claim(path, "note")
    o.confirm(path, "note", "note-v2")
    check("complete", o.status(path)["complete"] is True, o.status(path))
    finish()


def test_state_file() -> None:
    path = fresh()
    o.record_pr(path, 0, pr())
    before = path.read_bytes()
    check("same plan again is a no-op", o.start(path, TICKET, STEPS) is False and path.read_bytes() == before)
    changed = [dict(STEPS[0], stack="infra-prod"), STEPS[1]]
    check("changed plan refused", refused(lambda: o.start(path, TICKET, changed)) and path.read_bytes() == before)
    check("other ticket refused", refused(lambda: o.start(path, TICKET + "2", STEPS)))
    good = json.loads(before)
    for label, text in (("corrupt", "{"), ("list", "[]"), ("schema 2", json.dumps(dict(good, schema=2))),
                        ("no steps", json.dumps(dict(good, steps=[])))):
        path.write_text(text)
        ok = all(refused(call) for call in (lambda: o.status(path), lambda: o.claim(path, "teams:0"),
                                            lambda: o.start(path, TICKET, STEPS)))
        check(f"{label} file refused and left untouched", ok and path.read_text() == text)
    for label, key, value in (("empty deploy", "deploy", {}),
                              ("unknown deploy state", "deploy", {"state": "done", "reason": "", "run": "r1"}),
                              ("empty runtime", "runtime", {}),
                              ("text health", "runtime", {"run": "r1", "healthy": "yes"})):
        data = json.loads(before)
        data["steps"][0][key] = value
        path.write_text(json.dumps(data))
        check(f"{label} refused", refused(lambda: o.load(path)))
    path.write_bytes(before)
    check("action None refused", refused(lambda: o.claim(path, None)))
    missing = path.with_name("none.json")
    check("missing record refused", refused(lambda: o.status(missing)) and not missing.exists())
    for bad in ([], [{}], [dict(STEPS[0], resources=None)], [dict(STEPS[0], stack="")]):
        check(f"bad steps refused: {bad}", refused(lambda: o.start(missing, TICKET, bad)))
    source = SCRIPT.read_text()
    check("module starts no process and opens no connection",
          not any(w in source for w in ("import subprocess", "socket", "urllib", "http.client", "os.system")))
    check("state path differs per ticket", o.state_path(TICKET) != o.state_path(TICKET + "2"))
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
