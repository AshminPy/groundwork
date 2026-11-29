# Tasks: CloudOps AI engineering platform MVP

Authoritative checklist. Status values: VERIFIED, IMPLEMENTED-NOT-VERIFIED, PARTIAL, MISSING, BLOCKED, N/A.
Integration branch: `feat/cloudops-platform` (worktree `~/cybertls/groundwork-platform`). Each workstream works on its own branch and worktree, owns only the files listed, and commits locally. The main session merges into the integration branch. Nothing is pushed without the owner's go-ahead.

## 0. Baseline (2026-11-29)

| Capability | Status | Evidence |
|---|---|---|
| Rules (5), playbooks (10), routing | VERIFIED | `rules/`, `playbooks/`; 21 test files pass on main |
| Hooks (7): push guard, review gate, snapshot, telemetry, task gate, reply check, brief | VERIFIED | `hooks/`; wired in `scripts/merge_settings.py` |
| Task ledger, `groundwork task` CLI | VERIFIED | `hooks/groundwork_tasks.py:1049-1067` |
| Dashboard and telemetry | VERIFIED | `scripts/groundwork_report.py`, `hooks/groundwork_telemetry.py` |
| Compact reply shape | VERIFIED | PR #85 merged, `46e8f55` |
| Central policy (GW-2) | PARTIAL | `~/cybertls/groundwork-v3` uncommitted; 1 MUST FIX (uninstall) |
| Decision records | PARTIAL | branch `claude/decision-records-6172a6` (774b785), no PR |
| Docs match code | PARTIAL | README/ARCHITECTURE counts stale; docs-tidy session running |
| Benchmark / coordination demo | PARTIAL | targets 2.5.0; never run for 2.6.0 |
| Local-only work at risk | BLOCKED (needs push OK) | `release/v3`, `claude/baseline-benchmark` (a82e94e) exist only locally |
| Infrastructure gateway | MISSING | no `gateway/`; no `mcp` SDK installed |
| Workflow plugins | MISSING | no plugin manifest in repo |
| Pattern catalog | PARTIAL (company, private) | `~/SectigoSRE/gcp-deployment-factory-discovery/pattern-catalog.md` (237 lines), not in a machine format |
| SRE investigation | PARTIAL (other runtime) | `work-sre-agent-rca-baseline` is a Gemini app, so only its source-catalog ideas are reused |
| Architecture entry point and inventory | MISSING | no generated inventory |
| Capability registry | MISSING | — |
| Local Kubernetes | PARTIAL | kind 0.31.0, kubectl 1.36.1; Docker daemon was stopped (started 2026-11-29) |

## 1. Governance — workstream GOV (session "Groundwork A", `~/cybertls/groundwork-v3`)
- [ ] 1.1 Finish GW-2 with the smaller design: deny list for managed settings plus `permissions.disableBypassPermissionsMode`, company base plus personal layer, about 15 ask categories. Acceptance: `groundwork policy doctor` runs; tests pass.
- [ ] 1.2 Fix the uninstall MUST FIX (`scripts/unmerge_settings.py:74`): uninstall completes with a missing or invalid policy. Acceptance: new test.
- [ ] 1.3 Independent review, Must-fix 0, local commit. Depends on: none.

## 2. Gateway — workstream GW (branch `feat/gateway`)
Owns: `gateway/**`, `hooks/groundwork_gateway_guard.py`, `tests/test_gateway*.py`.
- [ ] 2.1 `gateway/registry.json`: operations (`k8s.get`, `k8s.describe`, `k8s.logs`, `k8s.events`, `k8s.rollout_status`, read-only; `k8s.rollout_restart`, `k8s.scale`, decision `approval`; anything else denied), allowed contexts (`^kind-`), namespace denylist (`kube-system` writes).
- [ ] 2.2 `gateway/server.py`: MCP stdio server (initialize, tools/list, tools/call). Tools: `k8s_get`, `k8s_describe`, `k8s_logs`, `k8s_events`, `k8s_rollout_status`, `k8s_request_change`. Each validates input (resource kinds allowlist, name regex, no flags injection), pins `--context`, runs `kubectl` with an argv list (no shell) and a timeout, and redacts Secret data and token-like strings.
- [ ] 2.3 Decisions are allow / deny / approval. Approval returns the exact command and never executes. Every call appends to `~/.claude/groundwork/telemetry/gateway-audit.jsonl` (ts, decision, operation, context, namespace, args hash, task key, session id, exit code, duration).
- [ ] 2.4 Guard hook: PreToolUse(Bash) denies direct `kubectl`, `helm` and `flux` write commands and points to the gateway. Read-only `kubectl config get-contexts` stays allowed.
- [ ] 2.5 Tests: denied ops never spawn `kubectl` (spy), context pinning, redaction, audit lines, malformed input. A live test runs against kind when available, else skips with a stated reason.
Acceptance: allow / deny / approval each proven by a test and by a live call in Claude Code.

