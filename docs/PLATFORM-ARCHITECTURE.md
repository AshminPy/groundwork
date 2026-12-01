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
| Native capabilities | 1 Native Claude Code | 19 | 0 |
| State engine | 2 Governance | 1 | 0 |
| Hooks | 2 Governance | 8 | 0 |
| Hook libraries | 2 Governance | 7 | 0 |
| Playbooks | 2 Governance | 10 | 0 |
| Policy | 2 Governance | 45 | 0 |
| Rules | 2 Governance | 5 | 0 |
| Gateway operations | 3 Gateway | 7 | 0 |
| MCP servers | 3 Gateway | 1 | 0 |
| Patterns | 4 Intelligence | 2 | 0 |
| Slash commands | 5 Workflows | 12 | 0 |
| Plugins | 5 Workflows | 2 | 0 |
| Routines | 5 Workflows | 6 | 0 |
| Skills | 5 Workflows | 10 | 0 |
| Workflow definitions | 5 Workflows | 5 | 0 |
| CLI subcommands | 6 Observability | 13 | 0 |
| Scripts | 6 Observability | 16 | 0 |
| Telemetry and runtime state | 6 Observability | 23 | 0 |

OpenSpec plan progress (checkboxes in `openspec/changes/cloudops-platform-mvp/tasks.md`; ticked means the plan says done, not that it was verified):

| Section | Done | Total |
|---|---|---|
| 1. Governance — workstream GOV (session "Groundwork A", `<governance worktree>`) | 2 | 3 |
| 2. Gateway — workstream GW (branch `feat/gateway`) | 5 | 5 |
| 3. Demo infrastructure — workstream DEMO (branch `feat/demo`) | 2 | 3 |
| 4. Intelligence — workstream INTEL | 4 | 4 |
| 5. Workflows plugin — workstream WF (branch `feat/workflows`) | 2 | 5 |
| 6. Architecture, inventory, dashboard — workstream ARCH (branch `feat/architecture`) | 3 | 4 |
| 7. Capability registry — workstream CAP (read-only research) | 1 | 1 |
| 8. Integration and acceptance (main session) | 2 | 5 |
| 9. State engine — workstream ENGINE (branch `feat/engine`) | 10 | 10 |
<!-- inventory:end:summary -->

## B. Repository tree by layer

Colour = layer (grey native, blue governance, red gateway, purple intelligence, green workflows, amber observability). A dashed white box is a folder that is planned and not on disk yet. Counts and status are generated; the descriptions are the only hand-written text in the generated sections.

