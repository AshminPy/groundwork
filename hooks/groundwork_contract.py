#!/usr/bin/env python3
"""Groundwork task contract (openspec/changes/gw-2-8-core-layer/, design §1).

Library for groundwork_tasks.py, groundwork_task_gate.py and groundwork_reply_check.py. Not registered as a hook.

A tracked task makes no change until its contract file validates. Claude writes the contract with the file tools;
this module only parses it and names what is missing. It never runs anything the contract contains.

File: $CLAUDE_CONFIG_DIR/groundwork/contracts/<repo key>/<KEY>.md (path computed by groundwork_tasks.contract_path).

Format (one item per line; lines inside <!-- --> comments are ignored):

    # Contract: <KEY> <title>
    Source: <link to the ticket or chat item, or "owner prompt">
    Target: <account / project / cluster / repository the change lands in>
    Risk: low | high

    ## Requirements
    - R1: "<exact quote>" — <who said it, where>
    ## Open questions
    - Q1: <question> — ANSWER: <answer, and who gave it>      (or "- none")
    ## Prior work
    - <finding, or "none found"> — <`command` or URL used to search>
    ## Verified inputs
    - I1: <fact the plan depends on> — EVIDENCE: <`command` run or URL read>   (or "- none")
    ## Plan
    - S1 [R1,R2]: <action> — CHECK: `<command>` — EXPECT: <observable result>
    ## Approvals
    - <action that needs the owner's yes, or "none">

Standard library only.
"""
import re

SECTIONS = ("requirements", "open questions", "prior work", "verified inputs", "plan", "approvals")
RISK_LEVELS = ("low", "high")

TEMPLATE = """# Contract: {key} {title}
<!-- Groundwork task contract. Fill every section before the first change: until it validates, file edits for this
task are denied, and repository changes made by shell commands are detected and reported. One item per line. Remove
the <placeholders>.
Check it any time: {cli} contract {key} -->
Source: owner prompt
Target: <account, project, cluster or repository the change lands in>
Risk: {risk}

## Requirements
<!-- Each requirement quotes the owner or ticket exactly, then says who said it and where. -->
- R1: "<exact quote>" — <who, where>

## Open questions
<!-- Every question needs an ANSWER from the owner before work starts. Write "- none" when there are none. -->
- Q1: <question> — ANSWER: <answer and who gave it>

## Prior work
<!-- What already exists (earlier changes, modules, tickets). Name the `command` or URL used to search. -->
- <finding or "none found"> — <`command` or URL used to search>

## Verified inputs
<!-- Facts the plan depends on, each with the `command` you ran or the URL you read. "- none" if there are none. -->
- I1: <fact> — EVIDENCE: <`command` or URL>

## Plan
<!-- Each step names the requirements it serves, one check command in backticks and the result it must show.
Running that exact command records the result; completion needs every check passing on the final code. -->
- S1 [R1]: <action> — CHECK: `<command>` — EXPECT: <observable result>

## Approvals
- none
"""

COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# The template's own <placeholders>; only these count as unfilled, so real text such as `grep '<title>'` is fine.
PLACEHOLDERS = tuple(sorted(set(re.findall(r"<[^<>!{}]+>", COMMENT.sub("", TEMPLATE))), key=len, reverse=True))


def _has_placeholder(text: str) -> bool:
    return any(p in (text or "") for p in PLACEHOLDERS)
