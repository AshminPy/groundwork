# Groundwork CloudOps platform: architecture

The single entry point for how the platform is built, what exists today and what is still planned. Everything in a table marked "generated" comes from `docs/inventory.json`, which `scripts/groundwork_inventory.py` builds from the files in this repository. To refresh after a change:

```sh
python3 scripts/groundwork_inventory.py          # rewrites docs/inventory.json and the generated sections below
python3 scripts/groundwork_inventory.py --check  # exits 1 when either is stale (also run by tests/test_inventory.py)
python3 scripts/groundwork_report.py architecture   # writes ~/.claude/groundwork/reports/architecture.html
```

Counts are never typed by hand in this document. Where prose needs a number, it points at the generated tables.

Status words used here: **implemented** means the file exists in this repository; **planned** means an OpenSpec task names it and it does not exist yet. Implemented does not mean live-validated; the dashboard's evidence section shows what has actually been observed running.

## Where things live

Four places hold platform state. They are different, and the diagrams below keep them apart.

| Place | What it is | Examples | Shared or per engineer |
|---|---|---|---|
| Source repository | this Git repository | `rules/`, `hooks/`, `plugins/`, `gateway/` | shared (one repo) |
| Installed config | files copied or merged into `~/.claude` by `install.sh` | `~/.claude/rules/groundwork/`, `~/.claude/hooks/`, `~/.claude/settings.json` hook wiring | per engineer |
| Config scopes Claude Code reads | user (`~/.claude/settings.json`), project (`.claude/`, `.mcp.json`), plugin (enabled plugins), managed (admin-deployed `managed-settings.json`) | Groundwork writes the user scope; this repo ships project-scope OpenSpec skills; the workflows plugin is plugin scope; managed scope is not used yet | user/project/plugin per engineer; managed is org-wide |
| Runtime state | written while sessions run, never committed | `~/.claude/groundwork/tasks/`, `telemetry/*.jsonl`, `gateway/audit.jsonl`, engine `runs/` | per engineer |

## A. Management overview

```mermaid
flowchart TB
  E["Engineers<br/>about 20 CloudOps engineers"] --> CC["Claude Code<br/>(native: sessions, subagents, Agent Teams, plugins, MCP, permissions)"]
  CC --> GOV["Groundwork governance<br/>rules, playbooks, hooks, task ledger, review gate, state engine"]
  GOV --> WF["Workflow plugin<br/>/dev-ops, /sre-agent, /solution-design, /agent-team, /aws-readonly"]
  GOV --> INT["Intelligence<br/>approved patterns with source and limits"]
  WF --> INT
  WF --> GW["Secure infrastructure access<br/>groundwork-gateway MCP server: allow / deny / approval"]
  GW --> INFRA[("Infrastructure<br/>MVP: local kind clusters only")]
  OBS["Observability and audit across every layer<br/>telemetry, task ledger, engine transitions, gateway audit log, dashboard"]
  OBS -.- CC
  OBS -.- GOV
  OBS -.- WF
  OBS -.- GW
  classDef l1 fill:#e7eaee,stroke:#5b6b7f
  classDef l2 fill:#dceaf7,stroke:#2b6cb0
  classDef l3 fill:#f7dedc,stroke:#c9463d
  classDef l4 fill:#e9e2f5,stroke:#7c5cbf
  classDef l5 fill:#dcf0e4,stroke:#2f8f5b
  classDef l6 fill:#f6ead3,stroke:#c98a1b
  class CC l1
  class GOV l2
  class GW l3
  class INT l4
  class WF l5
  class OBS l6
```

In one sentence each:

- Claude Code does the work. Groundwork does not replace any native feature; it configures and checks them.
- Governance decides what "done" means: evidence, independent review, validation and approval are checked by hooks and the state engine, not left to the model.
- Workflows are thin entry points. They add no gates of their own; they route into the shared governance.
- Intelligence is the reusable knowledge a workflow may apply, each pattern with its source and limits. Company patterns stay in the private company repository; this public repository ships only the format and synthetic examples.
- The gateway is the only audited path to infrastructure. Unknown operations are denied, writes need a human, and every call is logged.
- Observability records what actually happened, kept separate from what the model said happened.

Component counts per layer and kind:

<!-- inventory:begin:summary -->
| Kind | Layer | Implemented | Planned |
|---|---|---|---|
| Hooks | 2 Governance | 7 | 1 |
| Hook libraries | 2 Governance | 2 | 0 |
| Playbooks | 2 Governance | 10 | 0 |
| Policy | 2 Governance | 10 | 0 |
| Rules | 2 Governance | 5 | 0 |
| MCP servers | 3 Gateway | 0 | 2 |
| Patterns | 4 Intelligence | 0 | 1 |
| Slash commands | 5 Workflows | 6 | 0 |
| Demo assets | 5 Workflows | 0 | 3 |
| Plugins | 5 Workflows | 0 | 2 |
| Routines | 5 Workflows | 6 | 0 |
| Skills | 5 Workflows | 6 | 0 |
| CLI subcommands | 6 Observability | 10 | 0 |
| Generated documents | 6 Observability | 0 | 2 |
| Scripts | 6 Observability | 13 | 0 |
| Telemetry and runtime state | 6 Observability | 18 | 0 |

