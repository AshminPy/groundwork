# GW-1 design

## 1. Baseline (recorded 2026-11-30)

- Repository `AshminPy/groundwork`, working copy `groundwork-task`, branch `feat/unified-cloudops-platform`, base
  `062ae72cade7162b3e99fe36e1668c80d257bf51` (= `origin/feat/cloudops-platform`, merge of PR #97). Clean tree.
- Claude Code `2.1.316`; `claude agents --json` returns session JSON (Agent View available on this machine).
- Python `/usr/local/bin/python3`; pytest is not installed, so each `tests/test_*.py` runs standalone (README §tests).
- Baseline suite: see `baseline.md` (per-file pass/fail counts from the unmodified base).
- OpenSpec CLI 1.13.2 present; ECC plugin installed in the trial config.

## 2. Reconciliation against the contract

States: VERIFIED (code + test), IMPL-UNVERIFIED, PARTIAL, MISSING, BLOCKED. Owner = the component that keeps the
responsibility; nothing new is introduced where an owner exists.

| Req | State | Owner | Gap closed by |
|---|---|---|---|
| A1 engine: DAG, claims, leases, retries, gates, recovery | VERIFIED | `hooks/groundwork_engine.py` (`test_engine.py`) | reuse |
| A2 project task graph from an objective | MISSING | engine (definition model) | A.2 plan model |
| A3 deterministic graph validation | PARTIAL: ids, needs, cycles, criteria; no file-ownership check | `validate_definition` | A.2 |
| A4 execution-model routing | MISSING (prose only, `engineering-workflow.md` §6) | engine plan step `mode` | A.4 |
| A5 per-step execution record | PARTIAL: agent, session, lease only | engine step record | A.3 |
| A6 one project ledger across worktrees | MISSING: `repo_key` hashes the worktree path | `groundwork_tasks.repo_key` | A.1 |
| A7 dispatch / monitor / integrate | MISSING (claim, submit, resume exist) | engine + `run-workflow` skill | A.5–A.6 |
| A8 scope control | PARTIAL: outside-plan files, TODOs, notes capped at 30 | `scope_report`, `add_note` | A.7 |
| B1 fail closed on missing review evidence | PARTIAL: verdict/Must-fix contradiction passes | `require_material_review.py`, `evidence_state` | B.1 |
| B2 later reviewer masks earlier MUST FIX | MISSING (confirmed: only `reviews[-1]` decides) | same | B.1 |
| B3 review bound to integrated code | PARTIAL: per-worktree fingerprint; CI uses head SHA | `fingerprint` | B.2 |
| B4 approval only from a real reviewer result | PARTIAL: Agent result required; CI trusts PR body | gate + `review_check.py` | documented residual (B.5) |
| B5 per-role reviewer tracking | MISSING | ledger evidence | B.1 |
| B6 staleness | VERIFIED; review stamped with record-time fp, not claimed fp | `record_review` | B.1 |
| G1 Secret reads denied by default | PARTIAL: allowed with redaction | `gateway/registry.json`, `core.py` | B.3 |
| G2 target verification | PARTIAL: `kind-` name + loopback host only | `gateway/core.py` | B.3 |
| G3 denied ops never spawn | VERIFIED (`test_denied_never_spawn`) | gateway | reuse |
| G4 redaction | VERIFIED (pattern-based limits) | `gateway/redact.py` | reuse |
| G5 Bash guard | IMPL-UNVERIFIED, not registered | `groundwork_gateway_guard.py` | B.4 (register only after workflow tests) |
| G6 credential path under `CLAUDE_CONFIG_DIR` | PARTIAL: deny rule hard-codes `~/.claude` | `groundwork_policy.py` | B.4 |
| G7 read-only test identity | MISSING (kind admin context) | `demo/k8s` | B.3 |
| C catalog metadata, lifecycle, probes | PARTIAL: 13 entries, free-text auth, GitHub probe only, list/show/doctor/refresh | `scripts/groundwork_integrations.py` | C.1–C.4 |
| D artifact kinds, approval, resolver, validators, sync | PARTIAL: patterns only, free-text applicability, LLM selection, no pinning | `intelligence/`, `groundwork_patterns.py` | D.1–D.6 |
| E ECC/OpenSpec dependency | install/verify MANDATORY; runtime optional; `ecc:*` owners in 5 workflows | `install.sh`, `setup.sh`, workflows, plugin | E.1–E.5 |
| F War Room | MISSING (design only, in `local-ai-team-room`) | new runtime, shared agents | F.1–F.4 |
| G workflows entry points | IMPL-UNVERIFIED end to end | plugin commands | G.1–G.2 |
| H dashboard | PARTIAL: runs, tasks, gateway audit; no plans, sessions, worktrees, roles | `groundwork_report.py` | H.1–H.2 |
| cloudops-platform-mvp checklist | 1/40 checked while ~33 are implemented | that change's `tasks.md` | 0.3 reconcile |

Earlier work reused, not revived: `plan/ecc-replacement` (role map, single reviewer agent, guard rebuilds, bench
method); `feat/orchestrator-mvp` (deterministic acceptance, quota BLOCKs instead of retries, no `--bare`, intake hook
fires inside worker sessions — must be suppressed); `local-ai-team-room` (TurnPolicy, chair, budgets, PathGuard,
SQLite history, Agent SDK transport flagged UNKNOWN for subscription auth).

## 3. Shared contracts (owned by the main session)

### 3.1 Plan (project task graph) — extends the workflow definition

A plan is a workflow definition with `"kind": "plan"` and extra, optional fields; predefined definitions are unchanged.

- Top level: `objective` (string), `scope` (`{repos[], paths[], out_of_scope[]}`), `base_commit` (40-hex).
- Step: `role` (agent definition name), `mode` (`main` | `subagent` | `background` | `team`), `risk`
  (`low` | `medium` | `high`), `files` (path globs the step may change), `deliverables` (strings), `repo` (optional).
- Validation adds: duplicate ids, unknown needs, cycles (existing); every non-approval step has ≥ 1 acceptance criterion
  (existing); **two steps that can run concurrently (neither is an ancestor of the other) must not claim overlapping
  `files`**; `mode: background|team` steps must declare `files`; `scope.paths` must cover every step's `files`.
- Plans live in the ledger (`<ledger>/plans/<name>.json`, copied and digested at start); the run snapshots the
  definition as today, so later edits never change a running graph.

### 3.2 Project identity

`project_key` = key of the **main worktree** (parent of `git rev-parse --git-common-dir`). For the main worktree this
equals today's `repo_key`, so existing ledgers keep working. Linked worktrees resolve to the same ledger; the
fingerprint, plan files and verifications stay worktree-specific (computed in the caller's work tree). A task created
under an old per-worktree key is still found (read fallback).

### 3.3 Step execution record

Set by `claim` options and `dispatch`: `role`, `mode`, `worktree`, `branch`, `base_sha`, `native_session`
(`claude agents` short id or session UUID), `op_id` (unique per transition). A session reporting `done` moves nothing:
only `submit` with met acceptance completes a step.

### 3.4 Review evidence

Each review record keeps `reviewer`, `role` (`code` | `security` | other), `claimed_fp` (the `Reviewed:` value),
`verdict`, `must_fix`. A task's required roles come from its risk (security-sensitive → `code` + `security`; else
`code`). The review gate passes only when, for every required role, the latest review of that role on the current
fingerprint has `Must-fix: 0` and `Verdict: approve`. A contradictory block (`changes-required` with `Must-fix: 0`)
counts as unresolved.

## 4. Decisions

DECISION D1 — Plans are workflow definitions with optional fields, executed by the existing engine.
EVIDENCE `groundwork_engine.py:680` `start` snapshots `definition` into the run; `_refresh`, `claim`, `submit`, gates,
recovery and `diagram` operate on any validated definition.
WHY one engine; no second graph model. Alternative (separate plan store + scheduler) duplicates claims/leases/gates.
TRADEOFFS definitions grow optional fields; the schema gets slightly larger.
VALIDATION METHOD `tests/test_engine.py` plan cases: valid plan runs; cycle, duplicate id, missing dep, overlapping
concurrent files all rejected; predefined definitions still validate.
UNCERTAINTY none material.

DECISION D2 — Project identity from the git common directory, keyed to the main worktree.
EVIDENCE `groundwork_tasks.py:92-108`; `git worktree list` shows 14 worktrees of this repository.
WHY unifies ledgers without migrating existing ones (main-worktree key is unchanged).
TRADEOFFS tasks created in a linked worktree before this change keep their old key until closed (read fallback).
VALIDATION METHOD test: task created in the main worktree is visible from a linked worktree and vice versa.
UNCERTAINTY bare repositories / `--separate-git-dir` fall back to today's toplevel key.

DECISION D3 — Native background sessions (`claude --bg`) for independent implementation; reconcile with
`claude agents --json`.
EVIDENCE https://code.claude.com/docs/en/agent-view.md ("`claude agents --json` … the supported interface"; states
working/blocked/done/failed/stopped; `--bg` isolates in `.claude/worktrees/`); runtime `claude agents --json` works on
2.1.316. `-p` cannot combine with `--bg`.
WHY documented and status-queryable; no undocumented state files (`~/.claude/jobs` is "not a stable interface").
TRADEOFFS Agent View is a research preview and can be disabled by managed settings (`disableAgentView`); fallback is
native subagents with `isolation: worktree` (documented to branch from the default branch, not HEAD — the dispatcher
must pass the base SHA explicitly).
VALIDATION METHOD engine `dispatch --dry-run` prints the exact command; reconcile tests use a stub `claude` binary;
one live `--bg` dispatch in a scratch repo.
UNCERTAINTY whether hooks fire inside `--bg` sessions (RUNTIME VALIDATION REQUIRED); intake hook must not create
stray tasks in worker sessions (`GROUNDWORK_WORKER=1` suppresses intake).