HEADER_FIELD = re.compile(r"^(Source|Target|Risk)[ \t]*:[ \t]*(.*?)[ \t]*$", re.MULTILINE | re.IGNORECASE)
SECTION_HEAD = re.compile(r"^##[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
ITEM = re.compile(r"^[ \t]*[-*][ \t]+(.*\S)[ \t]*$")
NONE_ITEM = re.compile(r"^(?:none|n/?a|none found)\.?$", re.IGNORECASE)
REQ = re.compile(r"^R(\d{1,3})[ \t]*:[ \t]*(.*)$")
QUOTED = re.compile(r"[\"“]([^\"“”]*\S[^\"“”]*)[\"”]")
QUESTION = re.compile(r"^Q(\d{1,3})[ \t]*:[ \t]*(.*)$")
INPUT = re.compile(r"^I(\d{1,3})[ \t]*:[ \t]*(.*)$")
STEP = re.compile(r"^S(\d{1,3})[ \t]*\[([^\]]*)\][ \t]*:[ \t]*(.*)$")
ANSWER = re.compile(r"\bANSWER[ \t]*:[ \t]*(\S.*)$")
EVIDENCE = re.compile(r"\bEVIDENCE[ \t]*:[ \t]*(\S.*)$")
CHECK = re.compile(r"\bCHECK[ \t]*:[ \t]*`([^`\n]+)`")
EXPECT = re.compile(r"\bEXPECT[ \t]*:[ \t]*(\S.*)$")
SEPARATOR = re.compile(r"[ \t]+(?:—|–|--?)[ \t]+")
URL = re.compile(r"https?://\S+")
BACKTICKED = re.compile(r"`[^`\n]*\S[^`\n]*`")
REQ_ID = re.compile(r"^R\d{1,3}$")


def template(key: str, title: str, risk: str, cli: str) -> str:
    return TEMPLATE.format(key=key, title=" ".join(str(title or "").split())[:120], risk=risk, cli=cli)


def _reference(text: str) -> bool:
    """A search or evidence reference: a URL or a backticked command."""
    return bool(URL.search(text) or BACKTICKED.search(text))


def parse(text: str) -> dict:
    """Header fields and section items. Items are the text after the list marker; unknown sections are kept."""
    body = COMMENT.sub("", text or "")
    first = body.find("\n## ")
    header = body if first < 0 else body[:first]
    fields = {m.group(1).lower(): m.group(2) for m in HEADER_FIELD.finditer(header)}
    sections: dict[str, list[str]] = {}
    stray: dict[str, list[str]] = {}
    heads = list(SECTION_HEAD.finditer(body))
    for i, m in enumerate(heads):
        name = m.group(1).strip().lower()
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        items, other = [], []
        for line in body[m.end():end].splitlines():
            if not line.strip():
                continue
            im = ITEM.match(line)
            (items if im else other).append(im.group(1) if im else line.strip())
        sections.setdefault(name, []).extend(items)
        if other:
            stray.setdefault(name, []).extend(other)
    return {"fields": fields, "sections": sections, "stray": stray}


def requirements(text: str) -> dict[str, str]:
    """{"R1": "<the whole requirement line>"} for every parseable requirement."""
    out = {}
    for item in parse(text)["sections"].get("requirements", []):
        m = REQ.match(item)
        if m:
            out.setdefault(f"R{int(m.group(1))}", " ".join(item.split()))
    return out


def plan_steps(text: str) -> list[dict]:
    """[{"id", "reqs", "check", "expect"}] for every plan step that has a CHECK command."""
    steps = []
    for item in parse(text)["sections"].get("plan", []):
        m = STEP.match(item)
        if not m:
            continue
        check = CHECK.search(item)
        expect = EXPECT.search(item)
        steps.append({"id": f"S{int(m.group(1))}",
                      "reqs": [r.strip().upper() for r in m.group(2).split(",") if r.strip()],
                      "check": " ".join(check.group(1).split()) if check else "",
                      "expect": expect.group(1).strip() if expect else ""})
    return steps


def plan_lines(text: str) -> dict[str, str]:
    """{"S1": "CHECK `cmd` EXPECT result"} for every plan step: the part of the plan that proves the work, kept as a
    baseline at the first change so later edits to it can be reported."""
    return {s["id"]: f"CHECK `{s['check']}` EXPECT {s['expect']}" for s in plan_steps(text)}


# A check that passes whatever the code does proves nothing. A heuristic, not a proof: it catches the common shapes
# (an always-true command, an `|| …` fallback, a trailing `; true`, and a last pipeline stage such as `| tail` or
# `| head` that hides the exit status of the command before it).
ALWAYS_TRUE = r"(?:(?:/usr)?/bin/true|true|:|exit\s+0|test\s+1|\[\s+1\s+\]|echo\b[^|;&]*|printf\b[^|;&]*)"
TRIVIAL_CHECK = re.compile(r"^\s*" + ALWAYS_TRUE + r"\s*;?\s*$|\|\|\s*\S|;\s*" + ALWAYS_TRUE + r"\s*;?\s*$|"
                           r"\|\s*(?:tail|head|cat|tee|wc|sort|uniq)\b[^|]*$")


def trivial_check(cmd: str) -> bool:
    return bool(TRIVIAL_CHECK.search(cmd or ""))


def validate(text: str, required_risk: str | None = None) -> list[str]:
    """Every reason the contract does not validate, each naming the element; [] when it validates."""
    if not (text or "").strip():
        return ["the contract file is empty"]
    parsed = parse(text)
    fields, sections, stray = parsed["fields"], parsed["sections"], parsed["stray"]
    problems = []
    for name in ("source", "target"):
        value = fields.get(name, "")
        if not value or _has_placeholder(value):
            problems.append(f"header `{name.title()}:` is missing or still a placeholder")
    risk = fields.get("risk", "").strip().lower()
    if risk not in RISK_LEVELS:
        problems.append("header `Risk:` must be `low` or `high`")
    elif required_risk == "high" and risk != "high":
        problems.append("header `Risk:` must be `high`: the task was raised to high risk by what it changes "
                        "(it may be raised, never lowered)")
    for name in SECTIONS:
        if name not in sections and name not in stray:
            problems.append(f"section `## {name.title()}` is missing")
    for name, lines in stray.items():
        if name in SECTIONS:
            problems.append(f"`## {name.title()}`: every item must be a `- ` list line (found: {lines[0][:60]!r})")

    def placeholder(section: str, item: str) -> bool:
        if _has_placeholder(item):
            problems.append(f"`## {section}`: still has a template placeholder: {item[:80]!r}")
            return True
        return False

    reqs, seen = [], set()
    for item in sections.get("requirements", []):
        if placeholder("Requirements", item):
            continue
        m = REQ.match(item)
        if not m:
            problems.append(f"`## Requirements`: not a `R<n>: \"quote\" — who/where` line: {item[:80]!r}")
            continue
        rid = f"R{int(m.group(1))}"
        if rid in seen:
            problems.append(f"`## Requirements`: {rid} is listed twice")
        seen.add(rid)
        reqs.append(rid)
        if not QUOTED.search(m.group(2)):
            problems.append(f"`## Requirements`: {rid} has no quoted requirement text (quote the owner or ticket "
                            "exactly)")
    if "requirements" in sections and not reqs:
        problems.append("`## Requirements`: at least one requirement is needed")

    for item in sections.get("open questions", []):
        if NONE_ITEM.match(item) or placeholder("Open questions", item):
            continue
        m = QUESTION.match(item)
        if not m:
            problems.append(f"`## Open questions`: not a `Q<n>: question — ANSWER: answer` line: {item[:80]!r}")
        elif not ANSWER.search(item):
            problems.append(f"`## Open questions`: Q{int(m.group(1))} has no `ANSWER:` (ask the owner first)")

    prior = 0
    for item in sections.get("prior work", []):
        if placeholder("Prior work", item):
            continue
        parts = SEPARATOR.split(item, maxsplit=1)
        if len(parts) == 2 and _reference(parts[1]):
            prior += 1
        else:
            problems.append(f"`## Prior work`: no search reference (a `command` or URL after ` — `): {item[:80]!r}")
    if "prior work" in sections and not prior:
        problems.append("`## Prior work`: at least one line with the search that was made is needed")

    for item in sections.get("verified inputs", []):
        if NONE_ITEM.match(item) or placeholder("Verified inputs", item):
            continue
        m = INPUT.match(item)
        ev = EVIDENCE.search(item)
        if not m:
            problems.append(f"`## Verified inputs`: not an `I<n>: fact — EVIDENCE: ...` line: {item[:80]!r}")
        elif not ev or not _reference(ev.group(1)):
            problems.append(f"`## Verified inputs`: I{int(m.group(1))} needs `EVIDENCE:` with the `command` run or "
                            "the URL read")

    steps, step_ids, covered = 0, set(), set()
    for item in sections.get("plan", []):
        if placeholder("Plan", item):
            continue
        m = STEP.match(item)
        if not m:
            problems.append(f"`## Plan`: not a `S<n> [R1,R2]: action — CHECK: `command` — EXPECT: result` line: "
                            f"{item[:80]!r}")
            continue
        sid = f"S{int(m.group(1))}"
        if sid in step_ids:
            problems.append(f"`## Plan`: {sid} is listed twice")
        step_ids.add(sid)
        steps += 1
        named = [r.strip().upper() for r in m.group(2).split(",") if r.strip()]
        if not named:
            problems.append(f"`## Plan`: {sid} names no requirement in its [brackets]")
        for r in named:
            if not REQ_ID.match(r) or r not in reqs:
                problems.append(f"`## Plan`: {sid} names {r}, which is not a requirement")
            else:
                covered.add(r)
        check = CHECK.search(item)
        if not check:
            problems.append(f"`## Plan`: {sid} has no `CHECK:` with one command in backticks")
        elif trivial_check(check.group(1)):
            problems.append(f"`## Plan`: {sid} CHECK `{check.group(1).strip()}` passes whatever the code does; use a "
                            "command whose result depends on the change")
        if not EXPECT.search(item):
            problems.append(f"`## Plan`: {sid} has no `EXPECT:` naming the observable result")
    if "plan" in sections and not steps:
        problems.append("`## Plan`: at least one step is needed")
    for r in reqs:
        if r not in covered:
            problems.append(f"`## Plan`: requirement {r} is not covered by any step")
    return problems


def requirement_changes(baseline: dict, current: dict) -> list[str]:
    """Requirements removed or edited since the baseline, as readable lines."""
    out = []
    for rid, line in baseline.items():
        if rid not in current:
            out.append(f"{rid} removed (was: {line[:160]})")
        elif current[rid] != line:
            out.append(f"{rid} edited (was: {line[:120]}; now: {current[rid][:120]})")
    return out
