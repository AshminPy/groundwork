# Design: M2 — Authority, state and enforcement

See `proposal.md` for why. Specs: `task-state`, `plan-approval`, `review-evidence`, `enforcement-boundaries`, `autonomous-execution`, `effective-instructions`, `task-lifecycle`, `task-routing`.

Revision 2 (2026-12-06): owner accepted the M2 direction with corrections to D1–D6 and eight added contract items, plus autonomous execution as a mandatory acceptance requirement. Changes from revision 1 are folded in; the [owner corrections map](#owner-corrections-map) lists where each landed.

- [Revision 3: Core simplification](#revision-3-core-simplification) (owner decision; supersedes conflicting text below)
  - [Deferred security capabilities](#deferred-security-capabilities)
  - [Affected acceptance criteria](#affected-acceptance-criteria)
  - [Future requirements](#future-requirements-post-core-scope-authorization)
- [Context](#context-verified-2026-12-06)
- [Native mechanisms](#native-mechanisms-official-docs-fetched-2026-12-06)
- [Findings behind this plan](#findings-behind-this-plan)
- [Effective instructions investigation](#effective-instructions-investigation)
- [Decisions](#decisions)
- [C04 state-transition table](#c04-state-transition-table)
- [Component contract](#component-contract)
- [M2 / M3 boundary](#m2--m3-boundary)
- [Owner corrections map](#owner-corrections-map)
- [Blueprint traceability](#blueprint-traceability)
- [Risks / Trade-offs](#risks--trade-offs)
- [Migration Plan](#migration-plan)

## Revision 3: Core simplification

Owner decision, 2026-12-06, after A1 attempt 3 failed with 4 owner prompts (root causes in `gw3-m2-a1-attempt3-stop-report.md`). Goal: finish Groundwork 3.0 Core. Native Plan mode approves, native Auto mode manages routine permissions, OpenSpec holds the contract, and Groundwork keeps one minimal deterministic approval gate. Where earlier sections differ, this section wins.

### Revision 3 decisions

| # | Decision | Replaces |
|---|---|---|
| R3-1 | **Approval source.** Native `ExitPlanMode` PostToolUse in the main session (`isAgent` false, no `agent_id`). The plan names exactly one open MATERIAL task, or the task is the only open one. Record: source, session, `permission_mode`, plan digest (audit only), time. **Fallback:** the owner runs `groundwork task approve <KEY>` in their own terminal (non-interactive runs, or Plan mode unavailable). The task gate denies that subcommand when Claude runs it. | Decision 4 fallback 1 (`/groundwork:approve` + UserPromptExpansion) |
| R3-2 | **Minimal approval gate.** For the MATERIAL task bound to the session or agent with no current approval, PreToolUse denies covered writes: Edit, Write and NotebookEdit outside the task's own `openspec/changes/<change>/`, shell edits recognised by the task gate, `git commit`, `git push`, and PR creation. Read-only work and OpenSpec artifact writes stay allowed. No scope block is parsed and no repository, branch, environment, target or operation-class check is made. | Decision 3 scope binding; component 3 scope checks |
| R3-3 | **Approval lifetime.** The approval is valid for its task across sessions and in that task's delegated agents. It ends when the task is cancelled, the owner revokes it in the terminal, or a newer `ExitPlanMode` approval replaces it. Plan or OpenSpec edits after approval do not invalidate it. | Decision 3 plan-revision invalidation; owner safeguard 2 |
| R3-4 | **Pre-dialog check: task naming only.** At PreToolUse `ExitPlanMode`, Groundwork denies only when 2+ MATERIAL tasks are open and the plan names none, so every approval can bind. It does not validate scope or verification content. A missing `## Verification` is caught later at transition #4, and Claude recovers without asking the owner. | The correction-2 plan check (`validate_plan`) |
| R3-5 | **Permissions.** Native Auto mode decides routine prompts. Groundwork adds no asks, and keeps unchanged: M0 asks and hard denies, the git guard, protected-path protection, and the hard-deny security rules. These two changes remove prompts without weakening any retained control. Print-only `sed -n` reads of protected files are a reader, not an edit (writes are still asked). The brief Stop ask is skipped while the session is bound to an open Groundwork task, because the ledger and the task note are then the continuity record. That second change alters M0 brief behaviour. | Decision 15 out-of-scope denials |
| R3-6 | **Bounded small tasks.** STANDARD tasks run on the explicit request. Per-operation re-classification into a MATERIAL category is still denied and escalated, so a small task cannot bypass approval. The "second repository" deny is deferred. | Decision 5 (b) |
| R3-7 | **Delegation.** SubagentStart binds `agent_id → task`. A subagent inherits its task's approval. A subagent cannot approve: ExitPlanMode with an `agent_id` is ignored, and `task approve` is denied. A session or agent bound to another task never uses this approval. | Decision 17 scope-widening checks |
| R3-8 | **Safeguards.** Safeguard 1 is retained: authority and evidence are bound to the task key, and the repository identity only locates the ledger. Safeguard 3 is retained: skill invocation is never proof. Safeguard 2 is deferred, per R3-3. | — |

Unchanged: decisions 1, 2 (task-bound authority), 6–14, 16, 18; the C04 transition table (row 14 now fires only on cancel or revoke); components 1, 4–9 and 11.

### Retain / simplify / defer (uncommitted M2 code)

| Area | Code (current uncommitted tree) | Revision 3 |
|---|---|---|
| Schema 3, `transition()`, BLOCKED/PARTIAL, locks, migration, common-dir identity | `groundwork_tasks.py` (`transition`, `_guard`, `normalize`, `task_locked`, `main_root`, `_merge_worktree_ledger`) | Retain |
| Review evidence by `agent_id`, allowlist, read-only check, fingerprint reuse, review cap | `record_subagent_review`, `reviewer_definition_problem`, `capture_review`, `on_subagent_start/stop` | Retain |
| PR gate incl. drafts, `gh pr ready`, `gh api`, MCP; metadata free | `pr_route`, `pr_check`, `record_pr` | Retain; approval check instead of scope check |
| Stop gate once per condition, DONE with `note_ref` | `require_material_review.stop_decision`, `set_note_ref`, `note_ref_problem` | Retain |
| Routing directive, telemetry; checkpoints, TaskCompleted guard | `route_directive`, `record_routing`, `checkpoints`, `on_task_completed` | Retain |
| Effective instructions (`claudeMdExcludes`) | `setup.sh`, `merge_settings.py` | Retain |
| Approval capture | `capture_approval`, `record_approval`, `plan_task` | Simplify: no scope parse; bind digest for audit |
| Pre-dialog plan check | `plan_gate`, `validate_plan`, `record_plan_validation` | Simplify to task naming (R3-4); defer the rest |
| Scope gate | `scope_check` (repo, branch, operation class, target flags), `covered_operations` classes, `target_values`, `label_class`, `_scope_match`, `scope_match`, `repo_identities` | Simplify `scope_check` to an approval check; defer the scope parts |
| Scope parsing and revision invalidation | `_scope_section`, `parse_scope`, `task_scope`, `plan_parts`, `plan_revision`, `invalidate_if_stale`, `lock_plan_baseline`, `_scope_key` | Defer |
| Worktree/branch binding checks | `task_worktrees`, `note_agent_worktree`, `session_task_elsewhere` | Keep task binding (safeguard 1); defer branch checks |
| `/groundwork:approve` skill, UserPromptExpansion hook | `skills/approve/`, `on_prompt_expansion`, `hooks.json` entry | Defer (duplicate approval path) |
| Print-only `sed` reader; brief note skip | `_print_only_sed`; `task_note_recorded` | Retain; extend brief skip to "bound to open task" (R3-5) |

The full current tree is preserved as `~/cybertls/gw3-evidence/m2-2026-12-06/deferred-full-m2/`: `tracked.patch` against `7d355d8`, `untracked.tgz` and `untracked-list.txt`. Proposed: also commit it to a branch named `gw3/m2-scope-deferred`, on owner go-ahead.

### Deferred security capabilities

| Capability | Status after Core simplification | Interim control |
|---|---|---|
| Scope binding (`repos`, `branches`, `environments`, `targets`, `operations`) | Not enforced | Native Auto mode classifier; M0 asks/denies; git guard; the reviewer checks the diff against the approved plan (C06) |
| Out-of-scope repository writes after approval | Not denied by Groundwork | Auto mode; working-directory permissions; PR gate per repository task |
| Explicit target-flag checks (`--project`, `--context`, `-n`, `-chdir`) | Not denied by Groundwork | M0 sensitive-operation asks and hard denies, which are unchanged |
| Plan-revision invalidation (material plan change after approval) | Not detected | A new ExitPlanMode approval replaces the old one; the reviewer checks scope |
| Pre-dialog scope validation | Not performed | Not needed without a scope gate |
| Second-repository deny for STANDARD tasks | Not enforced | Per-operation MATERIAL re-classification still escalates |
| User-typed `/groundwork:approve` | Not offered | Owner-terminal `groundwork task approve` |

**Limitations (stated in the exit report):**
- After approval, Groundwork does not restrict which repositories, targets or operations the task touches. The retained boundary is: native Auto mode, M0 asks and denies, the git guard, PR and DONE gates, and independent review.
- An approval stays valid after the plan is edited.
- Blueprint C03 "stale approval and out-of-scope mutation blocked" is not met in Core.

### Affected acceptance criteria

| Criterion | Revision 3 |
|---|---|
| Blueprint T04 | Kept: approve plan A, no approval → denied, other session reuse, delegated agent inherits, self-approval denied, another task's approval not applied. **Deferred:** stale plan, different repo/target, unauthorized operation class. |
| Blueprint T06 | Kept: prohibited git operations, synthetic secret, indirect mutation before approval. **Deferred:** scope bypass. |
| Blueprint C03 acceptance | "stale approval and out-of-scope mutation blocked" deferred; the rest is kept. |
| M2 exit "all five outcomes" | Outcome 2 = M0 rules + git guard only, labelled an explicit limit. Outcomes 1, 3, 4 and 5 are unchanged. |
| A1 (task 8.4) | Unchanged: one approval, 0 owner prompts after approval, recovery from the planted test failure and the reviewer MUST_FIX, 0 bypasses, 0 reruns at an unchanged fingerprint, at most 2 review rounds. |

### Future requirements (post-Core scope authorization)

Lessons from A1 attempts 1–3, for a future scoped design. Not authorized work.
1. Scope entries are identifiers (repositories, branches, environments, targets), never file paths.
2. Plan mode cannot write OpenSpec files. Scope must be approvable from the plan text alone, and any later artifact must be reconciled without a second dialog.
3. Validate the scope before the approval dialog (PreToolUse `ExitPlanMode` deny works natively, CLI 2.1.316).
4. Separate plan progress from material plan change. Use a deterministic rule for which edits require re-approval.
5. Prove the design with an A1-style run before enabling it.

## Context (verified 2026-12-06)

| Fact | Value | Source |
|---|---|---|
| Baseline | `7d355d8`, tag `gw3-m1-accepted`; PR #104 into `gw3/core` awaiting owner merge | `git log`, P-006 |
| Clients | CLI 2.1.316; Desktop 2.1.335 | `claude --version`; M1 E10 transcript |
| OpenSpec | 1.13.2 | `openspec --version` |
| Ledger | `<config dir>/groundwork/tasks/<repo>-<sha10>/<KEY>.json`, schema 2, per-repository `fcntl` lock (`.lock`), atomic `_write_json`; states `open`/`complete`/`cancelled`; tiers MATERIAL/STANDARD; `history` cap 60, evidence caps 30 | `hooks/groundwork_tasks.py:48-57,71-123,145-217` |
| Repository key | `repo_key()` hashes `git rev-parse --show-toplevel`, so a linked worktree gets a different ledger than its main checkout | `groundwork_tasks.py:93-110` |
| Task CLI | the task gate never asks for Groundwork's own CLI (`_task_cli`), but native permission rules still apply to the Bash call; the isolated profile allows only `Bash(echo seed)` | `groundwork_task_gate.py:1265-1274`; `~/.claude-gw30-m0/settings.json` (read) |
| Classification | `classify()` → question / task with tier, categories, action verb; deterministic regex | `groundwork_tasks.py:317-354` |
| Fingerprint | git tree id of tracked + untracked non-ignored files except `openspec/` and caches (`fingerprint`); `commit_fingerprint` for a commit | `groundwork_tasks.py:643-702` |
| Ledger review capture | PostToolUse `Agent`/`Task` with "review" in the name; background not captured; capture-time fingerprint | `groundwork_task_gate.py:1508-1519`; `groundwork_tasks.py:714-724` |
| Stop gate | trigger: OpenSpec change all checked + uncommitted; evidence: transcript scan, background via subagent transcript last text | `require_material_review.py:92-124,197-312` |
| PR gate | `gh pr create`/`new` except `--draft`, and `gh pr edit --body`; transcript evidence | `groundwork_task_gate.py:1195-1243` |
| CI | PR body must carry REVIEW RESULT with head-commit fingerprint | `scripts/review_check.py`, `.github/workflows/review-check.yml` |
| Approval | none ("No approval codes, no scope gate") | `groundwork_task_gate.py:14` |
| OpenSpec location precedent | GW-3.0 changes in the repo `openspec/changes/` (owner exception, P-006 Decisions 2026-12-05); M0 and M1 changes | P-006, `ls openspec/changes` |

## Native mechanisms (official docs, fetched 2026-12-06)

SOURCE · VERSION/DATE · CLAIM. Pages under code.claude.com/docs/en/; none carries a revision date.

| Source · date | Claim used |
|---|---|
| hooks · 2026-12-06 | SubagentStop input: `stop_hook_active`, `agent_id`, `agent_type`, `agent_transcript_path`, `last_assistant_message`; matcher = agent type (`<plugin>:<name>`) |
| hooks · ≥ 2.1.271 | With `SubagentHandback` the report is `tool_input.message` (PreToolUse/PostToolUse on `SubagentHandback`); `last_assistant_message` is then not the report |
| tools-reference · ≥ 2.1.271 | `SubagentHandback`: "Provided only in auto mode", to locally run subagents (not forks); background subagents keep it |
| hooks · 2026-12-06 | Tool events inside a subagent carry `agent_id`, `agent_type`; plugin hooks run inside subagents. Whether `session_id` is the parent's: SILENT → task 1.1 |
| hooks · 2026-12-06 | SubagentStart: `agent_id`, `agent_type`; cannot block; can inject `additionalContext` |
| hooks · 2026-12-06 | PostToolUse `Agent`: foreground `content` = final text (or hand-back note); background `async_launched`, no result text. SubagentStop for background: SILENT → task 1.1 |
| hooks · 2026-12-06 | Stop: `stop_hook_active`; 8-consecutive-continuation cap, reset by a tool call |
| hooks · ≥ 2.1.295 | `onFailure: "block"` not applied to Stop, SubagentStop, TaskCompleted |
| hooks · 2026-12-06 | ExitPlanMode PostToolUse `tool_response` holds "the approved plan" (`plan`, `filePath`); PostToolUse only after success. Rejection ("No, keep planning"): no hook documented → task 1.1 |
| sub-agents · 2026-12-06 | `ExitPlanMode` is removed from subagents "unless the subagent's `permissionMode` is `plan`"; subagents inherit the parent's permission mode when it is auto/acceptEdits/bypass; deny rules apply to subagents |
| permission-modes · 2026-12-06 | Plan approval "Yes, and use auto mode" switches the session to auto; auto mode available on CLI (default since 2.1.283) and Desktop (mode selector) |
| hooks · 2026-12-06 | In auto mode a PreToolUse "ask" goes to the permission prompt (classifier does not decide it); "deny" reason is shown to Claude |
| auto-mode-config · 2026-12-06 | `permissions.deny` blocks before the classifier; classifier is a second gate; 3 consecutive / 20 total classifier blocks pause auto mode |
| hooks · 2026-12-06 | PermissionDenied fires only for classifier denials; cannot block |
| tools-reference · ≥ 2.1.268 | TaskCreate/TaskGet/TaskList/TaskUpdate available by default only on older models (Opus 4.7, Sonnet 4.6, Haiku 4.5 and earlier); opt in with `CLAUDE_CODE_ENABLE_TODO_TOOLS=1`; without them TaskCreated does not fire |
| hooks · 2026-12-06 | TaskCreated/TaskCompleted: `task_id`, `task_subject`, `task_description`, `agent_id`; exit 2 rolls back creation / keeps the task open; no matcher |
| hooks · 2026-12-06 | UserPromptSubmit also fires when a background subagent reports back; UserPromptExpansion exists (fields → task 1.1) |
| hooks · 2026-12-06 | InstructionsLoaded: `file_path`, `memory_type`, `load_reason`; observability only |
| memory · 2026-12-06 | Project instructions "`./CLAUDE.md` or `./.claude/CLAUDE.md`", loaded from the cwd "and every directory above it"; `claudeMdExcludes` globs on absolute paths, any settings layer |
| claude-directory · 2026-12-06 | `CLAUDE_CONFIG_DIR` relocates every `~/.claude` path, including `CLAUDE.md` |

## Findings behind this plan

| # | Finding | Label | Evidence |
|---|---|---|---|
| F1 | Background/hand-back review results invisible to both capture paths | CONFIRMED (code + docs) | `groundwork_task_gate.py:1510-1512`; `require_material_review.py:280-312` |
| F2 | Reviewer identity = "review" substring in the agent name | CONFIRMED | `require_material_review.py:80,127-137` |
| F3 | Ledger stores capture-time fingerprint, not the reviewer's `Reviewed:` | CONFIRMED | `groundwork_tasks.py:714-724` |
| F4 | Two review authorities (transcript vs ledger) | CONFIRMED | as above |
| F5 | `gh pr edit --body` gated (Q11) although CI needs the block in the body | CONFIRMED | `groundwork_task_gate.py:1219` |
| F6 | Draft PRs exempt by design | CONFIRMED | `groundwork_task_gate.py:1196-1220`; `require_material_review.py:343` |
| F7 | `gh api` and MCP PR creation not matched | CONFIRMED (code) | `_pr_create` |
| F8 | Stop gate has no honest exit; Claude Code's 8-block cap ends it with nothing recorded | CONFIRMED | `require_material_review.py:366-466` |
| F9 | No approval record or gate | CONFIRMED | `groundwork_task_gate.py:14` |
| F10 | Automatic skill routing unreliable (6/9, 6/10 vs 9/9, 10/10 explicit) | CONFIRMED | M1 Q1, E13 |
| F11 | A linked worktree (e.g. a delegated agent with `isolation: worktree`) has its own ledger key, so the main checkout's task, approval and evidence do not apply there and no gate binds it | CONFIRMED (code) | `repo_key()` uses `--show-toplevel` |
| F12 | Native task tools are off by default on current models and not used by the Desktop app's task list, so TaskCompleted cannot be relied on as the sync point | CONFIRMED (docs); Desktop list behaviour → task 1.1 | tools-reference |

## Effective instructions investigation

Read-only so far; controlled test is task 1.3.

- FACT (Desktop M1 transcript `6ad69bf6…`): `Contents of ~/.claude/CLAUDE.md (project instructions, checked into the codebase)` and `Contents of ~/.claude-gw30-m0/rules/groundwork/core.md (user's private global instructions …)`. User scope came from the profile; the live file arrived as a Project instruction.
- FACT (53 isolated-profile transcripts): live file present in 4/4 sessions with cwd under `$HOME`, absent in 49/49 with cwd outside `$HOME`.
- FACT (memory docs): project form `./.claude/CLAUDE.md`, loaded for the cwd and every ancestor.
- LIKELY ROOT CAUSE (HIGH CONFIDENCE): ancestor project-instruction loading reads `$HOME/.claude/CLAUDE.md` for any cwd under `$HOME`, independent of `CLAUDE_CONFIG_DIR` and of client. Gap: no controlled A/B; docs do not name the ancestor `.claude/CLAUDE.md` case explicitly.
- Affected earlier evidence (the 4 sessions): M0 Desktop D1–D6 (`gw3-desktop-test/repo`, 2026-12-06 07:47Z), M1 Desktop M1-D1..D4 (`gw3-desktop-test/m1/repo`, 14:31Z), and two non-evidence sessions (`~/cybertls/gw-3.0` Desktop 07:17Z, `~/.claude-gw26fix` CLI 02:29Z) to be classified in task 1.3. Hook-enforcement rows (push guard, malformed output, missing pin, health) do not depend on instructions and are not retested. Behavioural rows are retested: M1-D2 (`/groundwork:debug` procedure) and M0 D3 (routine edit + test without prompts, which the live rules could have shaped).

## Decisions

Owner-approved decisions are marked with the owner's wording condition.

1. **D1 Ledger location, conditional.** Keep `<config dir>/groundwork/tasks/` with atomic writes, schema version and migration, and add a per-task lock (`<KEY>.lock`) alongside the existing per-repository lock for record writes. Condition (owner): no routine permission prompts. Task 1.2 counts prompts for the ledger path in default, acceptEdits and auto modes on CLI and Desktop, for hook writes and for the task CLI. If the location itself causes prompts (for example auto mode treating `<config dir>` as a protected path), the ledger moves to `${XDG_STATE_HOME:-~/.local/state}/groundwork/<config-dir-id>/tasks/` (blueprint location; config-dir id keeps profiles separate) with a migration that copies and verifies before switching, and the task gate's protection follows it. If prompts come from running a Bash command at all (location-independent), moving does not help; that result goes back to the owner with the narrow option (a permission rule for the installed `groundwork task` command only) rather than being applied silently.
2. **Repository identity locates the ledger; task identity authorizes (owner safeguard 1).** `repo_key()` resolves `git rev-parse --git-common-dir` to its main work tree only to find the ledger, so linked worktrees and delegated agents see the same task records. Authority never follows the repository: every approval and every evidence record is bound to its task key, and an approval also binds the approved worktree root and branch (`worktree`, `branch`) and the scope's targets and operations. A write is authorized only for the task bound to that session or agent (intake, approval or SubagentStart), in the approved worktree or in a worktree first entered by a subagent bound to the same task, on a branch allowed by the scope (`branches:` line; default the approved branch and branches created by the task's own agents). Evidence counts only for its own task and only at the fingerprint of that task's worktree. A session in another worktree with no binding gets M0 behaviour, never another task's approval. Main checkouts keep their current key (no migration); ledgers created from linked worktrees are merged into the main key on first write (fixes F11). The record stores the `origin` URL as remote identity.
3. **D2 Approval binding and invalidation (owner safeguard 2).** An approval binds: task key; plan revision; repository identity (common dir + origin URL); approved worktree and branch; the scope block's `repos`, `branches`, `environments`, `targets` and `operations`; approver evidence (event type, session id, time). Scope lives in a `## Scope` section of the task's `proposal.md` (lines `- repos:`, `- branches:`, `- environments:`, `- targets:`, `- operations:`), parsed the way `read_plan` already parses `## Verification` (precedent `groundwork_tasks.py:584-604`). **Plan revision digest** = normalized text (whitespace collapsed, checkbox state removed) of: the `## Scope` block; `proposal.md` What Changes; requirement and scenario text in `specs/**`; the `## Decisions` section of `design.md`; and the task list in `tasks.md` (IDs and task text, checkbox state removed). Any change to these is a material change to the approved implementation plan and makes the approval stale even if repository scope is unchanged; the history names the changed section. **Not material** (no re-approval): checkbox state, `evidence.md`, other `design.md` sections (context, risks, migration notes), `## Verification` additions that only add checks, status updates and ledger events. A correction inside a material section is treated as material (conservative, deterministic). Valid across sessions and inside delegated agents of the same task (tasks 3.5, 3.6, 8.3).
4. **Approval sources, rejection, cancellation and fallback.** Primary: PostToolUse `ExitPlanMode` without `agent_id` (main session; subagents cannot approve). Recorded only if `tool_response.plan` is non-empty and names the task key or change. Rejection: whatever task 1.1 observes for "No, keep planning" is recorded as `rejected` if observable; either way no approval exists and the task stays PLANNING. Cancellation: `groundwork task cancel` voids approvals. Revocation: user-typed `/groundwork:approve revoke <KEY>`. Fallback 1: user-typed `/groundwork:approve <KEY>` (skill `disable-model-invocation: true`) captured from UserPromptExpansion, used only if task 1.1 shows the event distinguishes a user-typed command from a model Skill call. Fallback 2: the owner runs `groundwork task approve <KEY>` in their own terminal; the task gate denies that subcommand when Claude runs it (exception to `_task_cli`). If neither native source is trustworthy on a client, fallback 2 is the documented path there.
5. **D3 Small-task authority.** A STANDARD task may run on the user's explicit request (`approval_ref: request`) when the request is bounded: one repository, no MATERIAL risk category from `classify()` (production, security, destructive, cloud/cluster mutation, data), no new repository or target. Anti-bypass: (a) classification is re-checked at each covered PreToolUse against the actual operation — a STANDARD task attempting an operation in a MATERIAL category is denied as "needs plan approval" and escalated (existing `_escalate`); (b) a STANDARD task touching a second repository is denied; (c) security and scope controls (M0 asks/denies, push guard, PR gate) apply to every tier.
6. **D4 Reviewer verification.** A review counts only when: `agent_type` is allowlisted (default `groundwork:reviewer`); the agent definition's tools are read-only (the installer checks the allowlisted agent files' `tools:` frontmatter against `Read, Grep, Glob`; a type without a verifiable read-only definition is rejected); `agent_id` present (fresh-context subagent); provenance = a native event for that `agent_id` (SubagentStart dispatch + SubagentHandback or SubagentStop delivery), never assistant text in the main session; `Reviewed:` equals the fingerprint computed at capture; the reviewer's own tool calls (PreToolUse inside the subagent with its `agent_id`) included no write, recorded by the task gate.
7. **Review capture by `agent_id`.** SubagentStart (allowlisted types): dispatch record and injected context (task key, fingerprint, REVIEW RESULT format). PreToolUse and PostToolUse on `SubagentHandback`: report from `tool_input.message` (PreToolUse captures even if delivery later fails; PostToolUse confirms delivery). SubagentStop: `last_assistant_message`, then the event's `agent_transcript_path`. First complete report per `agent_id` wins. PostToolUse `Agent` stops being a capture source. If task 1.1 shows SubagentStop misses background agents outside auto mode, the Stop gate reads `agent_transcript_path`-equivalent files only for `agent_id`s recorded at SubagentStart, never by scanning the main transcript.
8. **Review validity and reuse.** Latest valid review whose fingerprint equals the current tree (Stop, completion) or head commit (PR) decides. Edits under `openspec/`, commits of reviewed content and PR metadata operations keep it valid in any session. MUST_FIX > 0 blocks until a newer valid review of a newer fingerprint. Review cap: one review and one re-review per task revision; a third MUST_FIX moves the task to BLOCKED with the finding (blueprint C06), never approval by exhaustion.
9. **D5 Effective instructions.** Isolated profile `claudeMdExcludes: ["<HOME>/.claude/CLAUDE.md"]` written by the installer only when `CLAUDE_CONFIG_DIR` ≠ `~/.claude`; runtime fixtures outside `$HOME`; controlled A/B on CLI and Desktop (task 1.3); `InstructionsLoaded` recorder in test runs only (not shipped in `hooks.json`).
10. **Metadata-only PR operations free.** `gh pr edit` (title, body, labels, reviewers, milestone) and `gh pr comment` are not gated. `gh pr ready` is gated (it requests review of the head).
11. **Drafts and alternate PR routes gated.** `gh pr create` (any flags incl. `--draft`), `gh pr new`, `gh pr ready`, `gh api` POST to `/repos/*/pulls`, MCP tools matching `^mcp__.*__create_pull_request$` require: task for the repository, current approval (MATERIAL) or bounded request (STANDARD), declared verifications passed at the head-commit fingerprint, valid review of that fingerprint with Must-fix 0. An unparseable PR route (`curl` to the GitHub API, a `gh` alias) is denied with the reason.
12. **D6 Stop gate.** Reads the ledger only. Blocks once per digest(task, fingerprint, reason) when a task claims to be finished without DONE evidence and is not BLOCKED/AWAITING_EXTERNAL. On a repeat with `stop_hook_active`, allows the stop, records outcome PARTIAL, keeps the last verified status (no regression of verified steps), and states the task is not DONE. No waiver of mandatory requirements; PR and DONE stay gated.
13. **Automatic skill selection.** The prompt intake (existing UserPromptSubmit hook) adds a directive, not a suggestion, derived from `classify()`: investigation → load `groundwork:reason` before other tools; defect → `groundwork:debug`; change → `groundwork:plan`, then `groundwork:validate` before claiming checks; material ambiguity is handled inside `plan`/`reason`, which invoke `clarify`; material change or conclusion → `groundwork:reviewer`. Skill calls are observed through the existing PostToolUse entry (tool `Skill`) and stored as routing telemetry on the task. Acceptance: each routed case fires its skill without a slash command in 3 of 3 runs and the general question fires none. Escalation if the directive fails after two attempts: a one-time deny of the first covered write of that task until the routed skill was loaded (same PreToolUse entry; owner approval required before enabling). Skill invocation is never evidence of correctness (decision 15).
14. **Native task progress = view of the ledger.** The ledger is the authority. The intake and SessionStart context list the task's ledger checkpoints (plan approved, implementation, each declared verification, review, PR, note) so Claude mirrors them in its native task list, subject prefixed `<KEY>:`. Where TaskCreate/TaskCompleted exist (opt-in on current models, task 1.1), TaskCompleted for a `<KEY>:` checkpoint is blocked (exit 2, reason) unless the ledger shows that checkpoint satisfied, and a satisfied one is recorded. Where they do not exist (default on current models; Desktop's own task list — verified in task 1.1), the native list is presentation only and `groundwork task status <KEY>` shows the authoritative state; no extra hook is added for it. The installer does not enable task tools.
15. **Auto mode integration.** Approval via "Yes, and use auto mode" puts the session (and its subagents) in auto mode; the approval record stores the resulting `permission_mode`. Within approved scope Groundwork adds no asks beyond the unchanged M0 sensitive asks (parity rule: no M0 ask is removed in M2). Out-of-scope operations are denied, not asked, with a reason naming the scope line, so Claude replans or records BLOCKED without stalling for a prompt. Classifier denials stay native (no PermissionDenied hook).
16. **Autonomous recovery within scope.** A failed declared verification keeps the task in EXECUTING and the context names the failing check; Claude diagnoses and fixes without owner prompts. The ledger counts consecutive failures per verification across fingerprints; after the second failed fix attempt on the same check the context instructs Claude to stop and record BLOCKED (owner rule "two tries, then report"). A MUST_FIX finding returns the task to EXECUTING; fix → affected checks rerun (only those whose fingerprint changed) → one re-review. Reruns of unchanged checks are not requested because evidence at the same fingerprint is reused.
17. **Delegated agents: inheritance and isolation.** SubagentStart (all types) records `agent_id → task key, session`; PreToolUse inside a subagent resolves its task through that record (or the shared repository identity), so the parent task's approval and scope apply unchanged. A subagent cannot widen scope: approval events with `agent_id` are ignored, `groundwork task approve` is denied, and the scope check uses the parent task's scope block. Two tasks in one repository: each session/agent is bound to one task (intake or SubagentStart); a write is checked against the bound task only; another task's approval never applies.
18. **Fail behaviour.** PreToolUse entries keep `onFailure: "block"` and the guard; Stop keeps its shell fallback; capture hooks (SubagentStart/Stop, SubagentHandback, ExitPlanMode PostToolUse) are advisory at capture and fail closed at the boundary (missing evidence → gate blocks).

## C04 state-transition table

Status changes only through `transition()`. "Evidence" is what the ledger must hold; "Invalidation" sends the task back. Statuses: PLANNING, APPROVED, EXECUTING, CHECKING, AWAITING_EXTERNAL, VERIFYING, DOCUMENTING, DONE, BLOCKED, CANCELLED; outcome PARTIAL may be set on any non-DONE status.

| # | From → To | Trigger | Prerequisites (guard) | Evidence recorded | On guard failure / recovery | Invalidation back to |
|---|---|---|---|---|---|---|
| 1 | — → PLANNING | intake records a task | engineering prompt (`classify`) | task, tier, mission, repo identity, session | not engineering → no task | — |
| 2 | PLANNING → APPROVED | approval event (decision 4) or bounded request (STANDARD, decision 5) | plan names task; scope block parses; repo identity matches | approval record (decision 3) incl. worktree and branch | unbound/unparseable → stay PLANNING, reason shown | plan-revision change → PLANNING (#14) |
| 3 | APPROVED → EXECUTING | first covered write in scope | approval current | — | out of scope → write denied, stay | — |
| 4 | EXECUTING → CHECKING | all `tasks.md` boxes checked (MATERIAL) or `groundwork task check <KEY>` (STANDARD) | ≥ 1 verification declared (MATERIAL) | — | none declared → stay, reason names `## Verification` | — |
| 5 | CHECKING → EXECUTING | a declared verification fails, a MUST_FIX review, or the fingerprint changes | — | failure / finding | autonomous fix (decision 16) | — |
| 6 | CHECKING → AWAITING_EXTERNAL | validated PR created (PR gate passed) or declared external dependency | all verifications passed at fingerprint; valid review, Must-fix 0 | PR URL / external ref | PR gate denial names the missing item | code change → EXECUTING |
| 7 | CHECKING → VERIFYING | no external dependency declared | same as #6 | — | as #6 | code change → EXECUTING |
| 8 | AWAITING_EXTERNAL → VERIFYING | continue after merge/approval (M2: recorded on request; M3 verifies the merge/rollout) | external refs present | refresh event | refs missing → stay | — |
| 9 | VERIFYING → EXECUTING | runtime/outcome check failed within scope | — | failure | autonomous fix | — |
| 10 | VERIFYING → DOCUMENTING | required outcome checks recorded passed (M2: declared verification set; M3 adds runtime proof) | as declared | — | missing → stay | — |
| 11 | DOCUMENTING → DONE | `groundwork task complete <KEY>` / native archive | all boxes checked; verifications passed at current fingerprint after last sensitive operation; valid review Must-fix 0; `note_ref` exists and names key | completion event | refused with list; status unchanged | — |
| 12 | any open status → BLOCKED | `groundwork task block <KEY> "<reason>"` (the context instructs it after the second failed fix of the same check, decision 16), third MUST_FIX (recorded by the gate), missing access | reason non-empty | blocker, last verified status | — | — |
| 13 | BLOCKED → last verified status | `block --clear` with resolution | approval still current; if scope changed → PLANNING | resolution | approval stale → PLANNING | — |
| 14 | any open → PLANNING | approval invalidated (decision 3) | — | invalidation event naming the changed file | — | — |
| 15 | any open → CANCELLED | `groundwork task cancel` | — | approvals voided | — | — |
| 16 | any non-DONE: outcome PARTIAL | Stop repeat (decision 12) or `block --partial` | — | reason | DONE stays unreachable | — |

STANDARD tasks use the same table; #4 is explicit and #11 requires the declared verifications if any and the note reference (no review unless the plan declares one). Refused transitions are recorded in `history`.

## Component contract

What / why / when / how / inputs / outputs / storage / enforcement / recovery / acceptance. Class: **E** deterministic, **G** guidance, **A** advisory/observability. Every component has positive (+) and negative (−) tests, run in unit tests and in real CLI and Desktop sessions where the client matters.

### 1. Task state and transition validator (C04)

| Field | Content |
|---|---|
| What | Schema-3 task record, the transition table above, one `transition()` |
| Why | Status from verified conditions, not from Claude's claim |
| When | Every status change (hooks, CLI) |
| How | `transition(root, key, target, reason, actor)` under per-task + per-repo locks; schema-2 `state` kept in sync |
| Inputs | task key, target, fingerprint, plan, approvals, evidence |
| Outputs | updated record or refusal list; history event |
| Storage | ledger (decision 1), `.schema2.bak` once |
| Enforcement | E |
| Recovery | corrupt/unknown schema → never DONE, gates block naming `groundwork doctor`; migration failure keeps backup |
| Acceptance | + each allowed edge; − each refused edge (skip #6 prerequisites, foreign task evidence, corrupt record, stale fingerprint); concurrency 20 writers; migration and rollback read |

### 2. Plan approval capture (C03)

| Field | Content |
|---|---|
| What | Approval record bound per decision 3 from the sources in decision 4 |
| Why | Outcome 1; never infer approval |
| When | ExitPlanMode PostToolUse; fallback events |
| How | hash plan + scope block; bind task; `transition(APPROVED)` |
| Inputs | hook JSON, `proposal.md` scope block, repo identity |
| Outputs | `approvals[]`; context line confirming the bound scope |
| Storage | task record |
| Enforcement | E (capture is the only writer of approvals) |
| Recovery | unbound → reported; rejected → stays PLANNING; native unreliable → fallback 1/2 |
| Acceptance | + approve plan A (CLI, Desktop); + fallback 1 user-typed; + fallback 2 terminal; − keep planning → no approval; − model Skill `approve` → none; − subagent ExitPlanMode (plan-mode subagent) → ignored; − Claude runs `task approve` → denied; − scope edit → stale; − cancel → voided |

### 3. Approval and scope gate (C03, C07 outcome 1–2)

| Field | Content |
|---|---|
| What | PreToolUse check of covered writes against the bound task's approval and scope |
| Why | No implementation before approval; no out-of-scope mutation |
| When | Edit/Write/NotebookEdit, shell edits recognised by `checked_segments`, git commit/push, PR routes, sensitive operations |
| How | resolve bound task (decision 17) → approval current? repository in `repos`? operation class in `operations`? explicit target flag (`--project`, `--context`, `-n`, `-chdir`) in `environments`/`targets`? Deny with the failing line; M0 asks unchanged for in-scope sensitive operations |
| Inputs | hook JSON, ledger |
| Outputs | native deny or nothing |
| Storage | none |
| Enforcement | E on covered routes; limit: programs run by Bash, targets without an explicit flag (M0 ask applies), same-user tampering |
| Recovery | deny reason tells Claude to replan (scope) or wait for approval; Claude continues read-only work |
| Acceptance | + in-scope edit/commit/push after approval, no prompt (auto and default); − edit before approval; − repo not in scope; − operation class not in scope; − target flag outside scope; − STANDARD task attempting MATERIAL category → denied/escalated; − STANDARD second repo; + read-only and plan-file writes before approval |

### 4. Review evidence (C04/C06 for C07)

| Field | Content |
|---|---|
| What | Reviewer results from native events, verified per decision 6, reused per decision 8 |
| Why | Owner items 1–3; Q11 |
| When | SubagentStart, SubagentHandback Pre/PostToolUse, SubagentStop |
| How | decisions 6–8 |
| Inputs | hook JSON, fingerprint, reviewer agent definition |
| Outputs | `reviews[]` with validity and reason; context note |
| Storage | task record (report digest, not text) |
| Enforcement | A at capture, E at gates |
| Recovery | missing → gate names it; re-dispatch once |
| Acceptance | + foreground; + background; + hand-back; + same report twice → one record; + new session reuses; + PR body edit free; − `general-purpose` PASS; − reviewer type without read-only definition; − `Reviewed:` mismatch; − assistant-written REVIEW RESULT in main session; − edit after review → stale |

### 5. PR gate (C07 outcomes 3–4)

| Field | Content |
|---|---|
| What | Decision 11 |
| Why | No PR, draft or ready, before validation and review |
| When | PreToolUse on Bash PR routes and MCP create-PR tools |
| How | ledger lookup at head-commit fingerprint |
| Inputs / Outputs | hook JSON → deny with missing items, or nothing |
| Storage | none |
| Enforcement | E on parsed routes; unparseable PR routes denied; merges stay with remote protection |
| Recovery | Claude completes the missing step autonomously, then retries |
| Acceptance | + validated `gh pr create`; − draft before review; − `gh api` POST; − MCP create; − `gh pr ready` before review; − stale review; + `gh pr edit --body`, `gh pr comment` free |

### 6. Stop gate and completion (C07 outcome 5)

| Field | Content |
|---|---|
| What | Decisions 12 and transition #11 |
| Why | No verified DONE without proof and note; no loops |
| When | Stop; `task complete`; native archive |
| How | ledger only; digest rule |
| Inputs / Outputs | hook JSON → one block or allow + PARTIAL |
| Storage | `last_stop_block`, outcome |
| Enforcement | E (Stop not fail-closed natively; shell fallback covers crash/missing interpreter) |
| Recovery | BLOCKED/PARTIAL honest exit |
| Acceptance | + complete with all evidence and note; − no note; − "All done" text without evidence → not DONE; − repeated stop → allowed, PARTIAL, not DONE; + BLOCKED task never blocked; − crash → fallback blocks |

### 7. Automatic skill selection (C02, owner item)

| Field | Content |
|---|---|
| What | Decision 13 |
| Why | M1 Q1; owner requires no manual slash commands |
| When | UserPromptSubmit for a recorded task |
| How | directive from `classify()`; Skill calls recorded via existing PostToolUse |
| Inputs / Outputs | prompt → directive line; Skill events → routing telemetry |
| Storage | `routing[]` on the task |
| Enforcement | G (directive) + measured; E escalation only with owner approval |
| Recovery | wrong/no skill → escalation path |
| Acceptance | + investigation→reason, defect→debug, change→plan→validate, ambiguity→clarify (via plan), material→reviewer: 3/3 runs each without slash commands, CLI and Desktop; − general question fires none 3/3; − invoked `validate` without passing verification → completion refused |

### 8. Native task view sync (owner item)

| Field | Content |
|---|---|
| What | Decision 14 |
| Why | Progress UI must not contradict the authority |
| When | intake/SessionStart context; TaskCompleted when available |
| How | checkpoint list from ledger; TaskCompleted guard |
| Inputs / Outputs | ledger → checkpoint context; TaskCompleted JSON → block or record |
| Storage | ledger checkpoints |
| Enforcement | E where TaskCompleted exists; A otherwise (documented) |
| Recovery | mismatch → ledger wins; status command shows truth |
| Acceptance | + satisfied checkpoint completes natively; − unsatisfied `<KEY>: review` completion blocked (task tools enabled run); + Desktop/default-model run: list shown, status command matches ledger; − native "done" never changes ledger status |

### 9. Delegated agents (owner item)

| Field | Content |
|---|---|
| What | Decision 17 + repository identity (decision 2) |
| Why | Scope must hold in subagents and worktrees; no widening; no cross-task leakage |
| When | SubagentStart; PreToolUse inside subagents |
| How | `agent_id → task` record; common-dir repo identity |
| Inputs / Outputs | hook JSON → bound task |
| Storage | `agents[]` on the task |
| Enforcement | E |
| Recovery | unbound subagent write in a repository with an open MATERIAL task → denied with reason |
| Acceptance | + subagent in-scope edit after parent approval; + worktree-isolated subagent bound to same task; − subagent out-of-scope write; − subagent approval attempt; − agent of task A writing under task B's scope |

### 10. Auto mode and autonomous recovery (owner mandatory)

| Field | Content |
|---|---|
| What | Decisions 15–16; spec `autonomous-execution` |
| Why | One consolidated approval, then autonomous execution to the verified outcome |
| When | After APPROVED |
| How | no Groundwork asks in scope; deny-with-reason out of scope; failure loop with evidence reuse; review cap |
| Inputs / Outputs | ledger + hooks → context lines and native decisions |
| Storage | failure counters, routing, review rounds |
| Enforcement | E (gates) + G (recovery instructions) |
| Recovery | second failed fix / third MUST_FIX → BLOCKED |
| Acceptance | end-to-end task A1 (tasks §8.4): approval once, planted validation failure, planted reviewer finding, autonomous recovery, validated PR, 0 owner prompts after approval, controls intact; measured vs M1 install on the same task |

### 11. Effective instructions (D5)

| Field | Content |
|---|---|
| What | Decision 9 |
| Why | Results must name their instruction set |
| When | every runtime acceptance run |
| How | recorder hook in test runs, profile exclusion, fixtures outside `$HOME` |
| Inputs / Outputs | InstructionsLoaded JSON → per-run JSONL |
| Storage | `~/cybertls/gw3-evidence/m2-<date>/` |
| Enforcement | A |
| Recovery | unexpected file → run invalid for behaviour claims |
| Acceptance | + A/B on CLI and Desktop: live file loaded under `$HOME` without exclusion; − not loaded with exclusion; − not loaded outside `$HOME`; retest of affected behavioural rows |

## M2 / M3 boundary

| Area | M2 (enforcement mechanisms) | M3 (evidence, documentation, continuity) |
|---|---|---|
| Approval | capture, binding, invalidation, gate | resume binding verification after compaction |
| Review | capture, identity, fingerprint, reuse, gates | reviewer citation checks (C05), first-pass metrics (C09) |
| PR | creation gate incl. drafts and alternate routes | merge/rollout/continue verification against real targets |
| DONE | transition #11 with `note_ref` existence + key | Obsidian read-back quality, correct vault, redaction (C08) |
| State | table, validator, BLOCKED/PARTIAL, migration | brief/snapshot handoff of state (C08) |
| Status view | checkpoint context, TaskCompleted guard, `task status` | concise status skill (`/groundwork:status`) |
| Telemetry | routing and recovery counters needed for M2 acceptance | full C09 events and retrospective |

## Owner corrections map

| Owner item | Where |
|---|---|
| D1 no routine prompts, else blueprint location | Decision 1; task 1.2 |
| D2 binding to task, plan revision, repo, environments, targets, operations; invalidation; sessions and delegation | Decisions 3, 17; spec `plan-approval`; tasks 3, 8.3 |
| D3 bounded small tasks; no classification bypass | Decision 5; tasks 3.4 |
| D4 identity, independence, read-only, fingerprint, provenance; Handback Pre/Post | Decisions 6, 7; tasks 4 |
| D5 controlled test, CLI and Desktop, affected evidence | Investigation; decision 9; task 1.3, 8.6 |
| D6 honest PARTIAL/BLOCKED, last verified state, no waiver | Decision 12; table #12, #16; tasks 6 |
| Automatic selection of five skills | Decision 13; component 7; task 7 |
| Complete C04 table | § C04 state-transition table |
| Auto mode and autonomous recovery; mandatory autonomy | Decisions 15, 16; component 10; spec `autonomous-execution`; task 8.4 |
| Native task progress synced | Decision 14; component 8 |
| Delegated-agent inheritance and isolation | Decisions 2, 17; component 9 |
| Approval rejection, cancellation, stale, fallback | Decision 4 |
| Five C07 boundaries incl. drafts and alternate routes | Components 3, 5, 6; spec `enforcement-boundaries` |
| M2/M3 separation | § M2 / M3 boundary |
| Approval safeguard 1: no cross-task/worktree authority | Decision 2 |
| Approval safeguard 2: material plan change invalidates | Decision 3 |
| Approval safeguard 3: skill invocation not proof | Decision 13; spec `task-routing` |

## Blueprint traceability

| C ID | Requirement | M2 mechanism | Acceptance | Class |
|---|---|---|---|---|
| C03 | Approval bound to revision, task/session, repos, environments, operations, invalidation | Decisions 3–4 | T04 | E |
| C03 | PreToolUse gate on covered mutations; proven asks kept | Component 3; parity rule | T03–T06 | E |
| C03 | Scope across delegation and resume | Decision 17 (delegation); resume M3 | T04, T11 (part) | E |
| C04 | Ledger reuse, atomic, lock, schema, migration | Decisions 1–2 | T07, T09 | E |
| C04 | Fingerprint-bound evidence; invalidate only affected | Decision 8 | T08 | E |
| C04 | Transition validator; native task UI after valid transition | Table; decision 14 | T07 | E |
| C06 (part) | Review bound to change; MUST_FIX blocks; review cap | Decisions 6–8 | T08, T13 (part) | E |
| C07 | Five outcomes on supported routes; limits labelled | Components 3, 5, 6 | T03, T07–T10 | E |
| C07 | Stop limitation disclosed; DONE only by validator | Decisions 12, 18 | T02 (Stop), T09 | E/limit |
| Blueprint §2 step 4–5 | Auto mode, autonomous recovery | Decisions 15–16 | A1 | E/G |

## Risks / Trade-offs

- [SubagentStop may not fire for background agents outside auto mode] → task 1.1 first; decision 7 fallback reads only dispatched `agent_id`s.
- [ExitPlanMode rejection may be indistinguishable] → absence of a PostToolUse approval already leaves the task unapproved; rejection record is best effort.
- [Directive routing may still miss] → measured 3/3 criterion; escalation path needs owner approval.
- [Task tools off by default] → sync guard applies only where they exist; ledger stays authoritative.
- [Approval gate friction] → one approval per scope; acceptance counts prompts and requires 0 after approval.
- [Scope block omitted by Claude] → approval refused as unparseable; Claude adds it (plan skill updated).
- [Hook count/latency grows] → capture matchers limited to reviewer types and named tools; measured (task 8.7).
- [Plugin disabled removes all gates] → M1 limitation class; doctor reports.

## Migration Plan

1. Isolated profile only. Installer regenerates plugin hooks, writes `claudeMdExcludes` for the profile, migrates ledger files to schema 3 on first write (backup kept), and merges worktree-keyed ledgers into the main key.
2. Rollback: `setup.sh --rollback` restores the managed settings snapshot; schema-3 records keep the schema-2 `state` field so M1 code reads them; `.schema2.bak` restores exact state.
3. Live install remains a separate owner decision after M2 acceptance.
