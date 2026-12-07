# Proposal: M3 — Evidence, review and continuity

C IDs: C05 (evidence-backed reasoning, reviewer citation check), C06 (validation evidence, first-pass failures, review), C08 (continuity, Obsidian note, status), C09 (quality metrics). C04/C07 are used as M2 delivered them and are not redesigned.
Blueprint: `docs/GW-3.0.md` §4 C05/C06/C08/C09, §6 M3, §7 T09–T14. Baseline: M2 revision 3, conditionally accepted (owner, 2026-12-07; `docs/GW3-M2-EXIT-REPORT.md` § Status). M2 Desktop rows still open are M4 release criteria and are not part of M3.

## Why

M2 enforces the boundaries. The evidence the boundaries read is still thin:

- **Failed validation runs can disappear** (M2 Limitation 3, carried into M3): a declared check inside `cmd; other`, `cmd | tail` or `cmd || …` is not recorded, so a failing run leaves no failure in the ledger (`hooks/groundwork_task_gate.py:1048` `verification_match`).
- **First-pass failures are not retained**: a failing run is removed from `task.failures` once it passes (`hooks/groundwork_tasks.py:935`), and run history is capped. A MUST_FIX review is outweighed by a later approving review. C06/C09 require a corrected defect to remain recorded as a first-pass failure.
- **PR and outcome evidence is a URL only**: `record_pr` (`groundwork_task_gate.py:1631`) stores the PR URL; leaving AWAITING_EXTERNAL needs only a non-empty `external` list, and `complete` does not check the PR. T10 requires that a pending PR, pending deployment or failed runtime check never becomes DONE.
- **Resume relies on advisory text**: the brief (`hooks/groundwork_brief.py`) records no task key, status, approval or fingerprint. The SessionStart task view is advisory. C08/T11 require that a fresh session resumes the correct task and cannot reuse another task's approval.
- **The note check is existence plus key** (`groundwork_tasks.py:1408` `note_ref_problem`): it has no read-back of required content, no vault check and no redaction check (C08/T12).
- **Telemetry has no task view** (`hooks/groundwork_telemetry.py`): it records no task key, outcome, review result, first-pass failure, elapsed time or source for missing values (C09/T14).
- **Reviewer citations are not checked** (C05): the reviewer is not asked to confirm critical external claims against the cited source.

## What Changes

- **Verification evidence.** A thin check runner in the existing task CLI (`groundwork task check <KEY> -- <declared command>`) runs the declared command once, leaves its output unchanged and records its actual exit status and fingerprint through the existing `record_verification`, wherever it runs, including inside compound commands. It is not an execution framework. Standalone declared runs stay captured by the hook as in M2. A declared command run inside a compound command without the runner is recorded as an unattributed run: never a pass, and a failure when the tool call fails.
- **First-pass failures.** A durable, uncapped `first_pass` list on the task: the first failing declared run after approval and every valid review with Must-fix > 0. Repair never removes an entry.
- **Reviewer citation check (C05).** The reviewer definition requires, for each critical external claim, the opened source and a short supporting quote or observation, and a MUST_FIX when a conclusion is unsupported. No hook parses citations.
- **External outcome evidence (OD2).** An opened validated PR moves the task to AWAITING_EXTERNAL. DONE requires the applicable merge, deployment and runtime verification declared in `## Outcome` (`pr: merged` by default when a PR is used; `check: <command>` for deployment or runtime verification) and the verified note. The PR record stores repository, number, URL and head commit; each outcome needs an observed read-back (`gh pr view --json …` output for that PR, or the declared check passing), not a CLI flag.
- **Fresh reviewer per round (OD1).** Each review round dispatches a new `groundwork:reviewer`; `SendMessage` to a recorded reviewer is denied with the next action.
- **Resume continuity.** The brief snapshot gains the task key, status, approval revision and fingerprint as data. On SessionStart (startup, resume, compact) the open-task view re-reads the ledger and repository state and states what changed. Gates keep reading only the ledger, so a brief cannot authorize anything. Tests cover cross-task approval reuse after compaction.
- **Task note read-back (OD3).** Vault roots come from `GROUNDWORK_NOTE_VAULTS` in the owner's own settings (precedent: `GROUNDWORK_REVIEWERS`); `groundwork doctor` lists Obsidian's registered vaults for the owner to confirm; no private path in the repository. Completion requires the note to be in a configured vault, contain the task key and the required sections, name the final commit or PR from the ledger, be written after the last evidence, and contain no secret pattern. If the vault is unavailable, the task stays incomplete.
- **Status skill.** `/groundwork:status` shows status, next action, owner action needed, PRs and evidence from the ledger.
- **Quality metrics.** A task metrics record written on each terminal transition: outcome, elapsed time, verification and review counts, first-pass failures, owner prompts after approval, compaction events and tokens where the transcript exposes them, each with its source or `unknown`.

## Non-goals

- M2 Desktop acceptance rows and Desktop routing inconsistencies (M4 release criteria).
- Scope binding, scope gate and the other capabilities deferred after Core (M2 design § Deferred security capabilities).
- New Jira, GitHub or deployment integration; a dashboard; external telemetry export.
- A claim scanner on responses, a general Bash parser, a second ledger.
- Changing the M2 approval model, review allowlist or routing classifier. The S5 classification gap is an M4 release criterion (`docs/GW-3.0.md` § 6).

## Capabilities

### New Capabilities
- `verification-evidence`: trusted check runner, unattributed compound runs, first-pass failure record.
- `review-quality`: reviewer citation check, first-pass review findings, fresh reviewer per round.
- `external-outcome`: declared outcomes, PR record, read-back before VERIFYING and DONE.
- `resume-continuity`: task state in the brief, resume verification, no cross-task reuse.
- `task-note`: note read-back, vault, required content, redaction.
- `task-status`: `/groundwork:status`.
- `quality-metrics`: task metrics record with sources.

### Modified Capabilities
- None in the accepted specs. M2 deltas (`review-evidence`, `task-state`, `enforcement-boundaries`) are extended through the new capabilities above, not rewritten.

## Impact

- Code: `hooks/groundwork_tasks.py`, `hooks/groundwork_task_gate.py`, `hooks/groundwork_brief.py`, `hooks/groundwork_session_snapshot.py`, `hooks/groundwork_telemetry.py`, `scripts/groundwork_cli.py` and `groundwork_tasks.py` (check runner, status), `agents/reviewer.md`, `skills/plan/SKILL.md` (`## Outcome`), new `skills/status/`.
- Ledger: schema 4 (additive fields `first_pass`, `outcomes`, `pr`), migrated in place with backup, as M2 did.
- Tests: `tests/test_task_lifecycle.py`, `tests/test_authority.py`, `tests/test_review_independence.py`, `tests/test_task_brief.py`, `tests/test_telemetry.py`, plus fixture runs for T10–T13.
- Hooks: no new event types expected; PreCompact and SessionStart are already registered (verify in task 1).
- Dependencies: none new. Claude Code version floor unchanged unless task 1 finds otherwise.
- Live `~/.claude` unchanged; all tests on the isolated profile.