DECISION D4 — Per-role review evidence replaces "latest review wins".
EVIDENCE confirmed masking: `require_material_review.py:439`, `groundwork_tasks.py:783` read only `reviews[-1]`.
WHY a later code review must not clear an unresolved security finding.
TRADEOFFS security-sensitive tasks need two reviewer runs.
VALIDATION METHOD tests: security MUST FIX then code approve → blocked; both roles approve → passes; contradictory
block → blocked; stale claimed fp → blocked.
UNCERTAINTY role inference from reviewer name is heuristic; an explicit `Role:` line in REVIEW RESULT is preferred.

DECISION D5 — Gateway denies `secrets` by default; the read-only identity is a dedicated ServiceAccount kubeconfig.
EVIDENCE `gateway/registry.json:23,39-40` allows `secrets` for get/describe; `demo/k8s/manifests.yaml` has no RBAC.
WHY redaction is pattern-based (`redact.py`), so it is not a boundary; platform RBAC is the enforced layer.
VALIDATION METHOD gateway tests for every alias (`secret`, `secrets`, `Secrets`, `secret/x`, `secrets.v1`); live check
against a disposable kind cluster with the read-only kubeconfig (`kubectl auth can-i` evidence).
UNCERTAINTY none.

DECISION D6 — War Room transport: native local Claude sessions via documented CLI interfaces first; Agent SDK only
after verifying subscription-auth compatibility with the owner.
EVIDENCE `local-ai-team-room` research §2 marks SDK + subscription login UNKNOWN; Agent Teams cannot run under `-p`
(agent-teams.md).
WHY the contract forbids assuming SDK auth or adding API keys.
VALIDATION METHOD a two-agent room exchanging real messages through `claude -p --resume <id>` per turn, transcript
persisted and recovered.
UNCERTAINTY GUI transport is owner-decision-gated (see §7).
OUTCOME (2026-11-30) owner chose Claude Code sessions, not the Agent SDK. Implemented as D9.

