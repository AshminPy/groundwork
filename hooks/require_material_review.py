#!/usr/bin/env python3
"""Stop hook — deterministically require an independent fresh-context review before
a MATERIAL (spec-driven) change is allowed to finish, and (Groundwork 2.0, Decision D3)
require that a review's own MUST FIX findings are followed by a FRESH independent
re-review of the resulting change — not merely by an edit and a re-run of validation —
before the change counts as reviewed.

Groundwork extension (not part of ECC or OpenSpec). Neither enforces review: ECC's
reviewer agents are invocable but nothing dispatches them, and OpenSpec tracks task
checkboxes only. Rather than trust a self-declared "MATERIAL" tier (gameable) or a
self-declared "I reviewed it" claim, this hook uses facts it can check directly:

  1. Was an OpenSpec change fully implemented this session? (every checkbox in its
     tasks.md is "[x]", and the change directory is uncommitted/untracked per git —
     i.e. it is this session's own work, not old already-reviewed work.)
  2. Did a reviewer-shaped tool call happen anywhere in this session's transcript?
     - an `Agent` (or legacy `Task`) call whose `subagent_type` or `name` contains
       "review" — this covers ECC/project/user reviewer subagents AND Agent Team
       reviewer teammates, which current Claude Code (>= 2.1.178) spawns through the
       same Agent tool with a `name` and no reviewer-specific `subagent_type`
       (docs/en/agent-teams, docs/en/sub-agents). The free-text `description` is
       deliberately NOT matched: "Review existing tests before implementing" on an
       Explore call is not a review, and matching it would let the gate be satisfied
       by coincidence (caught by independent review of 1.1.0);
     A `Skill` call whose name contains "review" is recognised but does not count as
     independent (point 4). This deliberately does not pin one specific reviewer name, so reviewer
     selection stays contextual per engineering-workflow.md.
  3. (2.0) Did that reviewer's OWN output contain a structured "REVIEW RESULT" block
     (`output-contract.md`, mirroring the already-proven "Harness metadata" block
     format) stating a MUST-FIX count? If the MOST RECENT review-shaped call's own
     result reports MUST-FIX > 0, the gate blocks — an edit and a re-run of the
     affected validation afterward are NOT, by themselves, sufficient evidence the
     finding was resolved (this was the first-pass design's known weakness, fixed
     here per explicit owner instruction): only a FRESH review-shaped call whose own
     result reports zero remaining findings (or approves) clears the gate, because the
     decision always looks at the transcript's *most recent* review result, so a
     second review is structurally required whenever the most recent one found a
     problem. A reviewer that does not emit the block does not clear the gate
     (point 4). What this hook genuinely CANNOT establish, and does not pretend to:
     that the fix was semantically correct, or that the reviewer actually read the
     diff — it only proves the reviewer subagent calls and their own self-reported
     verdicts that actually appear in the transcript.

  4. Is the review independent and current? Only an Agent/Task subagent call counts: a Skill
     runs inside the author's own conversation, so it is self-review. The most recent subagent
     review must emit a REVIEW RESULT block with `Reviewed: <fingerprint>`, and that fingerprint
     must equal the current content fingerprint (`groundwork task fingerprint`, shared with the
     task ledger). A code change after the review makes it stale. A review without the block no
     longer passes on presence alone. The gate still cannot prove the reviewer read the diff;
     it proves only that a fresh-context call reported on exactly the current code.

If (1) is true and no qualifying review exists, the most recent one's own result reports
unresolved MUST FIX findings, or it does not name the current fingerprint, the Stop is blocked with the concrete change name
and exactly what has/hasn't been observed. It re-checks on every Stop, so once a
qualifying review is dispatched the block clears itself — no state file, no
self-declaration, no findings database. Claude Code itself caps a Stop hook at 8
consecutive blocks (docs/en/hooks §Stop), so a session can never be trapped; the
transcript may also lag the in-memory turn, in which case the next Stop sees the call.

Nothing to gate (no repository, no OpenSpec change, nothing uncommitted) never blocks. Once a complete change is
found, the gate fails closed: an unreadable transcript or an uncomputable fingerprint blocks, and a crash of the
hook itself is turned into a block by the shell fallback on its Stop entry (scripts/merge_settings.py).
"""
from __future__ import annotations
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# A missing or broken groundwork_shared.py fails this hook; the Stop entry's shell fallback then blocks finishing.
from groundwork_shared import TEST_CMD, dirty_change_names, openspec_location  # noqa: E402

