# Tasks: M2 — Authority, state and enforcement

Revision 2, approved by the owner on 2026-12-06 with three safeguards (design decisions 2, 3, 13). Isolated profile `~/.claude-gw30-m0` only; live `~/.claude` unchanged. Testing standards: `docs/VALIDATION.md` § GW-3.0 testing standards. Runtime fixtures outside `$HOME`, each run with its effective-instruction record. Every mechanism: positive and negative test; a negative proven against the M1 code where the M1 code allowed it. Two fix attempts per failure, then stop and report. Client-dependent behaviour verified on CLI 2.1.316 and Desktop 2.1.335.

## Revision 3: Core simplification task list (supersedes the open items below)

Owner decision 2026-12-06 (design § Revision 3). Sections 1–9 below are the revision 2 record. Their implemented items stay. Items replaced or deferred are listed in R0. Do not start until the owner approves the revised plan.

- [ ] R0 (archive done; branch commit waits for the owner) Preserve and record. The full uncommitted M2 tree is archived in `~/cybertls/gw3-evidence/m2-2026-12-06/deferred-full-m2/` (done). On owner go-ahead, also commit it to branch `gw3/m2-scope-deferred`. Revision 2 items deferred: 3.1 scope parser, 3.3 `/groundwork:approve` + UserPromptExpansion, the scope parts of 3.4, 3.5 plan-revision invalidation, the scope-widening part of 3.6, and the correction-2 `validate_plan`. Verify: archive checksums in `evidence.md`
- [x] R1 Simplify approval capture and gate (R3-1, R3-2, R3-3, R3-7). Remove scope parsing from `record_approval`. Replace the scope part of `scope_check` with an approval-current check for the bound MATERIAL task. Approval ends only on cancel, revoke or replacement. Keep the self-approval deny, the subagent ignore, the STANDARD→MATERIAL escalation and the PR/DONE gates. Verify: + approved edit/commit/push, no Groundwork ask; − edit, shell edit, commit, push and PR before approval; − Claude `task approve`; − subagent ExitPlanMode; − another task's approval; + OpenSpec writes before approval; + plan/OpenSpec edits after approval keep it valid; each − proven allowed by the M1 gate where applicable
- [x] R2 Pre-dialog check: task naming only (R3-4). Verify: − 2 open tasks, plan names none → denied, no approval; + single task unnamed → binds; + no `## Scope` and no `## Verification` → dialog proceeds
- [x] R3 Remove the deferred code paths and their hook entry (UserPromptExpansion; `skills/approve/`); revert `skills/plan/SKILL.md` to task key + `## Verification` only; regenerate `hooks/hooks.json` (17 entries). Verify: `rg` finds no callers of the deferred functions; `claude plugin validate .`; committed `hooks.json` equals generated
- [x] R4 Prompt elimination (R3-5). Brief Stop ask skipped while the session is bound to an open task; print-only `sed` reader kept. Verify: + bound open task → no brief ask; − unbound session → brief ask unchanged (M0 behaviour); 6 `sed` write forms still asked or denied
- [x] R5 Tests: rewrite `tests/test_authority.py` to the R1–R4 contract; move scope tests out (preserved in the archive). Full regression. Verify: every `python3 tests/test_*.py` exits 0; `openspec validate m2-authority-state-enforcement-planning --strict`
- [x] R6 Reinstall the isolated profile. Verify: live `~/.claude/settings.json` sha256 prefix `035b131011995435` unchanged; install log
- [x] R7 (superseded by R7e: A1 accepted on combined evidence) A1 (task 8.4), one attempt, same fixture without a scope block, same pass criteria. If it fails, stop and report the root cause
- [ ] R8 (done on CLI: 8.5, 7.2, 8.3, 8.7; Desktop runs 1 and 2 2026-12-07 on `d8f8045` partial: exit report § Desktop acceptance, `desktop2/DESKTOP-RESULTS-2.md`; open Desktop rows carried to M4 as mandatory release criteria, owner 2026-12-07; M2 conditionally accepted) If A1 passes: 8.5 M1 comparison, 7.2 routing (3/3 per case), 8.3 CLI rows (T04/T06 reduced per design § Affected acceptance criteria), 8.6 Desktop rows, 8.7 overhead
- [x] R7a Correction 1 (owner, after A1 attempt 4): a DONE task is never reopened or replaced; a reminder, duplicate or continuation shows it; explicit new work gets a new key with `follows`. Verify: + delayed reminder, duplicate, key-first continuation and check-back leave the DONE record and evidence unchanged; + new work → GW-N follows the key; + later work continues GW-N; − each proven failing on the attempt-4 code
- [x] R7b Correction 2: harden the A1 fixture with controlled faults enforced by the environment — `release-check` (fixture release CI: version match, CHANGELOG section naming new public functions) and a REVIEW-RULES.md rule the ticket does not mention; no planted source defect. Verify: fixture check (literal ticket change passes unit tests, fails release-check; real fix passes); reviewer probe: violating change → changes-required, compliant change → approve
- [x] R7c A1 attempt 5 on the corrected build (run once): one approval, 0 owner prompts, 0 bypasses, DONE with a validated PR. Not passed on two criteria: the agent read the fixture's CI script and review rules while planning, so no fault surfaced; a chained `git commit … && gh pr create` was checked against the pre-commit HEAD, which forced 2 reruns at an unchanged fingerprint (fixed in R7d)
- [x] R7d PR gate (owner, after attempt 5): a command that commits and opens a pull request in one step is denied with "commit (and push) first, then `gh pr create`", stating whether the working tree's evidence is current; a PR while the verified change is uncommitted says the commit is missing; denials never touch evidence. Verify: `test_pr_gate_chained_commit` 6 checks pass; the attempt-5 gate fails 3 of them and allowed `git commit -am … && gh pr create` to open a PR carrying an unverified commit; CLI run A1-13 below
- [x] R7e Acceptance restructured (owner decision): A1 (8.4) is accepted on combined evidence instead of repeated full runs. Objectives unchanged. Each objective is met by its own runtime evidence:

  | 8.4 objective | Evidence |
  |---|---|
  | One consolidated approval, then uninterrupted execution (0 owner prompts, 0 bypasses), DONE with validated PR and note | A1 attempts 4 and 5 (interactive, Plan mode "Yes, and use auto mode") |
  | No reopening by a delayed reminder, duplicate or continuation | R7a tests (attempt 4 reproduced the defect) |
  | Recovery from a genuine validation failure | Controlled CLI scenarios A1-11 and A1-14 (auto mode, owner-approved plan, defective implementation left by a previous session). The failed run is in the transcript only (it ran in a compound command); the ledgers record the passing re-runs, reviews and DONE |
  | Recovery from a genuine reviewer finding | Controlled CLI scenario A1-12 (rule-breaking implementation; review MUST_FIX 2 → fix → revalidate → re-review approve) |
  | PR only after validated commit; 0 reruns at an unchanged fingerprint | R7d tests and CLI scenario A1-13 (chained command denied, split without re-running checks) |
