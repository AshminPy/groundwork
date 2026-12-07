# Proposal: M2 — Authority, state and enforcement

C IDs: C03 (approval capture, scope binding), C04 (task state, evidence, fingerprint, transition validator), C07 (five enforcement boundaries). C06 review-evidence capture and C02 automatic skill selection are included only as far as C07 and the owner's autonomy requirement need them. C08/C09 stay M3 (see design § M2 / M3 boundary).
Blueprint: `docs/GW-3.0.md` v0.1, §2 steps 3–6, §4 C03/C04/C07, §6 M2, §7 T03–T10. Baseline: M1 accepted at `7d355d8` (tag `gw3-m1-accepted`).
Revision 2 (2026-12-06): owner corrections to D1–D6, eight added contract items, and autonomous execution as a mandatory acceptance requirement.
Revision 3 (2026-12-06): **Core simplification** (owner decision after A1 attempt 3). Native Plan mode approves, native Auto mode manages routine permissions, OpenSpec holds the contract, and one minimal deterministic gate denies material implementation before a genuine plan approval. Custom scope-based authorization and permission management are deferred until after Groundwork 3.0 Core; see design § [Revision 3](design.md#revision-3-core-simplification) and § Deferred security capabilities. Where this file and revision 3 differ, revision 3 wins.

## Why

M1 delivered guidance, not enforcement. The M1 exit report and the code show:

- **No approval capture or scope gate** (`hooks/groundwork_task_gate.py:14`): outcome 1 is unenforced.
- **Review recognition depends on transcript shape** (Q11): reviewer = "review" in the agent name; background and `SubagentHandback` reports are missed; the ledger stores the capture-time fingerprint, not the reviewed one. Valid reviews are repeated and Stop loops follow.
- **Metadata edits gated, drafts not**: `gh pr edit --body` needs a fresh review, while `gh pr create --draft` is exempt by design.
- **No honest exit**: the Stop gate re-blocks until Claude Code's 8-block cap; the ledger has no BLOCKED/PARTIAL.
- **Automatic skill routing unreliable** (6/10, 6/9 vs 10/10, 9/9 when invoked).
- **Delegated agents in worktrees escape the ledger** (repository key = work-tree path).
- **Effective instructions unknown**: isolated-profile sessions under `$HOME` load the live `~/.claude/CLAUDE.md` as a project instruction.

The owner requires that after one consolidated scope approval Claude executes autonomously to a verified outcome, recovering from failures and review findings within scope, with fewer prompts and loops, not more.

## What Changes

- **Task state (C04).** Extend the existing ledger in place (schema 3, migration with backup, per-task lock added): the blueprint status set, a complete transition table with guards, evidence and invalidation (design § C04), one `transition()` used by every gate and the CLI, honest BLOCKED/PARTIAL. Repository identity becomes the git common directory so worktrees share their main checkout's task. Location stays unless it causes routine prompts (then the blueprint location).
- **Plan approval (C03, simplified in revision 3).** Captured from native `ExitPlanMode` approval in the main session and bound to the task, session and plan digest. No `## Scope` block is required. The approval stays valid for the task until it is cancelled, revoked or replaced by a newer approval. Fallback: the owner runs `groundwork task approve <KEY>` in their own terminal. Bounded small tasks run on the explicit request; classification is re-checked per operation so it cannot bypass approval.
- **Approval gate (revision 3).** PreToolUse denies covered writes of a MATERIAL task before approval. Read-only work and the task's own OpenSpec change files stay allowed. M0 asks/denies and the push guard are unchanged. Scope checks on repositories, branches, environments, targets and operation classes are **deferred** after Core.
- **Review evidence.** Captured from SubagentStart, PreToolUse/PostToolUse `SubagentHandback` and SubagentStop by `agent_id`; counted only for an allowlisted reviewer with a verified read-only definition, native provenance and matching `Reviewed:` fingerprint. Reused while the fingerprint is unchanged, across sessions. One review plus one re-review, then BLOCKED. Transcript scanning retired.
- **Five enforcement boundaries (C07)** incl. draft PRs, `gh pr ready`, `gh api` and MCP PR creation; PR metadata edits free; DONE only through the validated transition with a note reference; Stop blocks once per unchanged condition, then records PARTIAL.
- **Autonomous execution.** Auto mode after approval; no Groundwork asks after approval; native Auto mode decides routine permissions; autonomous fix-and-recheck loop with evidence reuse; two failed fixes or a third MUST_FIX → BLOCKED. Mandatory end-to-end acceptance with a planted validation failure and reviewer finding, 0 owner prompts after approval, measured against M1.
- **Automatic skill selection.** Intake directive from the existing deterministic classifier selects `reason`, `debug`, `plan`→`validate`, `clarify` (through `plan`/`reason`) and the reviewer; measured 3/3 per case without slash commands. Invocation is telemetry, never evidence.
- **Native task view.** Ledger checkpoints mirrored into the native list; TaskCompleted guard where the task tools exist; ledger authoritative.
- **Delegated agents.** Subagents inherit the parent task's approval and scope, cannot approve or widen, and are bound to one task.
- **Effective instructions.** Controlled CLI and Desktop test of the cause; isolated profile excludes the live user `CLAUDE.md`; every acceptance run records its instruction files; affected behavioural rows retested.
- **BREAKING (isolated profile only):** MATERIAL writes before approval, drafts and `gh api` PR creation are denied; non-allowlisted reviews no longer count.
- **Deferred after Core (revision 3):** scope block and scope gate, pre-approval plan validation, plan-revision invalidation, `/groundwork:approve` skill and its UserPromptExpansion hook. Preserved, not deleted: `~/cybertls/gw3-evidence/m2-2026-12-06/deferred-full-m2/`.

## Non-goals

- M3: Obsidian read-back quality, merge/rollout verification, resume binding, citation checks, status skill, full telemetry.
- New framework, orchestration engine, daemon, second ledger, event store, general Bash parser.
- Removing any M0 ask/deny rule or changing the push guard.
- Enabling native task tools or classifier settings on the user's behalf.
- Live `~/.claude` install; commit, push or PR without owner go-ahead.

## Capabilities

### New Capabilities
- `task-state`: status set, transition table, validator, BLOCKED/PARTIAL, repository identity, migration, native task view sync.
- `plan-approval`: native capture, task binding, rejection/cancellation/revocation, owner-terminal fallback, bounded small tasks, approval gate, delegation (revision 3; scope binding deferred).
- `review-evidence`: native-event capture, reviewer verification, fingerprint binding, reuse, review cap.
- `enforcement-boundaries`: five outcomes incl. draft and alternate PR routes; Stop once-per-condition.
- `autonomous-execution`: auto mode integration, autonomous recovery, end-to-end autonomy acceptance and overhead measurement.
- `effective-instructions`: controlled loading test, profile exclusion, per-run recording.

### Modified Capabilities
- `task-lifecycle`: evidence capture and completion move to native-event review records and the transition validator.
- `task-routing`: automatic skill selection directive; invocation is not evidence.

## Impact

- Code: `hooks/groundwork_tasks.py`, `hooks/groundwork_task_gate.py`, `hooks/require_material_review.py`, `hooks/groundwork_brief.py`, `scripts/merge_settings.py` + regenerated `hooks/hooks.json`, `install.sh`/`setup.sh`/`uninstall.sh` (profile `claudeMdExcludes`), `rules/core.md` (one line), tests, `evals/` autonomy fixture. Revision 3: no `skills/approve/`; `skills/plan/SKILL.md` keeps only the task-key and `## Verification` instruction.
- Hooks: new registrations SubagentStart, SubagentStop, TaskCompleted (17 entries; revision 3 drops UserPromptExpansion); InstructionsLoaded in test runs only.
- Runtime: isolated profile `~/.claude-gw30-m0` only; live `~/.claude` unchanged.
- Dependencies: Claude Code ≥ 2.1.295; `SubagentHandback` ≥ 2.1.271. Tested: CLI 2.1.316, Desktop 2.1.335.
