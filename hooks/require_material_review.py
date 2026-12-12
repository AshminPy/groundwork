#!/usr/bin/env python3
"""Stop hook — no task reaches a claimed finish without its evidence, and no stop loop (M2: decision 12 of
openspec/changes/m2-authority-state-enforcement-planning/design.md).

Groundwork extension (not part of ECC or OpenSpec). Reads the Groundwork task ledger only (hooks/groundwork_tasks.py):
  - A task of this session that looks finished (status CHECKING, VERIFYING or DOCUMENTING, or the reply claims it is
    done while it is still executing) and is not DONE blocks the stop once, listing exactly what is missing: plan
    approval, checked tasks, declared verifications passed on the current code, a verified independent review with
    Must-fix 0 (captured from the reviewer subagent's own events, bound by agent_id), the task note.
  - The same state at the next stop (stop_hook_active, or the same digest of task, fingerprint and missing items) is
    allowed: the task's outcome is recorded as PARTIAL, its last verified status is kept, and it is not DONE. An
    honest BLOCKED or AWAITING_EXTERNAL task is never blocked.
  - An OpenSpec change whose tasks are all checked, uncommitted, and owned by no task blocks once and then allows.
No mandatory requirement is waived: pull requests and DONE stay gated by the task gate and `groundwork task complete`.

Nothing to gate (no repository, no open task) never blocks. A crash of this hook is turned into a block by the shell
fallback on its Stop entry (scripts/merge_settings.py).
"""
from __future__ import annotations
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# A missing or broken groundwork_shared.py fails this hook; the Stop entry's shell fallback then blocks finishing.
from groundwork_shared import dirty_change_names, openspec_location  # noqa: E402

CHECKBOX_UNDONE = re.compile(r"^[ \t]*-[ \t]*\[[ \t]\]", re.MULTILINE)
CHECKBOX_ANY = re.compile(r"^[ \t]*-[ \t]*\[[ xX]\]", re.MULTILINE)

# A reviewer must emit this short structured block (same shape/tolerance as the existing
# "Harness metadata" block groundwork_telemetry.py already parses) naming its verdict, its
# MUST-FIX count and the fingerprint it reviewed. Without it the review does not count (point 4).
REVIEW_RESULT_HEADING = re.compile(r"^\s*(?:#+\s*|\*\*)?REVIEW RESULT(?:\*\*)?\s*$", re.MULTILINE | re.IGNORECASE)
# Field names may contain a hyphen ("Must-fix") unlike the Harness metadata block's fields,
# which never do — the char class is widened from that block's parser accordingly.
REVIEW_RESULT_FIELD = re.compile(r"^\s*(?:[-*]\s*)?\**\s*([A-Za-z][A-Za-z -]*?)\s*\**\s*:\s*\**\s*(.*?)\s*$")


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
    unresolved = re.match(r"(\d+)|none\b", fields.get("unresolved", "").lower())
    if unresolved:
        result["unresolved"] = int(unresolved.group(1) or 0)
    if fields.get("findings"):
        result["findings"] = fields["findings"]
    if not re.match(r"(?:none|no|n/a)\s*(?:$|[-.,;:(–—])|\W*$", fields.get("owner decision", "").lower()):
        result["owner_decision"] = fields["owner decision"]
    return result


def deny(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))
    sys.exit(0)


CLAIM_RE = re.compile(r"\b(?:done|complete[d]?|finished|all set|ready (?:to merge|for review))\b", re.IGNORECASE)
CLAIM_STATUSES = ("EXECUTING", "CHECKING", "VERIFYING", "DOCUMENTING")
FINISH_STATUSES = ("CHECKING", "VERIFYING", "DOCUMENTING")


def stop_decision(data: dict) -> str | None:
    """The reason to block this stop, or None to allow it. Records PARTIAL on an allowed repeat."""
    import hashlib
    import groundwork_tasks as gt
    cwd = data.get("cwd") or os.getcwd()
    root = gt.repo_root(cwd)
    if not root:
        return None
    sid = str(data.get("session_id") or "")
    repeat = bool(data.get("stop_hook_active"))
    claim = bool(CLAIM_RE.search(str(data.get("last_assistant_message") or "")))
    mine = [t for t in gt.open_tasks(root) if sid and sid in t.get("sessions", [])]
    reasons = []
    owned = set()
    for t in gt.load_tasks(root):  # a DONE task still records its change (its checks and review are in the ledger)
        if t.get("change") and t.get("status") != gt.CANCELLED_STATUS:
            owned.add(t["change"])
    for t in mine:
        key = t["key"]
        if t.get("status") in ("BLOCKED", "AWAITING_EXTERNAL", "PLANNING", "APPROVED"):
            continue
        st = gt.advance(root, key) or t.get("status")
        t = gt.load_task(root, key) or t
        if st not in FINISH_STATUSES and not (claim and st in CLAIM_STATUSES):
            continue
        problems = gt.completion_problems(root, t) if st == "DOCUMENTING" else (
            gt.checks_problems(root, t) if st in FINISH_STATUSES else []) or []
        if st == "DOCUMENTING" and not problems:
            problems = [f"all evidence is in place; run: {gt.task_cli()} complete {key}"]
        if st == "EXECUTING":
            plan = gt.read_plan(root, t) if t.get("change") else None
            problems = ([f"tasks.md: {plan['tasks_done']}/{plan['tasks_total']} tasks checked"] if plan else []) + \
                gt.completion_problems(root, t)
        if not problems:
            continue
        fp = gt.fingerprint(root, {})
        digest = hashlib.sha256("\0".join([key, fp, *problems]).encode()).hexdigest()[:16]
        if repeat or t.get("last_stop_block") == digest:
            def partial(r, d=digest):
                r["outcome"] = gt.PARTIAL
                r["last_stop_block"] = d
                gt.add_history(r, "stop-allowed", "PARTIAL: finished without DONE evidence; last status kept")
            gt.update_task(root, key, partial)
            continue
        gt.update_task(root, key, lambda r, d=digest: r.update(last_stop_block=d))
        reasons.append(f"{key} ({st}) is not DONE:\n" + "\n".join(f"  - {p}" for p in problems[:8]))
    try:
        unowned = [c for c in find_complete_unreviewed_changes(cwd) if c not in owned]
    except Exception as exc:
        unowned = []
        reasons.append(f"the review gate could not check this repository's OpenSpec changes ({type(exc).__name__})")
    if unowned and not repeat:
        reasons.append(f"OpenSpec change(s) [{', '.join(unowned)}] have every task checked but no Groundwork task "
                       "records them, so their checks and review cannot be confirmed. Name the ticket key in a prompt "
                       "so the task is recorded, or say plainly that this work is unverified.")
    if not reasons:
        return None
    return ("require_material_review: " + "\n".join(reasons) +
            "\nFinish the missing items within the approved scope. If something outside your control prevents it, "
            f"record it ({gt.task_cli()} block <KEY> \"<reason>\") and report the task as BLOCKED or PARTIAL; the "
            "next stop is allowed and the task is not DONE.")


def main() -> None:
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError("hook input must be a JSON object")
    except Exception:
        sys.exit(0)
    reason = stop_decision(data)
    if reason:
        deny(reason)
    sys.exit(0)


if __name__ == "__main__":
    main()