<!-- inventory:begin:repo-tree -->
```mermaid
flowchart LR
  repo["groundwork/ (source repository)"]
  repo --> d_rules["rules/<br/>5 built, 0 planned<br/>on disk"]:::L2
  repo --> d_playbooks["playbooks/<br/>10 built, 0 planned<br/>on disk"]:::L2
  repo --> d_hooks["hooks/<br/>27 built, 0 planned<br/>on disk"]:::L2
  repo --> d_policy["policy/<br/>2 built, 0 planned<br/>on disk"]:::L2
  repo --> d_workflows["workflows/<br/>5 built, 0 planned<br/>on disk"]:::L5
  repo --> d_plugins["plugins/<br/>13 built, 0 planned<br/>on disk"]:::L5
  repo --> d__claude_plugin[".claude-plugin/<br/>0 built, 0 planned<br/>on disk"]:::L5
  repo --> d_intelligence["intelligence/<br/>2 built, 0 planned<br/>on disk"]:::L4
  repo --> d_gateway["gateway/<br/>10 built, 0 planned<br/>on disk"]:::L3
  repo --> d_scripts["scripts/<br/>87 built, 0 planned<br/>on disk"]:::L6
  repo --> d_docs["docs/<br/>19 built, 0 planned<br/>on disk"]:::L6
  repo --> d_tests["tests/<br/>0 built, 0 planned<br/>on disk"]:::L6
  repo --> d_openspec["openspec/<br/>0 built, 0 planned<br/>on disk"]:::L6
  repo --> d_demo["demo/<br/>0 built, 0 planned<br/>on disk"]:::L5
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
| `hooks/` | 2 Governance | on disk (27 components) | hook scripts plus shared libraries | deterministic enforcement the model cannot skip | on Claude Code hook events | settings.json wiring from scripts/merge_settings.py |
| `policy/` | 2 Governance | on disk (2 components) | central policy (deny list, company and personal layers) | one policy for all engineers | install and policy checks | setup.sh, managed settings |
| `workflows/` | 5 Workflows | on disk (5 components) | workflow definitions for the state engine | explicit, resumable steps with gates | groundwork workflow start | hooks/groundwork_engine.py, plugin commands |
| `plugins/` | 5 Workflows | on disk (13 components) | the groundwork-workflows plugin: commands and skills | shared entry points for repeatable CloudOps work | engineer types a slash command | playbooks, gateway, patterns |
| `.claude-plugin/` | 5 Workflows | on disk (0 components) | marketplace manifest | lets Claude Code install the plugin from this repository | plugin install and update | setup.sh |
| `intelligence/` | 4 Intelligence | on disk (2 components) | pattern schema and synthetic demo patterns | approved patterns with source and limits | read by workflow commands | /dev-ops, scripts/groundwork_patterns.py |
| `gateway/` | 3 Gateway | on disk (10 components) | MCP server, operation registry, adapters | one audited, default-deny path to infrastructure | Claude Code starts it over stdio | /sre-agent, guard hook, audit log |
| `scripts/` | 6 Observability | on disk (87 components) | installer helpers, CLI, dashboard, routines, inventory | install, operate and observe the platform | install, CLI, launchd or by hand | install.sh, setup.sh |
| `docs/` | 6 Observability | on disk (19 components) | architecture, inventory, operations docs | one entry point that matches the code | read by people; inventory regenerated on change | README, dashboard |
| `tests/` | 6 Observability | on disk (0 components) | stdlib test files | prove behaviour before merge | before every commit and in CI | release process |
| `openspec/` | 6 Observability | on disk (0 components) | change proposals, designs and task lists | decision record and plan | planning and review | planned items in the inventory |
| `demo/` | 5 Workflows | on disk (0 components) | kind cluster with a real fault, sample infra repo, runbook | a repeatable five-minute demo | on demand | /sre-agent and /dev-ops demos |
| `.claude/` | 1 Native Claude Code | on disk (12 components) | project skills and commands (OpenSpec) | project-scoped capabilities for this repo | when Claude Code opens this repo | OpenSpec workflow |
<!-- inventory:end:repo-tree -->

## C. Inventories (generated)

Every row comes from a file on disk, or, when planned, from the OpenSpec task line that names it. Select any component in the dashboard's component registry to see its inputs, outputs, dependencies, permissions and the workflows that use it; the same fields are in `docs/inventory.json`.

### Governance: hooks, libraries, rules, playbooks, policy, engine

Hooks get their trigger from the real settings wiring (`scripts/merge_settings.py` `merge()` run on an empty settings file), so a hook that is in `hooks/` but not wired shows as a library, not a hook.

<!-- inventory:begin:governance -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `groundwork_engine` | implemented | `groundwork workflow ...` and the task-gate hook | Groundwork workflow state engine (openspec/changes/cloudops-platform-mvp/, section 9). | `hooks/groundwork_engine.py` |
| `block_protected_push` | implemented | PreToolUse(matcher='Bash') | PreToolUse hook (matcher: Bash) — deny `git push` to protected branches and force-pushes. | `hooks/block_protected_push.py` |
| `groundwork_brief` | implemented | PreCompact; SessionStart; Stop | SessionStart / PreCompact / Stop hook — per-task brief that survives compaction and new sessions. | `hooks/groundwork_brief.py` |
| `groundwork_reply_check` | implemented | Stop; UserPromptSubmit | UserPromptSubmit / Stop hook — enforces the reply format of output-contract.md. | `hooks/groundwork_reply_check.py` |
| `groundwork_session_snapshot` | implemented | SessionStart | SessionStart hook — inject a deterministic project snapshot built only from repository state, so a fresh session can reconstruct where a pr… | `hooks/groundwork_session_snapshot.py` |
| `groundwork_task_gate` | implemented | PostToolUse(matcher=''); PostToolUseFailure(matcher='Bash'); PreToolUse(matcher=''); User… | Groundwork task hook — native OpenSpec stays the workflow; this adds tracking, evidence and authorization (openspec/changes/add-task-lifecy… | `hooks/groundwork_task_gate.py` |
| `groundwork_telemetry` | implemented | PostToolUse(matcher=''); PostToolUseFailure(matcher=''); Stop | Stop / PostToolUse / PostToolUseFailure hook — Groundwork's only audit/telemetry mechanism. | `hooks/groundwork_telemetry.py` |
| `require_material_review` | implemented | Stop | Stop hook — deterministically require an independent fresh-context review before a MATERIAL (spec-driven) change is allowed to finish, and … | `hooks/require_material_review.py` |
| `workflow_guard` | implemented | registered by /aws-readonly (PreToolUse), /sre-agent (PreToolUse) | PreToolUse(Bash) guard for groundwork-workflows commands. | `plugins/groundwork-workflows/scripts/workflow_guard.py` |
| `groundwork_backup` | implemented | imported by other hooks or the groundwork CLI | Automatic backups taken by the task gate before an irreversible local action. | `hooks/groundwork_backup.py` |
| `groundwork_gateway_guard` | implemented | imported by other hooks or the groundwork CLI | PreToolUse hook (matcher: Bash) — deny direct kubectl / helm / flux commands that change a cluster. | `hooks/groundwork_gateway_guard.py` |
| `groundwork_progress` | implemented | imported by other hooks or the groundwork CLI | groundwork progress — one view of where a task stands, read from persisted state only. | `hooks/groundwork_progress.py` |
| `groundwork_scope` | implemented | imported by other hooks or the groundwork CLI | Session approvals the owner grants once: a kind of action (changing Claude settings, reading credentials, …) asked about once, after which … | `hooks/groundwork_scope.py` |
| `groundwork_shared` | implemented | imported by other hooks or the groundwork CLI | Small helpers shared by Groundwork's own hooks. Not a hook itself — never registered in settings.json, never invoked directly by Claude Cod… | `hooks/groundwork_shared.py` |
| `groundwork_targets` | implemented | imported by other hooks or the groundwork CLI | Where a cloud or cluster change lands, and whether the owner has confirmed that target. | `hooks/groundwork_targets.py` |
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
| `deny Bash(gh pr merge*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(git merge *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(git push --force*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(git push -f *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(mkfs*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(rm -fr *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(rm -rf *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(rm -rf /*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(rm -rf ~*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(sudo *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(sudo rm -fr *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Bash(sudo rm -rf *)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(*.key)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(*.p12)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(*.pfx)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(*.tfstate)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(*.tfstate.backup)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(.env)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(.env.dev)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(.env.development)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(.env.local)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(.env.prod)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(.env.production)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(.env.staging)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(id_ecdsa*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(id_ed25519*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(id_rsa*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.aws/credentials)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.claude/.credentials.json)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.config/gcloud/access_tokens.db)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.config/gcloud/application_default_credentials.json)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.config/gcloud/credentials.db)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.config/gcloud/legacy_credentials/**)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.docker/config.json)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.kube/config)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.netrc)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.ssh/id_*)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `deny Read(~/.vault-token)` | implemented | every matching Bash tool call | destructive command denied by Claude Code permissions | `scripts/merge_settings.py` |
| `gateway default decision` | implemented | every gateway call | unknown operations get 'deny' | `gateway/registry.json` |
| `groundwork-policy` | implemented | install and policy checks | policy file groundwork-policy.json | `policy/groundwork-policy.json` |
| `personal.example` | implemented | install and policy checks | policy file personal.example.json | `policy/personal.example.json` |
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
| `/agent-team` | implemented | engineer types /agent-team | Split a task into two to four genuinely independent workstreams and run them as a native Agent Team (or subagents when teams are off), driv… | `plugins/groundwork-workflows/commands/agent-team.md` |
| `/aws-readonly` | implemented | engineer types /aws-readonly | Read-only AWS investigation. Only aws describe-*, list-* and get-* operations run; every other aws call, and credential or secret reads, ar… | `plugins/groundwork-workflows/commands/aws-readonly.md` |
| `/dev-ops` | implemented | engineer types /dev-ops | DevOps factory - turn a ticket into a validated, reviewed Terraform change and a PR body, driven by the Groundwork state engine. No push. | `plugins/groundwork-workflows/commands/dev-ops.md` |
| `/gke-factory` | implemented | engineer types /gke-factory | Alias of /dev-ops for GKE onboarding tickets. Runs the same dev-ops workflow. | `plugins/groundwork-workflows/commands/gke-factory.md` |
| `/opsx:apply` | implemented | engineer types /opsx:apply | Implement tasks from an OpenSpec change (Experimental) | `.claude/commands/opsx/apply.md` |
| `/opsx:archive` | implemented | engineer types /opsx:archive | Archive a completed change in the experimental workflow | `.claude/commands/opsx/archive.md` |
| `/opsx:explore` | implemented | engineer types /opsx:explore | Enter explore mode - think through ideas, investigate problems, clarify requirements | `.claude/commands/opsx/explore.md` |
| `/opsx:propose` | implemented | engineer types /opsx:propose | Propose a new change - create it and generate all artifacts in one step | `.claude/commands/opsx/propose.md` |
| `/opsx:sync` | implemented | engineer types /opsx:sync | Sync delta specs from a change to main specs | `.claude/commands/opsx/sync.md` |
| `/opsx:update` | implemented | engineer types /opsx:update | Update a change - revise existing planning artifacts and keep them coherent (Experimental) | `.claude/commands/opsx/update.md` |
| `/solution-design` | implemented | engineer types /solution-design | Solution design entry point - requirements, options and evidence-backed DECISION records through the DESIGN playbook and ecc:architect, dri… | `plugins/groundwork-workflows/commands/solution-design.md` |
| `/sre-agent` | implemented | engineer types /sre-agent | Read-only Kubernetes incident investigation through the groundwork-gateway MCP tools - evidence table, hypotheses accepted or rejected with… | `plugins/groundwork-workflows/commands/sre-agent.md` |
| `groundwork-progress` | implemented | loaded at session start when enabled | A pane beside the chat showing the current Groundwork task: progress, now, next, approvals and workstreams | `plugins/groundwork-progress-pane/.claude-plugin/plugin.json` |
| `groundwork-workflows` | implemented | loaded at session start when enabled | Thin CloudOps workflow entry points that route into Groundwork playbooks, the task ledger and the workflow state engine | `plugins/groundwork-workflows/.claude-plugin/plugin.json` |
| `independent-review` | implemented | model-invoked when the description matches, or by name | Get an independent fresh-context review of the current change through a reviewer subagent with the model set, ending in a REVIEW RESULT blo… | `plugins/groundwork-workflows/skills/independent-review/SKILL.md` |
| `openspec-apply-change` | implemented | model-invoked when the description matches, or by name | Implement tasks from an OpenSpec change. Use when the user wants to start implementing, continue implementation, or work through tasks. | `.claude/skills/openspec-apply-change/SKILL.md` |
| `openspec-archive-change` | implemented | model-invoked when the description matches, or by name | Archive a completed change in the experimental workflow. Use when the user wants to finalize and archive a change after implementation is c… | `.claude/skills/openspec-archive-change/SKILL.md` |
| `openspec-explore` | implemented | model-invoked when the description matches, or by name | Enter explore mode - a thinking partner for exploring ideas, investigating problems, and clarifying requirements. Use when the user wants t… | `.claude/skills/openspec-explore/SKILL.md` |
| `openspec-propose` | implemented | model-invoked when the description matches, or by name | Propose a new change with all artifacts generated in one step. Use when the user wants to quickly describe what they want to build and get … | `.claude/skills/openspec-propose/SKILL.md` |
| `openspec-sync-specs` | implemented | model-invoked when the description matches, or by name | Sync delta specs from a change to main specs. Use when the user wants to update main specs with changes from a delta spec, without archivin… | `.claude/skills/openspec-sync-specs/SKILL.md` |
| `openspec-update-change` | implemented | model-invoked when the description matches, or by name | Update an OpenSpec change by revising its existing planning artifacts and keeping them coherent with one another. Use when the user wants t… | `.claude/skills/openspec-update-change/SKILL.md` |
| `run-workflow` | implemented | model-invoked when the description matches, or by name | Drive a Groundwork workflow run through the deterministic state engine (start, next, claim, submit, fail, status). Used by every groundwork… | `plugins/groundwork-workflows/skills/run-workflow/SKILL.md` |
| `validate-infra` | implemented | model-invoked when the description matches, or by name | Validate infrastructure code in a directory - terraform fmt -check, terraform validate, tflint, and kubeconform for Kubernetes manifests wh… | `plugins/groundwork-workflows/skills/validate-infra/SKILL.md` |
| `write-docs` | implemented | model-invoked when the description matches, or by name | Write the closing document of a workflow (PR body, RCA report, design record, summary or knowledge note) in the Groundwork output contract … | `plugins/groundwork-workflows/skills/write-docs/SKILL.md` |
| `agent-team` | implemented | `groundwork workflow start agent-team --task KEY` | Three independent workstreams after a shared plan; each teammate owns its own files. | `workflows/agent-team.json` |
| `aws-readonly` | implemented | `groundwork workflow start aws-readonly --task KEY` | Read-only aws CLI verbs only (describe, list, get); no changes. | `workflows/aws-readonly.json` |
| `dev-ops` | implemented | `groundwork workflow start dev-ops --task KEY` | Ticket -> pattern -> plan -> Terraform -> fmt/validate/tflint -> independent review -> human approval -> PR body. | `workflows/dev-ops.json` |
| `solution-design` | implemented | `groundwork workflow start solution-design --task KEY` | Requirements and current-state research run in parallel; the design needs both. | `workflows/solution-design.json` |
| `sre-agent` | implemented | `groundwork workflow start sre-agent --task KEY` | Gateway tools only; no remediation. Changes can only be requested through k8s_request_change. | `workflows/sre-agent.json` |
<!-- inventory:end:skills-commands -->

### Gateway: MCP servers and registry operations

<!-- inventory:begin:gateway -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `k8s.describe` | implemented | MCP tool k8s_describe | k8s.describe through the gateway (allow) | `gateway/registry.json` |
| `k8s.events` | implemented | MCP tool k8s_events | k8s.events through the gateway (allow) | `gateway/registry.json` |
| `k8s.get` | implemented | MCP tool k8s_get | k8s.get through the gateway (allow) | `gateway/registry.json` |
| `k8s.logs` | implemented | MCP tool k8s_logs | k8s.logs through the gateway (allow) | `gateway/registry.json` |
| `k8s.rollout_restart` | implemented | MCP tool k8s_request_change | k8s.rollout_restart through the gateway (approval) | `gateway/registry.json` |
| `k8s.rollout_status` | implemented | MCP tool k8s_rollout_status | k8s.rollout_status through the gateway (allow) | `gateway/registry.json` |
| `k8s.scale` | implemented | MCP tool k8s_request_change | k8s.scale through the gateway (approval) | `gateway/registry.json` |
| `groundwork-gateway` | implemented | started by Claude Code over stdio | groundwork-gateway: MCP stdio server (stdlib only). Run from the repository root: python3 -m gateway.server | `gateway/server.py` |
<!-- inventory:end:gateway -->

### Intelligence and native capabilities

<!-- inventory:begin:intelligence -->
| Name | Status | Trigger | Purpose | Source |
|---|---|---|---|---|
| `/batch (parallel large-scale changes)` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `/code-review (local) and ultrareview` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `/security-review and Claude Security plugin` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `/ship` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `/steward` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Advisor tool (owner term: 'Fable Advisor')` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Agent Teams (CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS)` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Background agents (agent view, claude --bg)` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Bash sandboxing` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Claude Data` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Claude Whiteboards` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Code Mode` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Dynamic workflows (/workflows, ultracode)` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `MCP spec and SDK versions` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Managed settings (endpoint and server-managed)` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Monthly recap (Reflect) and reporting` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `PR Steward / Claude Ship (org agents)` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Plugins and marketplaces` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `Routines / scheduled tasks (cloud, Desktop local, /loop)` | implemented | native Claude Code feature |  | `docs/capabilities.json` |
| `cloudsql-postgres` | implemented | read by workflow commands when the pattern applies | Cloud SQL PostgreSQL instance from a Terraform module | `intelligence/patterns/cloudsql-postgres/pattern.yaml` |
| `gke-app-onboarding` | implemented | read by workflow commands when the pattern applies | Onboard an application to a shared GKE cluster | `intelligence/patterns/gke-app-onboarding/pattern.yaml` |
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
| `groundwork policy` | implemented | engineer runs `groundwork policy` | central permission policy: show/doctor/apply/managed (see 'groundwork policy --help') | `scripts/groundwork_cli.py` |
| `groundwork progress` | implemented | engineer runs `groundwork progress` | where the current task stands: show / line / html / serve (see 'groundwork progress --help') | `scripts/groundwork_cli.py` |
| `groundwork rollback` | implemented | engineer runs `groundwork rollback` | restore a prior installation from an existing backup (see 'groundwork rollback --help') | `scripts/groundwork_cli.py` |
| `groundwork routines` | implemented | engineer runs `groundwork routines` | Routines: list/run/doctor/schedule (see 'groundwork routines --help') | `scripts/groundwork_cli.py` |
| `groundwork statusline` | implemented | engineer runs `groundwork statusline` | statusline display settings: config list/get/set/unset (see 'groundwork statusline config --help') | `scripts/groundwork_cli.py` |
| `groundwork task` | implemented | engineer runs `groundwork task` | engineering task tracking: list/show/complete/cancel/block (see 'groundwork task --help') | `scripts/groundwork_cli.py` |
| `groundwork update` | implemented | engineer runs `groundwork update` | check for, or install, a published Groundwork release (see 'groundwork update --help') | `scripts/groundwork_cli.py` |
| `groundwork usage` | implemented | engineer runs `groundwork usage` | which sessions used the plan most in the last 5h or 7d (see 'groundwork usage --help') | `scripts/groundwork_cli.py` |
| `groundwork version` | implemented | engineer runs `groundwork version` | print the installed Groundwork version | `scripts/groundwork_cli.py` |
| `groundwork workflow` | implemented | engineer runs `groundwork workflow` | workflow state engine: list/start/status/next/claim/submit/fail/approve/resume/cancel/diagram (see 'groundwork workflow --help') | `scripts/groundwork_cli.py` |
| `check_routing` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Live routing check — model-behaviour evidence, not a unit test. | `scripts/check_routing.py` |
| `groundwork_config` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 capability configuration — read/write/validate the one small, human-readable, no-secrets config file setup.sh's optional cap… | `scripts/groundwork_config.py` |
| `groundwork_copilot` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork Copilot — read-only, context-aware help with a failure in YOUR terminal. | `scripts/groundwork_copilot.py` |
| `groundwork_integrations` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 Integration Catalog — a structured, code-defined catalog of the external-system integrations Groundwork knows about (see doc… | `scripts/groundwork_integrations.py` |
| `groundwork_inventory` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | groundwork-inventory — generate docs/inventory.json from the files actually in the repository. | `scripts/groundwork_inventory.py` |
| `groundwork_knowledge` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Company engineering knowledge repository: layout, validation and index (stdlib plus PyYAML). | `scripts/groundwork_knowledge.py` |
| `groundwork_patterns` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Validate and list Groundwork patterns (stdlib plus PyYAML). | `scripts/groundwork_patterns.py` |
| `groundwork_policy` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork central policy: the company base (policy/groundwork-policy.json) plus an optional personal layer (policy.personal.json beside th… | `scripts/groundwork_policy.py` |
| `groundwork_report` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | groundwork-report — deterministic Groundwork health dashboard from local telemetry. | `scripts/groundwork_report.py` |
| `groundwork_routines` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 Routines — recurring/scheduled automation, distinct from a Playbook (task-routing.md §4). | `scripts/groundwork_routines.py` |
| `groundwork_statusline` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork 2.1 statusLine — a Claude Code `statusLine` command rendering Groundwork-specific state. See openspec/changes/add-statusline/ fo… | `scripts/groundwork_statusline.py` |
| `groundwork_update` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Groundwork version/update lifecycle (Next Release Program, Phase 3). | `scripts/groundwork_update.py` |
| `merge_settings` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Merge Groundwork's required settings.json entries into an existing Claude Code settings file, without touching anything else the user has c… | `scripts/merge_settings.py` |
| `migrate_legacy_rules` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Move a pre-Groundwork copy of the rules out of the way so they are not loaded twice. | `scripts/migrate_legacy_rules.py` |
| `review_check` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Pull request review check: the PR description must carry an independent reviewer's REVIEW RESULT block that reports Must-fix: 0 and names, … | `scripts/review_check.py` |
| `unmerge_settings` | implemented | run by install, by the groundwork CLI, by launchd, or by hand | Reverse of merge_settings.py — removes exactly the entries Groundwork's installer added, leaving everything else in settings.json untouched… | `scripts/unmerge_settings.py` |
| `~/.claude/groundwork/backups` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_backup.py` |
| `~/.claude/groundwork/briefs` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_brief.py` |
| `~/.claude/groundwork/briefs/.asked` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_brief.py` |
| `~/.claude/groundwork/config.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_engine.py` |
| `~/.claude/groundwork/integrations/cache.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_integrations.py` |
| `~/.claude/groundwork/inventory.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_report.py` |
| `~/.claude/groundwork/investigations` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_session_snapshot.py` |
| `~/.claude/groundwork/managed-settings.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_policy.py` |
| `~/.claude/groundwork/policy.personal.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_policy.py` |
| `~/.claude/groundwork/report.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_report.py` |
| `~/.claude/groundwork/reports` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_report.py` |
| `~/.claude/groundwork/reports/logs` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_routines.py` |
| `~/.claude/groundwork/reports/progress.html` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_progress.py` |
| `~/.claude/groundwork/routines/results` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_routines.py` |
| `~/.claude/groundwork/state/turns` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_shared.py` |
| `~/.claude/groundwork/statusline-config.json` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_statusline.py` |
| `~/.claude/groundwork/tasks` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_tasks.py` |
| `~/.claude/groundwork/telemetry/events.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_brief.py` |
| `~/.claude/groundwork/telemetry/gateway-audit.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `gateway/audit.py` |
| `~/.claude/groundwork/telemetry/routines.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `scripts/groundwork_routines.py` |
| `~/.claude/groundwork/telemetry/tool_events.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_shared.py` |
| `~/.claude/groundwork/telemetry/usage.jsonl` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_telemetry.py` |
| `~/.claude/groundwork/workflows` | implemented | written or read at runtime | runtime state on the engineer's machine (never in the repo) | `hooks/groundwork_engine.py` |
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
  CC->>PL: plan as an OpenSpec change with a Verification section
  CC->>CC: implement the smallest Terraform change (Edit)
  CC->>TG: PreToolUse on every tool call (sensitive actions ask the owner)
  CC->>VI: terraform fmt -check, validate, tflint
  VI-->>ENG: submit validate with passing evidence on the current fingerprint
  CC->>RV: fresh-context review, REVIEW RESULT with Reviewed fingerprint
  RV-->>ENG: submit review (Must-fix 0 required)
  ENG-->>Eng: approval is human-only: run the approve command in your own terminal
  Eng->>ENG: groundwork workflow approve RUN approval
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
#### `agent-team`

Source: `workflows/agent-team.json`; rendered by `python3 hooks/groundwork_engine.py diagram agent-team`.

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> READY
    PENDING --> AWAITING_APPROVAL
    PENDING --> BLOCKED
    PENDING --> CANCELLED
    READY --> PENDING
    READY --> RUNNING
    READY --> VALIDATING
    READY --> REVIEWING
    READY --> CANCELLED
    RUNNING --> READY
    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> INTERRUPTED
    RUNNING --> CANCELLED
    VALIDATING --> READY
    VALIDATING --> COMPLETED
    VALIDATING --> FAILED
    VALIDATING --> INTERRUPTED
    VALIDATING --> CANCELLED
    REVIEWING --> READY
    REVIEWING --> COMPLETED
    REVIEWING --> FAILED
    REVIEWING --> INTERRUPTED
    REVIEWING --> CANCELLED
    AWAITING_APPROVAL --> PENDING
    AWAITING_APPROVAL --> COMPLETED
    AWAITING_APPROVAL --> CANCELLED
    COMPLETED --> PENDING
    COMPLETED --> READY
    COMPLETED --> AWAITING_APPROVAL
    BLOCKED --> CANCELLED
    INTERRUPTED --> READY
    INTERRUPTED --> FAILED
    INTERRUPTED --> CANCELLED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

```mermaid
flowchart LR
    s_plan["plan<br/>work · lead"]
    s_workstream_a["workstream-a<br/>work · teammate-a"]
    s_workstream_b["workstream-b<br/>work · teammate-b"]
    s_workstream_c["workstream-c<br/>work · teammate-c"]
    s_integrate["integrate<br/>work · lead"]
    s_validate["validate<br/>validate · lead"]
    s_review["review<br/>review · ecc:code-reviewer"]
    s_approval["approval<br/>approval · owner"]
    s_knowledge_note["knowledge-note<br/>work · write-docs"]
    s_plan --> s_workstream_a
    s_plan --> s_workstream_b
    s_plan --> s_workstream_c
    s_workstream_a --> s_integrate
    s_workstream_b --> s_integrate
    s_workstream_c --> s_integrate
    s_integrate --> s_validate
    s_validate --> s_review
    s_review --> s_approval
    s_approval --> s_knowledge_note
```

#### `aws-readonly`

Source: `workflows/aws-readonly.json`; rendered by `python3 hooks/groundwork_engine.py diagram aws-readonly`.

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> READY
    PENDING --> AWAITING_APPROVAL
    PENDING --> BLOCKED
    PENDING --> CANCELLED
    READY --> PENDING
    READY --> RUNNING
    READY --> VALIDATING
    READY --> REVIEWING
    READY --> CANCELLED
    RUNNING --> READY
    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> INTERRUPTED
    RUNNING --> CANCELLED
    VALIDATING --> READY
    VALIDATING --> COMPLETED
    VALIDATING --> FAILED
    VALIDATING --> INTERRUPTED
    VALIDATING --> CANCELLED
    REVIEWING --> READY
    REVIEWING --> COMPLETED
    REVIEWING --> FAILED
    REVIEWING --> INTERRUPTED
    REVIEWING --> CANCELLED
    AWAITING_APPROVAL --> PENDING
    AWAITING_APPROVAL --> COMPLETED
    AWAITING_APPROVAL --> CANCELLED
    COMPLETED --> PENDING
    COMPLETED --> READY
    COMPLETED --> AWAITING_APPROVAL
    BLOCKED --> CANCELLED
    INTERRUPTED --> READY
    INTERRUPTED --> FAILED
    INTERRUPTED --> CANCELLED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

```mermaid
flowchart LR
    s_scope["scope<br/>work · cloud-engineer"]
    s_query["query<br/>work · cloud-engineer"]
    s_report["report<br/>work · cloud-engineer"]
    s_review["review<br/>review · ecc:code-reviewer"]
    s_knowledge_note["knowledge-note<br/>work · write-docs"]
    s_scope --> s_query
    s_query --> s_report
    s_report --> s_review
    s_review --> s_knowledge_note
```

#### `dev-ops`

Source: `workflows/dev-ops.json`; rendered by `python3 hooks/groundwork_engine.py diagram dev-ops`.

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> READY
    PENDING --> AWAITING_APPROVAL
    PENDING --> BLOCKED
    PENDING --> CANCELLED
    READY --> PENDING
    READY --> RUNNING
    READY --> VALIDATING
    READY --> REVIEWING
    READY --> CANCELLED
    RUNNING --> READY
    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> INTERRUPTED
    RUNNING --> CANCELLED
    VALIDATING --> READY
    VALIDATING --> COMPLETED
    VALIDATING --> FAILED
    VALIDATING --> INTERRUPTED
    VALIDATING --> CANCELLED
    REVIEWING --> READY
    REVIEWING --> COMPLETED
    REVIEWING --> FAILED
    REVIEWING --> INTERRUPTED
    REVIEWING --> CANCELLED
    AWAITING_APPROVAL --> PENDING
    AWAITING_APPROVAL --> COMPLETED
    AWAITING_APPROVAL --> CANCELLED
    COMPLETED --> PENDING
    COMPLETED --> READY
    COMPLETED --> AWAITING_APPROVAL
    BLOCKED --> CANCELLED
    INTERRUPTED --> READY
    INTERRUPTED --> FAILED
    INTERRUPTED --> CANCELLED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

```mermaid
flowchart LR
    s_ticket["ticket<br/>work · ecc:planner"]
    s_plan["plan<br/>work · ecc:planner"]
    s_implement["implement<br/>work · infrastructure-engineer"]
    s_validate["validate<br/>validate · infrastructure-engineer"]
    s_review["review<br/>review · ecc:code-reviewer"]
    s_approval["approval<br/>approval · owner"]
    s_pr["pr<br/>work · delivery-engineer"]
    s_knowledge_note["knowledge-note<br/>work · write-docs"]
    s_ticket --> s_plan
    s_plan --> s_implement
    s_implement --> s_validate
    s_validate --> s_review
    s_review --> s_approval
    s_approval --> s_pr
    s_pr --> s_knowledge_note
```

#### `solution-design`

Source: `workflows/solution-design.json`; rendered by `python3 hooks/groundwork_engine.py diagram solution-design`.

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> READY
    PENDING --> AWAITING_APPROVAL
    PENDING --> BLOCKED
    PENDING --> CANCELLED
    READY --> PENDING
    READY --> RUNNING
    READY --> VALIDATING
    READY --> REVIEWING
    READY --> CANCELLED
    RUNNING --> READY
    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> INTERRUPTED
    RUNNING --> CANCELLED
    VALIDATING --> READY
    VALIDATING --> COMPLETED
    VALIDATING --> FAILED
    VALIDATING --> INTERRUPTED
    VALIDATING --> CANCELLED
    REVIEWING --> READY
    REVIEWING --> COMPLETED
    REVIEWING --> FAILED
    REVIEWING --> INTERRUPTED
    REVIEWING --> CANCELLED
    AWAITING_APPROVAL --> PENDING
    AWAITING_APPROVAL --> COMPLETED
    AWAITING_APPROVAL --> CANCELLED
    COMPLETED --> PENDING
    COMPLETED --> READY
    COMPLETED --> AWAITING_APPROVAL
    BLOCKED --> CANCELLED
    INTERRUPTED --> READY
    INTERRUPTED --> FAILED
    INTERRUPTED --> CANCELLED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

```mermaid
flowchart LR
    s_scope["scope<br/>work · ecc:planner"]
    s_requirements["requirements<br/>work · ecc:planner"]
    s_current_state["current-state<br/>work · ecc:code-explorer"]
    s_design["design<br/>work · ecc:architect"]
    s_validate["validate<br/>validate · ecc:architect"]
    s_review["review<br/>review · ecc:code-reviewer"]
    s_approval["approval<br/>approval · owner"]
    s_knowledge_note["knowledge-note<br/>work · write-docs"]
    s_scope --> s_requirements
    s_scope --> s_current_state
    s_requirements --> s_design
    s_current_state --> s_design
    s_design --> s_validate
    s_validate --> s_review
    s_review --> s_approval
    s_approval --> s_knowledge_note
```

#### `sre-agent`

Source: `workflows/sre-agent.json`; rendered by `python3 hooks/groundwork_engine.py diagram sre-agent`.

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> READY
    PENDING --> AWAITING_APPROVAL
    PENDING --> BLOCKED
    PENDING --> CANCELLED
    READY --> PENDING
    READY --> RUNNING
    READY --> VALIDATING
    READY --> REVIEWING
    READY --> CANCELLED
    RUNNING --> READY
    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> INTERRUPTED
    RUNNING --> CANCELLED
    VALIDATING --> READY
    VALIDATING --> COMPLETED
    VALIDATING --> FAILED
    VALIDATING --> INTERRUPTED
    VALIDATING --> CANCELLED
    REVIEWING --> READY
    REVIEWING --> COMPLETED
    REVIEWING --> FAILED
    REVIEWING --> INTERRUPTED
    REVIEWING --> CANCELLED
    AWAITING_APPROVAL --> PENDING
    AWAITING_APPROVAL --> COMPLETED
    AWAITING_APPROVAL --> CANCELLED
    COMPLETED --> PENDING
    COMPLETED --> READY
    COMPLETED --> AWAITING_APPROVAL
    BLOCKED --> CANCELLED
    INTERRUPTED --> READY
    INTERRUPTED --> FAILED
    INTERRUPTED --> CANCELLED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

```mermaid
flowchart LR
    s_scope["scope<br/>work · sre-engineer"]
    s_evidence["evidence<br/>work · sre-engineer"]
    s_hypotheses["hypotheses<br/>work · sre-engineer"]
    s_rca["rca<br/>work · sre-engineer"]
    s_review["review<br/>review · ecc:code-reviewer"]
    s_knowledge_note["knowledge-note<br/>work · write-docs"]
    s_scope --> s_evidence
    s_evidence --> s_hypotheses
    s_hypotheses --> s_rca
    s_rca --> s_review
    s_review --> s_knowledge_note
```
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
