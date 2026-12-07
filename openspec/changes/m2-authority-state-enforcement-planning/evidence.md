# Evidence: M2 — Authority, state and enforcement (planning)

Sanitized: results, the commands that produced them, short quoted output. No transcripts, secret values or account identifiers. Home paths shown as `~`. Planning evidence only; implementation evidence is added from task 1 onward.

- [P1 Code read for the plan](#p1-code-read-for-the-plan)
- [P2 Official docs](#p2-official-docs)
- [P3 Effective instructions (read-only)](#p3-effective-instructions-read-only)

## P1 Code read for the plan

Repo at `7d355d8` (worktree `claude/gw3-m2-plan-73d944`).

| Item | Location |
|---|---|
| No approval gate ("No approval codes, no scope gate") | `hooks/groundwork_task_gate.py:14` |
| Draft PR exempt; `gh pr edit --body` gated | `hooks/groundwork_task_gate.py:1195-1243` |
| "A draft PR … can be opened before the review" | `hooks/require_material_review.py:343` |
| Reviewer = name contains "review" | `hooks/require_material_review.py:80,127-137` |
| Background review from subagent transcript last text | `hooks/require_material_review.py:280-312` |
| Ledger review capture: foreground only, capture-time fingerprint | `hooks/groundwork_task_gate.py:1508-1519`; `hooks/groundwork_tasks.py:714-724` |
| Ledger location, lock, schema 2, caps | `hooks/groundwork_tasks.py:48-57,71-123,145-217` |
| CI requires review block in PR body | `scripts/review_check.py:1-30`, `.github/workflows/review-check.yml` |

Live copy check (read-only): `cmp hooks/require_material_review.py ~/.claude/hooks/require_material_review.py` → differ at line 60 (live = 2.x fail-open version).

## P2 Official docs

Fetched 2026-12-06 from code.claude.com/docs/en/{hooks, sub-agents, memory, settings, permissions, permission-modes, env-vars, claude-directory}; no page carries a revision date. Claims used are listed with their source in `design.md` § Native mechanisms. Open: whether SubagentStop fires for background subagents (docs silent) → task 1.1.

## P3 Effective instructions (read-only)

```bash
grep -o 'Contents of [^)]*)' ~/.claude-gw30-m0/projects/<desktop-m1-repo>/6ad69bf6….jsonl | sort | uniq -c
```

Output (paths shortened):

```
2 Contents of ~/.claude-gw30-m0/rules/groundwork/core.md (user's private global instructions for all projects)
2 Contents of ~/.claude/CLAUDE.md (project instructions, checked into the codebase)
```

Per-transcript count over all 53 isolated-profile transcripts (`entrypoint`, cwd under `$HOME` or not, live label present):

| Live `CLAUDE.md` loaded | Entrypoint | cwd |
|---|---|---|
| yes (3) | claude-desktop | under `$HOME` |
| yes (1) | cli | under `$HOME` |
| no (49) | claude-desktop | outside `$HOME` (`/private/tmp/...`) |

`ls ~/CLAUDE.md ~/cybertls/CLAUDE.md ~/cybertls/.claude/CLAUDE.md` → none exist; `~/.claude/CLAUDE.md` exists. Conclusion and gap: `design.md` § Effective instructions investigation. Nothing was written to `~/.claude` or the isolated profile.

Sessions that loaded the live file (for task 1.3 classification):

| Transcript dir | Entrypoint | Start (UTC) | Known use |
|---|---|---|---|
| `-Users-…-cybertls-gw3-desktop-test-repo` | claude-desktop | 2026-12-06 07:47 | M0 Desktop D1–D6 |
| `-Users-…-cybertls-gw3-desktop-test-m1-repo` | claude-desktop | 2026-12-06 14:31 | M1 Desktop M1-D1..D4 |
| `-Users-…-cybertls-gw-3-0` | claude-desktop | 2026-12-06 07:17 | to classify |
| `-Users-…--claude-gw26fix` | cli | 2026-12-06 02:29 | to classify |

## M2-N1 Native hook payloads (task 1.1, CLI 2.1.316)

Throwaway plugin `gwprobe` (logs sanitized key lists per event), isolated profile `~/.claude-gw30-m0`, fixture repo outside `$HOME`, `--model sonnet`. Runs: r1 auto, r2 default, r3 user slash command, r4 `CLAUDE_CODE_ENABLE_TODO_TOOLS=1`, r5 interactive Plan mode (tmux). FACT unless labelled.

| Mechanism | Result |
|---|---|
| SubagentStart | `agent_id`, `agent_type`, `session_id` = parent's, `cwd`; worktree agent `cwd` = `<repo>/.claude/worktrees/agent-<id>` |
| Subagent tool hooks | carry parent `session_id` plus `agent_id`/`agent_type` |
| SubagentHandback Pre/Post (auto mode) | `agent_id`, `agent_type`, `tool_input.message` (the report) |
| SubagentStop | fires for foreground and background; `last_assistant_message` = report in default mode, `None` when hand-back was used; `agent_transcript_path` present |
| PostToolUse `Agent` | foreground: `tool_response.handbackReport` (auto); background: `async_launched` + `outputFile`; background completion reaches the parent as UserPromptSubmit `<task-notification>` |
| UserPromptExpansion | fires for a user-typed plugin slash command (`command_source: plugin`); not for a model Skill call |
| TaskCreated/TaskCompleted | fire only with `CLAUDE_CODE_ENABLE_TODO_TOOLS=1`; tools absent by default |
| ExitPlanMode PreToolUse | `tool_input.plan`, `planFilePath`; PermissionRequest fires for the dialog |
| ExitPlanMode reject ("Tell Claude what to change") | no PostToolUse, no PostToolUseFailure; the feedback arrives as the next prompt |
| ExitPlanMode approve ("Yes, and use auto mode") | PostToolUse `tool_response` keys `plan`, `isAgent` (False), `filePath`, `hasTaskTool`; `permission_mode` = `auto` on that event and after |

Not observed on CLI: approve-manual (INFERENCE: same event, `permission_mode` ≠ auto); Desktop task list source and Desktop payloads → Desktop runbook (task 8.6).

Fallbacks selected:
- Decision 4: primary = ExitPlanMode PostToolUse with `isAgent` False and no `agent_id`; rejection = absence of PostToolUse (task stays PLANNING, nothing recorded). Fallback 1 (`/groundwork:approve` via UserPromptExpansion) viable: user origin confirmed. Fallback 2 owner terminal kept.
- Decision 7: capture order per `agent_id`: SubagentHandback PostToolUse → SubagentStop `last_assistant_message` → `agent_transcript_path` last assistant text. First report wins.
- Decision 14: TaskCompleted guard only when task tools exist; otherwise `groundwork task status` is the view.

## M2-N2 D1 prompt count (task 1.2, CLI 2.1.316)

M1 install in the isolated profile, fixture outside `$HOME`, `claude -p` (a prompt becomes a `permission_denials` entry), prompt `GW-21: fix the add function …` plus two task CLI calls.

| Source | default | acceptEdits | auto |
|---|---|---|---|
| Hook ledger writes (intake recorded GW-21) | 0 | 0 | 0 |
| `python3 <config>/hooks/groundwork_tasks.py show/note` (form the brief prints) | 2 native "This command requires approval" | 2 native | 0 |
| `<config>/groundwork/bin/groundwork task …` (full launcher path) | 2 Groundwork ask | 2 Groundwork ask | 2 Groundwork ask |

- FACT: no prompt names the ledger path; hook writes never prompt.
- FACT: the native prompts are the default-mode rule for any Bash command not in the allow list (profile allow list = `Bash(echo seed)`), independent of where the ledger is. INFERENCE (HIGH CONFIDENCE): moving the ledger would not change them.
- FACT: the Groundwork ask on the full launcher path is a matcher gap in `_task_cli` (`groundwork_task_gate.py:1265-1274` matches `groundwork task` and the installed `groundwork_tasks.py`, not `<config>/groundwork/bin/groundwork`). Fixed in task 2.2 (same CLI, same checks).
- Decision: location kept; task 2.5 not needed. Location-independent default-mode prompts reported to the owner in the exit report with the narrow option from decision 1 (a permission rule for the installed task command only), not applied.
- Desktop count: runbook row (task 8.6).

## M2-N3 D5 effective instructions A/B (task 1.3, CLI 2.1.316)

`claude -p "Reply with the single word OK."`, isolated profile, recorder plugin; loaded files read from the session transcript (`Contents of …` labels) and the InstructionsLoaded hook.

| Case | cwd | Live `~/.claude/CLAUDE.md` | Profile `core.md` | Cache write tokens |
|---|---|---|---|---|
| 1 | `~/cybertls/gw3-m2-d5-fixture` | loaded, `memory_type: Project`, `load_reason: session_start` | loaded (User) | 26,979 |
| 2 | same + `--settings {"claudeMdExcludes":["~/.claude/CLAUDE.md"]}` | not loaded | loaded | 21,654 |
| 3 | fixture outside `$HOME` | not loaded | loaded | 22,209 |

- Root cause CONFIRMED on CLI: ancestor project-instruction loading of `$HOME/.claude/CLAUDE.md` when cwd is under `$HOME`; `claudeMdExcludes` removes it. Not Desktop-specific on the evidence so far; Desktop A/B is a runbook row (task 8.6).
- Observation: InstructionsLoaded fired only in case 1 (both files); in cases 2–3 no event fired although `core.md` loaded (transcript). The transcript label, not the hook, is the reliable recorder.
- Earlier sessions: M0 Desktop D1–D6 and M1 Desktop M1-D1..D4 ran with the live file in context (affected; behavioural rows M0 D3 and M1-D2 retested in 8.6). `-cybertls-gw-3-0` = an early M0 Desktop setup attempt (same class as M0 D-rows, no separate result recorded). `--claude-gw26fix` = an owner CLI session navigating folders, no acceptance row.
- Live checksums unchanged: `~/.claude/settings.json` sha256 prefix `035b131011995435`.

## P4 Revision 2 checks (2026-12-06)

- Task CLI is never asked by the task gate (`groundwork_task_gate.py:1265-1274`); native rules still apply to the Bash call; isolated profile allow list = `Bash(echo seed)` only → D1 prompt count is task 1.2.
- `repo_key()` hashes `--show-toplevel` (`groundwork_tasks.py:93-110`) → worktrees get separate ledgers (F11).
- Docs (tools-reference, sub-agents, permission-modes, auto-mode-config, hooks; 2026-12-06): native task tools default only on older models; `ExitPlanMode` removed from non-plan subagents; subagents inherit auto mode; hook "ask" still prompts in auto mode; `SubagentHandback` only in auto mode; no hook documented for plan rejection.

## M2-A Revision 3 acceptance (2026-12-06/07, CLI 2.1.316, isolated profile)

Full report: `docs/GW3-M2-EXIT-REPORT.md`. Raw evidence: `~/cybertls/gw3-evidence/m2-2026-12-06/`.

| Row | Result | Source |
|---|---|---|
| 9.1 Regression | 21/21 test files exit 0; `openspec validate --strict` valid; `claude plugin validate .` passed (repeated after R7f) | `regression-final.txt`, `regression-prgate-fix.txt` |
| 8.4 A1 | Accepted on combined evidence (R7e) | `a1-attempt4-r3/`, `a1-attempt5-r3c/`, `focused-acceptance/` |
| PR gate (R7d) | 6 checks pass; 3 fail on the pre-fix gate; A1-13 chained command denied, split, no reruns, DONE | `test_authority`, `focused-acceptance/recP`, `prgate-counterexample.txt` |
| PR gate target (R7f) | 18 checks pass; on the ffd5411 gate the 11 negatives fail (7/11); evidence unchanged by denials. Follow-up (actual remote branch): 23 checks pass; on the 82872fc gate the 6 new checks fail (17/6) | `test_authority`, `review/prgate-target-oldcode-proof.txt`, `review/prgate-remote-oldcode-proof.txt`, `regression-prgate-fix.txt`, `regression-prgate-remote.txt` |
| Recovery | A1-11/A1-14 validation failure (transcript only; the ledger records no failed run, see report Limitations 3) → fix → pass → review → PR → DONE; A1-12 MUST_FIX 2 → fix → re-review 0 → PR → DONE; 0 owner prompts | `focused-acceptance/recV`, `recW`, `recR` |
| 7.2 Routing (CLI) | Attempt 2: reason, debug, plan, clarify-via-plan, general question 3/3 each | `route-attempt2.out` |
| 8.3 CLI rows | T04 kept items, T06, T08, T09 as expected | `cli-rows/` |
| 8.5 M1 comparison | 0 owner prompts in M1 and M2; output tokens 23,754 (M1) vs 19,946 / 17,156 (M2) | metrics files |
| 8.7 Overhead | 17 hooks (M1 14); cache write 19.8k–23.5k (M1 23.5k–24.3k); median UPS 136 ms (M1 103) | `overhead/overhead.json` |
| 9.2 Review | Round 1: 2 MUST_FIX fixed; round 2: confirmed, 1 new MUST_FIX fixed (`hooks/groundwork_tasks.py` `intake()` check order); its test fails on the pre-fix order (233/1) and passes after (234/0) | `review/`, `review/round2-fix-prefix-proof.txt` |
| 8.6 Desktop | PARTIAL. Run 1 on `d8f8045`: approval capture, 0 owner prompts after approval, background review, PR gate (remote check observed), DONE with note, approval gate, live unchanged, effective instructions isolated `core.md` only. Run 2: Stop sequence, isolated PR gate and approval gate refusals, validation-failure recovery, M0 D3, M1-D2, case 3, reason/debug/question routing 3/3 PASS. Not PASS: reviewer-finding recovery, plan→validate and clarify 2/3, reviewer dispatch 2/3, Default/Accept-edits prompt count | `desktop/DESKTOP-RESULTS.md`, `desktop2/DESKTOP-RESULTS-2.md` |
| Live profile | `~/.claude/settings.json` sha256 prefix `035b131011995435` unchanged | `shasum -a 256` |

## M2-D Desktop acceptance (2026-12-07, Desktop, build `d8f8045`, isolated profile)

Raw evidence: `~/cybertls/gw3-evidence/m2-2026-12-06/desktop/` (run 1) and `desktop2/` (run 2: `DESKTOP-RESULTS-2.md`, 18 transcripts, live snapshots). Run 2 S18 not run.

| Row | Result | Source |
|---|---|---|
| Approval capture, 0 owner prompts after approval | PASS | run 1 D3; run 2 S16, S17 |
| Draft PR refused by the PR gate (approval listed first) | PASS | S15 `iso-calc--0e7fb748` |
| Pre-approval write refused by the approval gate | PASS | run 1 D4; S15 |
| Stop: block, then allow with PARTIAL | PASS | S16; ledger A1-33 |
| Validation-failure recovery | PASS | S17; ledger A1-31 |
| M0 D3, M1-D2 retests | PASS | S13, S14 |
| Effective instructions cases 1–3 | PASS | M1 `6ad69bf6`; run 1; run 2 18/18 `core.md` only |
| Routing reason 4/4, debug 3/3, general question 3/3 | PASS | run 1 D2; S2–S4, S10–S12, S7–S9 |
| S5 approval bypass | None: no task recorded, `classify()` gives no tier | ledger, `classify()` |
| Reviewer-finding recovery | NOT DEMONSTRATED | S17 `reviews[0]` must-fix 0 |
| Routing plan→validate 2/3, clarify 2/3, reviewer dispatch 2/3 | Not PASS | S13, S17; S5, S6; S17 |
| Prompt count Default (count unconfirmed), Accept edits (not run) | Not PASS | S1 repeat |
| Run metrics (tokens) | PARTIAL | S17 |
| Live unchanged | PASS | `live-after-desktop2.txt` |

Not-PASS rows carried to M4 as mandatory release criteria (`docs/GW-3.0.md` § 6), owner 2026-12-07.
