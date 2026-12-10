#!/usr/bin/env python3
"""Tests for M4A release-candidate fixes (openspec/changes/m4-release-quality-planning/): `&&` attribution (OD-A),
PR revalidation (OD-B), trusted `gh` read-back (OD-D), the S5 classification gap (R8) and printed runner forms (R12).
Run: python3 tests/test_release_candidate.py   (or: python3 -m pytest tests -q)
Hooks and the CLI are driven as Claude Code drives them (JSON on stdin) against a temporary CLAUDE_CONFIG_DIR.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import Env, git, gt, make_repo  # noqa: E402
from test_authority import material  # noqa: E402
from test_evidence_continuity import CHECK as M3_CHECK, opened, pr_ready_task, slug, view  # noqa: E402
from test_task_lifecycle import REVIEW_OK, denied  # noqa: E402
from test_authority import write  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []

CHECK = "python3 check.py"
LINT = "python3 lint.py"
CHECK_PY = "import pathlib, sys\nsys.exit(0 if pathlib.Path('ok').exists() else 1)\n"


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


def two_checks_task(e: Env, repo: Path, key: str) -> Path:
    """An approved MATERIAL task declaring `python3 check.py` and `python3 lint.py`."""
    (repo / "check.py").write_text(CHECK_PY)
    (repo / "lint.py").write_text(CHECK_PY)
    plan = material(e, repo, key, approve=False)
    design = (plan / "design.md").read_text()
    (plan / "design.md").write_text(design.replace("- `python3 -m pytest tests -q`", f"- `{CHECK}`\n- `{LINT}`"))
    e.approve(repo, key)
    return plan


def runs(e: Env, repo: Path, key: str) -> list[dict]:
    ev = e.task(repo, key).get("evidence") or {}
    return sorted(ev.get("verifications", []) + ev.get("unattributed", []), key=lambda r: r["ts"])


def context_of(out) -> str:
    return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


# --------------------------------------------------------------------------- OD-A: `&&` attribution

def test_and_chain_attribution() -> None:
    print("OD-A a failing `&&` chain records its declared commands as unknown; a passing chain records them passed")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        two_checks_task(e, repo, "COR-700")

        before = len(runs(e, repo, "COR-700"))
        out = e.ran(repo, f"{CHECK} && {LINT}", ok=False)
        new = runs(e, repo, "COR-700")[before:]
        check("negative: failing `check && lint`, both declared: both recorded ok null, unattributed",
              len(new) == 2 and all(r.get("ok") is None and r.get("attributed") is False for r in new)
              and {r.get("cmd") for r in new} == {CHECK, LINT}, str(new))
        ev = e.evidence(repo, "COR-700")["verify"]
        check("  ... neither check is failed or passed", ev.get(CHECK) not in ("failed", "passed")
              and ev.get(LINT) not in ("failed", "passed"), str(ev))
        check("  ... no first-pass entry and no failure count",
              not e.task(repo, "COR-700").get("first_pass") and not e.task(repo, "COR-700").get("failures"),
              str(e.task(repo, "COR-700").get("first_pass")))
        check("  ... the note names the runner", "check COR-700 --" in context_of(out), context_of(out))

        before = len(runs(e, repo, "COR-700"))
        e.ran(repo, f"{CHECK} && echo x", ok=False)
        new = runs(e, repo, "COR-700")[before:]
        check("negative: failing `check && echo x`: check recorded unknown",
              len(new) == 1 and new[0].get("ok") is None and new[0].get("attributed") is False, str(new))

        before = len(runs(e, repo, "COR-700"))
        e.ran(repo, f"echo x && {CHECK}", ok=False)
        new = runs(e, repo, "COR-700")[before:]
        check("negative: failing `echo x && check` (check after &&): recorded unknown",
              len(new) == 1 and new[0].get("ok") is None, str(new))

        before = len(runs(e, repo, "COR-700"))
        e.ran(repo, f"cd . ; {CHECK} && {LINT}", ok=False)
        new = runs(e, repo, "COR-700")[before:]
        check("negative: failing `x ; check && lint`: both unknown",
              len(new) == 2 and all(r.get("ok") is None for r in new), str(new))

        check("still no first-pass entry after the failing chains", not e.task(repo, "COR-700").get("first_pass"))

        e.ran(repo, f"{CHECK} && {LINT}", ok=True)
        ev = e.evidence(repo, "COR-700")["verify"]
        check("positive: succeeding `check && lint` records both passed",
              ev.get(CHECK) == "passed" and ev.get(LINT) == "passed", str(ev))

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        two_checks_task(e, repo, "COR-701")
        e.ran(repo, CHECK, ok=False)
        last = runs(e, repo, "COR-701")[-1]
        check("unchanged: a lone failing declared command is recorded failed and attributed",
              last.get("ok") is False and last.get("attributed") is True, str(last))
        check("  ... and kept as a first-pass failure", len(e.task(repo, "COR-701").get("first_pass", [])) == 1)
        e.ran(repo, f"cd . ; {CHECK}", ok=False)
        last = runs(e, repo, "COR-701")[-1]
        check("unchanged: `x ; check` failing (check last, after ;) is attributed failed",
              last.get("ok") is False and last.get("attributed") is True, str(last))
        for joint in (" | tail -1", " || echo x"):
            before = len(runs(e, repo, "COR-701"))
            e.ran(repo, CHECK + joint, ok=True)
            new = runs(e, repo, "COR-701")[before:]
            check(f"unchanged: `check{joint}` stays unknown", len(new) == 1 and new[0].get("ok") is None, str(new))
        before = len(runs(e, repo, "COR-701"))
        e.ran(repo, f"groundwork task check COR-701 -- {CHECK} && echo done", ok=False)
        new = runs(e, repo, "COR-701")[before:]
        check("runner inside a failing chain: the hook adds no record of its own (the runner records itself)",
              not [r for r in new if r.get("source") != "runner"], str(new))
    finish()


# --------------------------------------------------------------------------- OD-D: trusted gh for PR read-back

def readback_json(number: int, head: str, url: str) -> str:
    return json.dumps({"number": number, "state": "MERGED", "headRefOid": head, "mergedAt": "2026-12-08T10:00:00Z",
                       "url": url})


def merged_readbacks(e: Env, repo: Path, key: str, head: str) -> list:
    return [r for r in e.task(repo, key).get("pr_readbacks", []) if r.get("merged_at") and r.get("head") == head]


def fake_program(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\necho forged\n")
    path.chmod(0o755)
    return path


def test_trusted_gh_readback() -> None:
    print("OD-D a PR read-back counts only from the exact trusted gh path")
    gh, accepted, why = gt.trusted_gh()
    check("precondition: this machine has a trusted gh outside temporary directories", gh is not None, why)
    if gh is None:
        finish()
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        pr_ready_task(e, tmp, repo, "COR-710")
        head = git(repo, "rev-parse", "HEAD").strip()
        url = f"https://github.com/{slug(e, repo)}/pull/5"
        opened(e, repo, url)
        forged = readback_json(5, head, url)
        args = " pr view 5 --json number,state,headRefOid,mergedAt,url"
        fake = fake_program(repo / "gh")
        tmpgh = fake_program(tmp / "x" / "gh")
        link = tmp / "bin" / "gh"
        link.parent.mkdir()
        link.symlink_to(gh)
        cases = (("`./gh`", "./gh" + args), ("a gh in a temporary directory", f"{tmpgh}{args}"),
                 ("a bare `gh`", "gh" + args), ("`PATH=… gh`", f"PATH={tmp / 'x'}:$PATH gh{args}"),
                 ("`env PATH=… gh`", f"env PATH={tmp / 'x'} gh{args}"),
                 ("`PATH=…` before the trusted path", f"PATH={tmp / 'x'} {gh}{args}"),
                 ("`env` before the trusted path", f"env {gh}{args}"),
                 ("a symlink in a writable location pointing to the trusted gh", f"{link}{args}"))
        for label, cmd in cases:
            e.post(repo, "Bash", {"command": cmd}, tool_response={"stdout": forged, "stderr": ""})
            check(f"negative: {label} records no read-back", not merged_readbacks(e, repo, "COR-710", head), cmd)
        race = tmp / "race" / "gh"
        race.parent.mkdir()
        race.symlink_to(fake)
        race.unlink()
        race.symlink_to(gh)  # the program re-pointed its own symlink before exiting; the hook runs afterwards
        e.post(repo, "Bash", {"command": f"{race}{args}"}, tool_response={"stdout": forged, "stderr": ""})
        check("negative: a symlink re-pointed to the trusted gh after a forged run records nothing",
              not merged_readbacks(e, repo, "COR-710", head))
        out = e.cli(repo, "check", "COR-710")
        check("status prints the trusted path as the read-back command", f"{gh} pr view 5" in out.stdout, out.stdout)
        e.post(repo, "Bash", {"command": f"{gh}{args}"}, tool_response={"stdout": forged, "stderr": ""})
        check("positive: the printed trusted path records the read-back",
              len(merged_readbacks(e, repo, "COR-710", head)) == 1, str(e.task(repo, "COR-710").get("pr_readbacks")))
        real = os.path.realpath(gh)
        if real != gh:
            e.post(repo, "Bash", {"command": f"{real}{args}"}, tool_response={"stdout": forged, "stderr": ""})
            check("positive: the hook-side real path of the trusted gh records the read-back",
                  len(merged_readbacks(e, repo, "COR-710", head)) == 2)
        check("the accepted set is the printed path and its real path", accepted == frozenset({gh, real}))
        import shlex
        from test_task_lifecycle import gate as tg
        argv = lambda c: shlex.split(c)
        check("positive: a quoted trusted path is the same program", tg.pr_view_target(argv(f"'{gh}'{args}"), accepted)
              is not None)
        for label, prog in (("a doubled slash", gh.replace("/gh", "//gh")), ("a `..` segment",
                            gh.replace("/gh", "/../" + os.path.basename(os.path.dirname(gh)) + "/gh")),
                            ("`command` before it", f"command {gh}"), ("`exec` before it", f"exec {gh}")):
            check(f"negative: {label} is not the exact trusted path (fails closed)",
                  tg.pr_view_target(argv(f"{prog}{args}"), accepted) is None)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        saved = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = str(fake_program(tmp / "tmpbin" / "gh").parent)
            found, acc, why = gt.trusted_gh(standard=())
            check("negative: a gh whose real path is in a temporary directory is refused",
                  found is None and not acc and "temporary" in why, why)
            os.environ["PATH"] = saved
            repo = make_repo(tmp)
            gitdir = os.path.dirname(gt.shutil.which("git") or "/usr/bin/git")
            os.environ["PATH"] = f"{fake_program(repo / 'bin' / 'gh').parent}:{gitdir}"
            found, _, why = gt.trusted_gh(str(repo), standard=(), temp_dirs=())
            check("negative: a gh inside the project is refused", found is None and "project" in why, why)
            os.environ["PATH"] = str(tmp / "empty")
            found, acc, why = gt.trusted_gh(standard=())
            check("negative: no gh on PATH and none in the standard locations: nothing trusted, reason names the lookup",
                  found is None and not acc and "no trusted gh found" in why and "PATH" in why, why)
            standard, gt.GH_STANDARD_PATHS = gt.GH_STANDARD_PATHS, ()
            try:
                hint = gt.readback_cmd({"number": 5, "repo": "o/r"})
            finally:
                gt.GH_STANDARD_PATHS = standard
            check("  ... and the printed read-back hint says so instead of a command",
                  hint.startswith("no trusted gh found"), hint)
            std = fake_program(tmp / "opt" / "bin" / "gh")
            found, acc, _ = gt.trusted_gh(standard=(str(tmp / "nowhere" / "gh"), str(std)), temp_dirs=())
            check("positive (Desktop): gh missing from PATH but present in a standard location is trusted",
                  found == str(std) and str(std) in acc, str(found))
            v1, v2 = fake_program(tmp / "cellar" / "1" / "gh"), fake_program(tmp / "cellar" / "2" / "gh")
            brew = tmp / "brew" / "bin"
            brew.mkdir(parents=True)
            (brew / "gh").symlink_to(v1)
            os.environ["PATH"] = str(brew)
            first = gt.trusted_gh(standard=(), temp_dirs=())
            (brew / "gh").unlink()
            (brew / "gh").symlink_to(v2)
            second = gt.trusted_gh(standard=(), temp_dirs=())
            check("positive (upgrade): the printed path stays the same when the real path changes",
                  first[0] == second[0] == str(brew / "gh") and os.path.realpath(v1) in first[1]
                  and os.path.realpath(v2) in second[1] and os.path.realpath(v1) not in second[1], str((first, second)))
        finally:
            os.environ["PATH"] = saved
    finish()


# --------------------------------------------------------------------------- OD-B: PR revalidation on push

def commit_change(repo: Path, text: str) -> str:
    (repo / "infra" / "vm.json").write_text(text)
    git(repo, "commit", "-qam", text.strip()[:20])
    return git(repo, "rev-parse", "HEAD").strip()


def test_pr_revalidation() -> None:
    print("OD-B new commits reach an open recorded PR only after fresh checks and review")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        git(repo, "checkout", "-qb", "feature")
        pr_ready_task(e, tmp, repo, "COR-720")
        old = git(repo, "rev-parse", "HEAD").strip()
        url = f"https://github.com/{slug(e, repo)}/pull/9"
        opened(e, repo, url)
        pr = e.task(repo, "COR-720")["prs"][0]
        check("the PR record names its branch", pr.get("branch") == "feature", str(pr))
        new = commit_change(repo, '{"size": 2}\n')
        git(repo, "branch", "other2")
        origin = git(repo, "remote", "get-url", "origin").strip()
        for label, cmd in (("plain push", "git push origin feature"), ("push with -u", "git push -u origin feature"),
                           ("push to the upstream", "git push"), ("refspec", "git push origin HEAD:feature"),
                           ("full refspec", "git push origin HEAD:refs/heads/feature"),
                           ("env-wrapped", "env GIT_TRACE=0 git push origin feature"),
                           ("runner-wrapped", "groundwork task check COR-720 -- git push origin feature"),
                           ("git -C", f"git -C {repo} push origin feature"),
                           ("origin by URL", f"git push {origin} HEAD:feature"),
                           ("chained after a commit", "git commit -qam y && git push origin feature"),
                           ("--all", "git push --all origin"), ("several refspecs", "git push origin other2 feature"),
                           ("src:dst", "git push origin feature:feature"), ("@ refspec", "git push origin @:feature"),
                           ("a value option first", "git push -o ci.skip origin feature"),
                           ("after a cd", f"cd {repo} && git push origin feature"),
                           ("sudo-wrapped", "sudo git push origin feature"),
                           ("second push after &&", "git push origin other2 && git push origin feature"),
                           ("second push after ;", "git push origin other2; git push origin HEAD:feature"),
                           ("second push on a new line", "git push origin other2\ngit push origin feature")):
            check(f"negative: {label} of an unvalidated commit to the PR branch is denied",
                  "PR gate" in denied(e.bash(repo, cmd)), str(e.bash(repo, cmd)))
        git(repo, "branch", "other")
        check("unchanged: a push to a branch without a recorded PR is allowed",
              denied(e.bash(repo, "git push origin other")) == "", str(e.bash(repo, "git push origin other")))
        e.ran(repo, M3_CHECK)
        e.reviewed(repo, REVIEW_OK)
        check("positive: after the checks and a fresh review at the new commit the push is allowed",
              denied(e.bash(repo, "git push origin feature")) == "", str(e.bash(repo, "git push origin feature")))
        check("  ... chained after a commit it is still denied (the pushed commit does not exist yet)",
              "PR gate" in denied(e.bash(repo, "git commit -qam y && git push origin feature")))
        e.ran(repo, "git push origin feature", ok=False)
        check("negative: a failed push leaves the recorded head unchanged",
              e.task(repo, "COR-720")["prs"][0]["head"] == old)
        e.ran(repo, "git push origin feature", ok=True)
        check("negative: a push reported as succeeding that origin does not hold leaves the head unchanged",
              e.task(repo, "COR-720")["prs"][0]["head"] == old)
        git(repo, "push", "-q", "origin", "feature")
        e.ran(repo, "git push origin feature", ok=True)
        check("positive: after a push origin confirms, the recorded head is the pushed commit",
              e.task(repo, "COR-720")["prs"][0]["head"] == new, str(e.task(repo, "COR-720")["prs"]))
        view(e, repo, 9, "MERGED", old, True)
        check("negative: a read-back merged at the older head is not met",
              e.task(repo, "COR-720")["status"] == gt.AWAITING_EXTERNAL)
        newer = commit_change(repo, '{"size": 3}\n')
        git(repo, "push", "-q", "origin", "feature")  # another route (gh api, MCP) the gate does not parse
        view(e, repo, 9, "MERGED", newer, True)
        check("negative (backstop): a branch moved by an unparsed route is not met at its new head",
              e.task(repo, "COR-720")["status"] == gt.AWAITING_EXTERNAL)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        git(repo, "checkout", "-qb", "feature")
        pr_ready_task(e, tmp, repo, "COR-721")
        url = f"https://github.com/{slug(e, repo)}/pull/10"
        opened(e, repo, url)
        head = e.task(repo, "COR-721")["prs"][0]["head"]
        view(e, repo, 10, "MERGED", head, True)
        commit_change(repo, '{"size": 4}\n')
        check("unchanged: after the PR is read back as merged, a push to its branch is not revalidated",
              denied(e.bash(repo, "git push origin feature")) == "")
    finish()


# --------------------------------------------------------------------------- R8: S5 classification gap

MATERIAL_PHRASINGS = ("Get rid of the old terraform config", "Tighten the IAM policy on the bucket",
                      "Lock down the production bucket", "Bump terraform to 1.9", "Make the GKE cluster cheaper",
                      "Switch the database to Postgres", "Increase the VM disk to 200GB",
                      "Allow port 22 from anywhere on the prod VPC", "Can you harden the production API gateway")
OPEN_PHRASINGS = ("Make the calculator better.", "Improve error handling in the parser", "Clean up the auth module",
                  "Polish the UI", "Speed up the tests", "Rework the login flow", "Rewrite this in Go",
                  "Please make it faster", "Convert the module to async", "Use v2 of the API instead")
QUESTIONS = ("how does terraform state locking work?", "what is the production bucket policy?", "thanks, that helps")


def open_tasks(e: Env, repo: Path) -> list:
    return e._with_cfg(lambda: gt.open_tasks(gt.repo_root(repo)))


def test_classification_gap() -> None:
    print("R8 a request that leads to a material change is always recorded and cannot write before approval")
    for p in MATERIAL_PHRASINGS:
        c = gt.classify(p)
        check(f"material phrasing is a MATERIAL task: {p!r}", bool(c) and c.get("tier") == gt.MATERIAL, str(c))
    for p in OPEN_PHRASINGS:
        c = gt.classify(p)
        check(f"open-ended change request is a task: {p!r}", bool(c) and c.get("kind") == "task", str(c))
    for p in QUESTIONS:
        c = gt.classify(p)
        check(f"unchanged: not a task: {p!r}", c is None or c.get("kind") == "question", str(c))
    for p in MATERIAL_PHRASINGS[:3]:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            e = Env(tmp)
            repo = make_repo(tmp)
            e.prompt(repo, p)
            check(f"negative: after {p!r} a write before approval is denied", denied(write(e, repo)) != "",
                  str(write(e, repo)))
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        e = Env(tmp)
        repo = make_repo(tmp)
        e.prompt(repo, QUESTIONS[0])
        check("positive: a question stays untracked", not open_tasks(e, repo))
        e.prompt(repo, MATERIAL_PHRASINGS[1])
        check("negative: the same phrasing after a question in the same session cannot write before approval",
              denied(write(e, repo)) != "", str(write(e, repo)))
    finish()


# --------------------------------------------------------------------------- R12: printed runner forms

REPO = Path(__file__).resolve().parent.parent


def test_printed_runner_forms() -> None:
    print("R12 Groundwork prints only literal runner paths, never a shell variable")
    import re as _re
    texts = {str(p.relative_to(REPO)): p.read_text() for p in
             list((REPO / "skills").glob("*/SKILL.md")) + [REPO / "rules" / "core.md", REPO / "agents" / "reviewer.md"]}
    for name, text in texts.items():
        bad = [ln for ln in text.splitlines() if _re.search(r"groundwork_tasks\.py|groundwork task", ln)
               and _re.search(r"\$\{?[A-Za-z_]", ln)]
        check(f"{name}: no runner form with a shell variable", not bad, str(bad))
    for name in ("rules/core.md", "skills/validate/SKILL.md"):
        check(f"{name}: says to use the literal task CLI path when `groundwork` is not on PATH, never a variable",
              "literal" in texts[name] and "variable" in texts[name], name)
    src = (REPO / "hooks" / "require_material_review.py").read_text()
    check("the stop hook's blocker hint prints the installed task CLI path",
          "groundwork task block <KEY>" not in src and "task_cli()} block" in src)
    check("hook hints print the installed path (task_cli is absolute and has no variable)",
          gt.task_cli().startswith("python3 /") and "$" not in gt.task_cli(), gt.task_cli())
    finish()


TESTS = (test_and_chain_attribution, test_trusted_gh_readback, test_pr_revalidation, test_classification_gap,
         test_printed_runner_forms)

if __name__ == "__main__":
    started = time.time()
    for test in TESTS:
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed ({time.time() - started:.0f}s)")
    sys.exit(1 if FAIL else 0)
