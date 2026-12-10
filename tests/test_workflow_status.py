#!/usr/bin/env python3
"""Tests for the 3.0.0-rc.2 workflow tracker (openspec/changes/gw-2-groundwork-3-0-0-rc/, C4): the versioned
read-only `status KEY --json` projection with hierarchical steps from tasks.md, derived step states, the explicit step
checkpoint, the terminal step tree, and the read-only Groundwork Mod packaging.
Run: python3 tests/test_workflow_status.py   (or: python3 -m pytest tests -q)
Hooks and the CLI are driven as Claude Code drives them (JSON on stdin) against a temporary CLAUDE_CONFIG_DIR.
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import REVIEW_OK, Env, git, gt, make_repo  # noqa: E402
from test_authority import material, write  # noqa: E402
from test_evidence_continuity import CHECK, CHECK_PY  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []
ROOT = Path(__file__).resolve().parent.parent

TASKS = f"""# Tasks

## 1. Infrastructure repository

- [ ] 1.1 Cloud Run job configuration
- [ ] 1.2 Validate with `{CHECK}`
- [ ] 1.3 Scheduler configuration (repo: acme/infra)

## 2. Ansible repository

- [ ] 2.1 Certificate retrieval implementation (after: 1.1)
- [ ] 2.2 Owner go-ahead to merge (owner)
"""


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


def tracked_task(e: Env, repo: Path, key: str) -> Path:
    """An approved MATERIAL task whose tasks.md has two phases, a verification-linked step, a repo-tagged step, a
    dependency and an owner step."""
    (repo / "check.py").write_text(CHECK_PY)
    (repo / "ok").write_text("")
    plan = material(e, repo, key, approve=False)
    design = (plan / "design.md").read_text().replace("python3 -m pytest tests -q", CHECK)
    (plan / "design.md").write_text(design)
    (plan / "tasks.md").write_text(TASKS)
    e.approve(repo, key)
    write(e, repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    return plan


def status(e: Env, repo: Path, key: str) -> dict:
    r = e.cli(repo, "status", key, "--json")
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"_raw": r.stdout + r.stderr}


def steps(js: dict) -> dict:
    """step id -> step, flattened over phases."""
    out = {}
    for ph in js.get("steps", []) or []:
        out[ph.get("id")] = ph
        for s in ph.get("steps", []):
            out[s.get("id")] = s
    return out


def state(js: dict, sid: str) -> str:
    return (steps(js).get(sid) or {}).get("state", "")


def test_projection_and_states() -> None:
    print("C4: versioned projection, hierarchical steps, derived states, explicit checkpoints")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        plan = tracked_task(e, repo, "COR-900")
        path = e._with_cfg(lambda: gt.task_file(gt.main_root(str(repo)), "COR-900"))
        before = path.read_text()
        js = status(e, repo, "COR-900")
        check("the projection is versioned", js.get("version") == 1, str(js)[:300])
        check("the projection keeps the earlier fields", all(k in js for k in ("key", "status", "phase", "next",
                                                                                 "acceptance")), str(list(js)))
        st = steps(js)
        check("phases and steps come from tasks.md with stable ids", {"1", "1.1", "1.2", "1.3", "2", "2.1", "2.2"}
              <= set(st), str(sorted(st)))
        check("a step's repository tag is kept", (st.get("1.3") or {}).get("repo") == "acme/infra", str(st.get("1.3")))
        check("a step's dependency is kept", (st.get("2.1") or {}).get("after") == ["1.1"], str(st.get("2.1")))
        check("untouched steps are PENDING, an owner step WAITING", state(js, "1.1") == "PENDING"
              and state(js, "2.2") == "WAITING", str({k: v.get("state") for k, v in st.items()}))
        check("ready steps exclude a step whose dependency is open", "1.1" in js.get("ready", [])
              and "2.1" not in js.get("ready", []), str(js.get("ready")))
        check("status --json changes no record", path.read_text() == before)
        check("no percentage or ETA is invented", "percent" not in json.dumps(js) and js.get("eta") in (None, "unknown"),
              str(js.get("eta")))

        e.pre(repo, "Read", {"file_path": str(repo / "check.py")})
        check("reading a file never moves a step", state(status(e, repo, "COR-900"), "1.1") == "PENDING")

        r1 = e.cli(repo, "step", "COR-900", "1.1", "start")
        r2 = e.cli(repo, "step", "COR-900", "1.3", "start")
        js = status(e, repo, "COR-900")
        check("explicit checkpoints make two steps RUNNING at once", r1.returncode == 0 and r2.returncode == 0
              and state(js, "1.1") == "RUNNING" and state(js, "1.3") == "RUNNING" and
              {"1.1", "1.3"} <= set(js.get("active", [])), r1.stderr + r2.stderr + str(js.get("active")))
        check("a phase with a running step is RUNNING", state(js, "1") == "RUNNING", state(js, "1"))
        bad = e.cli(repo, "step", "COR-900", "9.9", "start")
        check("negative: an unknown step id is refused", bad.returncode == 2, bad.stdout + bad.stderr)
        bad = e.cli(repo, "step", "COR-900", "1.1", "finish")
        check("negative: an unknown checkpoint action is refused", bad.returncode != 0, bad.stdout + bad.stderr)

        e.cli(repo, "step", "COR-900", "1.3", "block", "waiting for the network team")
        js = status(e, repo, "COR-900")
        s13 = next(s for p in js["steps"] for s in p["steps"] if s["id"] == "1.3")
        check("a blocked step is BLOCKED with its reason, and is not a task blocker", state(js, "1.3") == "BLOCKED"
              and "network team" in s13["why"] and js.get("blockers") == [], str(s13) + str(js.get("blockers")))

        e.cli(repo, "block", "COR-900", "flaky", "lint", "run")
        js = status(e, repo, "COR-900")
        check("a task blocker with no --on is Claude's: kind claude, owner action none",
              js.get("blockers") == [{"reason": "flaky lint run", "kind": "claude"}] and js.get("owner_action") == "none",
              str(js.get("blockers")) + js.get("owner_action", ""))
        e.cli(repo, "block", "COR-900", "vendor", "API", "down", "--on", "external")
        js = status(e, repo, "COR-900")
        check("--on external is waiting on others, not the owner", js["blockers"][-1]["kind"] == "external"
              and js.get("owner_action") == "none", str(js.get("blockers")) + js.get("owner_action", ""))
        e.cli(repo, "block", "COR-900", "choose", "the", "region", "--on", "owner")
        js = status(e, repo, "COR-900")
        check("--on owner is the owner's action", js["blockers"][-1]["kind"] == "owner"
              and js.get("owner_action", "").startswith("resolve the blocker: choose the region"),
              str(js.get("blockers")) + js.get("owner_action", ""))
        bad = e.cli(repo, "block", "COR-900", "x", "--on", "someone")
        check("negative: an unknown --on kind is refused", bad.returncode != 0, bad.stdout + bad.stderr)
        e.cli(repo, "block", "COR-900", "--clear")
        check("a cleared task lists no blockers", status(e, repo, "COR-900").get("blockers") == [],
              str(status(e, repo, "COR-900").get("blockers")))

        e.cli(repo, "step", "COR-900", "1.1", "done")
        js = status(e, repo, "COR-900")
        check("an agent-reported step is REPORTED COMPLETE, never VERIFIED", state(js, "1.1") == "REPORTED COMPLETE",
              state(js, "1.1"))
        check("2.1 becomes ready once 1.1 is reported complete", "2.1" in js.get("ready", []), str(js.get("ready")))

        (plan / "tasks.md").write_text(TASKS.replace("- [ ] 1.2", "- [x] 1.2"))
        check("a ticked step whose linked check has not run is REPORTED COMPLETE",
              state(status(e, repo, "COR-900"), "1.2") == "REPORTED COMPLETE")
        e.ran(repo, CHECK)
        js = status(e, repo, "COR-900")
        check("a ticked step whose linked check passed at the current code is VERIFIED", state(js, "1.2") == "VERIFIED",
              state(js, "1.2"))
        (repo / "infra").mkdir(exist_ok=True)
        (repo / "infra" / "vm.json").write_text('{"size": 2}\n')
        js = status(e, repo, "COR-900")
        check("rework moves the step back to STALE", state(js, "1.2") == "STALE", state(js, "1.2"))
        e.ran(repo, CHECK, ok=False)
        check("a failed linked check makes the step FAILED", state(status(e, repo, "COR-900"), "1.2") == "FAILED")
        js = status(e, repo, "COR-900")
        check("counts are completed and remaining steps", isinstance(js.get("counts"), dict)
              and js["counts"].get("total") == 5, str(js.get("counts")))
        check("timing fields are present", js.get("elapsed_s") is not None and js.get("updated"), str(js)[:200])
        check("usage is null (UNKNOWN) when nothing measured it", "usage" in js and js["usage"] in (None, {}),
              str(js.get("usage")))
        check("the projection carries the session identity", isinstance(js.get("sessions"), list))
    finish()


def test_terminal_fallback_and_mod() -> None:
    print("C4: terminal step tree; read-only Mod packaging")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        tracked_task(e, repo, "COR-901")
        e.cli(repo, "step", "COR-901", "1.1", "start")
        out = e.cli(repo, "status", "COR-901").stdout
        check("`status KEY` prints the step tree", "1.1" in out and "RUNNING" in out and "2.2" in out
              and "WAITING" in out, out)
        unlinked = e.cli(repo, "status", "--json", "--session", "s-other")
        check("`status --json --session` shows no task for a session not linked to one, even with one open here",
              unlinked.returncode == 1 and "COR-901" not in unlinked.stdout, unlinked.stdout + unlinked.stderr)
        e.hook({"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": "s-other",
                "prompt": "continue COR-901"})
        linked = e.cli(repo, "status", "--json", "--session", "s-other")
        check("after `continue COR-901` the same session shows COR-901",
              linked.returncode == 0 and json.loads(linked.stdout or "{}").get("key") == "COR-901",
              linked.stdout + linked.stderr)
        folder = e.cli(repo, "status", "--json")
        check("without --session, `status --json` still shows this worktree's one open task",
              folder.returncode == 0 and json.loads(folder.stdout or "{}").get("key") == "COR-901",
              folder.stdout + folder.stderr)
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())
        mods = hooks.get("modules", [])
        check("hooks.json registers the Groundwork Mod module", any(m.endswith("groundwork_mod.tsx") for m in mods),
              str(mods))
        src = (ROOT / "hooks" / "groundwork_mod.tsx").read_text() if (ROOT / "hooks" / "groundwork_mod.tsx").is_file() else ""
        check("the Mod reads the status projection only", "'status'" in src and "'--json'" in src, "")
        for forbidden in ("'approve'", "'waive'", "'complete'", "'check'", "$.fs.write", "$.model", "$.prompt.submit",
                          "$.agent.spawn"):
            check(f"the Mod never calls {forbidden}", forbidden not in src)
        check("the Mod never runs a command inside ui.render", "process.run" not in
              src.split("on('ui.render'")[-1] if "on('ui.render'" in src else False)
        check("the Mod registers /gw-status and opens the pane at session start", "'gw-status'" in src
              and "session.start" in src and "$.ui.open" in src)
        check("the Mod shows a stale indicator and the last successful refresh", "stale" in src.lower()
              and "lastOk" in src)
    finish()


TESTS = (test_projection_and_states, test_terminal_fallback_and_mod)

if __name__ == "__main__":
    started = time.time()
    for test in TESTS:
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed ({time.time() - started:.0f}s)")
    sys.exit(1 if FAIL else 0)