# (?<![a-z]) so "preview"/"previewer" never count; "reviewer", "code-review", "orch-review" still do.
REVIEW_PATTERN = re.compile(r"(?<![a-zA-Z])review", re.IGNORECASE)
CHECKBOX_UNDONE = re.compile(r"^[ \t]*-[ \t]*\[[ \t]\]", re.MULTILINE)
CHECKBOX_ANY = re.compile(r"^[ \t]*-[ \t]*\[[ xX]\]", re.MULTILINE)
AGENT_TOOLS = ("Task", "Agent")
AGENT_REVIEW_FIELDS = ("subagent_type", "name")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

# A reviewer must emit this short structured block (same shape/tolerance as the existing
# "Harness metadata" block groundwork_telemetry.py already parses) naming its verdict, its
# MUST-FIX count and the fingerprint it reviewed. Without it the review does not count (point 4).
REVIEW_RESULT_HEADING = re.compile(r"^\s*(?:#+\s*|\*\*)?REVIEW RESULT(?:\*\*)?\s*$", re.MULTILINE | re.IGNORECASE)
# Field names may contain a hyphen ("Must-fix") unlike the Harness metadata block's fields,
# which never do — the char class is widened from that block's parser accordingly.
REVIEW_RESULT_FIELD = re.compile(r"^\s*(?:[-*]\s*)?\**\s*([A-Za-z][A-Za-z -]*?)\s*\**\s*:\s*\**\s*(.+?)\s*$")
EMPTY_FINDINGS = re.compile(r"^\s*(?:[-*]\s*)?\**\s*Findings\s*\**\s*:\s*\**\s*$", re.IGNORECASE)


def find_complete_unreviewed_changes(cwd: str) -> list[str]:
    """Return names of openspec changes that are fully task-complete AND look like
    this session's own uncommitted work (not old, already-reviewed, committed work)."""
    base, _store, prefix = openspec_location(cwd)
    changes_dir = base / "openspec" / "changes"
    if not changes_dir.is_dir():
        return []

    dirty = dirty_change_names(cwd, str(base))
    if not dirty:
        return []  # nothing uncommitted under openspec/changes, or not a git repo — nothing to gate

    candidates = []
    for entry in sorted(changes_dir.iterdir()):
        if not entry.is_dir() or entry.name == "archive" or not entry.name.startswith(prefix):
            continue  # a store holds every repository's changes: gate this one's only
        tasks_file = entry / "tasks.md"
        if not tasks_file.is_file():
            continue
        # Only a change that git shows as modified/untracked is "this session's work";
        # an old, already-committed, already-reviewed change is not re-flagged.
        if entry.name not in dirty:
            continue
        try:
            text = tasks_file.read_text()
        except Exception:
            continue
        if not CHECKBOX_ANY.search(text):
            continue  # no checkboxes at all — not a task list we understand
        if CHECKBOX_UNDONE.search(text):
            continue  # still has unchecked tasks — not complete yet, nothing to gate
        candidates.append(entry.name)
    return candidates


def is_review_call(name: str, tool_input) -> bool:
    """True when a single tool_use block is reviewer-shaped (see module docstring)."""
    if not isinstance(tool_input, dict):
        tool_input = {}
    if name in AGENT_TOOLS:
        target = " ".join(str(tool_input.get(field, "") or "") for field in AGENT_REVIEW_FIELDS)
    elif name == "Skill":
        target = str(tool_input.get("skill", "") or "")
    else:
        return False
    return bool(REVIEW_PATTERN.search(target))


def is_subagent_call(name: str) -> bool:
    """A subagent starts with its own context; a Skill runs inside the calling conversation."""
    return name in AGENT_TOOLS


