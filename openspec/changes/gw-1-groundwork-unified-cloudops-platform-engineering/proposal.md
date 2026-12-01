# GW-1: Unified CloudOps platform engineering

## Why

CloudOps engineers lose time to five recurring problems: Claude drifts off the objective, progress is invisible,
complex work is not split into independent workstreams, company conventions are re-taught by pointing Claude at other
repositories, and platform access (MCP, CLIs, credentials) is hard to set up and over-privileged. Groundwork already
has a ledger, a deterministic workflow engine, fingerprint-bound review, a central policy, an integration catalog, a
pattern schema, a gateway, a workflows plugin and a dashboard. This change extends those components into one system.
It is not a rewrite and adds no second engine, task database, catalog, agent registry or dashboard.

## What changes

Eight workstreams, each extending the component that already owns the responsibility (see `design.md` §2):

- **A. Orchestration** — the engine accepts a validated, project-specific task graph (a *plan*) generated from an
  objective, resolves one project ledger from any worktree, records per-step execution facts (role, worktree, branch,
  base SHA, native session id), dispatches independent steps to native background sessions and reconciles against
  `claude agents --json`.
- **B. Governance** — review evidence is tracked per required reviewer role against the revision it names; missing or
  contradictory review evidence fails closed; gateway Secret reads are denied by default; the credential deny rule
  follows `CLAUDE_CONFIG_DIR`.
- **C. Integrations** — the existing catalog gains structured auth, scope, target-restriction and trust metadata,
  lifecycle subcommands, and bounded read-only probes, starting with GitHub, GCP, GKE and AWS.
- **D. Engineering intelligence** — the pattern schema grows into four artifact kinds (standard, pattern, playbook,
  validator) with approval state and machine-matchable applicability; a resolver pins the knowledge revision a task
  uses; validators are executable; a discovery workflow runs on the engine against a private knowledge repository.
- **E. ECC/OpenSpec independence** — a small set of Groundwork-owned native agent definitions replaces the `ecc:*`
  owners; a Groundwork task spec sits behind the existing `read_plan` abstraction so OpenSpec becomes optional.
- **F. Collaboration** — Agent Teams (execute), Solution Design (design) and a War Room (discuss) share the same agent
  definitions and hand off through the engine; the War Room reuses `AshminPy/local-ai-team-room`'s design.
- **G. Workflows** — existing entry points use the shared resolver, engine, catalog and controls.
- **H. Dashboard** — the existing report shows plans, sessions, worktrees, review roles, scope deviations,
  integrations and knowledge status from persisted records only.

## Out of scope

On-premises infrastructure. Production deployment. Merging to protected branches or publishing a release without the
owner's authorization. Any change to `~/.claude` or to the working copy the installed plugin is loaded from.

## Impact

Code: `hooks/groundwork_engine.py`, `hooks/groundwork_tasks.py`, `hooks/require_material_review.py`, `gateway/`,
`scripts/groundwork_integrations.py`, `scripts/groundwork_patterns.py`, `scripts/groundwork_report.py`,
`scripts/groundwork_policy.py`, `workflows/`, `plugins/groundwork-workflows/`, `intelligence/`, new `agents/`.
Backward compatibility: existing workflow definitions, ledgers, OpenSpec changes and task history stay valid.