OpenSpec plan progress (checkboxes in `openspec/changes/cloudops-platform-mvp/tasks.md`; ticked means the plan says done, not that it was verified):

| Section | Done | Total |
|---|---|---|
| 1. Governance — workstream GOV (session "Groundwork A", `~/cybertls/groundwork-v3`) | 0 | 3 |
| 2. Gateway — workstream GW (branch `feat/gateway`) | 0 | 5 |
| 3. Demo infrastructure — workstream DEMO (branch `feat/demo`) | 0 | 3 |
| 4. Intelligence — workstream INTEL | 0 | 4 |
| 5. Workflows plugin — workstream WF (branch `feat/workflows`) | 0 | 5 |
| 6. Architecture, inventory, dashboard — workstream ARCH (branch `feat/architecture`) | 0 | 4 |
| 7. Capability registry — workstream CAP (read-only research) | 0 | 1 |
| 8. Integration and acceptance (main session) | 0 | 5 |
<!-- inventory:end:summary -->

## B. Repository tree by layer

Colour = layer (grey native, blue governance, red gateway, purple intelligence, green workflows, amber observability). A dashed white box is a folder that is planned and not on disk yet. Counts and status are generated; the descriptions are the only hand-written text in the generated sections.

<!-- inventory:begin:repo-tree -->
```mermaid
flowchart LR
  repo["groundwork/ (source repository)"]
  repo --> d_rules["rules/<br/>5 built, 0 planned<br/>on disk"]:::L2
  repo --> d_playbooks["playbooks/<br/>10 built, 0 planned<br/>on disk"]:::L2
  repo --> d_hooks["hooks/<br/>18 built, 1 planned<br/>on disk"]:::L2
  repo --> d_policy["policy/<br/>0 built, 0 planned<br/>planned"]:::L2p
  repo --> d_workflows["workflows/<br/>0 built, 0 planned<br/>planned"]:::L5p
  repo --> d_plugins["plugins/<br/>0 built, 1 planned<br/>planned"]:::L5p
  repo --> d__claude_plugin[".claude-plugin/<br/>0 built, 1 planned<br/>planned"]:::L5p
  repo --> d_intelligence["intelligence/<br/>0 built, 1 planned<br/>planned"]:::L4p
  repo --> d_gateway["gateway/<br/>0 built, 2 planned<br/>planned"]:::L3p
  repo --> d_scripts["scripts/<br/>48 built, 0 planned<br/>on disk"]:::L6
  repo --> d_docs["docs/<br/>0 built, 2 planned<br/>on disk"]:::L6
  repo --> d_tests["tests/<br/>0 built, 0 planned<br/>on disk"]:::L6
  repo --> d_openspec["openspec/<br/>0 built, 0 planned<br/>on disk"]:::L6
  repo --> d_demo["demo/<br/>0 built, 3 planned<br/>planned"]:::L5p
  repo --> d__claude[".claude/<br/>12 built, 0 planned<br/>on disk"]:::L1
  classDef L1 fill:#e7eaee,stroke:#5b6b7f
  classDef L2 fill:#dceaf7,stroke:#2b6cb0
  classDef L3 fill:#f7dedc,stroke:#c9463d
  classDef L4 fill:#e9e2f5,stroke:#7c5cbf
  classDef L5 fill:#dcf0e4,stroke:#2f8f5b
  classDef L6 fill:#f6ead3,stroke:#c98a1b
  classDef L1p fill:#ffffff,stroke-dasharray:4 3
  classDef L2p fill:#ffffff,stroke-dasharray:4 3
  classDef L3p fill:#ffffff,stroke-dasharray:4 3
  classDef L4p fill:#ffffff,stroke-dasharray:4 3
  classDef L5p fill:#ffffff,stroke-dasharray:4 3
  classDef L6p fill:#ffffff,stroke-dasharray:4 3
```

