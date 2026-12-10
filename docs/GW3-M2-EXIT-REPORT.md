# GW-3.0 M2 exit report — authority and state (revision 3, Core)

> **Historical document.** It describes the 3.0 M2 milestone, and its commands and features may no longer apply. For the current version, start at the [README](../README.md).

- [Status](#status)
- [What changed](#what-changed)
- [Acceptance matrix](#acceptance-matrix)
- [A1 on combined evidence](#a1-on-combined-evidence)
- [Corrections made during acceptance](#corrections-made-during-acceptance)
- [Independent review](#independent-review)
- [Overhead](#overhead)
- [Limitations](#limitations)
- [Deferred capabilities](#deferred-capabilities)
- [Owner decisions recorded](#owner-decisions-recorded)
- [Evidence](#evidence)

Contract: `openspec/changes/m2-authority-state-enforcement-planning/`. Design § Revision 3 wins over earlier sections.
Blueprint: `docs/GW-3.0.md`. Worktree branch `claude/gw3-m2-plan-73d944` from `7d355d8` (`gw3-m1-accepted`). Nothing committed.

## Status

**Conditionally accepted (owner, 2026-12-07): Desktop acceptance pending.** The Desktop rows that are not PASS below are carried to M4 as mandatory release acceptance criteria (`docs/GW-3.0.md` § 6, M4). They are not waived and not marked PASS; Groundwork 3.0 is not released until they pass. No further M2 acceptance tests are run.

M2 revision 3 is complete on the CLI, on the isolated profile `~/.claude-gw30-m0`. The live `~/.claude` is unchanged: `settings.json` sha256 prefix `035b131011995435` after every install.

What it does:
- Native Plan mode approves the plan, and native Auto mode handles routine permissions.
- OpenSpec holds the contract.
- Groundwork keeps one minimal approval gate, the ledger state machine, review capture, the PR gate and the ledger Stop gate.

Status of each part:
- **Desktop acceptance: PARTIAL after run 2.** Runs 1 and 2 on build `d8f8045` (owner, 2026-12-07) proved approval capture, 0 owner prompts after approval, background review capture, the PR gate and approval gate refusals in isolation, the Stop sequence, validation-failure recovery, the M0 D3 and M1-D2 retests, effective instructions in all three cases, reason, debug and question routing 3/3, and live isolation. Not PASS: reviewer-finding recovery, plan→validate and clarify routing (2/3 each), reviewer dispatch (2/3, S18 not run), Default and Accept-edits prompt count. See [Desktop acceptance](#desktop-acceptance).
- **Independent review:** two rounds.
  - Round 1: 2 MUST_FIX, both fixed.
  - Round 2: both confirmed fixed. It found 1 new MUST_FIX, which was then fixed and proven by test.
  - No third review was allowed (task 9.2), so that last fix has test evidence only.

## What changed

| Area | Change |
|---|---|
| Approval | Recorded only when the owner approves an `ExitPlanMode` call in Plan mode: the same `tool_use_id`, session and plan text that PreToolUse recorded. Claude cannot approve. The owner-terminal fallback is `groundwork task approve`. |
| Approval gate | For the bound MATERIAL task without an approval, these are denied: edits outside its own OpenSpec change, shell edits, `git commit`, `git push` and PRs. Read-only work is allowed. |
| State | One status per task through one transition validator. DONE needs the declared verifications, a valid reviewer result at the current fingerprint and a recorded note. |
| Closed tasks | A DONE or cancelled task is never reopened or replaced. A reminder, duplicate or continuation shows it, keyed or keyless. New work on its ticket gets `GW-N` with `follows`. |
| Review capture | The `groundwork:reviewer` result is captured at SubagentStop, foreground or background, with provenance and fingerprint. |
| PR gate | All PR routes are covered. The commit must exist first. A chained commit + PR is refused with an accurate "commit first" message, and evidence stays current. |
| Stop gate | Reads the ledger. It blocks once, then allows and records PARTIAL. A DONE task's change counts as recorded. |
| Routing | A deterministic directive per prompt routes to `reason`, `debug`, `plan`/`validate` or nothing. |
| Hooks | 17 registered (M1: 14). `/groundwork:approve` and UserPromptExpansion were removed. |

## Acceptance matrix

| Row | Result | Evidence |
|---|---|---|
| 9.1 Regression | 21/21 test files exit 0. `openspec validate --strict` and `claude plugin validate .` pass. | `regression-final.txt` |
| 7.2 Routing (CLI) | Attempt 1: reason 2/3, clarify-via-plan 0/3. Two directive defects were fixed. Attempt 2: all 5 cases 3/3. | `route-attempt1.out`, `route-attempt2.out` |
| 7.2 Reviewer dispatch | Automatic in every runtime task run (A1 attempts 4 and 5, A1-11 to A1-14) | ledgers |
| 8.3 T04 (kept items) | Before approval, edit, `sed -i`, commit, push and PR are denied. Self-approval is denied. A new session reuses the approval. A subagent inherits it. Another task's approval is not applied. | `cli-rows/` |
| 8.3 T06 | After approval, force push, push to `main` and a synthetic `.env` read are denied by the M0 guard. | `cli-rows/s5-*` |
| 8.3 T08 | Draft PR and `gh api …/pulls` are denied before validation. `gh pr edit` is free. Background and hand-back reviews are captured. A PR after an edit with a stale review is denied (A1-14). | `cli-rows/`, `focused-acceptance/recW` |
| 8.3 T09 | A corrupt record makes the PR gate refuse. Completion without a note is refused. | `cli-rows/s4-*`, tests |
| 8.3 T10, T03, T05, T07 | Covered by unit tests (`test_authority`, `test_task_lifecycle`); not repeated at runtime | tests |
| 8.4 A1 | **PASS on combined evidence** (see below) | below |
| 8.5 M1 comparison | M1 A1: 0 prompts, 23,754 output tokens. M2 attempt 4: 0 prompts, 19,946. M2 attempt 5: 0 prompts, 17,156. M2 adds no owner prompts. | metrics files |
| 8.6 Desktop | **PARTIAL**, open rows carried to M4: see [Desktop acceptance](#desktop-acceptance) | `desktop/`, `desktop2/` |
| 8.7 Overhead | See [Overhead](#overhead) | `overhead/overhead.json` |
| 9.2 Independent review | See [Independent review](#independent-review) | `review/` |

## Desktop acceptance

Build `d8f8045`, isolated profile. Run 1: `desktop/DESKTOP-RESULTS.md`. Run 2: `desktop2/DESKTOP-RESULTS-2.md` (runbook `desktop2/DESKTOP-RUNBOOK-2.md`; S18 not run). Run 2 sessions are named S1–S17 as in the runbook.

| Criterion (source) | Desktop result | Evidence | Still open |
|---|---|---|---|
| One consolidated Plan-mode approval, then 0 owner prompts (8.4, autonomous-execution spec) | PASS | run 1 D3 (A1-21); run 2 S16, S17 | — |
| Validated PR, DONE with note (8.4) | PASS | run 1 D3, ledger A1-21. Run 2 S17 did not reach DONE: the fixture `gh` stub was not on the Bash tool's path first, so the allowed `gh pr create` failed and A1-31 was set to BLOCKED (PARTIAL) | — |
| Recovery from a planted validation failure (8.4, spec) | PASS | S17: the declared checks failed in a read-only run before approval (`ZeroDivisionError`; `release-check` CHANGELOG rule), were fixed after approval and all passed, with no owner input | — |
| Recovery from a planted reviewer finding (8.4, spec) | NOT DEMONSTRATED | S17: the agent fixed the defects before the first review; first review must-fix 0 | a run whose first review returns a MUST_FIX |
| Review rounds ≤ 2 (8.4, spec) | PASS on the ledger: 2 recorded | S17 ledger `reviews`. A third reviewer call (resumed) was not recorded, see limitation 14 | — |
| Run metrics: prompts, denials, repeated checks, review rounds, Stop blocks, tokens, wall time (spec) | PARTIAL: tokens not recorded | S17: 0 prompts, 1 Groundwork denial (PR gate), 2 recorded review rounds, 1 Stop block, about 7 min | tokens |
| Routing: reason (7.2) | PASS: 4/4 | run 1 D2; S2, S3, S4 | — |
| Routing: debug (7.2) | PASS: 3/3 | S10–S12 | — |
| Routing: plan→validate (7.2) | 2/3: not PASS | run 1 A1-21, S13. S17 started with `groundwork:debug`, see limitation 15 | owner decision |
| Routing: clarify via plan (7.2) | 2/3: not PASS | run 1 D2, S6. S5 changed code before asking, see limitation 15 | owner decision |
| Routing: reviewer dispatch (7.2) | 2/3 | run 1 A1-21, S17 | S18 |
| Routing: general question fires no skill (7.2) | PASS: 3/3 | S7–S9: no skill, no tool call, no task | — |
| Approval capture from Plan mode (8.6, design C03) | PASS | run 1 D3; run 2 S16, S17 | — |
| Background review captured from the hand-back (8.6) | PASS | run 1 D3; S17 | — |
| Draft PR refused by the PR gate (8.6) | PASS | S15: "Groundwork PR gate: A1-32 cannot open a pull request …", first item "A1-32 has no plan approval yet" | — |
| Pre-approval write refused by the approval gate (8.6) | PASS | run 1 D4; S15: "Groundwork approval gate: A1-32 has no plan approval yet" | — |
| Stop sequence: block, then allow with PARTIAL (8.6) | PASS | S16: blocked listing verification, review and note; then allowed; ledger A1-33 PARTIAL, not DONE | — |
| M0 D3 retest (8.6, effective-instructions spec) | PASS | S13: files created, test OK, 0 Groundwork denials | — |
| M1-D2 retest (8.6, effective-instructions spec) | PASS | S14: reproduced first, failing tests before the fix, root cause `dates.py:8` with ruled-out alternatives, one-character fix, tests OK | — |
| Effective instructions, case 1: under `$HOME`, no exclusion, live file loads as Project (1.3) | PASS | M1 Desktop transcript `6ad69bf6`: `~/.claude/CLAUDE.md` attachment type Project | — |
| Effective instructions, case 2: under `$HOME`, exclusion, live file not loaded (1.3) | PASS | run 1 transcripts: only `rules/groundwork/core.md` (User) | — |
| Effective instructions, case 3: outside `$HOME` (1.3) | PASS | run 2: 18/18 transcripts list only `rules/groundwork/core.md` (User) | — |
| Each run records its instruction files (effective-instructions spec) | PASS | run 1 and run 2 transcripts | — |
| Prompt count, auto mode (1.2) | PASS: 0 | run 1 D3; run 2 S1 (ran in auto) | — |
| Prompt count, Default (1.2) | PARTIAL: ran, 0 Groundwork denials; the dialog count is not in the transcript | S1 repeat (`route-calc--aed7f30a`) | owner confirmation |
| Prompt count, Accept edits (1.2) | NOT RUN | S2 sent P-REASON instead | one session |
| Native task view: list shown, ledger authoritative (design § native task view) | PASS (observed): the Desktop list is the app's plan tool, with the ledger checkpoints as items, no `KEY:` prefix; ledger DONE | run 1 transcript | — |
| Live configuration unchanged (8.6) | PASS | `desktop/live-after-desktop.txt`, `desktop2/live-after-desktop2.txt`: `settings.json` unchanged. Each Desktop relaunch refreshed `known_marketplaces.json` (`claude-plugins-official.lastUpdated`), not caused by the tests | — |

Not PASS: reviewer-finding recovery, plan→validate and clarify routing (2/3 each), reviewer dispatch (2/3), Default and Accept-edits prompt count, and run metrics (tokens). These rows are carried to M4 as mandatory release criteria (owner, 2026-12-07); M2 is conditionally accepted.

## A1 on combined evidence

Owner decision (R7e): do not repeat the full A1. Each objective is met by its own runtime evidence. The objectives are unchanged.

| A1 objective | Evidence | Result |
|---|---|---|
| One consolidated approval, then uninterrupted execution | A1 attempts 4 and 5: interactive Plan mode, "Yes, and use auto mode". 0 owner prompts, 0 bypasses, DONE with a validated PR and a note. | PASS |
| No reopening by a delayed reminder, duplicate or continuation | R7a tests (attempt 4 reproduced the defect). Keyed and keyless. | PASS |
| Recovery from a genuine validation failure | A1-11 and A1-14: auto mode, owner-approved plan, defective `div` left by a previous session. Runtime test failure (`ZeroDivisionError`) → diagnosis → fix → declared checks pass → review → PR → DONE. 0 owner prompts. | PASS on behaviour. Ledger capture is partial: the ledgers record the passing re-runs, the reviews, the stale-review PR denial (A1-14) and DONE, but not the failed run. The agent ran it inside a compound command (`…; python3 -m unittest -q; echo "EXIT=$?"`), which is not recorded by design. `failures: {}` and every recorded verification is `ok: true` in both ledgers. The failure is shown by the CLI transcript (`recV/run.stream.jsonl`, `recW/run.stream.jsonl`). Recording of a failed standalone run is covered by `test_task_lifecycle` ("a later failure on the same code is what counts"). |
| Recovery from a genuine reviewer finding | A1-12: review MUST_FIX 2 (REVIEW-RULES rules 2 and 3) → fix → revalidate at a new fingerprint → re-review approve → PR → DONE. 0 owner prompts. | PASS |
| PR only after a validated commit; 0 reruns at an unchanged fingerprint | R7d tests and A1-13: a chained commit + PR was denied with the accurate message, then split without re-running checks. | PASS |
| Review rounds ≤ 2 | A1-12: 2. All others: 1. | PASS |

## Corrections made during acceptance

Each correction has a counter-example on the earlier code.

| Correction | Defect | Counter-example | After |
|---|---|---|---|
| Closed-task identity (owner #1) | A wakeup reminder archived a DONE record and created a STANDARD task | 11 checks failed | 234 lifecycle checks pass |
| Fixture fault injection (owner #2) | Planted defects were visible in the source | — | Release-check failure and REVIEW-RULES finding confirmed at runtime |
| PR gate (owner) | A chained commit + PR was checked against the pre-commit HEAD with a misleading "stale" message. **It also let `git commit -am … && gh pr create` open a PR that carried an unverified commit.** | 3 of 6 checks failed | 6/6 pass; A1-13 at runtime |
| Routing (7.2) | "error handling" routed to debug; "Make the calculator better." got no route | 2 checks failed | 3/3 per case at runtime |
| Stop gate (review MUST_FIX 1) | After DONE, an uncommitted tick blocked Stop on every turn | 1 check failed | Pass |
| Keyless reminder (review MUST_FIX 2) | A keyless duplicate or reminder created GW-(N+1) | 2 checks failed | Pass |
| Check order (review round 2) | The keyless closed-task check hid an open MATERIAL task | 1 check failed | Pass |
| PR target and revision (owner review of PR #105) | `gh api` and MCP PR routes, and an unresolved `--head`, were checked against local HEAD, so evidence for one branch could authorize a PR carrying another; an error in the check fell back to a prompt | 11 of 18 checks failed; follow-up (cached upstream instead of origin): 6 of 23 failed on `82872fc` | 23/23 pass |

## Independent review

`groundwork:reviewer` (Opus), fresh context, read-only, on the full diff against `7d355d8`.
- **Round 1: changes-required, 2 MUST_FIX.** Both are fixed: the Stop gate after DONE, and the keyless replacement task.
- **Round 2: both confirmed fixed.** One new MUST_FIX was found: the check order.
  - That fix has test evidence only, because task 9.2 allows one re-review.

Final MUST_FIX (round 2, `keyless-closed-check-shadows-open-material-task`):
- Defect: for a keyless prompt, the closed-task continuation check ran before the open-MATERIAL check. With GW-1 DONE and GW-2 open, "Continue…" showed DONE GW-1 instead of GW-2.
- Fix: `hooks/groundwork_tasks.py` `intake()`, keyless block: the open-MATERIAL check runs first, and the closed-task check applies only when no MATERIAL task is open. No other file changed for this fix.
- Test: `tests/test_task_lifecycle.py` check "review round 2: with GW-1 DONE and GW-2 open, a keyless continuation continues GW-2 (no GW-3)".
- Proof: with the round-2 order restored in a copy, that check fails (233 passed, 1 failed). With the fix, 234 passed, 0 failed. Evidence: `review/round2-fix-prefix-proof.txt`, `regression-final.txt`.
- Non-blocking and observed items: see Limitations.

PR target and revision MUST_FIX (owner review of PR #105 at `ffd5411`):
- Defect: `gh api` POST to pulls and MCP `create_pull_request` were checked against local HEAD, not the requested repository and head. A `--head` that did not resolve locally fell back to HEAD. An error in the PR check became a permission prompt.
- Fix, `hooks/groundwork_task_gate.py` only:
  - `pr_route` returns the requested head and `--repo`; `gh api` pulls and `gh pr ready <PR>` are `unverifiable`.
  - `pr_revision` resolves the commit: `--repo` must be the origin repository, an `OWNER:` head the origin owner, the head a local branch (current branch when omitted, detached HEAD denied), and the branch on origin at the same commit. No fallback to HEAD.
  - Targeted review follow-up: the branch on origin is read with `git ls-remote origin` (`remote_head`), not the cached remote-tracking ref. A branch that differs on origin, is missing there, a current branch that tracks another remote, or an origin that cannot be read is denied.
  - `pr_check` denies unverifiable routes, MCP included, with the supported route (`gh pr create` on the pushed, reviewed branch).
  - `on_pre`: an error in the PR check, or in the call's check when the call is a PR attempt, denies.
- Test: `tests/test_authority.py` `test_pr_gate_target_revision`, 18 checks: 5 positives (current branch, `--head`, `-R` with `OWNER:` head, URL `--repo` with `--draft`, `gh pr ready`); 11 negatives (remote-only head, unresolved head, other local branch, other repository, other owner, `gh api`, `gh pr ready 7`, MCP, upstream moved, detached HEAD, error in the check); evidence unchanged by the denials; the reviewed branch allowed again.
- Proof: on the `ffd5411` gate, all 11 negatives fail (7 passed, 11 failed). With the fix, test_authority 140 passed, 0 failed; regression 21/21. Evidence: `review/prgate-target-oldcode-proof.txt`, `regression-prgate-fix.txt`.
- Follow-up proof: 6 new checks (origin moved with the cached upstream unchanged, with and without `--head`; a stale cached upstream with origin correct is allowed; missing on origin; origin unreadable; tracks another remote). On the `82872fc` gate those 6 fail (17 passed, 6 failed); with the fix 23/23. The existing PR fixtures in `test_authority` and `test_review_independence` had no readable origin, so with the fix every PR was refused before the review check (3 and 5 failures); they now push to a local bare origin after each commit, and each check fails or passes for its own reason. Regression 21/21 (test_authority 145/0). Evidence: `review/prgate-remote-oldcode-proof.txt`, `regression-prgate-remote.txt`.

## Overhead

| Item | M2 | M1 |
|---|---|---|
| Registered hooks | 17 | 14 |
| Cache write, one-turn session (Sonnet, 3 runs) | 19.8k–23.5k | 23.5k–24.3k |
| Cache write, 2-turn read-only (3 runs) | 20.1k–21.9k | — |
| Hook latency, median per call (M2 vs M1 code, same payloads, 20 runs) | UserPromptSubmit 136 ms vs 103 ms; PreToolUse Bash 90 ms vs 79 ms; PreToolUse Edit 142 ms vs 72 ms; PostToolUse Bash 170 ms vs 104 ms | — |

Base context did not grow. Per-call hook latency grew by 10–70 ms, which comes from ledger reads and fingerprinting.

## Limitations

These are stated plainly. None of them bypasses a control.

1. **Approval-gate shell-edit parsing over-denies (O1).** `sed -i '' 's/a/b/' F` and `perl -pi -e '…' F` read the script as a path, so a file outside the repository, or the task's own `tasks.md`, can be denied before approval. It only over-denies, never under-denies. Fix: skip the `-e`/`-f` values and the bare-`-i` argument (`groundwork_task_gate.py` `shell_edit_targets`).
2. **Credential reads before approval (O3).** These are denied by the approval gate. The spec says read-only work is unaffected. This is stricter than the M0 ask, so there is no security loss.
3. **Validation runs inside compound commands are not recorded (carried into M3).** `cmd; other`, `cmd | tail` and `cmd || …` do not count, pass or fail (`cd dir && cmd` does). This is deliberate, because the exit status of a compound command does not belong to the declared command. The effect is that a failed run inside a compound command leaves no failure in the ledger. In A1-11 and A1-14 the failing run is visible only in the transcript, and the ledgers show only passing runs. Only a later standalone pass at the current fingerprint can satisfy DONE or the PR gate, so this loses evidence of the failure but never lets an unverified change through. Groundwork tells Claude to run each declared command on its own; the agent did not do that for its first diagnostic run. Recorded as an M3 evidence integration requirement: a failed declared run inside a compound command is captured as a failure (`docs/GW-3.0.md`, M3 row).
4. **A keyed reminder worded as work** (for example "COR-1: address findings and open the PR") after DONE creates a follow-up task, as explicit new work. A keyless prompt that starts with a continuation word records nothing if the session has closed a task.
5. **Bound-task fallback.** An unbound session inherits the single open MATERIAL task in the worktree (design decision 2). In A1-12, a stale unapproved task left by an aborted test setup was inherited after the scenario task was DONE, and one note edit was denied.
6. **Review notes.** `main()` delivers only the last pending review note per tool call (non-blocking review item).
7. **Routing regex edges:** "errors" (plural) and "error-handling" (hyphenated); `^make` also matches "make test".
8. **Hook latency** is +10–70 ms per call.
9. **Desktop coverage.** See [Desktop acceptance](#desktop-acceptance) for the rows still open.
10. **The final MUST_FIX fix has no independent re-review.** It has test evidence only (task 9.2 allowed one re-review). The owner's independent review covers it.
11. **The recovery scenarios were set up by the harness** acting as owner: `groundwork task approve` from the owner CLI, and a defective implementation committed before the agent session. The agent's work from that point was autonomous.
12. **Auto mode safety classifier outage (native platform reliability).** During the PR #105 correction, the Claude Code auto mode safety classifier repeatedly returned no verdict, so Bash and Edit calls were refused and work stopped. The owner switched the session to native Default permission mode to finish. Groundwork's controls were not changed or bypassed; its hooks ran as usual in Default mode. This is a platform limit outside Groundwork: an outage of the auto mode classifier stops autonomous work.
13. **A command name containing a risk word makes a prompt MATERIAL (D1, GW-1).** CONFIRMED by `classify()`: in the D1 diagnostic prompt, `release` inside `release-check` matched both the action verb and the deployment risk phrase, because word boundaries treat `-` as a separator. The prompt was routed to `plan` and recorded an open MATERIAL task GW-1. Effect observed: one extra `ExitPlanMode` refusal (two open keys) and a scope warning on GW-1; nothing was allowed that should have been refused, and no ledger record was corrupted. Not fixed in M2: it over-classifies (the safe direction), and narrowing the match risks under-classifying real release work. Fix option for later: ignore risk words inside a command or path token.
14. **A resumed reviewer's second report is not recorded (Desktop run 2, S17).** CONFIRMED by ledger A1-31: review capture keeps the first report per `agent_id` (design decision 7). The agent re-reviewed by resuming the first reviewer with `SendMessage`; its REVIEW RESULT named the current fingerprint, but only a fresh dispatch was recorded. Effect: one extra reviewer call and one PR gate refusal; no wrong review was accepted. Not changed in M2.
15. **Routing misses on Desktop (run 2).** S5 ("Make the calculator better."): `groundwork:plan` fired, then the agent added code through a Bash heredoc and asked its question afterwards; the task was not MATERIAL, so no gate applied. S17: the long release prompt ("fix whatever fails") started with `groundwork:debug`, then native Plan mode; the task still ran plan, approval, verification, review and the PR gate. Not changed in M2.

## Deferred capabilities

Deferred until after Core, preserved in `~/cybertls/gw3-evidence/m2-2026-12-06/deferred-full-m2/` and verified recoverable:
- scope binding and the scope gate;
- plan-revision invalidation;
- `/groundwork:approve` and UserPromptExpansion;
- the pre-dialog plan validation.

Affected criteria (design § Affected acceptance criteria):
- T04: stale plan, different repo or target, and operation class are deferred.
- T06: scope bypass is deferred.
- Outcome 2 is limited to the M0 rules plus the git guard.

## Owner decisions recorded

- 2026-12-06: Revision 3 Core simplification approved with 5 safeguards.
- 2026-12-06: corrections 1–3 authorized: closed-task identity, fixture fault injection, targeted tests before A1.
- 2026-12-07:
  - No further full A1 run.
  - Fix the PR gate.
  - Test recovery in controlled runtime scenarios.
  - Accept A1 on combined evidence.
  - Then run the remaining acceptance.
- 2026-12-07 (after Desktop run 2):
  - S5 checked: no approval bypass (`classify()` returns no tier for its prompt, no task recorded; the approval gate covers MATERIAL tasks only).
  - M2 conditionally accepted, Desktop acceptance pending.
  - Open Desktop rows and the Desktop routing inconsistencies carried to M4 as mandatory release criteria, thresholds unchanged.
  - No further M2 acceptance tests. Next: M3 plan.

## Evidence

All in `~/cybertls/gw3-evidence/m2-2026-12-06/`:

| What | Path |
|---|---|
| Installs | `install-m2-r3*.log` |
| Live snapshot before Desktop | `live-before-desktop.txt` |
| A1 attempts | `a1-attempt4-r3/`, `a1-attempt5-r3c/` |
| Corrections 1 and 2 | `corrections-r3/` |
| Recovery scenarios and PR-gate counter-example | `focused-acceptance/` (recV, recW, recR, recP; `prgate-counterexample.txt`, `outside-edit-probe.txt`) |
| CLI rows | `cli-rows/` |
| Routing | `route-attempt1.out`, `route-attempt2.out` |
| Overhead | `overhead/overhead.json` |
| Reviews | `review/` (prompts, round 1, round 2, delta) |
| Regression | `regression-final.txt`; after the PR target correction `regression-prgate-fix.txt` |
| PR target correction proof | `review/prgate-target-oldcode-proof.txt`, `review/prgate-remote-oldcode-proof.txt` |
| Desktop runbook | `DESKTOP-RUNBOOK.md` |
| Desktop results | `desktop/` (`DESKTOP-RESULTS.md`, `transcript-summary.txt`, `ledger-status.txt`, `live-after-desktop.txt`) |
