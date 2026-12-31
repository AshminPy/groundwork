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

DECISION            Second review round: on case-insensitive filesystems (macOS, Windows defaults) the gate compares protected paths and config names case-insensitively (`_fold` in `under()`, `check_file` and `_touches_protected`), so `~/.CLAUDE/groundwork/state/RECEIPTS/…` is the receipt store; this also closes the same case gap for the ledger, hooks and settings. (The `runtime` rule of this round was replaced by the owner's decision below.)
EVIDENCE            Security re-review reproduced the case variant on APFS (same inode, write allowed); code re-review reproduced `evidence: repo, tests, runtime · validation: verified` blocked after a local run. Both now covered in `test_review_findings`.
WHY                 Case folding errs toward asking or denying; a case-sensitive APFS volume only gets stricter. Groundwork's own metadata example lists `runtime` for local checks.
TRADEOFFS           On a case-sensitive macOS volume, a distinct `.CLAUDE` folder would also be treated as protected.
VALIDATION METHOD   `tests/test_evidence_receipts.py`, `tests/test_permission_boundaries.py`; the full suite.
UNCERTAINTY         None.

DECISION            `runtime` / `environment` evidence is local execution: it needs a successful command on the current code, like `tests`, and never makes a live-system claim. Live claims come only from the live kinds (`live`, `cloud`, `cluster`, `logs`, `metrics`, `traces`, `api`, `mcp`), which need a fresh live receipt from this turn or the freshness window, naming each identifier under `Resource / environment` (owner decision, Option A).
EVIDENCE            Third security review of ff794fc: a `runtime` reply whose Resource line named a local path was blocked as a live claim, because any identifier there turned `runtime` live. Two fixes of that classification had already failed review, so the owner chose the rule.
WHY                 The metadata example and everyday use list `runtime` for local checks; a live claim should be stated with a live kind so the check is unambiguous.
TRADEOFFS           A reply that verified a live system but labels it only `runtime` is checked as a local run; it must name a live kind to be checked against live receipts.
VALIDATION METHOD   `test_review_findings` and `test_live_enforcement` in `tests/test_evidence_receipts.py`: runtime with a project, a local path or an install path passes on a fresh command receipt; runtime after the code changed is blocked; each live kind naming a target without a live receipt is blocked.
UNCERTAINTY         None.

DECISION            Fourth security review: file tools are denied under all of `groundwork/state/` (receipts, turn markers, staged prompts) and ask before changing `groundwork/config.json`, since both decide freshness; `gh -R/--repo … pr ready` is parsed with the same value-flag skipping as `gh pr create`; a live target matches only a whole token or a whole `/`, `_`, `:` or `@` segment of a receipt's target.
EVIDENCE            Security review of ec26eef (3 MUST FIX), each reproduced: `gh -R o/r pr ready 7` passed with no receipt; Write to `state/turns/s1.json` and `config.json` needed no decision; a receipt for `my-proj-10` backed a claim on `my-proj-1`.
WHY                 Freshness inputs are evidence too; the same command must be checked however its flags are ordered; a near-miss project id is a different system.
TRADEOFFS           Editing Groundwork's config with a file tool now asks.
VALIDATION METHOD   The "security review 4" block in `test_live_enforcement` (`tests/test_evidence_receipts.py`).
UNCERTAINTY         A Bash interpreter that builds a protected path from pieces is not detected (text matching, documented same-user limit).

DECISION            A command run inside a repository records that repository and its revision even when its target is a live system (`terraform validate`, `helm lint`, `docker build`), so it can back code checks and MATERIAL verification; its live target is unchanged.
EVIDENCE            Code review of 9e82f53 (1 MUST FIX): `build_receipt` gave such commands no revision, so `receipt_completion_problems` refused every MATERIAL task verified with them.
WHY                 These are the normal local checks of IaC and container repositories; the code they ran on is known.
TRADEOFFS           A live-shaped command run in a repository (e.g. `curl` in a test chain) also counts as a command on that code, as any local command does.
VALIDATION METHOD   `terraform validate` and `helm lint` keep the revision and complete a MATERIAL verification (`tests/test_evidence_receipts.py`).
UNCERTAINTY         Which subcommands reach a remote system is not modelled; live targets stay program-based.

DECISION            Outside a repository, a verified code claim still needs a fresh successful tool result this turn or within the live window (a command for `tests`/`runtime`), since there is no revision to compare.
EVIDENCE            Security review of b79adc1 (1 MUST FIX): with the session cwd not a repository, `tests` / `repo` claims passed with a failed run or an empty store.
WHY                 Design decision (3) judges every verified claim; a session started in a folder of clones is common.
TRADEOFFS           Such a claim is backed by any fresh command, not one tied to code it cannot identify.
VALIDATION METHOD   The three "outside a repository" checks in `tests/test_evidence_receipts.py`.
UNCERTAINTY         None beyond the documented local-run trade-off.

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