| Folder | Layer | Status | Contains | Why it exists | When it runs | What depends on it |
|---|---|---|---|---|---|---|
| `rules/` | 2 Governance | on disk (5 components) | always-loaded rule files | one engineering contract for every session | every session start | every playbook, hook and workflow |
| `playbooks/` | 2 Governance | on disk (10 components) | task-category playbooks | consistent handling per kind of request | when routing selects a category | rules/task-routing.md, workflow commands |
| `hooks/` | 2 Governance | on disk (18 components) | hook scripts plus shared libraries | deterministic enforcement the model cannot skip | on Claude Code hook events | settings.json wiring from scripts/merge_settings.py |
| `policy/` | 2 Governance | planned (0 items) | central policy (deny list, company and personal layers) | one policy for all engineers | install and policy checks | setup.sh, managed settings |
| `workflows/` | 5 Workflows | planned (0 items) | workflow definitions for the state engine | explicit, resumable steps with gates | groundwork workflow start | hooks/groundwork_engine.py, plugin commands |
| `plugins/` | 5 Workflows | planned (1 items) | the groundwork-workflows plugin: commands and skills | shared entry points for repeatable CloudOps work | engineer types a slash command | playbooks, gateway, patterns |
| `.claude-plugin/` | 5 Workflows | planned (1 items) | marketplace manifest | lets Claude Code install the plugin from this repository | plugin install and update | setup.sh |
| `intelligence/` | 4 Intelligence | planned (1 items) | pattern schema and synthetic demo patterns | approved patterns with source and limits | read by workflow commands | /dev-ops, scripts/groundwork_patterns.py |
| `gateway/` | 3 Gateway | planned (2 items) | MCP server, operation registry, adapters | one audited, default-deny path to infrastructure | Claude Code starts it over stdio | /sre-agent, guard hook, audit log |
| `scripts/` | 6 Observability | on disk (48 components) | installer helpers, CLI, dashboard, routines, inventory | install, operate and observe the platform | install, CLI, launchd or by hand | install.sh, setup.sh |
| `docs/` | 6 Observability | on disk (0 components) | architecture, inventory, operations docs | one entry point that matches the code | read by people; inventory regenerated on change | README, dashboard |
| `tests/` | 6 Observability | on disk (0 components) | stdlib test files | prove behaviour before merge | before every commit and in CI | release process |
| `openspec/` | 6 Observability | on disk (0 components) | change proposals, designs and task lists | decision record and plan | planning and review | planned items in the inventory |
| `demo/` | 5 Workflows | planned (3 items) | kind cluster with a real fault, sample infra repo, runbook | a repeatable five-minute demo | on demand | /sre-agent and /dev-ops demos |
| `.claude/` | 1 Native Claude Code | on disk (12 components) | project skills and commands (OpenSpec) | project-scoped capabilities for this repo | when Claude Code opens this repo | OpenSpec workflow |
<!-- inventory:end:repo-tree -->

## C. Inventories (generated)

Every row comes from a file on disk, or, when planned, from the OpenSpec task line that names it. Select any component in the dashboard's component registry to see its inputs, outputs, dependencies, permissions and the workflows that use it; the same fields are in `docs/inventory.json`.

### Governance: hooks, libraries, rules, playbooks, policy, engine

Hooks get their trigger from the real settings wiring (`scripts/merge_settings.py` `merge()` run on an empty settings file), so a hook that is in `hooks/` but not wired shows as a library, not a hook.

