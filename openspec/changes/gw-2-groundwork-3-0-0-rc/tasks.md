# Tasks: Groundwork 3.0.0-rc.2 — Core foundation (C1–C7)

Order is binding within a phase; Phases 3–4 never block Phases 1–2. Every control or state change starts with a regression test that fails on rc.1 (`v3.0.0-rc.1`) or on the previous phase, covering negative cases, bypass forms and ordering variants. Two failed fix attempts on one problem → stop and report. Develop in this worktree and an isolated `CLAUDE_CONFIG_DIR` profile only; the installed rc.1 and `~/.claude-backups/` stay untouched. One consolidated independent review at the end, then targeted corrections and a delta review if needed. Nothing is committed, pushed, tagged, released or installed without the owner's go-ahead.

## 0. Planning

- [x] 0.1 Phase 1 plan approved by the owner in Plan mode (2026-12-09, earlier plan)
- [x] 0.2 Native interface check against the docs and client 2.1.316 (design §4)
- [x] 0.3 This consolidated OpenSpec change; `openspec validate --strict`
- [x] 0.4 Owner approves this plan (Plan mode) and GW-2 in the ledger (`groundwork task approve GW-2`, owner's terminal)

## 1. Phase 1 — C1 acceptance, C2 multi-repo gates, Defect C

Done under the earlier approved plan, uncommitted in this worktree:

- [x] 1.1 `tests/test_acceptance_repo_gates.py` written first; 57 failed / 15 passed on rc.1 (AC19 reproduction kept)
- [x] 1.2 Plan parser: `(repo:)` tags, `## Acceptance` items, `each:` expansion, plan errors
- [x] 1.3 Home-plan resolution for the same key in a declared repository; inherited approval
- [x] 1.4 Scoped `evidence_state` / `checks_problems` for PR create, push and state change; zero-check refusal; `pre` items
- [x] 1.5 Runner: acceptance commands with `expect:`, redacted matched line; repository check per runner call
- [x] 1.6 `--observe` and owner-only `waive`
- [x] 1.7 Acceptance state: digest, approval revision, merge timing, `paths:` invalidation, pending
- [x] 1.8 Completion gate for schema-5 approvals; schema-4 warning; per-repository merged-head checks
- [x] 1.9 Defect C refusal folded into the commit-first refusal
- [x] 1.10 Reporting: status part, show table, `status --json` acceptance block, `acceptance-report`
- [x] 1.11 Schema 4 → 5 with `.schema4.bak`; rollback to rc.1 tested
- [x] 1.12 Guidance edits (`skills/plan`, `skills/validate`, `skills/status`, `agents/reviewer.md`, `docs/TASK-LIFECYCLE.md`, `docs/VALIDATION.md`) and permission-boundary probes for `task waive`

Remaining:

- [x] 1.13 `req:` (linked requirement) and `needs:` (prerequisite items, WAITING until they pass); tests for both
- [x] 1.14 Phase 1 regression: all test files pass

## 2. Phase 2 — C3 one task per session

- [ ] 2.1 `tests/test_task_session.py` first: unrelated request blocked in a bound session; a second key named as work blocked; a key only referenced creates no task; questions and continuations pass; recovery binding by key + continuation; legacy multi-bound session keeps rc.1 resolution with a warning; PreToolUse cannot use another task's approval or evidence (AC07, AC08)
- [ ] 2.2 `session_owner` in the record; `intake`/`on_prompt` block via UserPromptSubmit `decision: "block"` with the new-session action (`claude "<request>"` or a new Desktop session)
- [ ] 2.3 `bound_task` resolves the session owner's task; gate attribution uses it
- [ ] 2.4 Docs: one task per session, worktrees isolate files only

## 3. Phase 3 — C4 workflow tracker

- [ ] 3.1 `tests/test_workflow_status.py` first: projection versioned; steps and substeps from `tasks.md` with repo tags; derived states (PENDING … UNKNOWN) including backward moves on stale evidence; file reads never move a step; checkpoint start/done/block; agent-reported vs verified kept apart (AC09, AC10)
- [ ] 3.2 `status_json` and `groundwork task step KEY N.M start|done|block`
- [ ] 3.3 Terminal fallback: `status KEY` prints the step tree (AC11)
- [ ] 3.4 `hooks/groundwork_mod.js` + `hooks/hooks.json` `modules`: `session.start` pane, `/gw-status` command, refresh on `turn.complete`/agent events and a 15 s timer, render from cache, stale indicator, `ui.press` toggles; read-only
- [ ] 3.5 Isolated-profile check on 2.1.316 (CLI and Desktop): pane matches `status --json`, survives compaction and restart, no model calls during refreshes (AC09, AC10, AC12); if Mods fail, record the limitation and leave the Mod disabled

## 4. Phase 4 — C5 handover, C7 telemetry, C6 routing profile

- [ ] 4.1 `tests/test_subagent_handover.py` first: assignment frame injected for bound agents; `HANDOVER RESULT` parsed into `handovers[]`; missing block → unknown; `SendMessage` to a completed agent denied without `Follow-up:` reason; duplicate step assignment warned; reviewer freshness unchanged (AC13, AC14)
- [ ] 4.2 Implement C5 in `on_subagent_start` / `on_subagent_stop` / gate SendMessage branch
- [ ] 4.3 `tests/test_usage_telemetry.py` first: task attribution; model/effort recorded only when present; compaction count; `turn_usage` dedup by turn id; turn totals not summed with steps; occupancy separate; missing → UNKNOWN (AC17)
- [ ] 4.4 Implement C7 in `groundwork_telemetry.py`, `task_metrics`, the Mod `turn.complete` writer, and the read-only `groundwork telemetry inventory` report
- [ ] 4.5 C6 `routing.profile` (`baseline` default, `hybrid` opt-in): Mod `agent.spawn` model override for non-critical agents only; reviewer, forks and critical agents untouched; requested vs actual recorded; tests that routing never changes permissions, approvals, review or validation (AC15, AC16)
- [ ] 4.6 Isolated-profile comparison of `hybrid` vs Opus-medium baseline on the same fixture tasks; report only, default unchanged
- [ ] 4.7 Docs: `docs/CONTEXT-ENGINEERING.md` (compaction window source and precedence), routing profile, handover contract

## 5. Phase 5 — Integrated validation and release

- [ ] 5.1 Version 3.0.0-rc.2 in `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `CHANGELOG.md` (already applied in Phase 1 WIP; update the entry for C3–C7)
- [ ] 5.2 One consolidated regression run (all Verification commands)
- [ ] 5.3 Isolated-profile install of rc.2 and `setup.sh --rollback` to rc.1; 2.6 backups untouched (AC18)
- [ ] 5.4 One independent review on the final fingerprint; targeted corrections and delta review if needed
- [ ] 5.5 Owner go-ahead to commit, push and open the PR (owner)
- [ ] 5.6 Owner installs rc.2; live pilot evidence on a real Jira task (AC20, owner-authorised)

## Verification

- `python3 tests/test_authority.py`
- `python3 tests/test_task_lifecycle.py`
- `python3 tests/test_evidence_continuity.py`
- `python3 tests/test_permission_boundaries.py`
- `python3 tests/test_release_candidate.py`
- `python3 tests/test_acceptance_repo_gates.py`
- `python3 tests/test_task_session.py`
- `python3 tests/test_workflow_status.py`
- `python3 tests/test_subagent_handover.py`
- `python3 tests/test_usage_telemetry.py`
- `claude plugin validate .`
- `openspec validate gw-2-groundwork-3-0-0-rc --strict`

## Acceptance

- A1 The infrastructure repository's PR is not blocked by the other repository's checks
  - req: AC01
  - stage: pre
  - observe: fixture result in `tests/test_acceptance_repo_gates.py` test_cross_repo_scoping, then the pilot PR gate output
- A2 Cross-repository checks and reviews cannot be skipped or attributed to another repository
  - req: AC02
  - observe: negative cases in test_cross_repo_scoping and test_completion_gate (wrong checkout refused, missing repo checks block completion)
- A3 Post-deployment checks do not block pre-merge PR creation
  - req: AC03
  - observe: test_placeholder_items_and_runtime_pre and test_pending_events results
- A4 Required acceptance criteria prevent a false verified DONE
  - req: AC04
  - observe: test_completion_gate result (complete refused until every item passed, observed or waived)
- A5 Invalid, stale, failed or fabricated evidence cannot pass
  - req: AC05
  - observe: test_evidence_invalidation and test_runner_and_waiver_bypass results
- A6 The acceptance runner cannot bypass authorization controls
  - req: AC06
  - observe: test_runner_and_waiver_bypass and `tests/test_permission_boundaries.py` waive probes
- A7 An unrelated task cannot inherit another task's session, approval or evidence
  - req: AC07
  - observe: `tests/test_task_session.py` results
- A8 Related subtasks and repositories stay on the same approved task
  - req: AC08
  - observe: `tests/test_task_session.py` continuation and cross-repo cases
- A9 The tracker shows completed, active, remaining and blocked work accurately
  - req: AC09
  - env: isolated profile, client 2.1.316
  - observe: pane screenshot compared with `groundwork task status GW-2 --json` at the same time
- A10 Progress survives compaction, restart and session recovery
  - req: AC10
  - env: isolated profile
  - observe: pane and `status --json` before and after `/compact`, a client restart and a resumed session
- A11 A failed UI or missing Mod does not affect execution or enforcement
  - req: AC11
  - observe: `tests/test_workflow_status.py` fallback case and an isolated-profile run with the Mod disabled
- A12 Display refreshes make no model calls
  - req: AC12
  - env: isolated profile
  - observe: `turn_usage.jsonl` shows no turns during pane refreshes over a 5-minute idle window
- A13 Completed subagents hand over without polling or resumed execution
  - req: AC13
  - observe: `tests/test_subagent_handover.py` results
- A14 Independent review quality, freshness and recognized-reviewer enforcement unchanged
  - req: AC14
  - observe: `tests/test_authority.py` and `tests/test_subagent_handover.py` reviewer cases
- A15 Actual model routing matches the configured policy on the supported client
  - req: AC15
  - env: isolated profile
  - observe: routing records (requested vs actual model per agent) for a `hybrid` run and a baseline run
- A16 Routing cannot weaken permissions, review or safety requirements
  - req: AC16
  - observe: `tests/test_usage_telemetry.py` routing cases
- A17 Usage measurements are traceable, attributed and not double-counted
  - req: AC17
  - observe: `tests/test_usage_telemetry.py` results and one isolated-profile session's `turn_usage.jsonl` against the client's `/cost` view
- A18 RC1 behaviour, active records, installation health and rollback stay compatible
  - req: AC18
  - observe: full regression output, test_schema5_rollback_to_rc1, isolated-profile install and `setup.sh --rollback` output
- A19 Both RC1 defects reproduced before the fix and proven fixed after
  - req: AC19
  - observe: rc.1 failing output of `tests/test_acceptance_repo_gates.py` and the passing rc.2 output
- A20 Real Jira pilot evidence shows functional correctness and fewer avoidable interventions
  - req: AC20
  - stage: post
  - observe: acceptance report of the pilot task after the owner installs rc.2

## Outcome

- pr: merged
