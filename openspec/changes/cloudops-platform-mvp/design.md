# Design: CloudOps AI engineering platform MVP

## Six layers and where each lives

| Layer | Responsibility | Location |
|---|---|---|
| 1 Native Claude Code | rules, skills, hooks, subagents, Agent Teams, plugins, MCP, permissions, sessions | Claude Code itself; installed into `~/.claude` |
| 2 Governance | routing, evidence, review gate, task ledger, approvals, continuity, policy | `rules/`, `playbooks/`, `hooks/`, `policy/` (from GW-2) |
| 3 Gateway | infrastructure access through one audited, default-deny MCP server | `gateway/` |
| 4 Intelligence | approved patterns, conventions, runbooks with source and limits | format plus synthetic demo patterns in `gateway/../intelligence/`; company content in `~/SectigoSRE/work-git/cloudops-harness/patterns/` (private) |
| 5 Workflows | slash-command entry points | `plugins/groundwork-workflows/` (official plugin layout) |
| 6 Observability | telemetry, audit, inventory, dashboard, install and upgrade | `hooks/groundwork_telemetry.py`, `scripts/groundwork_report.py`, `scripts/groundwork_inventory.py`, `setup.sh` |

No directory migration: existing components stay where they are.

## Decisions

DECISION: The gateway is a stdlib-Python MCP stdio server inside Groundwork.
EVIDENCE: The `mcp` Python SDK is not installed (`python3 -c "import mcp"` gives ModuleNotFoundError). PyYAML 6.0.3 is present. Groundwork code is stdlib Python (`scripts/`, `hooks/`).
WHY: Zero new dependencies on 20 machines, and the same language and test style as the existing code. A Node or SDK server would add an install step.
TRADEOFFS: The server implements only the MCP subset it needs (initialize, tools/list, tools/call), and spec upgrades are manual.
VALIDATION METHOD: Unit tests for registry and authorization; an integration test against a live `kind` cluster; a real Claude Code `claude mcp` call.
UNCERTAINTY: The MCP protocol version is pinned in code and must be checked against the current spec (capability registry task).

DECISION: The registry is JSON (`gateway/registry.json`). Unknown operations are denied, writes are denied unless the registry marks them `approval`, and contexts must match an allow pattern (MVP: `^kind-`).
EVIDENCE: The kubeconfig on this machine holds production GKE contexts (`kubectl config get-contexts`), so environment pinning is required, not optional.
WHY: Deterministic code decides; the model only asks.
TRADEOFFS: Every new operation needs a registry entry.
VALIDATION METHOD: Tests prove a denied call never reaches `kubectl` (subprocess spy) and is audited.

DECISION: Direct `kubectl`, `helm` and `flux` write commands through Bash are denied by a PreToolUse hook when the gateway is installed, with a message that points to the gateway tools. Direct reads are still allowed and are not audited.
WHY: One audited path. This is a supported-environment guard, not a tamper-proof boundary: an engineer can still run `kubectl` in their own terminal. Enterprise enforcement needs IAM, RBAC and credential isolation.

DECISION: Company knowledge never enters the public Groundwork repository (AshminPy/groundwork is PUBLIC per `gh repo view`). Groundwork ships the pattern format and synthetic examples; company patterns go to the private `cloudops-harness` repository.

DECISION: One plugin, `groundwork-workflows`, holds every workflow command. Each command is a thin entry point that routes into the existing playbooks and shared skills (validation, review, documentation), so there is no per-workflow governance.

DECISION: The inventory is generated, not hand-written. `scripts/groundwork_inventory.py` scans the actual files and settings and writes `docs/inventory.json`. The architecture doc tables and the dashboard both read that file, and a test fails when the file is stale.

## Answers (architecture-quality §2)

- Likely to change: the integrations list, the registry operations and the allowed contexts. All three are configuration (`registry.json`), not code.
- New environment, cluster or provider: add a registry entry plus an adapter function in `gateway/adapters/`. The Kubernetes adapter is the pattern to copy.
- Automation: install wires the gateway MCP server and guard hook; the demo cluster comes from one script.
- Dependency down (cluster or Docker unavailable): the gateway returns a clear `unavailable` result, the audit records it, and the workflow reports BLOCKED, never success.
- Observability: `~/.claude/groundwork/telemetry/gateway-audit.jsonl` (decision, operation, context, task, session, timing), shown on the dashboard.
- Testing: unit tests (registry, authorization, redaction) → integration (live kind) → runtime (a real Claude Code session calls the tools).
- Deploy and rollback: `setup.sh` / `uninstall.sh` and `groundwork rollback`, unchanged mechanics.
- Security boundary: the engineer's own kubeconfig. The gateway runs as the engineer and adds deny, pin and audit. It does not create a new credential.
- Scale and cost: local process per engineer, no server and no API cost.

DECISION: One deterministic state engine (`hooks/groundwork_engine.py`) on top of the existing task ledger, with workflow definitions as JSON data (`workflows/*.json`).
EVIDENCE: The ledger already provides locked I/O, history, fingerprint-bound evidence with stale detection, and `completion_problems` (`hooks/groundwork_tasks.py:851-905`). It has only open/complete/cancelled states and no step, dependency or approval model.
WHY: This reuses proven evidence and lock code and adds explicit transitions and a DAG. Temporal, Airflow or an Argo-style engine would add a server and a dependency for a per-engineer local tool, with no requirement that needs one.
TRADEOFFS: Single-machine only; runs are not shared across engineers until a central store exists (future).
VALIDATION METHOD: Transition-table tests, gate tests and interruption tests; a live dev-ops run.
UNCERTAINTY: Approval is a local deterrent, not a guarantee. The approve command is refused inside a Claude Code session (hook deny plus an engine-side environment and process-ancestry check), but a program Claude starts could detach from the process tree, clear its environment and pass every check. Only an OS authentication prompt would make approval human-only; that is an open owner decision.
