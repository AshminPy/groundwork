# Design: Groundwork 3.0.0-rc.2 — Core foundation (C1–C7)

Scope source: owner RC2 specification (2026-12-09). Line numbers refer to `ffb33e8` unless marked WIP (uncommitted Phase 1 work in this worktree). Files are `hooks/groundwork_tasks.py` (tasks) and `hooks/groundwork_task_gate.py` (gate) unless named.

## 1. Existing implementation coverage

| Capability | Classification | Evidence at `ffb33e8` |
|---|---|---|
| C1 acceptance | MISSING (built in WIP) | No `## Acceptance` parsing; `read_plan` (tasks L832) yields verify, outcomes, checkbox counts only |
| C2 multi-repo | PARTIAL (built in WIP) | `pr:` outcomes and `required_prs` exist; `checks_problems` treats Verification as one flat list |
| C3 one task per session | PARTIAL | `on_prompt` (gate L1945) → `intake` (tasks L597) → `bind_session` (L1081) is additive; `bound_task` (L1207) picks the newest bound task; a new key always creates a task (L650-654); no new-session instruction anywhere |
| C4 tracker | PARTIAL | `status KEY` text (L2453); `render` (L2276), `owner_action` (L2244), `next_action` (L2211); checkpoints (L1923) are evidence checkpoints, not an active step; no `--json`; no Mod or pane code |
| C5 subagents | PARTIAL | `on_subagent_start` (gate L1691) binds agents and frames reviewers; `on_subagent_stop` (L1724) → `record_subagent_review` (tasks L1474); reviewer freshness enforced (gate L2240-2245, tasks L1726); no assignment/handover contract for other agents |
| C6 routing | MISSING | Only `agents/reviewer.md:5` `model: opus`; no effort settings or routing anywhere |
| C7 telemetry | PARTIAL | `groundwork_telemetry.py` turn records (`build_record` L510) and tool records (L487) without task key or tokens; `task_metrics` (tasks L1346) hard-codes compactions/tokens as unknown; `groundwork_brief.py` preserves brief across PreCompact/SessionStart |

## 2. Reused source files and functions

| Need | Reused |
|---|---|
| Plan parsing (C1, C2, C4) | `read_plan` → `_read_own_plan` (WIP); `CHECKBOX_ANY`/`CHECKBOX_DONE` for steps |
| Running a check (C1) | `run_check` (`groundwork task check KEY -- CMD`), gate unwrap `_without_runner` — the same path `## Outcome` `check:` items use |
| Evidence (C1, C2) | `evidence.verifications`, `cap_runs` (WIP), `evidence_state`, `checks_problems` |
| Post-merge timing (C1, C2) | `required_prs`, PR read-backs, `outcome_state` |
| Repo identity (C2) | `origin_slug` (validated `origin` remote), `main_root`, `_all_roots` |
| Owner-only actions (C1) | `approve` guard (`CLAUDECODE` refusal) and gate `task approve` denial, extended to `task waive` |
| Session/task identity (C3) | `intake`, `classify`, `work_key`, `continuation`, `bind_session`, `bound_task`, `approval_check` (gate L1300), `presented_problem` (tasks L1095) |
| Status (C4) | `render`, `status_lines`, `next_action`, `owner_action`, `phase`, `checkpoints` |
| Subagents (C5) | `on_subagent_start`, `bind_agent` (L1149), `on_subagent_stop`, `capture_review` pattern, `take_pending_notes`, gate SendMessage branch |
| Telemetry (C7) | `groundwork_telemetry.py` (`build_record`, `build_tool_record`, `default_path`), `usage.jsonl` (statusline `ctx_pct`), `record_task_metrics` |
| Context (C7) | `groundwork_brief.py` (`refresh`, `task_block`, `on_session_start`), PreCompact/SessionStart hooks |
| Redaction | `_secret_patterns()` (`redact`, WIP) |
| Migration | `SCHEMA`, `normalize`, `save_task` backups |

## 3. Data contracts and state