def parse_review_result(text: str) -> dict:
    """Fields of a reviewer's own 'REVIEW RESULT' block, if it emitted one.

    Returns {} when no such block is found or nothing in it parses — callers must treat
    that as "unknown", never as "must_fix: 0". Mirrors groundwork_telemetry.py's proven
    'Harness metadata' block parser (same heading/field tolerance) rather than a new format.
    """
    if not text:
        return {}
    matches = list(REVIEW_RESULT_HEADING.finditer(text))
    if not matches:
        return {}
    m = matches[-1]  # the contract puts the block at the end; an earlier quoted block is not the verdict
    fields = {}
    for line in text[m.end():].splitlines():
        if not line.strip():
            if fields:
                break
            continue
        f = REVIEW_RESULT_FIELD.match(line)
        if not f and EMPTY_FINDINGS.match(line):
            continue  # a reviewer with nothing to report leaves `Findings:` empty; `Reviewed:` still follows
        if not f:
            if fields:
                break
            continue
        fields[f.group(1).strip().lower()] = f.group(2).strip().strip("*")
    result: dict = {}
    verdict = fields.get("verdict", "").strip().lower()
    if verdict in ("approve", "approved"):
        result["verdict"] = "approve"
    elif verdict in ("changes-required", "changes required", "changes_required"):
        result["verdict"] = "changes-required"
    must_fix_raw = fields.get("must-fix", fields.get("must fix", ""))
    digits = re.search(r"\d+", must_fix_raw)
    if digits:
        result["must_fix"] = int(digits.group())
    reviewed = re.search(r"\b[0-9a-f]{16}\b", fields.get("reviewed", "").lower())
    if reviewed:
        result["reviewed"] = reviewed.group()
    return result


def _tool_result_text(block_: dict) -> str:
    content = block_.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