DECISION D7 — One read-only progress view over persisted state: `hooks/groundwork_progress.py`.
EVIDENCE owner could not see progress; `groundwork workflow status` is raw. Run files embed the plan (titles, objective,
scope); the ledger holds notes and evidence; tasks.md headings name workstreams.
WHY no second progress store: the engine run, ledger and tasks.md stay the only records; views render them
(`show` terminal checklist, `line` status line, `html` file, `serve` 127.0.0.1 page refreshing every 3 s).
TRADEOFFS `serve` is a local HTTP server; workstream names fall back to tasks.md headings when a plan has no `groups`.
VALIDATION METHOD `tests/test_engine.py` progress cases (now/next/approval/decisions ahead, groups, escaping, CLI,
not-found messages naming the ledger and CLAUDE_CONFIG_DIR).
UNCERTAINTY none material.

DECISION D8 — The in-app view is a Claude Code mod pane (`plugins/groundwork-progress-pane`), not a web page.
EVIDENCE owner asked for a right-hand pane in the desktop app and in a terminal multiplexer; mods draw panes on terminal and
desktop surfaces (plugin-authoring skill, Claude Code 2.1.316).
WHY no context switch; it reads the same `show --json --light` output as D7 (~0.2 s per refresh).
TRADEOFFS loads only where the mod is enabled (`--plugin-dir`, `CLAUDE_CODE_PLUGIN_DIRS` or the session's dev mods);
packaging with the Groundwork plugin is open (E.4/H.1).
VALIDATION METHOD `claude plugin test` (terminal and desktop surfaces), `tsc`, `claude plugin validate`; loaded live in
the development session.
UNCERTAINTY desktop rendering seen only through the test surface, not observed by the owner yet.

DECISION D9 — War Room: local group chat over real `claude -p` sessions (`warroom/server.py`).
EVIDENCE D6 outcome; `claude --help` (2.1.316): `--session-id`, `--resume`, `--permission-mode plan|dontAsk`,
`--allowedTools`, `--append-system-prompt`; legal-and-compliance page permits the unmodified CLI under the user's own
subscription login.
WHY each role is its own session that keeps context; turns run one after another so roles answer each other; roles and
models are configuration (`warroom/roles.json`). Brainstorm roles are plan mode; QA is `dontAsk` with an allow-list.
Finalize asks the lead for a DECISION record saved as `decision.md` in the room folder in the ledger.
TRADEOFFS sequential turns are slower; loopback-only server with page token + Origin + Host checks protects against
other sites and devices, not against local processes; the first reply in a room may still carry reply-format
headings injected by Groundwork hooks (metadata line is stripped).
VALIDATION METHOD `tests/test_warroom.py` with a stub `claude`; live room `smoke-2` (Developer and Security, 4 turns).
UNCERTAINTY War Room decisions do not yet feed Solution Design or a plan (F.4).

DECISION D10 — Company knowledge repository layout and approval model (`scripts/groundwork_knowledge.py`).
EVIDENCE contract D; owner's layout (standards/patterns/playbooks/validators/registry/CHANGELOG); existing pattern
schema kept compatible.
WHY four kinds share one envelope (approval, applicability, commit-pinned evidence, limitations); approved artifacts may
only use approved ones; validators are declarative YAML (require/forbid regex, require key), never code executed from
the repository, so approvers review readable rules.
TRADEOFFS declarative checks cover less than scripts; the owner's sketch had `.py` validators.
VALIDATION METHOD `tests/test_knowledge.py`; the template validates; owner repository initialised and validated.
UNCERTAINTY resolver (D.2) and validator execution (D.3) not built yet.

## 5. Architecture-quality answers

- Likely to change: agent roles, integrations, knowledge artifacts, target environments → all configuration (agent
  `.md` files, catalog entries, knowledge repo, policy), not code.
- New environment/provider/tenant: a catalog entry + a knowledge applicability value; no engine change.
- Automated: graph validation, dispatch command construction, session reconciliation, knowledge sync candidates.
- Dependency down: `claude agents` unavailable → steps stay READY with mode `subagent` fallback and the report says so;
  integration probe fails → UNVERIFIED, never CONNECTED; knowledge repo missing → resolver reports "no approved
  knowledge" and the task proceeds without inventing conventions.
- Observability: engine transition log (append-only), `groundwork workflow status/diagram`, dashboard panels.
- Tests: standalone `tests/test_*.py` (deterministic, stub `claude`/`kubectl`), then live scratch-repo and kind runs.
- Deploy/rollback: `setup.sh` install/upgrade with its backup; `./setup.sh --rollback`; git revert per commit.
- Security boundary: native permissions + Groundwork policy/hooks (local, bypassable) + platform IAM/RBAC (enforced).
  Worktrees isolate code, not credentials.
- Scale/cost: bounded concurrency (default 2 background sessions); every dispatch consumes subscription quota.

Intake checklist (sizing, network placement, state location, exposure, deployment method): not applicable — this
change deploys no cloud infrastructure; the only runtime targets are local processes and a disposable kind cluster.

## 6. Execution model

Main session: shared contracts (§3), engine/ledger/review core, integration, final validation. At most one
implementation agent runs at a time (owner rule), in its own worktree, on files no other open task owns. Read-only
research runs in Sonnet subagents; independent reviews in Opus subagents.

## 7. Owner decisions and external dependencies

- War Room GUI transport via Agent SDK with subscription login — needs owner confirmation of the terms position.
- Company knowledge repository: decided 2026-11-30 — a private local folder outside this repository
  (moves to a hosted Git repository later), with one named approver. Still open: real company repositories for the
  frozen acceptance run.
- Comparative benchmark spends subscription quota (paid runs need the owner's budget approval).
- Enterprise managed settings (Agent View, Agent Teams, MCP allow-lists) and restricted delegated identities are
  administrator dependencies.

## Verification

- `python3 tests/test_engine.py`
- `python3 tests/test_task_lifecycle.py`
- `python3 tests/test_review_independence.py`
- `python3 tests/test_hooks.py`
- `python3 tests/test_gateway.py`
- `python3 tests/test_policy.py`
- `python3 tests/test_scope_control.py`
- `python3 tests/test_workflows_plugin.py`
- `python3 tests/test_inventory.py`
- `openspec validate gw-1-groundwork-unified-cloudops-platform-engineering --strict`
