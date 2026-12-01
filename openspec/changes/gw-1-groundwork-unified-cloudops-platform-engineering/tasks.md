## Conventions

Each task: `ID description (needs: …; files: …)`. Tasks with no shared `files` and no `needs` path between them may run
concurrently. The main session owns `hooks/groundwork_engine.py`, `hooks/groundwork_tasks.py` and
`hooks/require_material_review.py` (shared contracts, design.md §3). The same graph is loaded into the engine as the
plan `gw1-project` (task 0.4); this list is the human-readable view of that plan.

## 0. Baseline and plan
- [x] 0.1 Record baseline commit, Claude Code version and per-file test results (`baseline.md`)
- [x] 0.2 Reconcile every contract requirement to an owner and a state (design.md §2)
- [x] 0.3 Reconcile `cloudops-platform-mvp/tasks.md` checkboxes against merged PRs #86–#97 (files: openspec/changes/cloudops-platform-mvp/tasks.md)
- [x] 0.4 Load this graph into the engine as plan `gw1-project` and drive remaining work through it (needs: A.2)

## A. Orchestration (main session)
- [x] A.1 Project identity from the git common directory; linked worktrees share the main worktree's ledger; read fallback for old keys (files: hooks/groundwork_tasks.py, tests/test_task_lifecycle.py)
- [x] A.2 Plan model: `kind: plan`, objective, scope, base_commit, per-step role/mode/risk/files/deliverables; concurrent file-ownership and scope-coverage validation; `workflow plan validate|load` and `workflow start --plan` (needs: A.1; files: hooks/groundwork_engine.py, workflows/schema.json, tests/test_engine.py)
- [x] A.3 Step execution record: claim `--worktree --branch --base-sha --native-session --role`; unique `op_id` per transition (needs: A.2; files: hooks/groundwork_engine.py, tests/test_engine.py)
- [ ] A.4 Execution-mode routing: plan `mode` validated; simple plans default to `main` (needs: A.2)
- [ ] A.5 `workflow dispatch`: builds the documented `claude --bg --name <run>-<step> --agent <role>` command for a READY background step, records it, `--dry-run` prints only; `GROUNDWORK_WORKER=1` suppresses intake in workers (needs: A.3; files: hooks/groundwork_engine.py, hooks/groundwork_task_gate.py)
- [ ] A.6 `workflow reconcile`: reads `claude agents --json --all`, records native state per step; `done` never completes a step; `failed/stopped` → INTERRUPTED; dirty worktrees reported, never discarded (needs: A.5)
- [ ] A.7 Scope: plan `scope` drives outside-scope file warnings for plans; deferred findings stored without the 30-entry silent drop (needs: A.2; files: hooks/groundwork_tasks.py, tests/test_scope_control.py)
- [ ] A.8 `run-workflow` skill documents plan → validate → dispatch → reconcile → submit (needs: A.6; files: plugins/groundwork-workflows/skills/run-workflow/SKILL.md)

## B. Governance and security
- [x] B.1 Per-role review evidence: record `role`, `claimed_fp`, `verdict`; gate passes only when every required role's latest review on the current fingerprint approves with Must-fix 0; contradictory blocks fail (files: hooks/groundwork_tasks.py, hooks/require_material_review.py, tests/test_review_independence.py)
- [ ] B.2 Review of integrated code: completion re-checks review against the fingerprint of the integrated tree (needs: B.1, A.6)
- [x] B.3 Gateway: deny `secrets` (all aliases) by default; test every alias; read-only ServiceAccount kubeconfig for the demo cluster; host + CA check test (files: gateway/, demo/k8s/, tests/test_gateway.py)
- [ ] B.4 Credential deny rule derived from `CLAUDE_CONFIG_DIR`; Bash gateway guard registered only after legitimate-workflow tests pass (files: scripts/groundwork_policy.py, policy/, tests/test_policy.py)
- [ ] B.5 docs/PERMISSIONS.md: deterministic local controls vs advisory vs platform-enforced; residual risks (CI trusts PR body; worktrees ≠ credential isolation) (needs: B.1, B.3, B.4)

## C. Integrations
- [ ] C.1 Structured entry metadata: auth mechanisms, config scopes, capabilities, target restrictions, trust enum (files: scripts/groundwork_integrations.py, tests/test_groundwork_integrations.py)
- [ ] C.2 Read-only probes and principal discovery for GitHub (`gh api user`), GCP (`gcloud auth list`, `gcloud config get project`), GKE (`kubectl auth whoami`), AWS (`aws sts get-caller-identity`), bounded by timeout (needs: C.1)
- [ ] C.3 Lifecycle subcommands configure/enable/disable/remove (non-secret config only) and `auth` that prints the supported interactive login command (needs: C.1; files: scripts/groundwork_integrations.py, scripts/groundwork_cli.py)
- [ ] C.4 Entries for Git, GKE, Flux, Cloudflare, Elastic, MS Teams; official auth model cited per entry (needs: C.1)