## 3. Demo infrastructure — workstream DEMO (branch `feat/demo`)
Owns: `demo/**`.
- [ ] 3.1 `demo/k8s/up.sh` creates kind cluster `groundwork-demo` and deploys a sanitized app with a real fault (a bad config key causing CrashLoopBackOff, plus a missing ConfigMap reference). `down.sh` removes it.
- [ ] 3.2 `demo/devops-factory/`: a sanitized sample infra repo (Terraform, local backend, no cloud credentials) and a synthetic ticket `DEMO-101` for "onboard app to GKE".
- [ ] 3.3 `demo/RUNBOOK.md`: a five-minute demo with exact commands and expected output.

## 4. Intelligence — workstream INTEL
Owns: `intelligence/**` in Groundwork (format and synthetic demo patterns), and `~/SectigoSRE/work-git/cloudops-harness/patterns/**` (company, private, never pushed to Groundwork).
- [ ] 4.1 `intelligence/schema/pattern.schema.json`: id, title, source (repo, path or PR), applicability, inputs, validation checks, limitations, owner, version.
- [ ] 4.2 Two synthetic demo patterns (gke-app-onboarding, cloudsql-instance) used by the demo.
- [ ] 4.3 Convert the company pattern catalog into pattern files in `cloudops-harness`, citing sources.
- [ ] 4.4 `scripts/groundwork_patterns.py validate` plus tests.

## 5. Workflows plugin — workstream WF (branch `feat/workflows`)
Owns: `plugins/groundwork-workflows/**`, `.claude-plugin/marketplace.json`.
- [ ] 5.1 Official plugin layout: `.claude-plugin/plugin.json`, `commands/` (`dev-ops.md`, `gke-factory.md`, `sre-agent.md`, `solution-design.md`, `agent-team.md`, `aws-readonly.md`), shared `skills/` (validate-infra, independent-review, write-docs). Reuse ECC agents (`ecc:code-reviewer`, `ecc:security-reviewer`, `ecc:architect`, `ecc:planner`) rather than adding new ones.
- [ ] 5.2 `/dev-ops`: ticket → pattern → plan → Terraform → `terraform fmt -check`, `validate`, `tflint` → independent review → PR body with REVIEW RESULT. Demo runs on `demo/devops-factory`.
- [ ] 5.3 `/sre-agent`: read-only investigation via gateway tools only → evidence table → hypotheses (accepted or rejected with evidence) → RCA report. No remediation; it can only request changes through `k8s_request_change`.
- [ ] 5.4 `/solution-design`, `/agent-team`, `/aws-readonly`: entry points over existing playbooks and Agent Teams; aws-readonly is limited to read-only `aws` CLI verbs.
- [x] 5.5 Install: `setup.sh` registers the marketplace, plugin and gateway MCP server; uninstall removes them.

## 6. Architecture, inventory, dashboard — workstream ARCH (branch `feat/architecture`)
Owns: `scripts/groundwork_inventory.py`, `docs/PLATFORM-ARCHITECTURE.md`, `docs/inventory.json`, `tests/test_inventory.py`, dashboard sections in `scripts/groundwork_report.py`.
- [ ] 6.1 The inventory generator scans hooks, rules, playbooks, skills, commands, agents, plugins, MCP servers, the gateway registry, policies and telemetry files, with source path, installed scope, origin, trigger, inputs and outputs, dependencies, status and evidence. Planned items are marked planned.
- [ ] 6.2 `docs/PLATFORM-ARCHITECTURE.md`: views A–F (Mermaid), a repository tree with layer ownership, inventories rendered from `inventory.json`, sequence diagrams (GKE onboarding, k8s incident, Agent Teams, Solution Design, policy enforcement), security, and install and distribution.
- [ ] 6.3 Dashboard sections: architecture, component registry, workflow catalog, gateway decisions (from the audit log), task progress, evidence, usage, readiness. Data comes from `inventory.json` plus runtime files, and observed vs reported data is labelled.
- [ ] 6.4 A test fails if `inventory.json` is stale against the files.

## 7. Capability registry — workstream CAP (read-only research)
Owns: `docs/capabilities.json`, `docs/CAPABILITIES.md`.
- [ ] 7.1 For `/ship`, `/steward`, Code Mode, MCP spec version, whiteboards, Claude Data, advisor, routines, background agents, dynamic workflows, code review and security review: official doc URL, minimum version, Desktop and CLI support, plan and admin needs, availability on this machine (Claude Code 2.1.316), integration status, security notes, fallback, evidence.

## 8. Integration and acceptance (main session)
- [ ] 8.1 Merge workstreams into `feat/cloudops-platform`; full test suite passes.
- [ ] 8.2 End-to-end: `/dev-ops DEMO-101` produces validated Terraform and a review; `/sre-agent` finds the kind fault; a denied gateway call is audited and never runs.
- [ ] 8.3 Independent review of the integrated branch (Opus), Must-fix 0.
- [ ] 8.4 Regenerate the inventory; the dashboard shows real audit and task data.
- [ ] 8.5 Owner approval, then push and PR.

