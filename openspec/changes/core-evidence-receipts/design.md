# Design: evidence receipts back material conclusions

## Context

`hooks/groundwork_task_gate.py` already records verification runs, reviews and sensitive operations on open tasks (`record_verification`, `record_review`, `record_operation`, `evidence_state` in `hooks/groundwork_tasks.py`). `hooks/groundwork_reply_check.py` already checks the reply's format at Stop. Nothing tied a reply's claims to tool results. This change adds one receipt per tool result and checks claims against them.

## Hook documentation

- SOURCE https://code.claude.com/docs/en/hooks · read 2026-12-30 · CLAIM PostToolUse input has `tool_name`, `tool_input`, `tool_response`, `tool_use_id`; PostToolUseFailure has `error` and does not fire for calls rejected before execution.
- SOURCE https://code.claude.com/docs/en/hooks · read 2026-12-30 · CLAIM Stop input has `stop_hook_active` and `last_assistant_message`; `decision: "block"` with `reason` keeps Claude working.

## Decisions

DECISION            Record receipts in the existing PostToolUse handler of the task gate (registered with matcher "", `scripts/merge_settings.py:97`), before its early returns, wrapped so a failure never affects the tool result.
EVIDENCE            `on_post` in `hooks/groundwork_task_gate.py`; the PostToolUseFailure entry has matcher `Bash`, so failures of other tools are seen only through `tool_response` error flags.
WHY                 No new hook registration. Rejected: a separate hook file (another registration and install step).
TRADEOFFS           Failed non-Bash calls whose response carries no error flag are recorded as `ok`; they still need the right target and revision to back a claim.
VALIDATION METHOD   `tests/test_evidence_receipts.py` receipt cases.
UNCERTAINTY         The exact error flags in `tool_response` vary per tool (`is_error`, `isError`, `interrupted` are read).

DECISION            The revision is HEAD plus `fingerprint()`, cached behind a signature of HEAD, `git status --porcelain -z` and the size and mtime of each changed file.
EVIDENCE            `fingerprint` takes about 0.7 s on this repository (`python3 hooks/groundwork_tasks.py fingerprint`, 2026-12-30); a read changes none of the signature's inputs.
WHY                 Reuses the content fingerprint every gate already compares (reviews, verifications, CI). Rejected: HEAD alone (misses uncommitted edits); hashing on every call (too slow for reads).
TRADEOFFS           A content change that keeps a file's size and mtime is not seen until the next status change (same limit as git's own stat cache).
VALIDATION METHOD   "revision changes with the content" and stale-code cases in `tests/test_evidence_receipts.py`.
UNCERTAINTY         None material.

DECISION            Claims are read structurally from the reply contract (`output-contract.md`): metadata `validation:` and `evidence:` fields, the `Evidence & references` section, the Technical details `Resource / environment` field. Whether a claim is about a live system comes from the metadata evidence kinds alone; the `Resource / environment` field only names the target a live claim must match, using identifier-shaped tokens (containing a digit, `-`, `_`, `.` or `/`; bare version numbers are skipped). A local value there (a path, a tool version) is never a live claim. `runtime` / `environment` are live only when a target is named there; otherwise they claim a local run and need a successful command on the current code.
EVIDENCE            `parse_metadata` in `hooks/groundwork_telemetry.py`; `EVID_HEAD`, `TECH_HEAD`, `SECTION_END`, `CITATION` in `hooks/groundwork_reply_check.py`.
WHY                 The contract already asks for these fields, so no new reply format exists. Rejected: matching words such as "verified" or "works" in prose (lexical, easy to miss or trip).
TRADEOFFS           A reply that claims evidence only in prose, outside the contract fields, is not checked.
VALIDATION METHOD   Stop and live cases in `tests/test_evidence_receipts.py`.
UNCERTAINTY         None.

DECISION            The freshness window is `evidence.live_fresh_minutes` in `$CLAUDE_CONFIG_DIR/groundwork/config.json`, default 30; an invalid value uses the default.
EVIDENCE            Precedent: the top-level `workday` object read by `scripts/groundwork_day.py`.
WHY                 Fail-open for a Stop check: a broken value must not block every reply.
TRADEOFFS           A typo silently keeps 30 minutes (the block message names the window in use).
VALIDATION METHOD   Config cases in `tests/test_evidence_receipts.py`.
UNCERTAINTY         None.