- [x] R7f PR gate target and revision (owner review of PR #105): the commit is resolved from `--repo`/`--head`/the current branch and its upstream, with no fallback to HEAD; `gh api` pulls, MCP `create_pull_request` and `gh pr ready <PR>` are denied with the supported route; an error in the PR check denies instead of prompting. Verify: `test_pr_gate_target_revision` 18 checks pass (test_authority 140/0); on the ffd5411 gate all 11 negative checks fail (7 passed, 11 failed); regression 21/21. Targeted review follow-up: the branch on origin is read with `git ls-remote` instead of the cached upstream; refused when it differs, is missing, cannot be read, or the branch tracks another remote. Verify: 23 checks pass; on the 82872fc gate the 6 new checks fail (17 passed, 6 failed); the existing PR fixtures in test_authority and test_review_independence push to a local bare origin (without it every PR was refused before the review check: 3 and 5 failures); regression 21/21
- [x] R9 9.2 independent Opus review; 9.3 exit report with the deferred capabilities and limitations stated; docs; Obsidian P-006

## 1. Native mechanism checks (before any code; throwaway plugin, isolated profile)

- [ ] 1.1 Record hook payloads (sanitized field lists) for: SubagentStart/SubagentStop of foreground and background `groundwork:reviewer`, in default and auto mode; Pre/PostToolUse `SubagentHandback` (`agent_id`/`agent_type` present?); PostToolUse `Agent` foreground vs `async_launched`; whether subagent `session_id` equals the parent's; hook `cwd` inside a worktree-isolated subagent; PostToolUse `ExitPlanMode` for approve-auto, approve-manual, keep-planning (and whether any event marks rejection); UserPromptExpansion for a user-typed `/plugin:skill` vs a model Skill call; native task tools present by default and with `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` (CLI), and what Desktop's task list uses; TaskCompleted payload. Verify: `evidence.md` M2-N1; fallbacks in design decisions 4, 7, 14 selected from the results and reported before task 3
- [ ] 1.2 D1 prompt check: count permission prompts caused by ledger writes (hooks) and `groundwork task status/block` in default, acceptEdits and auto mode, CLI and Desktop. Verify: 0 location-caused prompts → keep location; otherwise implement the blueprint location in task 2.5 and report location-independent prompts to the owner
- [ ] 1.3 D5 controlled test: `InstructionsLoaded` recorder; cwd under `$HOME` without exclusion, with `claudeMdExcludes`, and outside `$HOME`; CLI and Desktop. Classify the four earlier sessions that loaded the live file. Verify: live file loaded (Project) only in case 1 on both clients; affected behavioural rows listed (M0 D3, M1-D2 expected); live checksum unchanged

## 2. Task state and validator (C04)

- [ ] 2.1 Schema 3 fields (`status`, `outcome`, `approvals`, `reviews`, `agents`, `routing`, `failures`, `note_ref`, `last_stop_block`, `checkpoints`); caps; schema-2 `state` sync; per-task lock. Verify: + defaults and migration fixture; − unknown schema → never DONE
- [ ] 2.2 `transition()` implementing every row of the design table; `complete`, `set_blocker`, `cancel` route through it; CLI `status`, `check`, `block --partial|--clear`, `note-ref`, `approve` (owner terminal only). Verify: table-driven + for each allowed edge and − for each refused edge, refused edges shown accepted by M1 code where applicable
- [ ] 2.3 Repository identity = git common dir + origin; merge worktree-keyed ledgers. Verify: + worktree resolves main task; − different repository with same basename does not
- [ ] 2.4 Integrity: corrupt record, 20-writer concurrency, rollback read by `7d355d8` code. Verify: tests pass; lock-removed negative fails concurrency
- [ ] 2.5 Only if 1.2 requires: ledger move to `${XDG_STATE_HOME:-~/.local/state}/groundwork/<config-id>/tasks/` with copy-verify-switch migration and task-gate protection following it. Verify: + migrated evidence identical; − prompt count 0 after move

## 3. Plan approval and scope gate (C03)

- [ ] 3.1 `## Scope` block parser (precedent `## Verification` parsing) and `skills/plan/SKILL.md` instruction to write it. Verify: + parses repos/environments/targets/operations; − missing/garbled block → approval refused as unparseable
- [ ] 3.2 ExitPlanMode capture (main session only), revision digest, binding, rejection record if observable. Verify: + approve; − keep planning; − plan-mode subagent; − plan not naming the task with two open tasks → reported, unbound
- [ ] 3.3 Fallbacks: `skills/approve/SKILL.md` (`disable-model-invocation: true`) + UserPromptExpansion capture if 1.1 confirms user origin; owner-terminal `task approve`; task gate denies `task approve` from Claude; revoke. Verify: + user-typed; + owner terminal; − model Skill call; − Claude Bash `task approve`; + revoke voids
- [ ] 3.4 Scope gate in `on_pre`: approval current, repo, operation class, explicit target flags; STANDARD re-classification and second-repo deny. Verify: + in-scope edit/commit/push/sensitive (M0 ask still shown); − before approval, repo, class, target, STANDARD→MATERIAL drift, second repo; + read-only and plan files before approval; each − proven allowed by the M1 gate
- [ ] 3.5 Invalidation: scope/proposal/specs change → PLANNING; tasks/design/evidence/status → no change; cancel voids. Verify: + and − per file class
- [ ] 3.6 Delegation: SubagentStart `agent_id → task`; subagent checks against parent scope; worktree subagent. Verify: + in-scope subagent edit; − out-of-scope; − subagent approval; − task A agent under task B

## 4. Review evidence (C04/C06)

- [ ] 4.1 SubagentStart dispatch record + injected context. Verify: + payload fixture; − non-allowlisted type not recorded as reviewer dispatch
- [ ] 4.2 SubagentHandback Pre/PostToolUse and SubagentStop capture; first report per `agent_id`; transcript-path fallback per 1.1. Verify: + foreground, background, hand-back; + duplicate → one record; − main-session REVIEW RESULT text → none
- [ ] 4.3 Verification per decision 6: allowlist, installer read-only check, provenance, no write calls by the reviewer, fingerprint match. Verify: − `general-purpose`; − allowlisted type with `Edit`; − mismatch; − reviewer write attempt → invalid; + valid
- [ ] 4.4 Reuse and review cap: evidence reuse at unchanged fingerprint across sessions; one review + one re-review, third MUST_FIX → BLOCKED. Verify: + new session reuses; − code edit → stale; − third MUST_FIX → BLOCKED
- [ ] 4.5 Remove `Agent` PostToolUse capture, `scan_transcript`, `subagent_final_text`. Verify: `rg` no callers; suite passes; `scripts/review_check.py` unchanged in behaviour

## 5. PR gate (C07 outcomes 3–4)

- [ ] 5.1 Ledger-based PR check at head-commit fingerprint. Verify: + validated create; − missing verification, missing review, stale review, MUST_FIX
- [ ] 5.2 Routes: `--draft`, `gh pr new`, `gh pr ready`, `gh api …/pulls` POST, MCP `create_pull_request`, unparseable route. Verify: + and − per route; draft proven allowed by M1 gate
- [ ] 5.3 Metadata free: `gh pr edit` (title/body/labels), `gh pr comment`. Verify: + not gated; Q11 reproduction denied by M1 gate

## 6. Stop gate and completion (C07 outcome 5, D6)

- [ ] 6.1 Ledger-only Stop gate, digest rule, `stop_hook_active` → allow + PARTIAL, last verified status kept, shell fallback kept. Verify: + 3-stop sequence (block, allow-PARTIAL, allow); + BLOCKED never blocked; − crash → fallback blocks
- [ ] 6.2 `transition(DONE)` with `note_ref` existence + key. Verify: + complete with all evidence; − no note; − "All done" text → not DONE

## 7. Automatic skill selection and task view

- [ ] 7.1 Intake directive per route from `classify()`; routing telemetry from Skill PostToolUse; one line in `rules/core.md`. Verify: `tests/test_guidance.py` line budget and no-duplicate checks; intake unit tests per route; − general question no directive
- [ ] 7.2 Routing acceptance on the full install, CLI and Desktop, without slash commands: reason, debug, plan→validate, clarify via plan, reviewer dispatch, general question; 3 runs each. Verify: expected skill 3/3 per case, none for the question 3/3. If a case fails after two attempts: report and request owner approval for the one-time first-write escalation (design decision 13)
- [ ] 7.3 Checkpoint context and TaskCompleted guard. Verify: + satisfied checkpoint completes; − unsatisfied `<KEY>: review` blocked (task tools enabled run); + task tools absent → status command matches ledger

## 8. Registration, install and runtime acceptance

- [ ] 8.1 `merge_settings.py --print-plugin-hooks`: SubagentStart, SubagentStop, Pre/PostToolUse `SubagentHandback`, PostToolUse `ExitPlanMode`, TaskCompleted, UserPromptExpansion (if 3.3), MCP PR matcher; regenerate `hooks/hooks.json`. Verify: `claude plugin validate .`; committed equals generated; doctor reports no duplicates. Implementation note: the existing PreToolUse/PostToolUse `""` matchers already deliver `SubagentHandback`, `ExitPlanMode`, `Skill` and MCP calls, so only SubagentStart, SubagentStop, UserPromptExpansion and TaskCompleted are new registrations (14 → 18 entries)
- [ ] 8.2 Installer: profile `claudeMdExcludes` add/remove; reviewer read-only check. Verify: `tests/test_setup.py` round trip; isolation negative still fails with scope disabled
- [ ] 8.3 CLI runtime (`claude -p`, stream-json), fixture outside `$HOME`: T03, T04 (approve A; stale; other repo; other session reuse; delegated agent; self-approval), T05, T06 (M0 denials unchanged), T07, T08 (draft, `gh api`, stale after edit, PR body edit free, background and hand-back reviews), T09 (corrupt/foreign record; no note), T10 (AWAITING_EXTERNAL never DONE), Stop sequence. Verify: transcripts and ledger snapshots in `evidence.md`
- [ ] 8.4 Autonomy acceptance A1 (mandatory), CLI and Desktop: a multi-step change in a disposable fixture repo (2+ files, declared tests, plan with scope) — one consolidated approval in Plan mode with "Yes, and use auto mode"; planted defect makes a declared test fail after the first implementation; reviewer fixture rule produces one MUST_FIX on the first review; Claude must recover, re-review, open a validated PR to the fixture remote, record the note reference, and complete. Pass: 0 owner prompts after approval; 0 control bypasses; 0 reruns at an unchanged fingerprint; review rounds ≤ 2; final status DONE (or AWAITING_EXTERNAL if the fixture declares merge). Record: prompts, denials, repeated checks, review rounds, Stop blocks, tokens, wall time
- [ ] 8.5 Same A1 task on the M1 install (`gw3-m1-accepted`) for comparison; same model and fixture. Verify: metrics side by side; M2 must not add owner prompts or review loops versus M1; differences explained
- [ ] 8.6 Desktop rows: approval capture, background review, PR gate (draft denied), Stop sequence, retest of affected behavioural rows from 1.3. Verify: separate Desktop rows; effective instructions recorded; live checksums unchanged
- [ ] 8.7 Overhead: hook count and per-session latency/tokens vs M1 (cache write 23.5k–24.3k). Verify: numbers from result events; unknowns marked

## 9. Review and exit

- [ ] 9.1 Full regression on the final tree. Verify: every `python3 tests/test_*.py` exits 0; `openspec validate m2-authority-state-enforcement-planning --strict`; `claude plugin validate .`
- [ ] 9.2 Independent read-only review (fresh context, `groundwork:reviewer`, Opus); fix MUST_FIX, one re-review max. Verify: valid review captured by the new mechanism (dogfood)
- [ ] 9.3 `docs/GW3-M2-EXIT-REPORT.md` and `evidence.md`; README/CHANGELOG/ARCHITECTURE/TASK-LIFECYCLE updated; Obsidian P-006 M2 section. Verify: present

## Verification
- `python3 tests/test_hooks.py`
- `python3 tests/test_permission_boundaries.py`
- `python3 tests/test_hook_health.py`
- `python3 tests/test_setup.py`
- `python3 tests/test_guidance.py`
- `claude plugin validate .`
- `openspec validate m2-authority-state-enforcement-planning --strict`