## Verification
```sh
cd ~/cybertls/groundwork-platform
for t in tests/test_*.py; do python3 "$t" || echo "FAIL $t"; done
python3 scripts/groundwork_inventory.py --check
bash demo/k8s/up.sh && python3 -m gateway.selftest --live
```

## 9. State engine — workstream ENGINE (branch `feat/engine`)
Owns: `hooks/groundwork_engine.py`, `workflows/**` (workflow definitions), `tests/test_engine*.py`, the `workflow` subcommand wiring in `scripts/groundwork_cli.py`, and engine-related additions to `hooks/groundwork_tasks.py` (no behaviour change to existing commands) and `hooks/groundwork_task_gate.py` (the human-approval guard only).
Reuses: the task ledger (`hooks/groundwork_tasks.py`: ledger I/O with lock, `add_history`, `evidence_state` with stale detection, `completion_problems`, `fingerprint`) and OpenSpec `## Verification` commands. The engine is a thin, deterministic layer on top of them, not a second ledger.
- [ ] 9.1 Explicit states and transition table. Run states: PENDING, READY, RUNNING, VALIDATING, REVIEWING, AWAITING_APPROVAL, COMPLETED, FAILED, BLOCKED, INTERRUPTED, CANCELLED. Step states: the same set without AWAITING_APPROVAL for non-gate steps. Any transition not in the table is refused, and the refusal is itself recorded.
- [ ] 9.2 Workflow definitions in `workflows/<name>.json` (validated against `workflows/schema.json`): steps with id, kind (work | validate | review | approval), needs (DAG), owner role, acceptance criteria (command or evidence kind), retry policy (max, idempotent flag), timeout. Definitions for dev-ops, sre-agent, solution-design, agent-team, aws-readonly.
- [ ] 9.3 Persistence: run state at `<ledger>/runs/<run_id>.json` plus append-only `<ledger>/runs/<run_id>.transitions.jsonl` (ts, run_id, task_key, step, from, to, session_id, agent, reason, evidence refs, code fingerprint), written under the existing ledger lock.
- [ ] 9.4 Scheduling: `next` returns every READY step whose needs are COMPLETED (parallel-safe), `claim` is atomic (one agent per step), and a dependency in FAILED or CANCELLED moves dependents to BLOCKED with the reason.
- [ ] 9.5 Gates: a validate step completes only with passing evidence on the current fingerprint; a review step only with a REVIEW RESULT, Must-fix 0, on the current fingerprint (reuse `evidence_state`). An approval step completes only via `groundwork workflow approve`, which the task-gate hook denies when Claude runs it through Bash and the engine refuses inside a Claude Code session. This is a local deterrent, not a guarantee (see design.md UNCERTAINTY). A code change after validation or review moves those steps back to READY (stale invalidation).
- [ ] 9.6 Recovery: a RUNNING step whose session is gone or whose lease expired becomes INTERRUPTED and then READY on `resume`. Retries respect max and idempotency, and replaying the same `submit` is a no-op.
- [ ] 9.7 Completion: a run reaches COMPLETED only when every step is COMPLETED and the task's `completion_problems` is empty. Then it calls the ledger `complete`.
- [ ] 9.8 CLI `groundwork workflow`: list, start <def> --task KEY, status [run], next, claim, submit, fail, approve, resume, cancel, diagram <def|run> (Mermaid stateDiagram of the state machine plus a dependency graph from the actual definition, with live state colours for a run).
- [ ] 9.9 Dashboard contract: the engine exposes `runs_summary(root)` (plain dict) for the ARCH dashboard, and progress is computed only from persisted state.
- [ ] 9.10 Tests: every invalid transition refused, failed validation, stale review after a code change, dependency failure → BLOCKED, interrupted run → resume, retry limit, idempotent submit, approval refused from Claude Bash, COMPLETED refused with unmet gates.
Acceptance: all tests pass; a live `groundwork workflow start dev-ops --task DEMO-101` run cannot reach COMPLETED without validation, review and approval evidence; the diagram renders.

## 10. Next iteration (not started; revisit only after section 8 acceptance passes)
Ideas recorded for the next iteration. No design or implementation in this change.
- Epic mode for `/dev-ops`: one ticket becomes a dependency graph of repository tasks. Each task runs in its own isolated worktree session when its dependencies are met and ends at an open PR. The parent run waits for the human review and the infrastructure confirm before dependent tasks start. End-to-end checks run read-only after each environment, and the run ends with a knowledge-base note. Start with the deployment shape whose patterns are template-ready. Company patterns and workflow definitions stay in the private company repository.
- Live ticket intake from the issue tracker (browser or an authorised connector).
- Discussion mode for `/agent-team` and `/solution-design`: a native Agent Team of personas (architect as lead, security, developer, QA, SRE) that message each other and the user, cite evidence, and end with the architect's plan and DECISION records, recorded as engine steps (discussion, decision, human approval, plan).
- A live progress view of engine runs (the dashboard reads `runs_summary`).