DECISION            Completion and pull requests reuse receipts. A task or session with no receipts at all (recorded before this change, or with receipts switched off) is not judged by the receipt rule.
EVIDENCE            `complete` and `check_pr_review` in the ledger and gate; existing tests complete tasks and open PRs without receipts.
WHY                 Compatibility with tasks and sessions that predate receipts. `gh pr ready` had no local check (`docs/PERMISSIONS.md`), so it gets the receipt rule only, not the review gate.
TRADEOFFS           Deleting the session's receipt file skips the PR rule; the GitHub `review-check` workflow still checks every PR.
VALIDATION METHOD   Protected-transition cases in `tests/test_evidence_receipts.py`.
UNCERTAINTY         None.

DECISION            Review fixes (independent code and security review of the first version): (1) file tools may not write the receipt store (`check_file`), as for the ledger; (2) a command's receipt belongs to the directory a literal `cd DIR` / `pushd DIR` prefix moves it to; (3) a session with no receipt store while tools ran is not judged at Stop (receipts off or unreadable), but a verified claim with no tools at all is; (4) each recorded verification carries the receipt of the tool call it was read from, and MATERIAL completion needs that receipt to be successful on the current code, so the gate's existing command matcher decides which run counts and no cap evicts it; the task keeps command receipts only.
EVIDENCE            Review findings reproduced in `tests/test_evidence_receipts.py` `test_review_findings` (12 of its checks fail on the first version, all pass now).
WHY                 Matching receipt command text again would duplicate `verification_match` in the gate and miss `cd repo && cmd`; linking the verification to its own receipt reuses it.
TRADEOFFS           Receipts written by Bash still need the owner's approval (protected path), not a hard deny, as for the ledger.
VALIDATION METHOD   `test_review_findings`; the full suite.
UNCERTAINTY         None.

DECISION            Second review round: on case-insensitive filesystems (macOS, Windows defaults) the gate compares protected paths and config names case-insensitively (`_fold` in `under()`, `check_file` and `_touches_protected`), so `~/.CLAUDE/groundwork/state/RECEIPTS/…` is the receipt store; this also closes the same case gap for the ledger, hooks and settings. `runtime` / `environment` evidence is a live claim only with a named Resource / environment target, else a local run.
EVIDENCE            Security re-review reproduced the case variant on APFS (same inode, write allowed); code re-review reproduced `evidence: repo, tests, runtime · validation: verified` blocked after a local run. Both now covered in `test_review_findings`.
WHY                 Case folding errs toward asking or denying; a case-sensitive APFS volume only gets stricter. Groundwork's own metadata example lists `runtime` for local checks.
TRADEOFFS           On a case-sensitive macOS volume, a distinct `.CLAUDE` folder would also be treated as protected.
VALIDATION METHOD   `tests/test_evidence_receipts.py`, `tests/test_permission_boundaries.py`; the full suite.
UNCERTAINTY         None.

## Architecture checks

- Likely to change: the live-command and identity-flag sets, the evidence-type words (module constants).
- Dependency failure: unreadable receipts or git → the Stop check (when tools ran) and the PR rule fail open; completion still applies the existing evidence rules.
- Operator view: the session store `$CLAUDE_CONFIG_DIR/groundwork/state/receipts/<session>.jsonl`; receipts on the task in `groundwork task show`'s record.
- Security boundary: receipts hold the command line (clipped to 300 characters) and target identity, never tool output; the store is owner-only (0600 in a 0700 directory). Receipts are written only by the hook: file tools are denied the store, and a Bash write there asks the owner.
- Rollback: revert the commit; receipts files are ignored by older code.
- Scale and cost: one append per tool call; the fingerprint is cached; the store rotates at about 300 receipts and expires after 8 days.

## Verification

- `python3 tests/test_evidence_receipts.py`
- `python3 tests/test_reply_check.py`
- `python3 tests/test_task_lifecycle.py`
- `python3 tests/test_permission_boundaries.py`
- `openspec validate core-evidence-receipts --strict`
- `python3 scripts/check_test_isolation.py --only test_evidence`