<!-- inventory:begin:governance -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `block_protected_push` | implemented | PreToolUse(matcher='Bash') | PreToolUse hook (matcher: Bash) — deny `git push` to protected branches and force-pushes. | `hooks/block_protected_push.py` |
| `groundwork_brief` | implemented | PreCompact; SessionStart; Stop | SessionStart / PreCompact / Stop hook — per-task brief that survives compaction and new sessions. | `hooks/groundwork_brief.py` |
| `groundwork_reply_check` | implemented | Stop; UserPromptSubmit | UserPromptSubmit / Stop hook — enforces the reply format of output-contract.md. | `hooks/groundwork_reply_check.py` |
| `groundwork_session_snapshot` | implemented | SessionStart | SessionStart hook — inject a deterministic project snapshot built only from repository state, so a fresh session can reconstruct where a pr… | `hooks/groundwork_session_snapshot.py` |
| `groundwork_task_gate` | implemented | PostToolUse(matcher=''); PostToolUseFailure(matcher='Bash'); PreToolUse(matcher=''); User… | Groundwork task hook — native OpenSpec stays the workflow; this adds tracking, evidence and authorization (openspec/changes/add-task-lifecy… | `hooks/groundwork_task_gate.py` |
| `groundwork_telemetry` | implemented | PostToolUse(matcher=''); PostToolUseFailure(matcher=''); Stop | Stop / PostToolUse / PostToolUseFailure hook — Groundwork's only audit/telemetry mechanism. | `hooks/groundwork_telemetry.py` |
| `require_material_review` | implemented | Stop | Stop hook — deterministically require an independent fresh-context review before a MATERIAL (spec-driven) change is allowed to finish, and … | `hooks/require_material_review.py` |
| `hooks/groundwork_gateway_guard.py` | planned | not built yet | planned in: 2. Gateway — workstream GW (branch `feat/gateway`) | `hooks/groundwork_gateway_guard.py` |
| `groundwork_shared` | implemented | imported by other hooks or the groundwork CLI | Small helpers shared by Groundwork's own hooks. Not a hook itself — never registered in settings.json, never invoked directly by Claude Cod… | `hooks/groundwork_shared.py` |
| `groundwork_tasks` | implemented | imported by other hooks or the groundwork CLI | Groundwork task tracking around native OpenSpec (openspec/changes/add-task-lifecycle-gate/). | `hooks/groundwork_tasks.py` |
| `audit` | implemented | read when task routing selects this category | Judge whether an implementation, configuration, policy or design safely meets a stated requirement, reporting only findings that matter and… | `playbooks/audit.md` |
| `deploy` | implemented | read when task routing selects this category | Change a running system (cloud, Kubernetes, Docker, local) safely, prove it is healthy afterwards, and know how to roll it back. | `playbooks/deploy.md` |
| `design` | implemented | read when task routing selects this category | Recommend one design that satisfies today's requirement with the smallest sound approach while preserving low-cost paths for foreseeable ch… | `playbooks/design.md` |
| `document` | implemented | read when task routing selects this category | Produce a document that its intended audience can use, grounded in the actual code, configuration, runtime or findings — never in what the … | `playbooks/document.md` |
| `explain` | implemented | read when task routing selects this category | Make the user understand something well enough to act on it or reason about it themselves, at the depth they asked for. | `playbooks/explain.md` |
| `implement` | implemented | read when task routing selects this category | Make the smallest safe change that delivers the requested behaviour, prove it with the project's own validation, and report completion trut… | `playbooks/implement.md` |
| `plan` | implemented | read when task routing selects this category | Produce an executable, ordered plan whose steps another engineer could carry out, with real dependencies, real risks, and a clear definitio… | `playbooks/plan.md` |
| `research` | implemented | read when task routing selects this category | Answer a question about current state, technology, or fact with evidence the user can check, and say what remains unknown. | `playbooks/research.md` |
| `troubleshoot` | implemented | read when task routing selects this category | Find the real cause of a failure with evidence, apply or recommend the smallest safe fix, prove it, and say plainly what is still unverifie… | `playbooks/troubleshoot.md` |
| `validate` | implemented | read when task routing selects this category | Prove whether something behaves as required, using the strongest evidence available, and report PASS only for what was actually checked. | `playbooks/validate.md` |
| `deny Bash(chmod -R 777 *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(chmod 777 *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(dd *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(diskutil erase*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(git push --force*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(git push -f *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(mkfs*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(rm -rf /*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(rm -rf ~*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(sudo *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `architecture-quality` | implemented | loaded into every session by Claude Code (user rules) | Architecture and implementation quality (Groundwork governance — applies to every engineering change) | `rules/architecture-quality.md` |
| `engineering-workflow` | implemented | loaded into every session by Claude Code (user rules) | Engineering workflow (Groundwork governance — applies to every engineering request) | `rules/engineering-workflow.md` |
| `evidence-policy` | implemented | loaded into every session by Claude Code (user rules) | Evidence policy (Groundwork governance — HARD RULE, applies everywhere) | `rules/evidence-policy.md` |
| `output-contract` | implemented | loaded into every session by Claude Code (user rules) | Output contract (Groundwork — inherited by every playbook; applies to every substantive response) | `rules/output-contract.md` |
| `task-routing` | implemented | loaded into every session by Claude Code (user rules) | Task routing and output contract (Groundwork — applies to every substantive request) | `rules/task-routing.md` |
<!-- inventory:end:governance -->

### Workflows: plugins, commands, skills, agents, workflow definitions

<!-- inventory:begin:skills-commands -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `/opsx:apply` | implemented | engineer types /opsx:apply | Implement tasks from an OpenSpec change (Experimental) | `.claude/commands/opsx/apply.md` |
| `/opsx:archive` | implemented | engineer types /opsx:archive | Archive a completed change in the experimental workflow | `.claude/commands/opsx/archive.md` |
| `/opsx:explore` | implemented | engineer types /opsx:explore | Enter explore mode - think through ideas, investigate problems, clarify requirements | `.claude/commands/opsx/explore.md` |
| `/opsx:propose` | implemented | engineer types /opsx:propose | Propose a new change - create it and generate all artifacts in one step | `.claude/commands/opsx/propose.md` |
| `/opsx:sync` | implemented | engineer types /opsx:sync | Sync delta specs from a change to main specs | `.claude/commands/opsx/sync.md` |
| `/opsx:update` | implemented | engineer types /opsx:update | Update a change - revise existing planning artifacts and keep them coherent (Experimental) | `.claude/commands/opsx/update.md` |
| `.claude-plugin/marketplace.json` | planned | not built yet | planned in: 5. Workflows plugin — workstream WF (branch `feat/workflows`) | `.claude-plugin/marketplace.json` |
| `plugins/groundwork-workflows/**` | planned | not built yet | planned in: 5. Workflows plugin — workstream WF (branch `feat/workflows`) | `plugins/groundwork-workflows/**` |
| `openspec-apply-change` | implemented | model-invoked when the description matches, or by name | Implement tasks from an OpenSpec change. Use when the user wants to start implementing, continue implementation, or work through tasks. | `.claude/skills/openspec-apply-change/SKILL.md` |
| `openspec-archive-change` | implemented | model-invoked when the description matches, or by name | Archive a completed change in the experimental workflow. Use when the user wants to finalize and archive a change after implementation is c… | `.claude/skills/openspec-archive-change/SKILL.md` |
| `openspec-explore` | implemented | model-invoked when the description matches, or by name | Enter explore mode - a thinking partner for exploring ideas, investigating problems, and clarifying requirements. Use when the user wants t… | `.claude/skills/openspec-explore/SKILL.md` |
| `openspec-propose` | implemented | model-invoked when the description matches, or by name | Propose a new change with all artifacts generated in one step. Use when the user wants to quickly describe what they want to build and get … | `.claude/skills/openspec-propose/SKILL.md` |
| `openspec-sync-specs` | implemented | model-invoked when the description matches, or by name | Sync delta specs from a change to main specs. Use when the user wants to update main specs with changes from a delta spec, without archivin… | `.claude/skills/openspec-sync-specs/SKILL.md` |
| `openspec-update-change` | implemented | model-invoked when the description matches, or by name | Update an OpenSpec change by revising its existing planning artifacts and keeping them coherent with one another. Use when the user wants t… | `.claude/skills/openspec-update-change/SKILL.md` |
<!-- inventory:end:skills-commands -->

### Gateway: MCP servers and registry operations

<!-- inventory:begin:gateway -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `gateway/registry.json` | planned | not built yet | planned in: 2. Gateway — workstream GW (branch `feat/gateway`) | `gateway/registry.json` |
| `gateway/server.py` | planned | not built yet | planned in: 2. Gateway — workstream GW (branch `feat/gateway`) | `gateway/server.py` |
<!-- inventory:end:gateway -->

### Intelligence and native capabilities

<!-- inventory:begin:intelligence -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `intelligence/schema/pattern.schema.json` | planned | not built yet | planned in: 4. Intelligence — workstream INTEL | `intelligence/schema/pattern.schema.json` |
<!-- inventory:end:intelligence -->

### Observability and operations: routines, CLI, scripts, runtime state

<!-- inventory:begin:observability -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `doc_drift` | implemented | launchd schedule (default weekly) or `groundwork routines run doc_drift` | scheduled headless `claude -p` routine (read-only) | `scripts/groundwork_routines.py` |
| `jira_eod` | implemented | launchd schedule (default daily) or `groundwork routines run jira_eod` | scheduled headless `claude -p` routine (mutating) | `scripts/groundwork_routines.py` |
| `news` | implemented | launchd schedule (default daily) or `groundwork routines run news` | scheduled headless `claude -p` routine (read-only) | `scripts/groundwork_routines.py` |
| `pr_followup` | implemented | launchd schedule (default daily) or `groundwork routines run pr_followup` | scheduled headless `claude -p` routine (read-only) | `scripts/groundwork_routines.py` |
| `weekly_status` | implemented | launchd schedule (default weekly) or `groundwork routines run weekly_status` | scheduled headless `claude -p` routine (read-only) | `scripts/groundwork_routines.py` |
| `work_digest` | implemented | launchd schedule (default daily) or `groundwork routines run work_digest` | scheduled headless `claude -p` routine (read-only) | `scripts/groundwork_routines.py` |
| `groundwork copilot` | implemented | engineer runs `groundwork copilot` | read-only help with what happened in this terminal: explain (see 'groundwork copilot --help') | `scripts/groundwork_cli.py` |
| `groundwork doctor` | implemented | engineer runs `groundwork doctor` | read-only health check (identical to ./setup.sh --doctor) | `scripts/groundwork_cli.py` |
| `groundwork integrations` | implemented | engineer runs `groundwork integrations` | Integration Catalog: list/show/refresh/doctor (see 'groundwork integrations --help') | `scripts/groundwork_cli.py` |
| `groundwork rollback` | implemented | engineer runs `groundwork rollback` | restore a prior installation from an existing backup (see 'groundwork rollback --help') | `scripts/groundwork_cli.py` |
| `groundwork routines` | implemented | engineer runs `groundwork routines` | Routines: list/run/doctor/schedule (see 'groundwork routines --help') | `scripts/groundwork_cli.py` |
| `groundwork statusline` | implemented | engineer runs `groundwork statusline` | statusline display settings: config list/get/set/unset (see 'groundwork statusline config --help') | `scripts/groundwork_cli.py` |
| `groundwork task` | implemented | engineer runs `groundwork task` | engineering task tracking: list/show/complete/cancel/block (see 'groundwork task --help') | `scripts/groundwork_cli.py` |
| `groundwork update` | implemented | engineer runs `groundwork update` | check for, or install, a published Groundwork release (see 'groundwork update --help') | `scripts/groundwork_cli.py` |
| `groundwork usage` | implemented | engineer runs `groundwork usage` | which sessions used the plan most in the last 5h or 7d (see 'groundwork usage --help') | `scripts/groundwork_cli.py` |
| `groundwork version` | implemented | engineer runs `groundwork version` | print the installed Groundwork version | `scripts/groundwork_cli.py` |
| `check_routing` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Live routing check — model-behaviour evidence, not a unit test. | `scripts/check_routing.py` |
| `groundwork_config` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 capability configuration — read/write/validate the one small, human-readable, no-secrets config file setup.sh's optional cap… | `scripts/groundwork_config.py` |
| `groundwork_copilot` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork Copilot — read-only, context-aware help with a failure in YOUR terminal. | `scripts/groundwork_copilot.py` |
| `groundwork_integrations` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 Integration Catalog — a structured, code-defined catalog of the external-system integrations Groundwork knows about (see doc… | `scripts/groundwork_integrations.py` |
| `groundwork_inventory` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | groundwork-inventory — generate docs/inventory.json from the files actually in the repository. | `scripts/groundwork_inventory.py` |
| `groundwork_report` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | groundwork-report — deterministic Groundwork health dashboard from local telemetry. | `scripts/groundwork_report.py` |
| `groundwork_routines` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 Routines — recurring/scheduled automation, distinct from a Playbook (task-routing.md §4). | `scripts/groundwork_routines.py` |
| `groundwork_statusline` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 statusLine — a Claude Code `statusLine` command rendering Groundwork-specific state. See openspec/changes/add-statusline/ fo… | `scripts/groundwork_statusline.py` |
| `groundwork_update` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork version/update lifecycle (Next Release Program, Phase 3). | `scripts/groundwork_update.py` |
| `merge_settings` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Merge Groundwork's required settings.json entries into an existing Claude Code settings file, without touching anything else the user has c… | `scripts/merge_settings.py` |
| `migrate_legacy_rules` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Move a pre-Groundwork copy of the rules out of the way so they are not loaded twice. | `scripts/migrate_legacy_rules.py` |
| `review_check` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Pull request review check: the PR description must carry an independent reviewer's REVIEW RESULT block that reports Must-fix: 0 and names, … | `scripts/review_check.py` |
| `unmerge_settings` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Reverse of merge_settings.py — removes exactly the entries Groundwork's installer added, leaving everything else in settings.json untouched… | `scripts/unmerge_settings.py` |
| `~/.claude/groundwork/briefs` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_brief.py` |
| `~/.claude/groundwork/briefs/.asked` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_brief.py` |
| `~/.claude/groundwork/config.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_shared.py` |
| `~/.claude/groundwork/gateway/audit.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_report.py` |
| `~/.claude/groundwork/integrations/cache.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_integrations.py` |
| `~/.claude/groundwork/inventory.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_report.py` |
| `~/.claude/groundwork/investigations` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_session_snapshot.py` |
| `~/.claude/groundwork/report.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_report.py` |
| `~/.claude/groundwork/reports` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_report.py` |
| `~/.claude/groundwork/reports/logs` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_routines.py` |
| `~/.claude/groundwork/routines/results` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_routines.py` |
| `~/.claude/groundwork/state/turns` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_shared.py` |
| `~/.claude/groundwork/statusline-config.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_statusline.py` |
| `~/.claude/groundwork/tasks` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_tasks.py` |
| `~/.claude/groundwork/telemetry/events.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_brief.py` |
| `~/.claude/groundwork/telemetry/routines.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_routines.py` |
| `~/.claude/groundwork/telemetry/tool_events.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_shared.py` |
| `~/.claude/groundwork/telemetry/usage.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_telemetry.py` |
<!-- inventory:end:observability -->

## D. How the main flows run

Participants are named after real components; a participant that is planned is marked "(planned)" in the generated inventories above, and the diagram shows the intended order. Hooks run because Claude Code calls them on events; the model cannot skip them.

### D1. GKE onboarding: `/dev-ops` (alias `/gke-factory`)

```mermaid
sequenceDiagram
  autonumber
  actor Eng as Engineer
  participant CC as Claude Code
  participant TG as groundwork_task_gate (hook)
  participant ENG as State engine (groundwork workflow)
  participant PAT as Pattern gke-app-onboarding
  participant PL as ecc:planner (agent)
  participant VI as validate-infra (skill)
  participant RV as independent-review (skill) / ecc:code-reviewer
  participant MR as require_material_review (Stop hook)
  participant TEL as groundwork_telemetry (hook)
  Eng->>CC: /dev-ops DEMO-101
  CC->>TG: UserPromptSubmit
  TG-->>CC: task recorded in the ledger (tier, OpenSpec intake)
  CC->>ENG: workflow start dev-ops --task KEY, then next / claim per step
  CC->>PAT: read pattern, check applicability and limits
  CC->>PL: plan files, variables, validation, rollback
  ENG-->>Eng: approve-plan is human-only: run the approve command in your own terminal
  Eng->>ENG: groundwork workflow approve approve-plan
  CC->>CC: implement the smallest Terraform change (Edit)
  CC->>TG: PreToolUse on every tool call (sensitive actions ask the owner)
  CC->>VI: terraform fmt -check, validate, tflint
  VI-->>ENG: submit validate with passing evidence on the current fingerprint
  CC->>RV: fresh-context review, REVIEW RESULT with Reviewed fingerprint
  RV-->>ENG: submit review (Must-fix 0 required)
  CC->>CC: write-docs: PR body ending with the REVIEW RESULT block
  CC->>MR: Stop: blocks finishing if review is missing or stale
  CC->>TEL: Stop and PostToolUse records (observed vs declared)
  Note over ENG: COMPLETED only when every step and the ledger's completion checks pass. Nothing is pushed.
```

### D2. Kubernetes incident: `/sre-agent`

```mermaid
sequenceDiagram
  autonumber
  actor Eng as Engineer
  participant CC as Claude Code
  participant WG as workflow_guard.py sre (plugin hook)
  participant GW as groundwork-gateway (MCP)
  participant REG as gateway/registry.json
  participant K as kubectl (pinned kind context)
  participant AUD as gateway audit.jsonl
  participant RV as independent-review (skill)
  Eng->>CC: /sre-agent "pods crash in demo namespace"
  CC->>CC: TROUBLESHOOT playbook, task intake, engine steps
  CC->>WG: PreToolUse(Bash) kubectl get pods
  WG-->>CC: denied: use the gateway tools
  CC->>GW: tools/call k8s_get, k8s_describe, k8s_logs, k8s_events
  GW->>REG: operation decision and context allow pattern
  alt allow
    GW->>K: argv list, no shell, timeout, --context pinned
    K-->>GW: output
    GW->>GW: redact Secret data and token-like strings
  else deny or unknown operation
    GW-->>CC: denied, kubectl never started
  end
  GW->>AUD: ts, decision, operation, context, namespace, args hash, task, session, exit, duration
  CC->>GW: k8s_request_change (a fix)
  GW-->>CC: approval: exact command for a human, never executed
  CC->>CC: evidence table, hypotheses accepted or rejected, RCA report
  CC->>RV: review the evidence chain
  Note over CC: No remediation is executed by the workflow.
```

### D3. Agent Teams: `/agent-team`

```mermaid
sequenceDiagram
  autonumber
  actor Eng as Engineer
  participant Lead as Lead session
  participant ENG as State engine
  participant T1 as Teammate A (owns files A)
  participant T2 as Teammate B (owns files B)
  participant R as Reviewer teammate or ecc:code-reviewer
  participant MR as require_material_review (Stop hook)
  Eng->>Lead: /agent-team <task>
  Lead->>Lead: check 2 or more genuinely independent workstreams (engineering-workflow.md section 6)
  Lead->>ENG: start agent-team run, one step per workstream
  alt CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1 and interactive
    Lead->>T1: native teammate: scope, owned files, deliverable, evidence, model
    Lead->>T2: native teammate
  else teams off or headless
    Lead->>T1: subagent with the same brief
    Lead->>T2: subagent with the same brief
  end
  T1-->>ENG: submit with evidence
  T2-->>ENG: submit with evidence
  Lead->>R: independent review of the combined change
  R-->>ENG: REVIEW RESULT, Must-fix 0
  Lead->>MR: Stop gate checks the review is current
```

### D4. Solution design: `/solution-design`

```mermaid
sequenceDiagram
  autonumber
  actor Eng as Engineer
  participant CC as Claude Code
  participant PB as DESIGN playbook + architecture-quality.md
  participant AR as ecc:architect (agent)
  participant DOC as Official vendor docs
  participant OS as OpenSpec (/opsx:propose)
  participant RV as independent-review (skill)
  Eng->>CC: /solution-design <requirement>
  CC->>PB: requirements, constraints, section 2 questions
  CC->>AR: options and trade-offs
  AR->>DOC: check current vendor behaviour, cite pages
  CC->>CC: DECISION records (evidence-policy.md section 3)
  CC->>OS: proposal, design, tasks with a Verification section
  CC->>RV: independent review of the design
```

### D5. Security policy enforcement on a tool call

```mermaid
sequenceDiagram
  autonumber
  participant M as Model
  participant CC as Claude Code permission system
  participant PP as block_protected_push (PreToolUse Bash)
  participant TG as groundwork_task_gate (PreToolUse, every tool)
  participant WG as workflow guard / gateway guard (PreToolUse Bash)
  actor H as Human
  participant TEL as telemetry (PostToolUse)
  M->>CC: tool call
  CC->>CC: permissions.deny rules (Groundwork deny list; managed settings when deployed)
  CC->>PP: git push to a protected branch or force-push?
  PP-->>CC: deny
  CC->>TG: sensitive action (cloud, cluster, production, destructive git, credentials)?
  TG-->>H: ask through the native permission prompt
  H-->>CC: allow or deny
  CC->>WG: direct kubectl / helm / flux / cloud CLI in a gated workflow?
  WG-->>CC: deny, point to gateway tools
  CC->>TEL: record the call and its result
```

### D6. Workflow state machines (generated from `workflows/*.json`)

Rendered by the state engine's own `diagram` command when `hooks/groundwork_engine.py` is present; otherwise a dependency graph is computed from each definition's `needs`. The main session re-runs the generator after merging the engine.

<!-- inventory:begin:workflow-diagrams -->
_No workflow definitions on disk yet (`workflows/*.json` is planned in section 9 of the OpenSpec tasks)._
<!-- inventory:end:workflow-diagrams -->

## E. Security

```mermaid
flowchart LR
  subgraph Engineer machine
    CC["Claude Code session<br/>runs as the engineer"]
    H["Hooks: deny, ask, block"]
    GWS["groundwork-gateway<br/>stdio MCP, same user"]
    KC[("engineer's kubeconfig<br/>and cloud credentials")]
  end
  CC --> H
  CC -->|MCP tools only| GWS
  GWS -->|context pinned, argv, timeout| KC
  KC --> K8S[("kind cluster (MVP)")]
  GWS --> AUD[("gateway audit.jsonl")]
  H --> TEL[("telemetry and task ledger")]
  ADM["Security admin (future)"] -.->|managed-settings.json| CC
  ADM -.->|IAM and RBAC per engineer| KC
```

| Control | What it does | Enforced by | Limit today |
|---|---|---|---|
| Credential boundary | the gateway uses the engineer's own kubeconfig; it creates no new credential and never prints Secret data or token-like strings | gateway code | the engineer still holds the credential and can use it outside Claude Code |
| Environment pinning | only contexts matching the registry allow pattern (MVP `^kind-`) are reachable; production contexts on the same kubeconfig are refused | gateway registry | depends on context names; IAM is the real boundary |
| Allow / deny / approval | read operations are allowed, writes return an approval request with the exact command and never run, unknown operations are denied | gateway registry and server | approval is a hand-off to a human, not an in-gateway approval workflow |
| Direct CLI guard | PreToolUse hooks deny direct `kubectl`, `helm`, `flux` and cloud CLIs where a workflow requires the gateway | plugin `workflow_guard.py`; planned `groundwork_gateway_guard.py` | a supported-environment guard, not tamper-proof: an engineer can run the CLI in their own terminal |
| Destructive commands | `permissions.deny` patterns for `sudo`, `rm -rf /`, force-push and similar | Claude Code permissions (user settings) | user settings can be edited by the engineer |
| Protected branches | `git push` to protected branches and force-pushes are denied | `block_protected_push` hook | GitHub branch protection is the server-side control |
| Human approval points | sensitive actions ask through the native permission prompt; workflow approval steps can only be approved from the engineer's own terminal | `groundwork_task_gate` hook, state engine | relies on the engineer reading the prompt |
| Review gate | a MATERIAL change cannot finish without a current independent review with Must-fix 0 | `require_material_review` hook, engine review step | local check; CI `review-check` covers pull requests |
| Audit | every gateway call, every tool call and every task transition is recorded locally | gateway, telemetry hook, task ledger, engine transitions | local files per engineer; no central collection yet |

Future enterprise enforcement, which needs a security administrator and is out of scope for the MVP:

- Managed settings (`managed-settings.json`) to make the deny list and `permissions.disableBypassPermissionsMode` non-overridable.
- IAM and Kubernetes RBAC per engineer, so the credential itself cannot reach production from a laptop.
- Credential isolation: the gateway runs with its own scoped identity instead of the engineer's kubeconfig.
- Central collection of the audit and telemetry files.

## F. Install and distribution

```mermaid
flowchart LR
  subgraph Shared["Shared (one copy)"]
    R["groundwork repository<br/>rules, playbooks, hooks, scripts, plugin, gateway, patterns format"]
    MP[".claude-plugin/marketplace.json"]
    CP[("company patterns<br/>private cloudops-harness repo")]
  end
  subgraph Local["Per engineer (~/.claude)"]
    S["settings.json<br/>hook wiring, deny list, statusLine"]
    RU["rules/groundwork/ and groundwork/playbooks/"]
    HK["hooks/"]
    BIN["groundwork/bin/: groundwork CLI, report, routines"]
    PLG["enabled plugin: groundwork-workflows"]
    RT[("runtime state: tasks, telemetry, gateway audit, engine runs")]
  end
  R -->|./setup.sh then install.sh| RU
  R --> HK
  R --> BIN
  R -->|scripts/merge_settings.py, additive and idempotent| S
  MP -->|plugin install| PLG
  CP -.->|read by workflows when cloned| PLG
  HK --> RT
```

- Install: `./setup.sh` (wizard) runs `install.sh`, which copies files into `~/.claude` and merges only the keys Groundwork owns into `settings.json`. Re-running is safe.
- Update and rollback: `groundwork update` and `groundwork rollback`, using the existing backup mechanics.
- Uninstall: `./uninstall.sh` removes Groundwork's entries and leaves the engineer's own settings in place.
- What each engineer can see on their machine: `python3 scripts/groundwork_inventory.py --installed` prints installed hook events, plugins, MCP server names and counts. It prints names only, never values.
- The workflow plugin is planned to be registered by `setup.sh` (OpenSpec task 5.5); until then it is installed through the plugin marketplace manually.

## Honest limits

- This is a per-engineer, local platform. Nothing here is centrally enforced until managed settings, IAM and RBAC are rolled out by an administrator.
- The gateway reaches local `kind` clusters only in the MVP. No production access exists or is planned in this change.
- "Implemented" in the inventory means the file exists. Whether it works is shown by tests and by the dashboard's observed data, not by this document.
- AI-reported fields (outcome, declared validation, execution mode) are shown next to observed fields and are never counted as proof.