def scan_transcript(transcript_path: str):
    """One sequential pass over the transcript.

    Returns (reviews, edit_after, test_after):
      reviews — ordered list of {"must_fix": int|None} for every reviewer-shaped call found,
        in transcript order; must_fix is None when that call's own result had no parseable
        REVIEW RESULT block (or none was found at all before Stop).
      edit_after / test_after — whether an Edit-family tool call / a TEST_CMD-shaped Bash call
        was observed after the most recent review that reported must_fix > 0 (diagnostic only,
        included in the block message; not itself part of the gating decision — see docstring).
    Returns (None, False, False) when the transcript cannot be read; the callers then block, because no review
    can be confirmed.
    """
    if not transcript_path or not os.path.isfile(transcript_path):
        return None, False, False
    reviews: list = []
    pending: dict = {}  # tool_use id -> index into `reviews`, awaiting its tool_result
    have_problem = False
    edit_after = False
    test_after = False
    try:
        with open(transcript_path, "r", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except Exception:
                    continue
                if not isinstance(entry, dict):
                    # One anomalous line (valid JSON, not an object) must not abort the whole
                    # scan via the outer except below — that would silently discard every
                    # review already parsed from earlier lines, including a real unresolved
                    # MUST-FIX finding, and fail open in the unsafe direction (allow Stop).
                    continue
                content = (entry.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                for block_ in content:
                    if not isinstance(block_, dict):
                        continue
                    btype = block_.get("type")
                    if btype == "tool_use":
                        name = block_.get("name", "")
                        if is_review_call(name, block_.get("input")):
                            reviews.append({"must_fix": None, "reviewed": None,
                                            "subagent": is_subagent_call(name)})
                            tid = block_.get("id")
                            if tid:
                                # Correlatable with a later tool_result; if it never arrives (or
                                # carries no parseable block) this entry stays must_fix=None, which
                                # blocks with a correctable message (point 4).
                                pending[tid] = len(reviews) - 1
                        elif have_problem and name in EDIT_TOOLS:
                            edit_after = True
                        elif have_problem and name == "Bash":
                            cmd = str((block_.get("input") or {}).get("command") or "")
                            if TEST_CMD.search(cmd):
                                test_after = True
                    elif btype == "tool_result":
                        tid = block_.get("tool_use_id")
                        if tid in pending:
                            idx = pending.pop(tid)
                            parsed = parse_review_result(_tool_result_text(block_))
                            if not parsed:
                                # A background subagent's tool_result only says it launched; its own
                                # final answer is in the transcript Claude Code writes for it.
                                parsed = parse_review_result(subagent_final_text(transcript_path, tid))
                            mf = parsed.get("must_fix")
                            if mf is None and parsed.get("verdict") == "approve":
                                mf = 0
                            reviews[idx]["must_fix"] = mf
                            reviews[idx]["reviewed"] = parsed.get("reviewed")
                            if mf is not None and mf > 0:
                                have_problem = True
                                edit_after = False
                                test_after = False
    except Exception:
        return None, False, False
    return reviews, edit_after, test_after


HANDBACK_TOOL = "SubagentHandback"
HANDBACK_FIELD = "message"


def subagent_final_text(transcript_path: str, tool_use_id: str) -> str:
    """The latest final report of the subagent launched by `tool_use_id`, read from the transcript Claude Code
    writes for it (<session>/subagents/agent-<id>.jsonl, matched through its .meta.json toolUseId), or "".
    A report is either the text of an assistant message or the string `message` input of a SubagentHandback
    tool call; within one message the hand-back counts as the later of the two. A hand-back whose message is
    missing, empty or not a string is still the latest report and yields "", so no earlier verdict survives it."""
    try:
        sub_dir = Path(transcript_path).with_suffix("") / "subagents"
        if not tool_use_id or not sub_dir.is_dir():
            return ""
        for meta in sub_dir.glob("agent-*.meta.json"):
            try:
                info = json.loads(meta.read_text(errors="ignore"))
            except Exception:
                continue
            if not isinstance(info, dict) or info.get("toolUseId") != tool_use_id:
                continue
            log = meta.with_name(meta.name[: -len(".meta.json")] + ".jsonl")
            last = ""
            with open(log, "r", errors="ignore") as f:
                for line in f:
                    try:
                        entry = json.loads(line)
                    except Exception:
                        continue
                    if not isinstance(entry, dict) or entry.get("type") != "assistant":
                        continue
                    message = entry.get("message")
                    content = message.get("content") if isinstance(message, dict) else None
                    if not isinstance(content, list):
                        continue
                    texts: list[str] = []
                    handback = None
                    for b in content:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "text" and isinstance(b.get("text"), str):
                            texts.append(b["text"])
                        elif b.get("type") == "tool_use" and b.get("name") == HANDBACK_TOOL:
                            tool_input = b.get("input")
                            report = tool_input.get(HANDBACK_FIELD) if isinstance(tool_input, dict) else None
                            handback = report if isinstance(report, str) and report.strip() else ""
                    if any(t.strip() for t in texts):
                        last = "\n".join(texts)
                    if handback is not None:
                        last = handback
            return last
    except Exception:
        return ""
    return ""


REVIEWED_LINE = re.compile(r"^\W*Reviewed\W+([0-9a-f]{16})\b", re.IGNORECASE | re.MULTILINE)
TASK_NOTICE = re.compile(r"<tool-use-id>(\w+)</tool-use-id>.{0,600}?<status>\w+</status>")


def _epoch(stamp) -> float:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _rows(path):
    """The JSON objects of a transcript; a line still being written is skipped."""
    with open(path, "r", errors="ignore") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry, line


def _blocks(entry: dict) -> list:
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _read_reviewer(log) -> dict:
    """What a subagent's log says: `waiting` (a message to it is unanswered or it still works), `followed` (it was asked
    again), `answered` and `last` (times of its last report and activity) and `findings`, {code: MUST FIX count} over
    all its reports. A later report never removes a finding about the code it names; a finding that names no code
    (key None) stands until the same subagent reports it again with the code."""
    waiting, followed, answered, last, found = False, False, 0.0, 0.0, {}
    for entry, _line in _rows(log):
        at = _epoch(entry.get("timestamp"))
        last = max(last, at)
        blocks = _blocks(entry)
        if entry.get("type") == "user":
            origin, message = entry.get("origin"), entry.get("message")
            # Claude Code marks a follow-up from the session isMeta, like its own reminders; only the origin differs.
            again = isinstance(origin, dict) and origin.get("kind") == "coordinator"
            followed = followed or again
            if (again or not entry.get("isMeta")) and (
                    isinstance(message, dict) and isinstance(message.get("content"), str)
                    or any(b.get("type") == "text" for b in blocks)):
                waiting = True
        elif entry.get("type") == "assistant":
            for b in blocks:
                handback = b.get("type") == "tool_use" and b.get("name") == HANDBACK_TOOL
                text = b.get("text") if b.get("type") == "text" else None
                if handback and isinstance(b.get("input"), dict):
                    text = b["input"].get(HANDBACK_FIELD)
                text = text if isinstance(text, str) else ""
                result = parse_review_result(text)
                if handback or result:
                    waiting, answered = False, at
                elif b.get("type") == "tool_use":
                    waiting = True  # still working, so a result written before this was not its last word
                count = result.get("must_fix")
                if count is None and result.get("verdict") == "changes-required":
                    count = 1
                code = result.get("reviewed")
                if count and not code:
                    code = (REVIEWED_LINE.findall(text) or [None])[-1]
                if count:
                    if code:
                        found.pop(None, None)
                    found[code] = count
    return {"waiting": waiting, "followed": followed, "answered": answered, "last": last, "findings": found}


def session_reviews(transcript_path: str) -> list[dict]:
    """Every review subagent the session launched, read from the report files Claude Code writes, so a foreground,
    background or handed-back report counts alike. Each: `launched` and `quiet` (last activity) in epoch seconds,
    `ended`, the latest report's `verdict`, `must_fix` and `reviewed` (None when absent or superseded by an
    unanswered message), and `findings`, the MUST FIX counts of all its reports by the code they name. A subagent
    without "review" in its name or type cannot approve, but its MUST FIX counts.
    Raises OSError when the session's transcript cannot be read."""
    launches: dict = {}
    named: set = set()
    ended: set = set()
    refused: set = set()
    names: dict = {}
    sends: list = []
    for entry, line in _rows(transcript_path):
        ended.update(TASK_NOTICE.findall(line))
        for b in _blocks(entry):
            if b.get("type") == "tool_use" and b.get("id") and is_subagent_call(b.get("name", "")):
                if is_review_call(b["name"], b.get("input")):
                    named.add(b["id"])
                launches.setdefault(b["id"], _epoch(entry.get("timestamp")))
                names[(b.get("input") or {}).get("name")] = b["id"]
            elif b.get("type") == "tool_use" and b.get("name") == "SendMessage":
                to = (b.get("input") or {}).get("to")
                sends.append((names.get(to, to), _epoch(entry.get("timestamp")), b.get("id")))
            elif b.get("type") == "tool_result" and b.get("tool_use_id"):
                result = entry.get("toolUseResult")
                if isinstance(result, dict) and result.get("status") == "completed":
                    ended.add(b["tool_use_id"])
                if b.get("is_error"):
                    refused.add(b["tool_use_id"])
    logs = {}
    if launches:
        for meta in (Path(transcript_path).with_suffix("") / "subagents").glob("agent-*.meta.json"):
            try:
                info = json.loads(meta.read_text(errors="ignore"))
            except ValueError:
                continue
            if isinstance(info, dict) and info.get("toolUseId") in launches:
                logs[info["toolUseId"]] = meta.with_name(meta.name[: -len(".meta.json")] + ".jsonl")
                if info.get("finished") is True:
                    ended.add(info["toolUseId"])
    reviews = []
    for call, launched in launches.items():
        if call not in logs and call in refused:
            continue  # the launch was denied or failed, so no reviewer ever ran
        log = _read_reviewer(logs[call]) if call in logs and logs[call].is_file() else {
            "waiting": True, "followed": False, "answered": 0.0, "last": launched, "findings": {}}
        # The log shows a follow-up only seconds after the session sent it; its end notice names the message, not the launch.
        agent = logs[call].stem.removeprefix("agent-") if call in logs else call
        asked, turn = max(((at, send) for to, at, send in sends if to in (call, agent) and send not in refused),
                          default=(0.0, None))
        waiting = log["waiting"] or asked > log["answered"]
        if call not in named and not log["findings"]:
            continue
        result = {} if waiting else parse_review_result(subagent_final_text(transcript_path, call))
        reviews.append({"launched": launched, "quiet": max(log["last"], asked, launched), "findings": log["findings"],
                        "ended": (turn if waiting and (turn or log["followed"]) else call) in ended,
                        **{k: result.get(k) for k in ("verdict", "must_fix", "reviewed")}})
    return reviews


def current_fingerprint(cwd: str) -> str | None:
    """The task ledger's content fingerprint of the repository at `cwd`, or None when it cannot be computed."""
    try:
        from groundwork_tasks import fingerprint, repo_root
        root = repo_root(cwd)
        fp = fingerprint(root, {}) if root else ""
    except Exception:
        return None
    return fp if re.fullmatch(r"[0-9a-f]{16}", fp or "") else None


def pr_review_problem(transcript_path: str, root: str, rev: str = "HEAD") -> str | None:
    """Why a pull request for `rev` may not be opened yet, or None. Used by the task gate before `gh pr create`:
    the most recent reviewer subagent must report Must-fix: 0 on exactly the commit's content. Self-review and
    inline Skill reviews do not count. Fails closed (a problem) when the commit or the transcript cannot be read."""
    try:
        from groundwork_tasks import commit_fingerprint
        fp = commit_fingerprint(root, rev)
        reviews, _edit, _test = scan_transcript(transcript_path)
    except Exception as exc:
        return f"Groundwork could not check the review ({type(exc).__name__}: {exc}). Run `groundwork doctor`."
    if not fp:
        return f"Groundwork could not compute the fingerprint of commit {rev}, so the review cannot be checked."
    if reviews is None:
        return "the session transcript could not be read, so no independent review can be confirmed."
    how = (f"Dispatch a reviewer subagent (an Agent call, e.g. subagent_type ecc:code-reviewer) on the PR diff, give it "
           f"the commit fingerprint {fp} (`groundwork task fingerprint --commit {rev}`), and ask it to end with a "
           f"REVIEW RESULT block: Verdict, Must-fix: N, Reviewed: {fp}. Put that block in the PR description. "
           "A draft PR (`gh pr create --draft`) can be opened before the review.")
    subagent_reviews = [r for r in reviews if r["subagent"]]
    if not subagent_reviews:
        inline = " (the only review ran inline as a Skill, which is not independent)" if reviews else ""
        return f"no independent reviewer subagent reviewed this change in this session{inline}. {how}"
    last = subagent_reviews[-1]
    if last["must_fix"] is None or last["reviewed"] is None:
        return f"the most recent reviewer's result has no REVIEW RESULT block with Must-fix and Reviewed. {how}"
    if last["must_fix"] > 0:
        return (f"the most recent review reported {last['must_fix']} unresolved MUST FIX finding(s). Fix them, commit, "
                f"and get a fresh review. {how}")
    if last["reviewed"] != fp:
        return (f"the most recent review covered {last['reviewed']}, but the commit for this PR is {fp}: the approval "
                "is stale, or the reviewed working tree had changes that are not committed. Commit exactly what was "
                f"reviewed, or get a fresh review of the commit. {how}")
    return None


def deny(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))
    sys.exit(0)


def main() -> None:
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError("hook input must be a JSON object")
    except Exception:
        sys.exit(0)

    cwd = data.get("cwd") or os.getcwd()
    transcript_path = data.get("transcript_path", "")

    try:
        candidates = find_complete_unreviewed_changes(cwd)
    except Exception as exc:
        deny(f"require_material_review: the review gate could not check this repository's OpenSpec changes "
             f"({type(exc).__name__}: {exc}), so finishing is blocked. Run `groundwork doctor`.")
        return

    if not candidates:
        sys.exit(0)

    names = ", ".join(candidates)
    try:
        reviews, edit_after, test_after = scan_transcript(transcript_path)
    except Exception:
        reviews = None
    if reviews is None:
        deny(f"require_material_review: OpenSpec change(s) [{names}] have every task checked off, but the session "
             "transcript could not be read, so no independent review can be confirmed and finishing is blocked.")
        return
    inline_only = bool(reviews) and not any(r["subagent"] for r in reviews)
    reviews = [r for r in reviews if r["subagent"]]

    if inline_only:
        deny(
            f"require_material_review: OpenSpec change(s) [{names}] have every task checked off, but the only "
            "review this session ran inline as a Skill, inside this same conversation, so it is not independent. "
            "Dispatch a reviewer subagent (an Agent call, e.g. subagent_type ecc:code-reviewer) on the diff. Give it "
            "the output of `groundwork task fingerprint`, and ask it to end with a REVIEW RESULT block "
            "(Verdict, Must-fix: N, Reviewed: <fingerprint>)."
        )
        return

    if not reviews:
        deny(
            f"require_material_review: OpenSpec change(s) [{names}] have every task checked off, "
            "but no independent fresh-context review was dispatched this session (looked for an "
            "Agent/Task call whose subagent_type or name contains \"review\" — e.g. ecc:code-reviewer, "
            "ecc:security-reviewer, ecc:python-reviewer, or a reviewer teammate). Dispatch an appropriate "
            "reviewer subagent on the diff with the output of `groundwork task fingerprint`, and ask it to end "
            "with a REVIEW RESULT block (Verdict, Must-fix: N, Reviewed: <fingerprint>). Fix any MUST FIX "
            "findings, then finish."
        )
        return

    most_recent_must_fix = reviews[-1]["must_fix"]
    if most_recent_must_fix is None or most_recent_must_fix == 0:
        reviewed = reviews[-1]["reviewed"]
        current = current_fingerprint(cwd)
        if current is None:
            deny(f"require_material_review: OpenSpec change(s) [{names}] are complete, but the current code "
                 "fingerprint could not be computed (`groundwork task fingerprint` failed), so the review cannot be "
                 "tied to the current code and finishing is blocked.")
            return
        if most_recent_must_fix is None or reviewed is None:
            deny(
                f"require_material_review: OpenSpec change(s) [{names}] are complete, but the most recent reviewer "
                "subagent's result has no REVIEW RESULT block with both Must-fix and Reviewed: <fingerprint>, so the review cannot be tied "
                f"to the current code. The current fingerprint is {current} (`groundwork task fingerprint`). "
                "Dispatch a fresh reviewer subagent on the diff and ask it to end with a REVIEW RESULT block: "
                f"Verdict: approve/changes-required, Must-fix: N, Reviewed: {current}."
            )
            return
        if reviewed != current:
            deny(
                f"require_material_review: OpenSpec change(s) [{names}] are complete, but the code changed after the "
                f"most recent review: it reviewed {reviewed}, and the code is now {current}. That approval is stale. "
                "Dispatch a fresh reviewer subagent on the current diff, ending with a REVIEW RESULT block that "
                f"includes Reviewed: {current}."
            )
            return
        sys.exit(0)

    # The most recent review's own result reports unresolved MUST FIX findings. An edit and a
    # re-run of validation afterward are not, by themselves, evidence of resolution (Decision
    # D3, strengthened) — only a fresh independent review of the resulting change clears this,
    # and because the decision always looks at the *most recent* review's own verdict, a
    # second review-shaped call is structurally required to change the outcome.
    progress = [
        "a follow-up edit was observed" if edit_after else "no follow-up edit has been observed yet",
        "the affected validation was re-run" if test_after else "validation has not been re-run yet",
    ]
    deny(
        f"require_material_review: OpenSpec change(s) [{names}] are complete, but the most recent "
        f"independent review reported {most_recent_must_fix} unresolved MUST FIX finding(s) "
        f"({'; '.join(progress)}). An edit and a validation re-run are not, by themselves, evidence "
        "the finding was resolved — fix it, re-run the affected validation, then dispatch a FRESH "
        "independent reviewer subagent (a new Agent/Task call) on the resulting change, asking it to end "
        "its response with a REVIEW RESULT block (Verdict: approve/changes-required, Must-fix: N, "
        "Reviewed: <output of `groundwork task fingerprint`>). "
        "Only when that fresh review reports zero remaining MUST FIX findings will this gate clear."
    )


if __name__ == "__main__":
    main()