- **Task record schema 5** (WIP): approvals carry `schema`; verification entries may carry `accept`, `stage`, `repo`, `env`, `resource`, `revision`, `digest`, `approval`, `source`, `evidence`; `waivers[]` (item, reason, ts, tty, session, approval). Phase 2–4 add: `session_bound` (true: the task's sessions follow one task per session; `session_owner()` derives the owned task: the one open task a session is bound to, else the task it last closed), `steps{id: {state, ts, agent}}`, `handovers[]` (agent id, step, result, deliverables, files, verification, risks, ts), `routing[]` (agent id, requested model/effort, actual model/effort, source). All new fields optional; absent means the rc.1 behaviour.
- **Plan format** (OpenSpec `tasks.md`/`design.md`):
  - `## Verification` lines may end `(repo: owner/name)`; untagged = home repository.
  - `## Acceptance` items `- A<n> <expected behaviour>` with fields `req:` (linked requirement id), `stage: pre|post`, `repo:`, `env:`, `resource:`, `each:`, `needs:` (prerequisite items), `after:`, `paths:`, and exactly one of `run:` + `expect:` or `observe:`; or `- none: <reason>`. Scenario kind (positive, negative, failure, recovery) is part of the item text.
  - `tasks.md` steps: `## N. <phase>` headings and `- [ ] N.M <step>` lines are the stable step ids; a step line may end `(repo: owner/name)`.
- **`status KEY --json`**: versioned (`"version": 1`) read-only projection: task key, title, sessions, lifecycle status and phase, steps (id, title, parent, repo, state, evidence, agent, started/ended), active and ready steps, blockers and owner action, verification/review/PR/acceptance summaries, elapsed time, last update, usage (or `null` = UNKNOWN). Step state is derived, never stored as a second state machine: PENDING, RUNNING (checkpoint open), REPORTED COMPLETE (box ticked or handover completed), VERIFIED (linked check passed at the current fingerprint), FAILED, STALE, BLOCKED, WAITING (post/after/pending PR), WAIVED, UNKNOWN.
- **Step checkpoint** (smallest mechanism): `groundwork task step KEY N.M start|done|block "<reason>"`. A subagent's step comes from its `HANDOVER RESULT` (C5, Phase 4): the SubagentStart payload carries no prompt, so a step is not bound at agent start. File access never moves a step.
- **Mod packaging** (precedent: the installed `savvy-progress` Mod, `hooks/register.tsx` + `types/index.d.ts` + manifest `types`): `hooks/groundwork_mod.tsx`, state contract in `types/index.d.ts`, `"types"` in `.claude-plugin/plugin.json`; `claude plugin validate .` checks the contract.
- **Handover block** returned by a subagent: `HANDOVER RESULT` with `Task:`, `Step:`, `Result: completed|partial|blocked|failed`, `Deliverables:`, `Files changed:`, `Verification:`, `Risks:`.
- **Telemetry**: `events.jsonl` and `tool_events.jsonl` records gain `task` and `model`/`effort` (from hook payload when present, else omitted = UNKNOWN); `turn_usage.jsonl` (new, written by the Mod) holds one record per `turn.complete`: ts, session, turn id, agent id, model, input/output/cache-creation/cache-read tokens, duration. `task_metrics.compactions` counts PreCompact events for the bound task.
- **Routing config** in `~/.claude/groundwork/config.json`: `routing.profile = "baseline" | "hybrid"` (default `baseline`).

## 4. Native Claude Code compatibility (client 2.1.316)

Checked against the official docs (2026-12-09): code.claude.com/docs/en `plugins/mods/{overview,interface,events,api,reference}`, `model-config`, `sub-agents`, `hooks`; and the Mod type file on the `main` branch (may be newer than 2.1.316).

| Interface | Verdict | Use |
|---|---|---|
| Mods (min 2.1.287 CLI / 2.1.286 Desktop) | SUPPORTED | Packaging: `hooks/hooks.json` `"modules": ["./groundwork_mod.tsx"]`, module exports `register(on, options)` |
| `session.start` | SUPPORTED | open the pane when the session has a bound task |
| `command.run` + `$.command.register` | SUPPORTED | `/gw-status` reopens the pane with no Claude turn |
| `ui.render`, `$.ui.open/close/invalidate` pane | SUPPORTED | right-side pane (wide terminal, Desktop, VS Code); render from cached state only; invalidate throttled by the client (10/s) |
| Expand/collapse | No element documented; `ui.key` needs ≥2.1.333 (installed 2.1.316 → **unsupported**); `Button` + `ui.press` documented | toggle state on `ui.press` (Button per phase) and `$.ui.invalidate`; if `ui.press` fails on 2.1.316 in the isolated profile, phases render expanded |
| `$.process.run`, `$.fs`, `$.store` | SUPPORTED | Mod runs `groundwork task status KEY --json` in event handlers and a bounded timer, never in render |
| `turn.step`, `turn.complete` usage | SUPPORTED (turn.complete field list UNCONFIRMED) | C7 token usage from `turn.complete` totals only |
| `agent.spawn` model override | SUPPORTED (not for forks) | C6 hybrid profile only |
| `agent.spawn` effort override | NOT DOCUMENTED | **unsupported, left off**; effort comes from agent frontmatter `effort:` (documented) |
| Mod renders/events cost LLM calls | No (documented) | AC12 |
| Hook common fields `session_id`, `agent_id`, `agent_type` | SUPPORTED | C3, C5 |
| SubagentStart output | additionalContext only (cannot block) | C5 duplicate assignment is a warning, not a block |
| SubagentStop `last_assistant_message` | SUPPORTED | C5 handover capture |
| PreCompact `trigger`; SessionStart `source` incl. `compact` | SUPPORTED | C7 compaction count |
| `model`/`effort` in tool hook payloads | CONFLICTING (prose vs type file) | recorded only when present; verified on 2.1.316 in the isolated profile before relying on it |
| UserPromptSubmit `decision: "block"` + `reason` (`suppressOriginalPrompt`) | SUPPORTED (hooks#userpromptsubmit); reason shown to the user, prompt not sent to Claude; prompt still in local transcript/history | C3 block |
| Start a new interactive session with a prompt from a hook; Desktop deep link | NOT DOCUMENTED | **unsupported**; C3 prints the action: `claude "<request>"` (cli-reference: starts an interactive session with that prompt) or a new Desktop session |
| Sub-agent frontmatter `model`, `effort`; per-invocation `model`/`effort` (≥2.1.292) | SUPPORTED | C6 |
| `opusplan` alias | SUPPORTED | documented as an optional profile, not default |
| Fork mode, background default, completion notifications, TaskStop | SUPPORTED | C5 guidance; no global setting changes |
| Admin policy (`allowManagedModsOnly`, `disableAllHooks`, safe mode) | SUPPORTED | Mod may be disabled → terminal fallback (AC11) |

Compaction window: `~/.claude/settings.json` sets `modelSettings.claude-opus-5-5.autoCompactWindow = "auto"`; no `CLAUDE_CODE_AUTO_COMPACT_WINDOW` env override, no top-level `autoCompactWindow`, no top-level model/effort. model-config#compaction-near-400k-on-a-1m-model: `auto` is 400K on native-1M models including "Opus 4.7 and later" (Opus 5.5 by INFERENCE; compaction near 367K). Precedence: env var > flag/`/autocompact` > settings. The 400K is the compaction window, not the model's 1M capacity. RC2 keeps it unchanged.

## 5. Decisions per capability

**C1 / C2 / Defect C (Phase 1, WIP).** As built: `acceptance_entries`/`acceptance_items` (each-expansion, plan errors), `run_check` records acceptance commands with `expect:` matching and redacted matched line, `observe` (source reference required, runs nothing), `waive` (owner-only), `acceptance_state` (digest, approval revision, merge timing, `paths:` invalidation from the item's repository), `completion_acceptance_problems` for schema-5 approvals, `scoped_verify`/`checks_problems(repo=)` for PR, push and state gates, `home_plan` for a record of the same key in a declared repository (requires `pr: <origin slug>` in the home plan and a current home approval), zero-check refusal, Defect C wording folded into the existing commit-first refusal. Added after approval: `req:` and `needs:` fields; `needs:` items stay WAITING until their prerequisites pass. Exit 0 counts only with `expect: exit 0`.

**C3 (Phase 2).** In `intake`/`on_prompt`: when the session already owns an open task, a prompt that names a different key as its work (`work_key`) or classifies as a new task without naming the bound key is blocked with "This session is bound to KEY. Start a new session for: <request>" plus the exact command to start one (`claude "<request>"` in a new terminal, or a new Desktop session). A key that is only referenced creates no task. Questions and continuations pass. `bound_task` returns the session owner's task; a session whose task closed resolves no task, and its covered operations are denied only while a MATERIAL task is open in the same worktree (`local_material_tasks`), so housekeeping passes and another worktree's task never counts. A legacy session bound to several tasks keeps rc.1 resolution. Recovery: a prompt naming the key with a continuation phrase binds a new session explicitly. Worktrees isolate files only, never credentials or cloud resources (stated in the message and docs).

**C4 (Phase 3).** `status_json(root, task)` builds the projection from `read_plan` steps, ledger evidence and step checkpoints. `groundwork_mod.tsx`: on `session.start` resolve the bound task (via `status --json` of the session), `$.ui.open` the pane; refresh on `turn.complete`, agent events and a 15-second timer while the pane is open; render from the last successful projection with its timestamp, and a "stale/unavailable" line after a failed refresh. The Mod never writes the ledger and never evaluates completion. Fallback: `groundwork task status KEY` prints the same step tree as text.

**C5 (Phase 4).** SubagentStart adds the assignment frame to every agent bound to a task (key, step if named, completion condition, return format). SubagentStop parses `HANDOVER RESULT` from `last_assistant_message` into `handovers[]`; a missing block is recorded as `unknown`. Gate: `SendMessage` to an agent whose handover is `completed` is denied unless the message starts with `Follow-up:` and a reason (explicit outstanding responsibility). Duplicate assignment of a step that already has an active agent is a SubagentStart warning. Reviewer rules are unchanged.

**C6 (Phase 4).** `baseline` (default): no change. `hybrid` (opt-in): the Mod's `agent.spawn` hook sets `model: sonnet` only for the built-in `Explore` agent and agents whose definition is not on the critical list; reviewer types, planning, debugging and security-sensitive agents keep their model; forks are never changed (they inherit). Requested and actual model are recorded per agent. A model change never changes permissions, approvals or validation. Enabling `hybrid` by default needs the comparison evidence of AC15 and is out of RC2.

**C7 (Phase 4).** Telemetry hooks add task key and payload model/effort when present. The Mod writes `turn_usage.jsonl` from `turn.complete` only (turn totals; `turn.step` is not summed), keyed by turn id so a repeated event is written once. Context occupancy stays in `usage.jsonl` and is never added to token totals. `task_metrics` reads compactions from PreCompact counts and tokens from `turn_usage.jsonl`; anything missing stays UNKNOWN. `groundwork telemetry inventory` (read-only) reports the effective configuration's context contributors (plugins, skills, agents, MCP servers, memory, deferred vs loaded where the client reports it) to a Markdown file; it removes nothing.

## 6. Design questions

- Likely to change → configuration: routing profile, Mod refresh interval, telemetry path (existing env vars), reports directory.
- Another repository: add a `pr:` outcome and `(repo:)` tags; no code change.
- Dependency down: `gh` unavailable → PR read-back pending (existing); `status --json` fails → pane shows stale; Mod disabled → terminal fallback; hook timeout → existing `onFailure` policy (task gate blocks, telemetry fails open).
- Idempotency: acceptance runs append entries; `turn_usage` dedupes by turn id; handover first complete report per agent wins (as reviews).
- Concurrency: ledger writes use the existing `locked`/`task_locked` file locks; the Mod only reads.
- Observability: `status`, `status --json`, the pane, the acceptance report, telemetry files.
- Security boundary: the runner, observe and waive never bypass the gate's command classification, sensitive-operation authorization or production restrictions; acceptance commands that mutate (trigger jobs, deployments) need the same authorization as any command; waive and approve are owner-only; the Mod is unsandboxed per the docs, so it runs only `groundwork task status ... --json` and writes only its own telemetry file; no prompt content is stored.
- Scaling and cost: zero LLM calls for status and pane; no new daemons; files are append-only JSONL with existing caps.

## 7. Security boundaries and known limitations

- Worktrees and separate sessions do not isolate cloud credentials or shared external resources.
- A manual cloud change outside git does not invalidate an acceptance result; `resource:`/`env:` are kept for audit.
- Automatic new-session creation from a hook is not documented: C3 stops and instructs.
- Session ownership is read from the ledger of the prompt's repository: a session that owns a task in one repository is not blocked from recording a task in another repository's ledger (task records are per repository).
- Routed model per spawn is recorded by the Mod (`started.model`); hook payloads may not carry model or effort, so telemetry records them only when present.
- Effort cannot be set per spawn by a Mod; per-invocation and frontmatter effort are the only routes.
- `model`/`effort` in tool hook payloads is unconfirmed on 2.1.316; when absent, routing records show UNKNOWN.
- Org policy can disable Mods or hooks; enforcement in hooks is unaffected by a missing Mod, and a disabled hook layer is reported by the existing health check.
- Defect C's live confirmation in the affected repository stays pending the owner's OK.

## 8. Migration and backward compatibility

- Schema 4 → 5 on first save, `.schema4.bak` kept once. rc.1 refuses schema-5 records; the configuration-only rollback (§11) marks each one as schema 4 in place with every field kept (`.schema5.bak` beside it) and never restores the older `.schema4.bak` (tested). RC1 rollback keeps RC2 task data but cannot enforce RC2-specific acceptance controls: rc.1 ignores the added fields (acceptance items, waivers, the VERIFIED/EXCEPTIONS/UNGATED outcome, blocker kind), so a task completed under rc.1 has no acceptance gate and no such outcome.
- Plans without tags, `## Acceptance` or step checkpoints behave as rc.1. Tasks approved before schema 5 show "acceptance gate: not active" instead of being blocked.
- Sessions bound to several tasks before RC2 keep rc.1 resolution.
- New telemetry fields are additive; readers ignore unknown fields.

## 9. Implementation phases

1. Correctness and governance: C1, C2, Defect C (WIP) + `req:`/`needs:`.
2. Task isolation: C3.
3. Workflow visibility: `status --json` steps + Mod pane + fallback.
4. Execution efficiency: C5, C7, C6 opt-in profile.
5. Integrated validation: one regression run, one independent review, isolated-profile install, rollback.

A blocker in Phase 3 or C6 (for example Mod compatibility) is reported and the feature stays disabled; it does not hold Phases 1–2.

## 10. Acceptance evidence requirements

- AC01–AC08, AC11–AC14, AC16–AC18: deterministic local fixtures in the test files named in `tasks.md` (negative cases, bypass forms and ordering variants), run on rc.1 first where they reproduce a defect (AC19 output kept in the task evidence).
- AC09, AC10, AC12, AC15: isolated-profile CLI/Desktop session observations (pane content against `status --json`, survival across compaction/restart, no model calls in turn usage during refreshes, actual model per agent).
- AC20: real Jira pilot evidence after the owner installs rc.2; owner-run.

## 11. Rollback

- Before install: nothing installed; discard the branch.
- After an owner-approved install: the configuration-only procedure in `docs/UPGRADE-ROLLBACK.md` restores rc.1's `hooks/groundwork_*` and `groundwork/{VERSION,plugin,bin}` from the `setup.sh` backup, checks them byte for byte, and marks schema-5 records as schema 4 with every field kept (`.schema5.bak` beside each). `setup.sh --rollback` is not used: it replaces the whole config directory. Task records, telemetry and session history stay. Evidence: a personal kit outside the repository (the rc.1 kit format) was rehearsed on an isolated copy (60 records kept, 7 marked schema 4, rc.1 `list --all` reads them, 4,973 other files unchanged), and the documented commands were run as written on another isolated copy (7 converted with every field kept, session and record counts unchanged; the procedure now stops on a missing rc.1 backup and fails if any schema-5 record is left). The automated test covers only rc.1 read compatibility of a schema-4-marked record. A packaged kit builder is deferred to rc.3. The `v3.0.0-rc.1` tag is unchanged. RC1 rollback keeps RC2 task data but cannot enforce RC2-specific acceptance controls: rc.1 ignores the added fields (acceptance items, waivers, the VERIFIED/EXCEPTIONS/UNGATED outcome, blocker kind), so a task completed under rc.1 has no acceptance gate and no such outcome.
- The 2.6 backups (`~/.claude-backups/gw26-pre-rc1-20261208-050001`, `groundwork-20261208-051534`) are never pruned or overwritten; RC2 setup writes a new timestamped backup.
- The Mod is removed with the plugin; it holds no state outside `$.store` and its telemetry file.
