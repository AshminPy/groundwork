#!/usr/bin/env python3
"""Deterministic checks for Groundwork's guidance files: the core rule, the plugin skills and the reviewer agent.

Run: python3 tests/test_guidance.py
Proves the artefacts' shape, limits and routing table. It does NOT prove that Claude follows them; that is model
behaviour, measured by the plugin evals (evals/) and the runtime acceptance sessions.
"""
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CORE = REPO_ROOT / "rules" / "core.md"
SKILLS = ("clarify", "plan", "reason", "validate", "debug", "status")
REVIEWER = REPO_ROOT / "agents" / "reviewer.md"
MAX_CORE_LINES = 60
MAX_DESCRIPTION = 1536  # Claude Code skill listing: description plus when_to_use is cut at 1,536 characters
SOURCES = {"clarify": ["mattpocock/skills `f72828b`", "grilling"],
           "validate": ["mattpocock/skills `f72828b`", "tdd", "affaan-m/ECC `5064474`", "verification-loop"],
           "debug": ["mattpocock/skills `f72828b`", "diagnosing-bugs"]}
# Topics that must live in exactly one guidance file: a phrase unique to the topic, and the file that owns it.
TOPICS = {"evidence labels": ("VERIFIED (seen in code", "core"),
          "routing table": ("| The request is |", "core"),
          "ask threshold": ("Ask before acting only when", "core"),
          "plan fields": ("Objective · scope and non-goals", "plan"),
          "openspec strict validation": ("openspec validate <change> --strict", "plan"),
          "clarify rounds": ("The frontier is every owner decision", "clarify"),
          "source priority": ("Approved company standards and existing patterns, then official vendor", "reason"),
          "investigation file": ("rejected hypotheses first", "reason"),
          "repository discovery": ("narrowest first: the files next to the target", "reason"),
          "reference implementation": ("Select one reference implementation", "reason"),
          "code comparison": ("Compare** the target with the reference element by element", "reason"),
          "citation verification": ("Before you cite a line, open it", "reason"),
          "evidence reuse": ("`git diff <commit> -- <path>` is empty", "reason"),
          "retry limit": ("after two failed attempts at the same problem", "validate"),
          "failure classification": ("implementation defect, test defect or environment failure", "validate"),
          "validation ladder": ("static checks (lint, type, schema", "validate"),
          "mocking boundary": ("Mock only system boundaries", "validate"),
          "failing signal": ("Before any hypothesis, get one command", "debug"),
          "ranked hypotheses": ("three to five ranked hypotheses", "debug"),
          "review verdicts": ("`PASS`, `MUST_FIX` or `BLOCKED`", "reviewer"),
          "review result block": ("REVIEW RESULT", "reviewer")}

PASS = FAIL = 0
_FAILURES: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {detail}")


def frontmatter(path: Path) -> tuple[dict, str]:
    text = path.read_text()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        return {}, text
    fields = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields, m.group(2)


def texts() -> dict:
    out = {"core": CORE.read_text(), "reviewer": REVIEWER.read_text()}
    for s in SKILLS:
        out[s] = (REPO_ROOT / "skills" / s / "SKILL.md").read_text()
    return out


def test_guidance() -> None:
    print("guidance files: core rule, skills, reviewer")
    rules = sorted(p.name for p in (REPO_ROOT / "rules").glob("*.md"))
    check("exactly one rule file, rules/core.md", rules == ["core.md"], rules)
    lines = CORE.read_text().splitlines()
    check(f"core rule is at most {MAX_CORE_LINES} lines", len(lines) <= MAX_CORE_LINES, str(len(lines)))
    check("no playbooks directory in the repository", not (REPO_ROOT / "playbooks").exists())
    core = CORE.read_text()
    for s in SKILLS:
        check(f"core routes to /groundwork:{s}", f"/groundwork:{s}" in core)
    check("core routes material work to the reviewer agent", "groundwork:reviewer" in core)
    check("core defines small and material", "**Small**:" in core and "**Material**:" in core)
    check("core routes a general question to a direct answer with no skill", "Answer directly. No skill, plan or OpenSpec change." in core)

    found = sorted(p.parent.name for p in (REPO_ROOT / "skills").glob("*/SKILL.md"))
    check("exactly the six Groundwork skills", found == sorted(SKILLS), found)
    check("core tells Claude to follow the prompt hook's route line", "[Groundwork] Route:" in core)
    for s in SKILLS:
        fields, body = frontmatter(REPO_ROOT / "skills" / s / "SKILL.md")
        desc = fields.get("description", "")
        check(f"{s}: frontmatter name matches its directory", fields.get("name") == s, fields)
        check(f"{s}: description says when to use and when not to", desc.startswith(("Resolve", "Plan", "Evidence", "Prove", "Systematic", "Report"))
              and "Use " in desc and "Do not use" in desc, desc)
        check(f"{s}: description under the listing limit", 0 < len(desc) <= MAX_DESCRIPTION, str(len(desc)))
        check(f"{s}: body is not empty", len(body.strip()) > 200)
        for src in SOURCES.get(s, []):
            check(f"{s}: names its adapted source {src}", src in body)

    fields, body = frontmatter(REVIEWER)
    check("reviewer: read-only tools exactly Read, Grep, Glob", fields.get("tools") == "Read, Grep, Glob", fields)
    check("reviewer: model set explicitly", fields.get("model") == "opus", fields)
    check("reviewer: name contains 'review' (the Stop review gate recognises it)", "review" in fields.get("name", ""), fields)
    check("reviewer: ends with the REVIEW RESULT block the review gate parses",
          all(f in body for f in ("Verdict:   approve | changes-required", "Must-fix:  <N>", "Reviewed:  ")), body[-400:])
    check("reviewer: BLOCKED when requirements, change or evidence are missing", "the verdict is BLOCKED" in body)

    all_texts = texts()
    for topic, (phrase, owner) in TOPICS.items():
        holders = [name for name, t in all_texts.items() if phrase in t]
        check(f"topic '{topic}' appears only in {owner}", holders == [owner], holders)

    credits = (REPO_ROOT / "CREDITS.md").read_text()
    check("CREDITS names both adapted upstreams with their commits",
          "mattpocock/skills" in credits and "f72828b" in credits and "5064474" in credits, "")
    intake = REPO_ROOT / "docs" / "research" / "SKILL-INTAKE-2026-12-06.md"
    check("skill intake record present", intake.is_file())
    assert not _FAILURES, "\n".join(_FAILURES)


if __name__ == "__main__":
    try:
        test_guidance()
    except AssertionError:
        pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
