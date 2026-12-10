# Proposal: Groundwork 3.0.0-rc.2 — Core foundation (C1–C7)

Task GW-2. Baseline: 3.0.0-rc.1 (tag `v3.0.0-rc.1`, `ffb33e8`). Source of scope: the owner's RC2 specification (2026-12-09, capabilities C1–C7, acceptance criteria AC01–AC20). This one change replaces the earlier Phase-1-only plan; it gets one owner approval.

## Why

RC1 pilot findings (COR-12851, TLS certificate renewal across an infrastructure and an Ansible repository):

1. **Defect A — no functional acceptance.** Groundwork verifies implementation checks but cannot record whether the delivered workflow works. Runtime checks were written as checkboxes (no evidence) or `<id>` placeholders (refused).
2. **Defect B — one flat verification list.** The PR gate applied every `## Verification` command to every PR: another repository's checks and post-deployment checks blocked a pre-merge PR, and read-only runtime checks went stale on every commit.
3. **Defect C — untracked paths.** An untracked `docs/` folder made the tree fingerprint differ from the commit's; the refusal said only "commit first" (LIKELY root cause; live read-only confirmation not authorized yet).

Owner requirements beyond the defects: one task per session (C3), a live task workflow tracker (C4), a subagent assignment and handover contract (C5), model and effort routing measured against the Opus-medium baseline (C6), and context and usage telemetry (C7).

## What Changes

Phases are independently testable. Phase 1 must not wait on Phases 3–4.

| Phase | Capability | Status at `ffb33e8` | Change |
|---|---|---|---|
| 1 | C1 acceptance testing | MISSING | `## Acceptance` items with stable IDs, linked requirement, stage, environment, prerequisites and evidence method; recorded through the existing runner; hard completion gate; owner-only waivers; Markdown report. **Built, uncommitted, under the earlier approved plan.** |
| 1 | C2 multi-repo gates | PARTIAL (`pr:` outcomes exist; checks are one flat list) | `(repo: owner/name)` on Verification lines; scoped `checks_problems` / `evidence_state` for PR, push and state gates; home-plan resolution for the same key in a declared repository; aggregated completion. **Built, uncommitted.** Defect C refusal. **Built, uncommitted.** |
| 2 | C3 one task per session | PARTIAL (session binding exists; nothing stops rebinding) | A session binds one task; an unrelated request or a different ticket named as work is blocked with a new-session instruction; a mere ticket reference creates no task; PreToolUse attribution uses the session's bound task. |
| 3 | C4 workflow tracker | PARTIAL (text `status`/`show`; checkbox counts only) | Versioned read-only `status KEY --json` projection with hierarchical steps from `tasks.md`; explicit step checkpoint; a read-only Groundwork Mod pane plus `/gw-status`; terminal fallback. |
| 4 | C5 subagent handover | PARTIAL (reviewer capture only) | Assignment frame at SubagentStart for every bound subagent; `HANDOVER RESULT` captured at SubagentStop into the task; a finished agent is not messaged again without a recorded reason. |
| 4 | C6 model/effort routing | MISSING (only `reviewer.md: model: opus`) | Opt-in `hybrid` routing profile (default stays the Opus-medium baseline); requested vs actual model recorded; reviewer and critical work never downgraded. |
| 4 | C7 context and telemetry | PARTIAL (turn/tool records; tokens and compactions hard-coded unknown) | Task attribution, model/effort, compaction counts and per-turn token usage (Mod `turn.complete`), deduplicated; read-only context inventory report. |
| 5 | Integrated validation | — | One consolidated regression run, one independent review, isolated-profile install check, rollback check. |

Release: version 3.0.0-rc.2 (`.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `CHANGELOG.md`). Task records move to schema 5 (additive fields); rollback to rc.1 marks them schema 4 and keeps every field.

## Non-goals

- Multi-task switching, task queues, session supervisors, automatic multi-session scheduling, centralized orchestration, company intelligence, account-wide usage dashboards (future Platform scope).
- A second evidence store, daemon, database, web server, external telemetry export, AI classifier or model gateway.
- Automatic infrastructure dependency discovery.
- Changing fingerprint semantics.
- Removing user integrations, agents, plugins or permissions (C7 inventory is report-only).
- Enabling `hybrid` routing by default in RC2.

## Impact

- Code: `hooks/groundwork_tasks.py`, `hooks/groundwork_task_gate.py`, `hooks/groundwork_telemetry.py`, `hooks/groundwork_brief.py`, `hooks/hooks.json`; new Mod module `hooks/groundwork_mod.tsx`.
- Guidance: `skills/plan`, `skills/validate`, `skills/status`, `agents/reviewer.md`, `docs/TASK-LIFECYCLE.md`, `docs/VALIDATION.md`, `docs/CONTEXT-ENGINEERING.md`.
- Tests: one file per capability group (`tests/test_acceptance_repo_gates.py`, `tests/test_task_session.py`, `tests/test_workflow_status.py`, `tests/test_subagent_handover.py`, `tests/test_usage_telemetry.py`) plus fixture updates in existing tests.
- Release files above. Installed rc.1, the `v3.0.0-rc.1` tag and the 2.6 backups under `~/.claude-backups/` are not touched.
