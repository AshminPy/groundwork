#!/usr/bin/env python3
"""Unit tests for the task contract parser (hooks/groundwork_contract.py, openspec/changes/gw-2-8-core-layer/ §1).

Run: python3 tests/test_contract.py   (or: python3 -m pytest tests -q)
One test per validation rule: each starts from a valid contract and breaks exactly one element.
"""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "hooks"))
import groundwork_contract as gc  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []

VALID = """# Contract: COR-1 proxy host
Source: https://example.atlassian.net/browse/COR-1
Target: aws account sandbox, eu-west-1
Risk: low

## Requirements
- R1: "The proxy must only accept traffic from the office range" — ticket COR-1
- R2: “Use the existing VPC” — owner, chat 2026-12-01

## Open questions
- Q1: Which instance size? — ANSWER: t3.small, owner in chat

## Prior work
- module modules/proxy exists — `rg -n proxy modules/`

## Verified inputs
- I1: VPC vpc-0abc exists in eu-west-1 — EVIDENCE: `aws ec2 describe-vpcs --vpc-ids vpc-0abc`

## Plan
- S1 [R1]: add the ingress rule — CHECK: `terraform plan -no-color` — EXPECT: one rule with the office CIDR
- S2 [R2]: reference the VPC data source — CHECK: `terraform validate` — EXPECT: Success

## Approvals
- terraform apply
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


def broken(old: str, new: str) -> list[str]:
    assert old in VALID, old
    return gc.validate(VALID.replace(old, new, 1))


def has(problems: list[str], *words: str) -> bool:
    return any(all(w in p for w in words) for p in problems)


def test_valid_contract_and_template() -> None:
    print("contract: valid contract and template")
    check("a complete contract validates", gc.validate(VALID) == [], str(gc.validate(VALID)))
    tpl = gc.template("COR-9", "a title", "low", "groundwork task")
    problems = gc.validate(tpl)
    check("the untouched template does not validate", len(problems) >= 5, str(problems))
    check("the template names its placeholders as unfilled", has(problems, "placeholder"), str(problems))
    check("an empty file is named", gc.validate("") == ["the contract file is empty"])
    check("plan steps are read with their checks", [s["check"] for s in gc.plan_steps(VALID)] ==
          ["terraform plan -no-color", "terraform validate"], str(gc.plan_steps(VALID)))
    check("requirements are read by id", sorted(gc.requirements(VALID)) == ["R1", "R2"])
    check("a real angle-bracket in a check is not a placeholder",
          gc.validate(VALID.replace("`terraform validate`", "`grep -c '<title>' index.html`")) == [])
    finish()


def test_header_rules() -> None:
    print("contract: header")
    check("missing Target is named", has(broken("Target: aws account sandbox, eu-west-1\n", ""), "Target"))
    check("Risk must be low or high", has(broken("Risk: low", "Risk: medium"), "Risk"))
    check("Risk cannot stay low on a high-risk task", has(gc.validate(VALID, "high"), "Risk", "high"))
    check("Risk high satisfies a high-risk task", gc.validate(VALID.replace("Risk: low", "Risk: high"), "high") == [])
    finish()


def test_requirement_rules() -> None:
    print("contract: requirements")
    p = broken('- R1: "The proxy must only accept traffic from the office range" — ticket COR-1',
               "- R1: The proxy must only accept office traffic — ticket COR-1")
    check("a requirement needs a quoted string", has(p, "R1", "quoted"), str(p))
    p = broken("## Requirements\n- R1", "## Requirements\n- R2: \"dup\" — x\n- R1")
    check("a duplicated requirement id is named", has(p, "R2", "twice"), str(p))
    p = gc.validate(VALID.replace("## Requirements", "## Requirementz"))
    check("a missing section is named", has(p, "Requirements", "missing"), str(p))
    p = broken("- R2: “Use the existing VPC” — owner, chat 2026-12-01", "R2 was dropped")
    check("a non-list line in a section is named", has(p, "list line"), str(p))
    finish()


def test_question_rules() -> None:
    print("contract: open questions")
    p = broken("- Q1: Which instance size? — ANSWER: t3.small, owner in chat", "- Q1: Which instance size?")
    check("every question needs ANSWER", has(p, "Q1", "ANSWER"), str(p))
    check("`- none` is accepted", broken("- Q1: Which instance size? — ANSWER: t3.small, owner in chat", "- none") == [])
    finish()


def test_prior_work_rules() -> None:
    print("contract: prior work")
    p = broken("- module modules/proxy exists — `rg -n proxy modules/`", "- module modules/proxy exists")
    check("prior work needs a search reference", has(p, "Prior work", "search"), str(p))
    check("a URL counts as a search reference",
          broken("`rg -n proxy modules/`", "https://github.com/example/repo/pulls?q=proxy") == [])
    finish()


def test_input_rules() -> None:
    print("contract: verified inputs")
    p = broken(" — EVIDENCE: `aws ec2 describe-vpcs --vpc-ids vpc-0abc`", "")
    check("an input needs EVIDENCE", has(p, "I1", "EVIDENCE"), str(p))
    p = broken("EVIDENCE: `aws ec2 describe-vpcs --vpc-ids vpc-0abc`", "EVIDENCE: I remember it")
    check("EVIDENCE must be a command or URL", has(p, "I1", "EVIDENCE"), str(p))
    finish()


def test_plan_rules() -> None:
    print("contract: plan")
    p = broken(" — CHECK: `terraform validate`", "")
    check("a step needs a CHECK command", has(p, "S2", "CHECK"), str(p))
    p = broken(" — EXPECT: Success", "")
    check("a step needs EXPECT", has(p, "S2", "EXPECT"), str(p))
    p = broken("- S2 [R2]", "- S2 [R1]")
    check("an uncovered requirement is named", has(p, "R2", "not covered"), str(p))
    p = broken("- S2 [R2]", "- S2 [R2,R7]")
    check("a step naming an unknown requirement is named", has(p, "S2", "R7"), str(p))
    p = broken("- S2 [R2]", "- S2 []")
    check("a step must name a requirement", has(p, "S2", "names no requirement"), str(p))
    p = gc.validate(VALID.split("## Plan")[0] + "## Plan\n\n## Approvals\n- none\n")
    check("at least one step is needed", has(p, "at least one step"), str(p))
    for cmd in ("true", ":", "exit 0", "echo ok", "printf done", "terraform validate || true", "make test; exit 0",
                "pytest -q || :"):
        p = broken("`terraform validate`", f"`{cmd}`")
        check(f"a trivially-true CHECK is named: {cmd}", has(p, "S2", "passes whatever"), str(p))
    for cmd in ("grep -q proxy infra/main.tf", "test -f out.txt", "terraform plan -detailed-exitcode"):
        check(f"a real CHECK is accepted: {cmd}", broken("`terraform validate`", f"`{cmd}`") == [])
    check("plan lines keep CHECK and EXPECT per step",
          gc.plan_lines(VALID) == {"S1": "CHECK `terraform plan -no-color` EXPECT one rule with the office CIDR",
                                   "S2": "CHECK `terraform validate` EXPECT Success"}, str(gc.plan_lines(VALID)))
    finish()


def test_requirement_changes() -> None:
    print("contract: requirement changes")
    base = gc.requirements(VALID)
    edited = gc.requirements(VALID.replace("office range", "office and VPN ranges"))
    removed = gc.requirements(VALID.replace("- R2: “Use the existing VPC” — owner, chat 2026-12-01\n", ""))
    check("an edited requirement is reported", any("R1 edited" in c for c in gc.requirement_changes(base, edited)))
    check("a removed requirement is reported", any("R2 removed" in c for c in gc.requirement_changes(base, removed)))
    check("no change, no report", gc.requirement_changes(base, base) == [])
    finish()


if __name__ == "__main__":
    for fn in (test_valid_contract_and_template, test_header_rules, test_requirement_rules, test_question_rules,
               test_prior_work_rules, test_input_rules, test_plan_rules, test_requirement_changes):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
