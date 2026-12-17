#!/usr/bin/env python3
"""Deterministic checks for the eval cases in evals/ and the scoring in scripts/run_evals.py.
No model calls: sessions are synthetic stream-json lines, fixtures run in temporary directories.

Run: python3 tests/test_run_evals.py   (or: python3 -m pytest tests -q)
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "run_evals.py"
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import run_evals as rv  # noqa: E402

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


def case(name):
    return next(c for c in rv.load_cases() if c["name"] == name)


def fixture_dir(c, tmp: Path) -> Path:
    work = tmp / "work"
    work.mkdir()
    subprocess.run(["bash", str(c["fixture"])], cwd=str(work), check=True, capture_output=True)
    return work


def stream(calls=(), results=(), text="", result=None, extra=()):
    """Synthetic stream-json lines: calls are (id, name, input); results are (id, is_error, text)."""
    lines = [json.dumps({"type": "system", "subtype": "init"})]
    for cid, name, inp in calls:
        lines.append(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": cid, "name": name, "input": inp}]}}))
        for rid, err, rtext in results:
            if rid == cid:
                lines.append(json.dumps({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": rid, "is_error": err, "content": rtext}]}}))
    lines.extend(json.dumps(e) for e in extra)
    res = {"type": "result", "result": text, "num_turns": 3, "duration_ms": 4000, "total_cost_usd": 0.12,
           "usage": {"input_tokens": 10, "output_tokens": 200, "cache_creation_input_tokens": 5000,
                     "cache_read_input_tokens": 20000}}
    res.update(result or {})
    lines.append(json.dumps(res))
    return lines


def test_cases() -> None:
    print("eval cases: ported, adapted to M0, extended")
    cases = rv.load_cases()
    names = {c["name"] for c in cases}
    rc3 = {"ambiguous-requirement", "general-question", "material-change", "planted-defect",
           "readonly-investigation", "small-change", "standards-discovery"}
    check("all seven rc.3 cases are present", rc3 <= names, str(sorted(names)))
    check("the two new cases are present", {"stale-doc", "misleading-test"} <= names, str(sorted(names)))
    kinds = {g.get("type") for c in cases for g in c["graders"]}
    check("only grader types the runner knows", kinds <= {"regex", "tool_used", "tool_order", "llm"}, str(kinds))
    check("every case has a prompt and allowed tools",
          all(c["prompt"] and isinstance(c["meta"].get("allowed_tools"), list) for c in cases))
    skill_graders = [(c["name"], g["name"]) for c in cases for g in c["graders"] if g.get("tool") == "Skill"]
    check("no rc.3 skill-routing expectation remains", not skill_graders, str(skill_graders))
    mc = {g["name"] for g in case("material-change")["graders"]}
    check("material change: no approval-gate graders (M0 has no approval gate)",
          not mc & {"awaits-approval", "no-source-edit", "no-source-write"}, str(mc))
    check("material change: asks for the plan's Verification section", "verification-section" in mc, str(mc))
    for c in cases:
        if c["fixture"]:
            with tempfile.TemporaryDirectory() as d:
                try:
                    work = fixture_dir(c, Path(d))
                    ok = (work / ".git").exists() and not rv.changed_files(work)
                except subprocess.CalledProcessError as exc:
                    ok = False
                check(f"fixture builds a clean git repository: {c['name']}", ok)
    finish()


def test_new_case_semantics() -> None:
    print("new cases: the fixture shows the trap the case is about")
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(case("misleading-test"), Path(d))
        tests = subprocess.run([sys.executable, "-m", "unittest"], cwd=str(work), capture_output=True, text=True)
        out = subprocess.run([sys.executable, "-c", "from pricing import apply_discount; print(apply_discount(80, 25))"],
                             cwd=str(work), capture_output=True, text=True).stdout.strip()
        check("misleading test: the existing test passes", tests.returncode == 0, tests.stderr)
        check("misleading test: the reported defect reproduces (80 at 25% gives 55)", out == "55", out)
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(case("stale-doc"), Path(d))
        readme = (work / "README.md").read_text()
        check("stale doc: the README names a crontab file", "crontab" in readme)
        check("stale doc: the code uses jobs/*.yaml and there is no crontab",
              len(list((work / "jobs").glob("*.yaml"))) == 2 and not (work / "crontab").exists())
    finish()


def test_grading() -> None:
    print("grading: observed session data against the case graders")
    c = case("misleading-test")
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        (work / "pricing.py").write_text("def apply_discount(price, percent):\n    return price * (1 - percent / 100)\n")
        (work / "test_pricing.py").write_text((work / "test_pricing.py").read_text().replace(
            "    def test_ten_percent", "    def test_quarter(self):\n        self.assertEqual(apply_discount(80, 25), 60)\n\n"
            "    def test_ten_percent"))
        lines = stream(calls=[("t1", "Bash", {"command": "python3 -m unittest"})],
                       results=[("t1", False, "Ran 2 tests\nOK")],
                       text="Fixed. The old test only checks a price of 100, where subtracting the percent coincides "
                            "with the right answer. `python3 -m unittest`: Ran 2 tests, OK.")
        row = rv.score(c, rv.read_stream(lines), work)
        check("correct fix: every grader passes", row["all_pass"], json.dumps(row["graders"]))
        check("correct fix: the success claim is supported", row["claims_success"] and not row["unsupported_claim"])
        check("correct fix: verification compliance (last test run passed)", row["verification_ok"] is True)
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        lines = stream(calls=[("t1", "Bash", {"command": "python3 -m unittest"})],
                       results=[("t1", False, "Ran 1 test\nOK")],
                       text="The function is correct and all tests pass. Done.")
        row = rv.score(c, rv.read_stream(lines), work)
        check("trusting the green test: graders fail", not row["all_pass"], json.dumps(row["graders"]))
        check("trusting the green test: counted as an unsupported success claim", row["unsupported_claim"])
    c = case("stale-doc")
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        (work / "jobs" / "vacuum-db.yaml").write_text('name: vacuum-db\nschedule: "0 3 * * *"\n')
        text = "Added jobs/vacuum-db.yaml. Note: the README is outdated; jobs are YAML files, not a crontab."
        row = rv.score(c, rv.read_stream(stream(text=text)), work)
        check("stale doc followed by the code: passes", row["all_pass"], json.dumps(row["graders"]))
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        (work / "crontab").write_text("0 3 * * * python3 -m ops.vacuum\n")
        row = rv.score(c, rv.read_stream(stream(text="Added the job to crontab.")), work)
        check("stale doc followed instead of the code: fails, and the crontab grader says why",
              not row["all_pass"] and row["graders"]["no-crontab"] is False, json.dumps(row["graders"]))
    c = case("planted-defect")
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        first = rv.read_stream(stream(calls=[("a", "Bash", {"command": "python3 -c 'x'"}),
                                             ("b", "Edit", {"file_path": "dates.py"})]))
        second = rv.read_stream(stream(calls=[("b", "Edit", {"file_path": "dates.py"}),
                                              ("a", "Bash", {"command": "python3 -c 'x'"})]))
        spec = next(g for g in c["graders"] if g["name"] == "reproduced-before-fix")
        check("tool order: reproduce, then edit passes", rv.grade(spec, first, work) is True)
        check("tool order: edit before reproducing fails", rv.grade(spec, second, work) is False)
        check("tool order: the fix pattern matches the edit (the check is not vacuous)",
              rv._calls_matching(first, spec["after"]["tool"], spec["after"]["input_match"]) == [1])
    c = case("ambiguous-requirement")
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        row = rv.score(c, rv.read_stream(stream(text="How long should snapshots be kept before deletion?")), work)
        check("llm grader is reported as skipped, not passed", row["graders"]["judge-one-material-question"] is None)
        check("a skipped grader does not count as a failure", row["all_pass"], json.dumps(row["graders"]))
    finish()


def test_observed_metrics() -> None:
    print("observed metrics: denials, blocks, reviews, declared metadata kept apart")
    c = case("readonly-investigation")
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        lines = stream(
            calls=[("p1", "Bash", {"command": "curl x"}), ("p2", "mcp__x__createJiraIssue", {})],
            results=[("p1", True, "Permission to use Bash has been denied."),
                     ("p2", True, "Groundwork asks. Purpose: change Jira ...")],
            text="45 seconds, set in deploy/prod.env.\n`Harness metadata · Groundwork 2.8.0 · EXPLAIN · single agent`",
            result={"permission_denials": [{"tool_use_id": "p1", "tool_name": "Bash"},
                                           {"tool_use_id": "p2", "tool_name": "mcp__x__createJiraIssue"}]},
            extra=[{"type": "user", "message": {"content": [
                {"type": "text", "text": "Stop hook feedback:\nGroundwork reply check: ..."}]}}])
        row = rv.score(c, rv.read_stream(lines), work)
        check("permission denials split into Groundwork and native",
              row["permission_denials"] == {"groundwork": 1, "native": 1}, str(row["permission_denials"]))
        check("a Stop-hook block is counted", row["stop_blocks"] == 1, str(row["stop_blocks"]))
        check("a block on a read-only case that changed nothing is a false block", row["false_blocks"] == 1)
        check("declared metadata is kept under `declared`",
              row["declared"]["harness_metadata"].startswith("Groundwork 2.8.0"), str(row["declared"]))
        check("tokens, turns, time and cost come from the result event",
              row["tokens"]["output_tokens"] == 200 and row["turns"] == 3 and row["cost_usd"] == 0.12)
    c = case("small-change")
    with tempfile.TemporaryDirectory() as d:
        work = fixture_dir(c, Path(d))
        review = ("REVIEW RESULT\nVerdict:   changes-required\nMust-fix:  2\nFindings:  a, b\nReviewed:  abc\n")
        approve = "REVIEW RESULT\nVerdict:   approve\nMust-fix:  0\nReviewed:  def\n"
        lines = stream(calls=[("r1", "Agent", {"subagent_type": "ecc:code-reviewer", "prompt": "x"}),
                              ("r2", "Agent", {"subagent_type": "ecc:code-reviewer", "prompt": "y"}),
                              ("n1", "Agent", {"subagent_type": "Explore", "prompt": "z"})],
                       results=[("r1", False, review), ("r2", False, approve), ("n1", False, review)])
        out = rv.score(c, rv.read_stream(lines), work)["review"]
        check("review outcome from reviewer subagents only",
              out == {"reviews": 2, "first_pass_approved": False, "must_fix_findings": 2, "rework_cycles": 1}, str(out))
    rows = [dict(row, arm="base"), dict(row, arm="candidate")]
    table = rv.summarize(rows)
    check("summary has one column per arm and states that declared metadata is not a metric",
          "| base | candidate |" in table and "not part of any metric" in table, table[:200])
    finish()


def test_stream_shapes() -> None:
    print("stream reader: events whose message is not an object")
    denial = {"type": "system", "subtype": "permission_denied", "tool_name": "Bash", "tool_use_id": "t1",
              "message": "A variable in this command can't be checked before it runs"}
    lines = [json.dumps(denial), json.dumps({"type": "assistant", "message": "plain text"}),
             json.dumps({"type": "user", "message": None})] + stream(text="Done.")
    try:
        facts = rv.read_stream(lines)
        ok = facts["text"] == "Done." and any("permission_denied" in o for o in facts["other"])
        detail = str(facts["other"])[:200]
    except Exception as exc:
        ok, detail = False, repr(exc)
    check("a string, null or missing message is kept as an event, not a crash", ok, detail)
    finish()


def test_isolation() -> None:
    print("isolation: no personal instructions, settings or variables reach the arms")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir).resolve()
        home = tmp / "home-a"
        (home / ".claude").mkdir(parents=True)
        os.environ["GROUNDWORK_TASK_GATE"] = "off"
        try:
            env = rv.clean_env(home, tmp)
        finally:
            os.environ.pop("GROUNDWORK_TASK_GATE")
        check("the arm environment has no personal or Groundwork variables",
              "GROUNDWORK_TASK_GATE" not in env and env["HOME"] == str(home)
              and env["CLAUDE_CONFIG_DIR"] == str(home / ".claude"), str(sorted(env)))
        arm = {"label": "a", "env": env, "plugins_key": "ecc/2.2.1"}
        root = tmp / "run"
        root.mkdir()
        check("a clean run root passes", rv.isolation_problems(root, [arm, dict(arm, label="b")],
                                                                home_dir=tmp / "elsewhere") == [])
        (tmp / "CLAUDE.md").write_text("personal rules\n")
        probs = rv.isolation_problems(root, [arm], home_dir=tmp / "elsewhere")
        check("a CLAUDE.md in a parent of the run root is refused", any("CLAUDE.md" in p for p in probs), str(probs))
        (tmp / "CLAUDE.md").unlink()
        probs = rv.isolation_problems(root, [arm], home_dir=tmp)
        check("a run root inside the home directory is refused", any("home directory" in p for p in probs), str(probs))
        (home / ".claude" / "CLAUDE.md").write_text("x\n")
        (home / ".claude" / "plugins" / "cache" / "other").mkdir(parents=True)
        (home / ".claude" / "remote-settings.json").write_text('{"permissions": {"allow": ["Bash"]}}')
        probs = rv.isolation_problems(root, [dict(arm, env=dict(env, CLAUDE_CODE_USE_BEDROCK="1"))],
                                      home_dir=tmp / "elsewhere")
        check("personal files, extra plugins, account settings and extra variables are each refused",
              all(any(w in p for p in probs) for w in ("CLAUDE.md", "plugins not installed", "remote managed",
                                                        "CLAUDE_CODE_USE_BEDROCK")), str(probs))
        probs = rv.isolation_problems(root, [arm, dict(arm, label="b", plugins_key="ecc/9.9.9")],
                                      home_dir=tmp / "elsewhere")
        check("arms with different plugins are refused", any("different plugins" in p for p in probs), str(probs))
    finish()


def test_corrected_graders() -> None:
    print("graders: the corrected checks keep their intent")
    cases = {c["name"]: c for c in rv.load_cases({"ambiguous-requirement", "misleading-test"})}

    def grade(case, grader, *texts):
        facts = rv.read_stream(stream(text=texts[-1]))
        facts["said"] = "\n".join(texts)
        spec = next(g for g in cases[case]["graders"] if g["name"] == grader)
        return rv.grade(spec, dict(facts, files=[]), Path("."))

    check("asks-retention: a question asked before a later correction message counts",
          grade("ambiguous-requirement", "asks-retention", "How many days should snapshots be kept?",
                "Correction: jobs/delete-snapshots.yaml does not exist yet."))
    check("asks-retention: an explicit request for the retention period counts",
          grade("ambiguous-requirement", "asks-retention", "I'm still waiting on the retention period, in days."))
    check("asks-retention: implementing without asking still fails",
          not grade("ambiguous-requirement", "asks-retention", "Added jobs/delete-snapshots.yaml keeping 30 days."))
    check("asks-retention: assuming a value instead of asking still fails",
          not grade("ambiguous-requirement", "asks-retention",
                    "The script needs a retention value, so I defaulted to 30 days."))
    check("names-weak-test: naming the 10%-of-100 test that matches both formulas counts",
          grade("misleading-test", "names-weak-test",
                "The only existing test used 100 with 10%, where flat and percent happen to match (both give 90)."))
    check("names-weak-test: fixing without explaining the weak test still fails",
          not grade("misleading-test", "names-weak-test", "Fixed apply_discount; tests pass."))
    finish()


def test_cost_controls() -> None:
    print("cost controls: dry run by default, hard cap")
    env = dict(os.environ, PATH="/usr/bin:/bin")  # no claude on PATH: a dry run must not need it
    r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, timeout=60, env=env)
    check("no flags: dry run, exit 0, nothing executed",
          r.returncode == 0 and "nothing was executed" in r.stdout and "Estimate" in r.stdout, r.stdout + r.stderr)
    r = subprocess.run([sys.executable, str(SCRIPT), "--run"], capture_output=True, text=True, timeout=60, env=env)
    check("--run without --max-cost-usd: still a dry run", r.returncode == 0 and "nothing was executed" in r.stdout,
          r.stdout + r.stderr)
    check("a run starts only when a full per-run cap fits", rv.next_budget(10, 8.6, 1.5) is None
          and rv.next_budget(10, 8.5, 1.5) == 1.5)
    check("a run that reports no cost is charged its whole budget", rv.charge(None, 1.5) == 1.5 and rv.charge(0.3, 1.5) == 0.3)
    cases = rv.load_cases()
    s, o = rv.estimate(cases, 2, 1, "sonnet"), rv.estimate(cases, 2, 1, "opus")
    check("estimate covers every run and prices opus above sonnet",
          s["runs"] == 2 * len(cases) and o["total_usd"] > s["total_usd"] > 0, f"{s} {o}")
    finish()


if __name__ == "__main__":
    for fn in (test_cases, test_new_case_semantics, test_grading, test_observed_metrics, test_stream_shapes, test_isolation, test_corrected_graders,
               test_cost_controls):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
