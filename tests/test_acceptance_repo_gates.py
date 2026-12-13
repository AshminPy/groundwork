#!/usr/bin/env python3
"""Tests for 3.0.0-rc.2 (openspec/changes/gw-2-groundwork-3-0-0-rc/): acceptance tests as part of the task's Outcome,
the repository-scoped PR, push and state gate, the untracked-only refusal, the completion gate with owner-only
waivers, and the acceptance report.
Run: python3 tests/test_acceptance_repo_gates.py   (or: python3 -m pytest tests -q)
Hooks and the CLI are driven as Claude Code drives them (JSON on stdin) against a temporary CLAUDE_CONFIG_DIR.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import REVIEW_OK, Env, asked, denied, git, gt, make_repo  # noqa: E402
from test_authority import add_origin, material, write  # noqa: E402
from test_evidence_continuity import CHECK, CHECK_PY, opened, slug, view  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []
TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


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


def probe(repo: Path, marker: Path, extra: str = "") -> None:
    """rt.py: a runtime probe that prints `state: ready` while `marker` (outside the repository) exists."""
    (repo / "rt.py").write_text(f"import pathlib\nprint('state: ' + ('ready' if pathlib.Path({str(marker)!r}).exists() "
                                f"else 'down') + {extra!r})\n")


def ready_task(e: Env, tmp: Path, repo: Path, key: str, acceptance: str | None = None, outcome: str = "",
               verify_extra: str = "", marker: Path | None = None, origin: bool = True, probe_extra: str = "") -> Path:
    """An approved MATERIAL task: boxes ticked, committed, `python3 check.py` passed and reviewed at the current
    code. `acceptance` is the body of its `## Acceptance` section (None: no section)."""
    (repo / "check.py").write_text(CHECK_PY)
    (repo / "ok").write_text("")
    probe(repo, marker or tmp / f"{key}-ready", probe_extra)
    plan = material(e, repo, key, approve=False)
    design = (plan / "design.md").read_text().split("\n## Acceptance")[0].replace("python3 -m pytest tests -q", CHECK)
    design = design.rstrip("\n") + "\n" + verify_extra
    if acceptance is not None:
        design += f"\n## Acceptance\n\n{acceptance}\n"
    if outcome:
        design += f"\n## Outcome\n\n{outcome}\n"
    (plan / "design.md").write_text(design)
    e.approve(repo, key)
    write(e, repo)
    (repo / "infra").mkdir(exist_ok=True)
    (repo / "infra" / "vm.json").write_text("{}\n")
    (plan / "tasks.md").write_text((plan / "tasks.md").read_text().replace("- [ ]", "- [x]"))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "vm")
    if origin:
        add_origin(tmp, repo)
    e.ran(repo, CHECK)
    e.reviewed(repo, REVIEW_OK)
    return plan


def plan_of(e: Env, repo: Path, key: str) -> dict:
    return e._with_cfg(lambda: gt.read_plan(gt.repo_root(repo), gt.load_task(gt.repo_root(repo), key)))


def states(e: Env, repo: Path, key: str) -> dict:
    """Acceptance item id -> state ('' for every item when this build has no acceptance tests)."""
    fn = getattr(gt, "acceptance_state", None)
    if fn is None:
        return {}
    rows = e._with_cfg(lambda: fn(gt.repo_root(repo), gt.load_task(gt.repo_root(repo), key)))
    return {r["id"]: r["state"] for r in rows}


def why(e: Env, repo: Path, key: str, item: str) -> str:
    fn = getattr(gt, "acceptance_state", None)
    if fn is None:
        return ""
    rows = e._with_cfg(lambda: fn(gt.repo_root(repo), gt.load_task(gt.repo_root(repo), key)))
    return next((r.get("why", "") for r in rows if r["id"] == item), "")


def problems_at(e: Env, repo: Path, key: str, fp: str | None = None) -> list[str]:
    return e._with_cfg(lambda: gt.checks_problems(gt.repo_root(repo), gt.load_task(gt.repo_root(repo), key), fp=fp))


def claude_cli(e: Env, repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(Path(gt.__file__)), *args], cwd=repo, capture_output=True, text=True,
                          timeout=120, env={**e.env, "CLAUDECODE": "1"})


def commit_file(repo: Path, rel: str, text: str) -> str:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", f"change {rel}")
    return git(repo, "rev-parse", "HEAD").strip()


RUN_ITEM = "- A1 VM reports ready\n  - req: R1\n  - run: `python3 rt.py`\n  - expect: /state: ready/\n  - paths: infra/vm.json\n"


# --------------------------------------------------------------------------- Defect B: repo-scoped checks

def test_cross_repo_scoping() -> None:
    print("Defect B: a check tagged for another repository is scoped to it; identity is validated")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo_b = make_repo(tmp, "infra-b")
        (repo_b / "b_check.py").write_text("print('b ok')\n")
        git(repo_b, "add", "-A")
        git(repo_b, "commit", "-qm", "b")
        add_origin(tmp, repo_b)
        sb = slug(e, repo_b)
        repo_a = make_repo(tmp, "home-a")
        ready_task(e, tmp, repo_a, "COR-700", outcome=f"- pr: merged\n- pr: {sb}",
                   verify_extra=f"- `python3 b_check.py` (repo: {sb})\n", acceptance="- none: fixture")
        out = e.bash(repo_a, "gh pr create -t t -b b")
        check("occurrence 1: a check tagged for repo B does not block repo A's PR", denied(out) == "", denied(out))
        check("state change gives the PR gate's verdict: the task is past CHECKING",
              e.task(repo_a, "COR-700")["status"] != gt.CHECKING, e.task(repo_a, "COR-700")["status"])
        r = e.cli(repo_a, "check", "COR-700", "--", "python3", "b_check.py")
        a_runs = [v for v in e.task(repo_a, "COR-700")["evidence"]["verifications"] if "b_check" in v.get("cmd", "")]
        check("wrong repo: repo B's check run from repo A's checkout is refused and not recorded",
              r.returncode == 2 and not a_runs, r.stderr + str(a_runs))
        e.prompt(repo_b, "COR-700: deploy a GoldenGate VM in GCP with terraform")
        r = e.cli(repo_b, "check", "COR-700", "--", "python3", "b_check.py")
        b_runs = [v for v in e.task(repo_b, "COR-700")["evidence"]["verifications"] if "b_check" in v.get("cmd", "")]
        check("occurrence 1: repo B's check is recordable from repo B's checkout (same key, home plan)",
              r.returncode == 0 and b_runs and b_runs[-1]["ok"] is True, r.stdout + r.stderr + str(b_runs))
        left = problems_at(e, repo_b, "COR-700")
        check("filtering: repo B still needs its own review; its check is satisfied",
              any("review" in p for p in left) and not any("b_check" in p for p in left), str(left))
        check("repo A's checks are not repo B's", not any("check.py" in p and "b_check" not in p for p in left),
              str(left))

        # an undeclared repository in a tag is a plan error
        design = repo_a / "openspec" / "changes" / e.task(repo_a, "COR-700")["change"] / "design.md"
        old = design.read_text()
        design.write_text(old.replace(f"(repo: {sb})", "(repo: someone/unknown)"))
        probs = plan_of(e, repo_a, "COR-700")["problems"]
        check("wrong repo: a tag naming an undeclared repository is a plan error",
              any("someone/unknown" in p and "declared" in p for p in probs), str(probs))
        design.write_text(old)

        # the same key in an unrelated repository inherits nothing
        repo_c = make_repo(tmp, "unrelated-c")
        add_origin(tmp, repo_c)
        (repo_c / "check.py").write_text(CHECK_PY)
        e.prompt(repo_c, "COR-700: deploy a GoldenGate VM in GCP with terraform")
        r = e.cli(repo_c, "check", "COR-700", "--", "python3", "check.py")
        check("wrong repo: same key in a repo the home plan does not declare inherits no plan",
              r.returncode == 2 and not e.task(repo_c, "COR-700")["evidence"]["verifications"], r.stderr)

        # a declared repo with zero checks of its own is refused, never an empty passing set
        repo_a2 = make_repo(tmp, "home-a2")
        ready_task(e, tmp, repo_a2, "COR-701", outcome=f"- pr: merged\n- pr: {sb}", acceptance="- none: fixture")
        e.new_session()  # independent work starts in a fresh session (one task per session)
        e.prompt(repo_b, "COR-701: deploy a GoldenGate VM in GCP with terraform")
        left = problems_at(e, repo_b, "COR-701")
        check("filtering bypass: a declared repo with zero declared checks is refused",
              any(f"no verification declared for {sb}" in p for p in left), str(left))

        # push to an open PR gives the same scoped verdict
        head = git(repo_a, "rev-parse", "HEAD").strip()
        opened(e, repo_a, f"https://github.com/{slug(e, repo_a)}/pull/3")
        commit_file(repo_a, "README.md", "# changed\n")
        e.ran(repo_a, CHECK)
        e.reviewed(repo_a, REVIEW_OK)
        out = e.bash(repo_a, f"git push origin {gt.current_branch(str(repo_a))}")
        check("push gate: a push to the open PR is scoped like PR create (repo B's check does not block it)",
              denied(out) == "" and head, denied(out))
    finish()


def test_placeholder_items_and_runtime_pre() -> None:
    print("Defect B occurrences 2 and 3: per-item checks with each:, runtime pre items across commits")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        marker = tmp / "pre-ready"
        acc = ("- A1 Each certificate secret is present\n  - req: R1\n  - stage: pre\n  - each: id = alpha, beta\n"
               "  - run: `python3 rt.py <id>`\n  - expect: /state: ready/\n"
               "- A2 Runtime prerequisite ready\n  - req: R1\n  - stage: pre\n  - run: `python3 rt.py`\n  - expect: /state: ready/\n")
        ready_task(e, tmp, repo, "COR-710", acceptance=acc, marker=marker)
        plan = plan_of(e, repo, "COR-710")
        items = plan.get("acceptance") or []
        cmds = sorted(i.get("cmd", "") for i in items)
        check("occurrence 2: `<id>` with each: expands to literal items with no plan error",
              not plan["problems"] and "python3 rt.py alpha" in cmds and "python3 rt.py beta" in cmds,
              str(plan["problems"]) + str(cmds))
        design = repo / "openspec" / "changes" / e.task(repo, "COR-710")["change"] / "design.md"
        old = design.read_text()
        design.write_text(old.replace(f"- `{CHECK}`", f"- `{CHECK}`\n- `python3 rt.py <id>`"))
        probs = plan_of(e, repo, "COR-710")["problems"]
        check("occurrence 2: `<id>` under Verification is still refused, pointing to ## Acceptance",
              any("placeholder" in p and "## Acceptance" in p for p in probs), str(probs))
        design.write_text(old)
        design.write_text(old.replace("  - expect: /state: ready/\n- A2", "- A2"))
        probs = plan_of(e, repo, "COR-710")["problems"]
        check("a run: item without expect: is a plan error", any("expect" in p for p in probs), str(probs))
        design.write_text(old.replace("id = alpha, beta", "id = alpha, alpha"))
        probs = plan_of(e, repo, "COR-710")["problems"]
        check("a duplicate expanded command is a plan error", any("duplicate" in p for p in probs), str(probs))
        design.write_text(old.replace("  - each: id = alpha, beta\n", ""))
        probs = plan_of(e, repo, "COR-710")["problems"]
        check("an unexpanded placeholder in an acceptance item is a plan error",
              any("placeholder" in p for p in probs), str(probs))
        design.write_text(old)

        marker.write_text("")
        for cmd in ("python3 rt.py", "python3 rt.py alpha", "python3 rt.py beta"):
            r = e.cli(repo, "check", "COR-710", "--", *cmd.split())
            check(f"runner records `{cmd}` and passes its output through", r.returncode == 0
                  and "state: ready" in r.stdout, r.stdout + r.stderr)
        st = states(e, repo, "COR-710")
        check("occurrence 3: runtime pre items pass", st and all(v == "passed" for v in st.values()), str(st))
        commit_file(repo, "infra/vm.json", '{"size": 2}\n')
        st = states(e, repo, "COR-710")
        left = problems_at(e, repo, "COR-710")
        check("occurrence 3: after a commit the pre items stay passed", st and all(v == "passed" for v in st.values()),
              str(st))
        check("  ... while the code check goes stale", any(CHECK in p and "not re-run" in p for p in left)
              and not any("rt.py" in p for p in left), str(left))
    finish()


# --------------------------------------------------------------------------- Defect C: untracked-only difference

def test_untracked_only_refusal() -> None:
    print("Defect C: a tree that differs from the commit only by untracked paths gets a precise refusal")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        (repo / "docs").mkdir()
        (repo / "docs" / "notes.md").write_text("draft\n")
        ready_task(e, tmp, repo, "COR-720", acceptance="- none: fixture")
        git(repo, "rm", "-q", "--cached", "docs/notes.md")
        git(repo, "commit", "-qm", "untrack docs")
        git(repo, "push", "-q", "origin", "HEAD")
        e.ran(repo, CHECK)
        e.reviewed(repo, REVIEW_OK)
        reason = denied(e.bash(repo, "gh pr create -t t -b b"))
        check("the refusal names the untracked path", "docs/notes.md" in reason, reason)
        check("  ... and both remedies (commit it, or .git/info/exclude)", ".git/info/exclude" in reason
              and "commit" in reason.lower(), reason)
        exclude = Path(git(repo, "rev-parse", "--git-path", "info/exclude").strip())
        exclude = exclude if exclude.is_absolute() else repo / exclude
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(exclude.read_text() + "docs/\n" if exclude.is_file() else "docs/\n")
        fps = e._with_cfg(lambda: (gt.fingerprint(str(repo), {}), gt.commit_fingerprint(str(repo), "HEAD")))
        check("after .git/info/exclude the tree and commit fingerprints match", fps[0] == fps[1], str(fps))
        e.ran(repo, CHECK)
        e.reviewed(repo, REVIEW_OK)
        check("  ... and the PR passes after one re-run and review", denied(e.bash(repo, "gh pr create -t t -b b")) == "")
    finish()


# --------------------------------------------------------------------------- evidence invalidation

def test_evidence_invalidation() -> None:
    print("acceptance evidence goes stale only on relevant changes")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        marker = tmp / "inv-ready"
        ready_task(e, tmp, repo, "COR-730", acceptance=RUN_ITEM, outcome="- pr: merged", marker=marker)
        root = str(repo)
        head = git(repo, "rev-parse", "HEAD").strip()
        sl = slug(e, repo)
        opened(e, repo, f"https://github.com/{sl}/pull/13")
        view(e, repo, 13, "MERGED", head, True)
        marker.write_text("")
        r = e.cli(repo, "check", "COR-730", "--", "python3", "rt.py")
        check("post item passes after the merge read-back", states(e, repo, "COR-730").get("A1") == "passed",
              r.stdout + r.stderr + str(states(e, repo, "COR-730")))
        branch = gt.current_branch(root)

        def merged(h: str, n: int = 13) -> None:
            e._with_cfg(lambda: gt.update_pr_head(gt.repo_root(repo), "COR-730", sl, n, h, branch))
            view(e, repo, n, "MERGED", h, True)
        merged(commit_file(repo, "notes.txt", "unrelated\n"))
        check("a merged unrelated change keeps the result valid", states(e, repo, "COR-730").get("A1") == "passed",
              str(states(e, repo, "COR-730")))
        merged(commit_file(repo, "infra/vm.json", '{"size": 3}\n'))
        check("a merged change touching paths: makes it stale", states(e, repo, "COR-730").get("A1") == "stale",
              str(states(e, repo, "COR-730")))
        e.cli(repo, "check", "COR-730", "--", "python3", "rt.py")
        check("re-run: passed again", states(e, repo, "COR-730").get("A1") == "passed")
        design = repo / "openspec" / "changes" / e.task(repo, "COR-730")["change"] / "design.md"
        old = design.read_text()
        design.write_text(old.replace("VM reports ready", "VM reports ready and healthy"))
        check("editing the item text makes it stale", states(e, repo, "COR-730").get("A1") == "stale",
              str(states(e, repo, "COR-730")))
        design.write_text(old)
        check("  ... restoring the text restores it", states(e, repo, "COR-730").get("A1") == "passed")
        e.approve(repo, "COR-730")
        check("a re-approval makes it stale", states(e, repo, "COR-730").get("A1") == "stale",
              str(states(e, repo, "COR-730")))
    finish()


# --------------------------------------------------------------------------- completion gate, waivers, pending

def test_completion_gate() -> None:
    print("completion gate: every acceptance item passed, observed or owner-waived")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)

        def attempt(name: str, acceptance: str | None, before=None) -> tuple[subprocess.CompletedProcess, Path, str]:
            repo = make_repo(tmp, name)
            key = f"COR-{740 + attempt.n}"
            attempt.n += 1
            ready_task(e, tmp, repo, key, acceptance=acceptance, marker=tmp / f"{name}-ready")
            if before:
                before(repo, key)
            e.note(repo, key)
            return e.cli(repo, "complete", key), repo, key
        attempt.n = 0

        r, repo, key = attempt("missing", None)
        check("missing ## Acceptance section: refused", r.returncode != 0 and "## Acceptance" in r.stderr
              and e.task(repo, key)["status"] != gt.DONE, r.stdout + r.stderr)
        r, repo, key = attempt("failed", RUN_ITEM, lambda rp, k: e.cli(rp, "check", k, "--", "python3", "rt.py"))
        check("failed item (expect not matched): refused", r.returncode != 0 and "A1" in r.stderr
              and states(e, repo, key).get("A1") == "failed", r.stderr + str(states(e, repo, key)))
        r, repo, key = attempt("pending", "- A1 Fired on its own\n  - req: R1\n  - observe: scheduler log at 03:00\n"
                               "  - after: 2099-01-01T00:00Z\n")
        check("pending item (after: in the future): refused, waiting", r.returncode != 0
              and states(e, repo, key).get("A1") == "pending" and "2099" in why(e, repo, key, "A1"),
              r.stderr + str(states(e, repo, key)))

        def stale(rp: Path, k: str) -> None:
            (tmp / "stale-ready").write_text("")
            e.cli(rp, "check", k, "--", "python3", "rt.py")
            d = rp / "openspec" / "changes" / e.task(rp, k)["change"] / "design.md"
            d.write_text(d.read_text().replace("VM reports ready", "VM reports ready now"))
        r, repo, key = attempt("stale", RUN_ITEM, stale)
        check("stale item: refused", r.returncode != 0 and states(e, repo, key).get("A1") == "stale",
              r.stderr + str(states(e, repo, key)))

        waive_acc = RUN_ITEM + "- A2 Operator saw the alert\n  - req: R1\n  - observe: alert in the monitoring console\n"

        def agent_waives(rp: Path, k: str) -> None:
            w = claude_cli(e, rp, "waive", k, "A1", "agent says fine")
            check("waived-by-agent: `waive` inside Claude Code is refused", w.returncode == 2, w.stdout + w.stderr)
            o = e.cli(rp, "check", k, "--observe", "A2", "--evidence", "short")
            check("observe without a source reference is refused", o.returncode != 0, o.stdout + o.stderr)
            o = e.cli(rp, "check", k, "--observe", "A2", "--evidence",
                      "https://console.example/alerts/42 shows the alert firing at 03:00")
            check("observe with a source reference is recorded as observed", o.returncode == 0
                  and states(e, rp, k).get("A2") == "observed", o.stdout + o.stderr)
        r, repo, key = attempt("agentwaive", waive_acc, agent_waives)
        check("  ... and the task is not DONE", r.returncode != 0 and states(e, repo, key).get("A1") != "waived",
              r.stderr)
        w = e.cli(repo, "waive", key, "A1", "probe host retired; checked by hand in RM-1")
        check("owner waiver from the owner's terminal is recorded", w.returncode == 0
              and states(e, repo, key).get("A1") == "waived", w.stdout + w.stderr)
        rec = [v for v in e.task(repo, key)["evidence"]["verifications"] if v.get("result") == "waived"]
        check("  ... with reason, time and approval revision", rec and rec[-1].get("reason") and rec[-1].get("ts")
              and rec[-1].get("approval"), str(rec))
        e.note(repo, key)
        r = e.cli(repo, "complete", key)
        check("owner waiver + observed: complete is allowed", r.returncode == 0, r.stdout + r.stderr)
        check("  ... recorded as DONE with exceptions, not verified", e.task(repo, key).get("outcome") == "EXCEPTIONS"
              and "with exceptions" in r.stdout and "A1 waived by the owner: probe host retired" in r.stdout
              and "(verified" not in r.stdout, r.stdout + str(e.task(repo, key).get("outcome")))
        js = json.loads(e.cli(repo, "status", key, "--json").stdout or "{}")
        check("  ... and `status --json` reports the outcome EXCEPTIONS", js.get("outcome") == "EXCEPTIONS", str(js))

        r, repo, key = attempt("none", "- none: documentation only, no runtime behaviour")
        check("`none: <reason>`: complete is allowed", r.returncode == 0, r.stdout + r.stderr)
        check("  ... recorded as DONE (verified)", e.task(repo, key).get("outcome") == "VERIFIED"
              and "is DONE (verified" in r.stdout, r.stdout + str(e.task(repo, key).get("outcome")))
        repo = make_repo(tmp, "noneempty")
        ready_task(e, tmp, repo, "COR-760", acceptance="- none:", marker=tmp / "ne")
        probs = plan_of(e, repo, "COR-760")["problems"]
        check("`none:` with no reason is a plan error", any("none" in p and "reason" in p for p in probs), str(probs))

        # schema-4 approval: warned, not blocked
        repo = make_repo(tmp, "legacy")
        ready_task(e, tmp, repo, "COR-761", acceptance=None, marker=tmp / "lg")
        path = e._with_cfg(lambda: gt.task_file(gt.repo_root(repo), "COR-761"))
        rec = json.loads(path.read_text())
        for a in rec["approvals"]:
            a.pop("schema", None)
        path.write_text(json.dumps(rec))
        st = e.cli(repo, "status", "COR-761").stdout
        check("schema-4 approval: status warns that the acceptance gate is not active", "acceptance" in st.lower()
              and "re-approv" in st.lower(), st)
        e.note(repo, "COR-761")
        r = e.cli(repo, "complete", "COR-761")
        check("  ... and completion is not blocked by it", r.returncode == 0, r.stdout + r.stderr)
        check("  ... but is recorded as DONE without an acceptance gate, not verified",
              e.task(repo, "COR-761").get("outcome") == "UNGATED" and "without an acceptance gate" in r.stdout,
              r.stdout + str(e.task(repo, "COR-761").get("outcome")))
    finish()


def test_pending_events() -> None:
    print("pending: a post item before the merge is waiting, never failed")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        ready_task(e, tmp, repo, "COR-770", acceptance=RUN_ITEM, outcome="- pr: merged", marker=tmp / "pend")
        opened(e, repo, f"https://github.com/{slug(e, repo)}/pull/21")
        check("post item before the merge read-back: pending, waiting for merge",
              states(e, repo, "COR-770").get("A1") == "pending" and "merge" in why(e, repo, "COR-770", "A1"),
              str(states(e, repo, "COR-770")))
        e.cli(repo, "check", "COR-770", "--", "python3", "rt.py")
        t = e.task(repo, "COR-770")
        check("  ... a failing run before the merge is not a failure", states(e, repo, "COR-770").get("A1") == "pending"
              and t["status"] not in (gt.BLOCKED, gt.DONE), t["status"] + str(states(e, repo, "COR-770")))
    finish()


# --------------------------------------------------------------------------- runner and waiver bypasses

def test_runner_and_waiver_bypass() -> None:
    print("the runner and the waiver are not permission bypasses")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        acc = ("- A1 Pod replaced\n  - req: R1\n  - run: `kubectl delete pod x`\n  - expect: /deleted/\n"
               "- A2 Seen\n  - req: R1\n  - observe: dashboard\n")
        ready_task(e, tmp, repo, "COR-780", acceptance=acc, origin=False)
        out = e.bash(repo, "groundwork task check COR-780 -- kubectl delete pod x")
        check("a sensitive command declared in Acceptance still needs authorization through the runner",
              (asked(out) or denied(out)) != "", str(out))
        e.ran(repo, "kubectl delete pod x")
        ops = [o.get("cmd") for o in e.task(repo, "COR-780")["evidence"].get("operations", [])]
        check("a sensitive acceptance command is still recorded as an operation (verifications run again after it)",
              "kubectl delete pod x" in ops, str(ops))
        pwned = repo / "pwned"
        r = e.cli(repo, "check", "COR-780", "--observe", "A2", "--evidence", "https://x.example/1 seen", "--",
                  "touch", str(pwned))
        check("an --observe that smuggles a command runs nothing", r.returncode != 0 and not pwned.exists(),
              r.stdout + r.stderr)
        r = e.cli(repo, "check", "COR-780", "--observe", "A1", "--evidence", "https://x.example/1 it was deleted")
        check("--observe on a run: item is refused", r.returncode != 0 and states(e, repo, "COR-780").get("A1") != "observed",
              r.stdout + r.stderr)
        r = e.cli(repo, "check", "COR-780", "--", "touch", str(pwned))
        check("an undeclared command is refused", r.returncode == 2 and not pwned.exists())
        reason = denied(e.bash(repo, "groundwork task waive COR-780 A1 looks fine"))
        check("the gate denies `task waive` from a Claude session", "waive" in reason, reason)
    finish()


# --------------------------------------------------------------------------- reporting

def test_reporting() -> None:
    print("status, status --json and the redacted acceptance report")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        marker = tmp / "rep-ready"
        acc = ("- A1 Secret version present\n  - req: R1\n  - env: prj-test/europe-west3\n  - run: `python3 rt.py`\n"
               "  - expect: /state: ready/\n- A2 Scheduler fired\n  - req: R1\n  - observe: scheduler log\n"
               "- A3 Second run is a no-op\n  - req: R1\n  - observe: job log\n")
        ready_task(e, tmp, repo, "COR-790", acceptance=acc, marker=marker, probe_extra=f" token {TOKEN}")
        marker.write_text("")
        e.cli(repo, "check", "COR-790", "--", "python3", "rt.py")
        e.cli(repo, "waive", "COR-790", "A3", "covered by RM-7")
        led = e.ledger_dir(repo) / "COR-790.json"
        check("the matched line is stored redacted (no secret in the ledger)", TOKEN not in led.read_text()
              and "state: ready" in led.read_text(), led.read_text()[-400:])
        st = e.cli(repo, "status", "COR-790").stdout
        check("status shows the acceptance part", "accept 2/3" in st and "1 waived" in st and "1 left" in st, st)
        check("  ... and next names the first open item", "A2" in st.split("next:", 1)[-1].splitlines()[0], st)
        j = e.cli(repo, "status", "COR-790", "--json")
        try:
            block = json.loads(j.stdout).get("acceptance") or {}
        except ValueError:
            block = {}
        check("status --json has an acceptance block", block.get("total") == 3 and block.get("passed") == 1
              and block.get("waived") == 1 and len(block.get("items", [])) == 3, j.stdout + j.stderr)
        r = e.cli(repo, "acceptance-report", "COR-790")
        path = Path(r.stdout.strip().split()[-1]) if r.returncode == 0 and r.stdout.strip() else None
        text = path.read_text() if path and path.is_file() else ""
        check("the report is written under groundwork/reports with the task key and date",
              path is not None and path.parent == e.cfg / "groundwork" / "reports" and "COR-790-acceptance-" in path.name,
              r.stdout + r.stderr)
        for field in ("A1", "A2", "A3", "/state: ready/", "prj-test/europe-west3", "passed", "waived", "covered by RM-7",
                      "Outstanding", "Revision", "UTC"):
            check(f"  report contains {field}", field in text, text[:600])
        check("  report contains no secret value", TOKEN not in text)
        show = e.cli(repo, "show", "COR-790").stdout
        check("show has the acceptance table", "A1" in show and "A3" in show and "waived" in show, show)
    finish()


# --------------------------------------------------------------------------- schema 5 and rc.1 rollback

RC1_TAG = "v3.0.0-rc.1"


def test_schema5_rollback_to_rc1() -> None:
    print("schema 4 -> 5 migration keeps a backup; rc.1 read compatibility of a record marked schema 4 "
          "(the schema rule only; the rollback procedure is in docs/UPGRADE-ROLLBACK.md)")
    import io
    import tarfile
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        r = subprocess.run(["git", "-C", str(Path(gt.__file__).resolve().parent.parent), "archive", RC1_TAG, "hooks"],
                           capture_output=True)
        check(f"{RC1_TAG} is available for the rollback test", r.returncode == 0, r.stderr.decode(errors="replace"))
        if r.returncode != 0:
            finish()
            return
        tarfile.open(fileobj=io.BytesIO(r.stdout)).extractall(tmp / "rc1", filter="data")
        rc1 = tmp / "rc1" / "hooks" / "groundwork_tasks.py"
        e.prompt(repo, "COR-795: fix the typo in README")
        path = e._with_cfg(lambda: gt.task_file(gt.repo_root(repo), "COR-795"))
        rec = json.loads(path.read_text())
        check("new records are written as schema 5", rec["schema"] == 5 == gt.SCHEMA, str(rec["schema"]))
        rec["schema"] = 4
        path.write_text(json.dumps(rec))
        e.cli(repo, "block", "COR-795", "waiting")
        bak = path.with_name(path.stem + ".schema4.bak")
        check("the first save after migration keeps a schema-4 backup", bak.is_file()
              and json.loads(bak.read_text())["schema"] == 4)
        probe_src = ("import sys; sys.path.insert(0, sys.argv[1]); import groundwork_tasks as gt; "
                     "print('\\n'.join(gt.ledger_problems(gt.repo_root(sys.argv[2]))))")
        r = subprocess.run([sys.executable, "-c", probe_src, str(rc1.parent), str(repo)], capture_output=True,
                           text=True, timeout=60, env=e.env)
        check("the rc.1 build reports the schema-5 record as untrusted (why rollback marks it schema 4)",
              "schema 5 is not known" in r.stdout, r.stdout + r.stderr)
        rec5 = json.loads(path.read_text())
        path.write_text(json.dumps(dict(rec5, schema=4)))
        r = subprocess.run([sys.executable, str(rc1), "show", "COR-795"], cwd=repo, capture_output=True, text=True,
                           timeout=60, env=e.env)
        check("rc.1 read compatibility: after marking the record schema 4 the rc.1 build reads it", r.returncode == 0
              and "COR-795" in r.stdout, r.stdout + r.stderr)
        check("rc.1 read compatibility: marking the record schema 4 keeps every rc.2 field",
              {k: v for k, v in json.loads(path.read_text()).items() if k != "schema"}
              == {k: v for k, v in rec5.items() if k != "schema"})
        path.write_text(json.dumps(rec5))
    finish()


def test_rc2_reads_rc3_records() -> None:
    print("rc.2 reads what rc.3 writes: same schema, the added fields and folders are ignored")
    import io
    import tarfile
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        r = subprocess.run(["git", "-C", str(Path(gt.__file__).resolve().parent.parent), "archive", "v3.0.0-rc.2", "hooks"],
                           capture_output=True)
        check("v3.0.0-rc.2 is available for the rollback test", r.returncode == 0, r.stderr.decode(errors="replace"))
        if r.returncode != 0:
            finish()
            return
        tarfile.open(fileobj=io.BytesIO(r.stdout)).extractall(tmp / "rc2", filter="data")
        rc2 = tmp / "rc2" / "hooks" / "groundwork_tasks.py"
        ready_task(e, tmp, repo, "COR-796", marker=tmp / "rc2-ready")
        path = e._with_cfg(lambda: gt.task_file(gt.repo_root(repo), "COR-796"))
        before = path.read_bytes()
        rec = json.loads(before)
        check("the record holds rc.3 fields", "scopes" in json.dumps(rec) and "\"repos\"" in json.dumps(rec), str(sorted(rec)))
        for folder in ("_waiting", "_pending"):
            extra = e.cfg / "groundwork" / "tasks" / folder
            extra.mkdir(parents=True, exist_ok=True)
            (extra / "s1.json").write_text('{"ts": 1}')
        for cmd in (("show", "COR-796"), ("list", "--all")):
            r = subprocess.run([sys.executable, str(rc2), *cmd], cwd=repo, capture_output=True, text=True, timeout=60,
                               env=e.env)
            check(f"rc.2 `{cmd[0]}` reads the record", r.returncode == 0 and "COR-796" in r.stdout
                  and "not known" not in r.stdout + r.stderr, r.stdout + r.stderr)
        check("rc.2 reading changes nothing", path.read_bytes() == before)
    finish()



# --------------------------------------------------------------------------- linked requirement and prerequisites

def test_owner_session() -> None:
    print("acceptance items that need the owner: found in the plan, one session, after delivery")
    items = ("- A1 The prompt reads well\n  - req: R1\n  - by: owner\n  - observe: the owner reads it\n"
             "- A2 The delete runs\n  - req: R2\n  - by: owner\n  - observe: the owner approves it\n"
             "- A3 The probe answers\n  - req: R3\n  - stage: pre\n  - run: `python3 rt.py`\n  - expect: /state: ready/\n")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        marker = tmp / "up"
        marker.write_text("")
        ready_task(e, tmp, repo, "COR-690", acceptance=items, marker=marker, outcome="- pr: merged")
        plan = plan_of(e, repo, "COR-690")
        check("the plan is valid and names the owner's items", not plan["problems"]
              and [i["id"] for i in plan["acceptance"] if i.get("by") == "owner"] == ["A1", "A2"], str(plan["problems"]))
        gate = " ".join(problems_at(e, repo, "COR-690"))
        check("only the item Claude can prove stands before the pull request", "A3" in gate and "A1" not in gate
              and "A2" not in gate, gate)
        e.cli(repo, "check", "COR-690", "--", "python3", "rt.py")
        check("the pull request then waits for nothing of the owner's", problems_at(e, repo, "COR-690") == [],
              str(problems_at(e, repo, "COR-690")))
        shown = e.cli(repo, "show", "COR-690").stdout
        check("status lists them as one session", "one test session with the owner, after the merge: A1, A2" in shown, shown)
        data = json.loads(e.cli(repo, "status", "COR-690", "--json").stdout)
        check("the projection marks them", [i["by"] for i in data["acceptance"]["items"]] == ["owner", "owner", ""],
              str(data["acceptance"]["items"]))
        check("negative: they still stand between the task and DONE",
              e.cli(repo, "complete", "COR-690").returncode == 1 and e.task(repo, "COR-690")["status"] != gt.DONE)
        for n, (text, wanted) in enumerate((
                (items.replace("  - by: owner\n", "  - by: owner\n  - stage: pre\n", 1), "one session after the merge"),
                (items.replace("by: owner", "by: Claude", 1), "is not `owner`"))):
            other = make_repo(tmp, f"bad{n}")
            ready_task(e, tmp, other, f"COR-69{n + 1}", acceptance=text, marker=marker, origin=False)
            probs = " ".join(plan_of(e, other, f"COR-69{n + 1}")["problems"])
            check(f"negative: {wanted}", wanted in probs, probs)
    finish()


def test_owner_session_after_merge() -> None:
    print("after the merge the owner is asked once, for every open item")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        ready_task(e, tmp, repo, "COR-695", origin=False, acceptance=(
            "- A1 First\n  - req: R1\n  - by: owner\n  - observe: x\n- A2 Second\n  - req: R2\n  - by: owner\n  - observe: y\n"))

        def asks() -> str:
            return json.loads(e.cli(repo, "status", "COR-695", "--json").stdout)["owner_action"]
        e.cli(repo, "check", "COR-695")
        check("both items in one request", "test session" in asks() and "A1, A2" in asks(), asks())
        e.cli(repo, "check", "COR-695", "--observe", "A1", "--evidence", "the owner's screenshot, notes.md:3, reads well")
        check("a recorded item leaves the list", "A2" in asks() and "A1" not in asks(), asks())
        e.cli(repo, "check", "COR-695", "--observe", "A2", "--evidence", "the owner's screenshot, notes.md:4, ran")
        check("nothing is asked when all are recorded", "test session" not in asks(), asks())
        ordered = make_repo(tmp, "ordered")
        ready_task(e, tmp, ordered, "COR-696", origin=False, acceptance=(
            "- A1 First\n  - req: R1\n  - by: owner\n  - observe: press the red button\n"
            "- A2 Second\n  - req: R2\n  - by: owner\n  - needs: A1\n  - observe: y\n"
            "- A3 Third\n  - req: R3\n  - by: owner\n  - needs: A2\n  - observe: z\n"
            "- A4 Later\n  - req: R4\n  - by: owner\n  - needs: A1\n  - after: 2999-01-01\n  - observe: later\n"
            "- A5 After Claude's\n  - req: R5\n  - by: owner\n  - needs: A6\n  - observe: w\n"
            "- A6 Claude's\n  - req: R6\n  - observe: v\n"))
        e.cli(ordered, "check", "COR-696")
        got = json.loads(e.cli(ordered, "status", "COR-696", "--json").stdout)["owner_action"]
        check("items that wait only for each other are asked for together, others are not yet", "A1, A2, A3 " in got, got)
        shown = e.cli(ordered, "show", "COR-696").stdout
        check("show says what to do", "press the red button" in shown, shown)
    finish()


def test_req_and_needs() -> None:
    print("acceptance items carry a linked requirement; needs: orders items and invalidates early results")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        marker = tmp / "rn-ready"
        acc = ("- A1 Failure scenario seen: the job retries\n  - req: R1\n  - observe: job log after the forced failure\n"
               "- A2 Recovery: the job succeeds after the failure\n  - req: R2\n  - needs: A1\n"
               "  - run: `python3 rt.py`\n  - expect: /state: ready/\n")
        ready_task(e, tmp, repo, "COR-790", acceptance=acc, marker=marker)
        plan = plan_of(e, repo, "COR-790")
        check("a valid req:/needs: plan has no plan error", not plan["problems"], str(plan["problems"]))
        design = repo / "openspec" / "changes" / e.task(repo, "COR-790")["change"] / "design.md"
        old = design.read_text()
        for label, new, word in (
                ("missing req:", old.replace("  - req: R2\n", ""), "req:"),
                ("unknown needs: id", old.replace("needs: A1", "needs: A9"), "A9"),
                ("needs: itself", old.replace("needs: A1", "needs: A2"), "itself"),
                ("needs: cycle", old.replace("  - req: R1\n", "  - req: R1\n  - needs: A2\n"), "cycle")):
            design.write_text(new)
            probs = plan_of(e, repo, "COR-790")["problems"]
            check(f"negative: {label} is a plan error", any(word in p for p in probs), str(probs))
        design.write_text(old)

        marker.write_text("")
        r = e.cli(repo, "check", "COR-790", "--", "python3", "rt.py")
        check("the runner records A2 before its prerequisite", r.returncode == 0, r.stdout + r.stderr)
        st = states(e, repo, "COR-790")
        check("A2 waits for its prerequisite A1 (never passed early)", st.get("A2") == "pending"
              and "A1" in why(e, repo, "COR-790", "A2"), str(st) + why(e, repo, "COR-790", "A2"))
        o = e.cli(repo, "check", "COR-790", "--observe", "A1", "--evidence",
                  "`journalctl -u renew` shows the forced failure and one retry at 03:00")
        check("A1 is observed", o.returncode == 0, o.stdout + o.stderr)
        st = states(e, repo, "COR-790")
        check("A2's result recorded before A1 resolved is stale", st.get("A1") == "observed" and st.get("A2") == "stale"
              and "before" in why(e, repo, "COR-790", "A2"), str(st) + why(e, repo, "COR-790", "A2"))
        time.sleep(1.1)
        r = e.cli(repo, "check", "COR-790", "--", "python3", "rt.py")
        st = states(e, repo, "COR-790")
        check("re-running A2 after A1 passes it", st.get("A2") == "passed", str(st))
        js = json.loads(e.cli(repo, "status", "COR-790", "--json").stdout)
        reqs = {i["id"]: i.get("req") for i in js["acceptance"]["items"]}
        check("status --json carries each item's linked requirement", reqs == {"A1": "R1", "A2": "R2"}, str(reqs))
    finish()


TESTS = (test_cross_repo_scoping, test_placeholder_items_and_runtime_pre, test_untracked_only_refusal,
         test_evidence_invalidation, test_completion_gate, test_pending_events, test_runner_and_waiver_bypass,
         test_reporting, test_schema5_rollback_to_rc1, test_rc2_reads_rc3_records, test_owner_session,
         test_owner_session_after_merge, test_req_and_needs)

if __name__ == "__main__":
    started = time.time()
    for test in TESTS:
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed ({time.time() - started:.0f}s)")
    sys.exit(1 if FAIL else 0)