## D. Engineering intelligence
- [x] D.1 Schema: artifact kinds standard/pattern/playbook/validator, `approval` (candidate/approved/deprecated), structured applicability (platform, resource, environment), evidence refs with commit SHA; repository layout template, `groundwork_knowledge.py init|validate|index|list` (files: intelligence/schema/, intelligence/template/, scripts/groundwork_knowledge.py, tests/test_knowledge.py)
- [ ] D.2 Resolver: `groundwork patterns resolve --platform --resource --env` returns approved artifacts with ids, versions and the knowledge repo revision; records them on the task (needs: D.1, A.2)
- [ ] D.3 Executable validators (regex / JSON-path checks over files) with a deliberately noncompliant synthetic fixture that fails (needs: D.1)
- [ ] D.4 Repository inventory + discovery workflow definition on the engine (needs: D.1, A.2)
- [ ] D.5 Incremental sync: `git diff <last>..HEAD -- <paths>` per inventoried repo → deduplicated candidates; approved artifacts never rewritten (needs: D.4)
- [ ] D.6 Private knowledge repo bootstrap from existing GCP/GKE audits (owner decision: location, approvers) (needs: D.1)

## E. ECC/OpenSpec independence
- [ ] E.1 Groundwork agent definitions: planner, architect, repo-explorer, implementer, code-reviewer, security-reviewer, sre, qa (files: agents/, THIRD_PARTY_NOTICES.md)
- [ ] E.2 Replace `ecc:*` owners in workflows, plugin skills and tests (needs: E.1; files: workflows/*.json, plugins/groundwork-workflows/, tests/test_workflows_plugin.py)
- [ ] E.3 Groundwork task spec behind `read_plan` (spec.md with requirements, criteria, tasks, verification) alongside OpenSpec (needs: A.2)
- [ ] E.4 install/setup: ECC and OpenSpec optional; `--verify` reports them as optional (needs: E.2, E.3; files: install.sh, setup.sh, tests/test_setup.py)
- [ ] E.5 Clean isolated install without ECC/OpenSpec runs plan, implement, recover, validate and review (needs: E.4)

## F. Collaboration
- [ ] F.1 Agent Teams workflow consumes a plan and uses shared agent definitions (needs: E.1, A.6)
- [ ] F.2 Solution Design emits a plan the engine accepts (needs: A.2)
- [ ] F.3 War Room: local group chat over real `claude -p` sessions (one per role, --session-id/--resume, plan mode or allow-listed read-only tools), persisted recoverable room in the ledger, Finalize → DECISION record (status: built and tested, waiting on owner review and approval of f3-transport-decision; owner chose Claude Code sessions over the Agent SDK; files: warroom/server.py, warroom/index.html, warroom/roles.json, tests/test_warroom.py)
- [ ] F.4 War Room decisions → Solution Design input → plan (needs: F.2, F.3)

## G. Workflows
- [ ] G.1 Workflow commands call the resolver and record pinned knowledge (needs: D.2, E.2)
- [ ] G.2 Capability registry updated: Agent View, `--bg`, Agent Teams, Code Mode, advisor, /ship, /steward with version and fallback (files: docs/capabilities.json, docs/CAPABILITIES.md)

## H. Dashboard and inventory
- [x] H.0 Progress tracker: `groundwork progress show|line|html|serve` from persisted run, ledger and tasks.md state; status line segment; not-found messages name the ledger and config directory (files: hooks/groundwork_progress.py, hooks/groundwork_engine.py, scripts/groundwork_cli.py, scripts/groundwork_statusline.py, workflows/schema.json, tests/test_engine.py)
- [ ] H.1 Report: plans, per-step role/session/worktree/branch, review roles, scope deviations, integrations, knowledge status (needs: A.6, B.1, C.1, D.2; files: scripts/groundwork_report.py, tests/test_report.py)
- [ ] H.2 Inventory regenerated; `groundwork_inventory.py --check` clean (needs: all code tasks)
- [x] H.3 Documentation synchronized with the implementation (docs/STATE-ENGINE.md, docs/WAR-ROOM.md, README, architecture, lifecycle, coordination, permissions, troubleshooting, upgrade/rollback, demo runbook, changelog, knowledge README); drift checks in `groundwork_inventory.py --check` (files: docs/**, README.md, CHANGELOG.md, demo/RUNBOOK.md, intelligence/README.md, scripts/groundwork_inventory.py, tests/test_inventory.py)

## Z. Integration and acceptance
- [ ] Z.1 Full regression suite and `openspec validate --strict` on the integrated revision
- [ ] Z.2 Independent review (code + security roles) of the integrated revision
- [ ] Z.3 Frozen-revision acceptance on an authorized GCP/GKE/Terraform repository group (owner authorization)
- [ ] Z.4 Comparative benchmark plain Claude Code vs Groundwork (owner budget approval)
- [ ] Z.5 Release-readiness report
