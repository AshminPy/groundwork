# State engine

The state engine runs a task as a graph of steps with explicit states. Claude does the work of a step; the engine
decides what may happen next and refuses every other move. Source: [`hooks/groundwork_engine.py`](../hooks/groundwork_engine.py)
(CLI: `groundwork workflow ...`, or `python3 hooks/groundwork_engine.py ...`). Tests: `tests/test_engine.py`.
Change record: [`openspec/changes/gw-1-groundwork-unified-cloudops-platform-engineering/`](../openspec/changes/gw-1-groundwork-unified-cloudops-platform-engineering/) (design.md §3, D1-D10).

Contents: [Status](#status) · [Why](#why) · [Task graphs](#task-graphs) · [States and transitions](#states-and-transitions) · [Scheduling](#scheduling) · [Claims and leases](#claims-and-leases) · [Execution record](#execution-record) · [Retries and interruption](#retries-and-interruption) · [Evidence gates](#evidence-gates) · [Human approvals](#human-approvals) · [Transition log](#transition-log) · [Storage](#storage-and-lifecycle) · [Project identity](#project-identity) · [Progress tracker](#progress-tracker) · [Command reference](#command-reference) · [Examples](#examples) · [Troubleshooting](#troubleshooting) · [Security and limits](#security-and-limits)

## Status

| Capability | Status | Evidence |
|---|---|---|
| Run and step states, one transition table, illegal moves refused and logged | IMPLEMENTED+VERIFIED | `tests/test_engine.py` |
| Scheduling, atomic claims, leases, retries, `resume`, replayed `submit` is a no-op | IMPLEMENTED+VERIFIED | `tests/test_engine.py` |
| Evidence gates (verification, command, review per role, approval, knowledge note) and stale invalidation | IMPLEMENTED+VERIFIED | `tests/test_engine.py`, `tests/test_review_independence.py` |
| Project plans (`kind: plan`): objective, scope, per-step role/mode/risk/files, ownership and scope validation | IMPLEMENTED+VERIFIED (GW-1 A.2) | `tests/test_engine.py` |
| Step execution record (`claim --role --mode --worktree --branch --base-sha --native-session`) | IMPLEMENTED+VERIFIED (A.3) | `tests/test_engine.py` |
| Project identity across linked worktrees, per-role review evidence | IMPLEMENTED+VERIFIED (A.1, B.1) | `tests/test_task_lifecycle.py`, `tests/test_review_independence.py` |
| Progress tracker CLI (`groundwork progress show/line/html/serve`), status-line segment | IMPLEMENTED+VERIFIED (H.0) | `tests/test_engine.py` |
| Progress pane (Claude Code mod) | IMPLEMENTED+VERIFIED: drawn in the terminal and in the desktop app's side panel for a session started on this computer (seen by the owner); not drawn in a Remote Control view | `plugins/groundwork-progress-pane/tests/pane.test.tsx` |
| Execution-mode routing defaults (A.4), `workflow dispatch` (A.5), `workflow reconcile` (A.6), plan-driven scope warnings (A.7), `run-workflow` skill update (A.8) | PLANNED, not built | `openspec/changes/gw-1-.../tasks.md` |
| Review of the integrated tree (B.2) | PLANNED | same |

Today `mode` is recorded and validated (`main`, `subagent`, `background`, `team`) but nothing launches a background session
for you: a person or Claude starts the session, then claims the step in it.

## Why

| Problem | What the engine does |
|---|---|
| "Done" claimed without proof | validate, review and approval steps complete only on evidence for the current code fingerprint |
| Work lost when a session ends | runs are files in the ledger; leases expire into `INTERRUPTED`; `resume` makes the step `READY` again |
| Two agents on one step | `claim` is atomic and records owner (agent plus session id) |
| A later reviewer hiding an earlier finding | review evidence is kept per role |
| Parallel steps editing the same files | plan validation rejects overlapping `files` for steps that can run at the same time |
| No record of who did what | append-only transition log with an `op_id` per entry |

## Task graphs

Two kinds of graph use the same engine and the same validator (design.md D1).

| | Workflow definition | Project plan (`kind: plan`) |
|---|---|---|
| Source | `workflows/<name>.json`, shipped | a file you or Claude write for one objective |
| Listed by | `workflow list` | not listed; validated with `workflow plan validate FILE` |
| Started with | `workflow start NAME --task KEY` | `workflow start --plan FILE --task KEY` |
| Copy kept | snapshot inside the run | snapshot inside the run, and `<ledger>/plans/<name>-<digest>.json` |
| Extra fields | none | `objective`, `scope`, `base_commit`, `groups`; per step `role`, `mode`, `risk`, `files`, `deliverables`, `repo` |

Shipped definitions: `agent-team`, `aws-readonly`, `dev-ops`, `solution-design`, `sre-agent` (`groundwork workflow list`).
The schema is [`workflows/schema.json`](../workflows/schema.json); `groundwork workflow validate` checks every shipped definition.

### Step fields

| Field | Meaning |
|---|---|
| `id` | `^[a-z][a-z0-9-]{0,40}$`, unique |
| `kind` | `work`, `validate`, `review` or `approval` |
| `title`, `owner` | what and who (an agent definition name, or `owner` for approvals) |
| `needs` | ids that must be `COMPLETED` first |
| `acceptance` | criteria, at least one (below) |
| `retry` | `{max: 0-10, idempotent: true/false}` |
| `timeout_s` | 60-86400; the lease length of a claim |
| plan only | `role`, `mode` (`main`, `subagent`, `background`, `team`), `risk` (`low`, `medium`, `high`), `files` (globs the step may change), `deliverables`, `repo` |

### Acceptance criteria

| Type | Allowed on | Met when |
|---|---|---|
| `submission` | any non-approval step | `submit` carried a summary |
| `openspec_tasks` | any | every checkbox in the task's `tasks.md` is ticked |
| `verification` | `validate` (or `work`) | every command in the plan's `## Verification` passed on the current code |
| `command` (`run`) | `validate` | that one exact, simple command passed on the current code (it must also be listed in `## Verification`) |
| `review` | `review` only | review evidence clears the current code for every required role ([per-role review](#evidence-gates)) |
| `approval` | `approval` only | a person approved for the current code |
| `knowledge_note` | `work` | an absolute-path `.md` in `evidence`, inside a configured note folder, mentioning the task key and run id, written during the run |

Rules the schema cannot state, enforced by `validate_definition`:

- ids unique; every `needs` id exists; no step needs itself; no cycle;
- a `validate` step has `verification` or `command`; `review`/`approval` criteria only on their own kind;
- `command` criteria are one exact command without placeholders;
- every workflow ends with exactly one knowledge-note step that comes after every other step.

Additional rules for a plan (`plan_problems`):

- `objective` and `scope` (`paths` required; `repos`, `out_of_scope` optional);
- `background` and `team` steps must declare `files`;
- every step file lies inside `scope.paths`;
- two steps that can run concurrently (neither is an ancestor of the other) must not own overlapping `files`;
- `groups` maps one letter to a workstream name (`a1-x` belongs to group `a`), shown by the progress tracker.

## States and transitions

Steps and runs share one state set: `PENDING`, `READY`, `RUNNING`, `VALIDATING`, `REVIEWING`, `AWAITING_APPROVAL`,
`COMPLETED`, `FAILED`, `BLOCKED`, `INTERRUPTED`, `CANCELLED`. A claim enters the working state of the step's kind
(`work` is `RUNNING`, `validate` is `VALIDATING`, `review` is `REVIEWING`). `AWAITING_APPROVAL` exists for approval steps only.
`COMPLETED` can move back only for gate steps (stale invalidation). A run's state is derived from its steps.

Generated with `groundwork workflow diagram sre-agent` (the transition table is the same for every definition):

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

`groundwork workflow diagram <definition|run id>` also prints the dependency graph; for a run, steps are coloured by state.
A refused transition is not an error exit: it is written to the transition log with `refused: true` and counted in the run's `refusals`.

## Scheduling

- A step is `READY` when every `needs` step is `COMPLETED` (an approval step becomes `AWAITING_APPROVAL` instead).
- `workflow next [RUN]` lists every `READY` step and every step awaiting approval, across active runs. Independent steps are `READY` together, so they can be claimed in parallel.
- A `FAILED`, `CANCELLED` or `BLOCKED` need moves its dependents to `BLOCKED`.
- If a needed step stops being `COMPLETED` (stale gate), its `READY` dependents go back to `PENDING`.
- Every command refreshes the run first (expired leases, stale gates, dependencies, derived run state).
- Starting a workflow for a task that already has an active run of it returns that run instead of a second one.

## Claims and leases

`workflow claim RUN [STEP]` moves a `READY` step into its working state, atomically under the ledger lock. Without `STEP` it claims the first `READY` step.

- The claim records `agent` and `session_id`; both must match on `submit` and `fail`. Two sessions using the same agent name are different owners.
- The lease is `timeout_s` seconds. Claiming a step you already hold renews the lease.
- Approval steps cannot be claimed.
- Identity: `--agent` / `$GROUNDWORK_AGENT` (default `claude:<session>` inside Claude Code, else the user name) and `--session` / `$GROUNDWORK_SESSION_ID` / `$CLAUDE_CODE_SESSION_ID`.

## Execution record

`claim` accepts where and as whom the step runs. Unset `role` and `mode` default from the plan step. Stored on the step as `execution`:

| Flag | Stored as | Validation |
|---|---|---|
| `--role` | `role` | none |
| `--mode` | `mode` | `main`, `subagent`, `background`, `team` |
| `--worktree` | `worktree` | absolute path |
| `--branch` | `branch` | none |
| `--base-sha` | `base_sha` | 7-40 hex characters |
| `--native-session` | `native_session` | none (Claude Code short id or session UUID) |

`op_id` is recorded per transition in the [log](#transition-log). A session reporting itself finished moves nothing: only `submit` with met acceptance completes a step.

## Retries and interruption

| Event | Result |
|---|---|
| `fail` on a claimed step, `idempotent: true`, attempts <= `max` | back to `READY`, attempt counted |
| `fail`, retry limit reached or not idempotent | `FAILED`; dependents `BLOCKED` |
| Lease expires while claimed | `INTERRUPTED` (noticed on the next command) |
| `resume RUN` | `INTERRUPTED` to `READY` within the retry policy; over the limit to `FAILED`; a non-idempotent step stays `INTERRUPTED` and says why |
| `resume RUN --force` | first declares every working step's session gone, then resumes (check the step's effect first) |
| `submit` replayed with the same content | no-op |
| `cancel RUN` | every non-terminal step and the run become `CANCELLED` |

## Evidence gates

Gate steps (`validate`, `review`, `approval`) complete only when their criteria hold for the **current code fingerprint** (`groundwork task fingerprint`).

- If the code changes after a gate step completed, the next refresh moves it back (`stale: ...`) and its dependents wait again.
- **Review per role.** Each review record keeps `reviewer`, `role`, `claimed_fp` (the `Reviewed:` value), `verdict`, `must_fix`. Roles are `code` and `security`; a task needs `code`, plus `security` when its risk categories include security. The role comes from a `Role:` line in the `REVIEW RESULT` block, else `security` when the reviewer name contains "secur", else `code`. For every required role the latest review on the current fingerprint must say `approve` with `Must-fix: 0`. A later `code` approval does not clear an earlier `security` finding. A contradictory block (`changes-required` with `Must-fix: 0`) counts as unresolved. The Stop hook and the `gh pr create` check use the same function. See [TASK-LIFECYCLE.md](TASK-LIFECYCLE.md#per-role-review).
- **Run completion.** A run is `COMPLETED` only when every step is `COMPLETED` and the ledger task passes its own completion check; then the task is completed too. If the task cannot complete, the run is `BLOCKED` with the reason.

## Human approvals

An `approval` step waits in `AWAITING_APPROVAL`. Only a person completes it, with `groundwork workflow approve RUN [STEP] [--note TEXT]`, typed in their own terminal. Approval is bound to the fingerprint; a later code change invalidates it.

- Refused when a Claude Code marker is in the environment (`CLAUDECODE`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_PID`), when a Claude Code process is among the ancestors, or when stdin is not a terminal. The refusal is logged.
- The task gate hook also denies the command on Claude's command tools.
- This is a deterrent, not a guarantee: a program Claude starts can detach and open its own pseudo-terminal. A factor Claude cannot supply (an OS authentication prompt) would close it; that is not built.

## Transition log

`<ledger>/runs/<run id>.transitions.jsonl`, append-only, fsynced. Each line:

`ts`, `run_id`, `task_key`, `entity` (`run` or `step`), `step`, `from`, `to`, `session_id`, `agent`, `op` (the command), `op_id` (random 8 bytes, unique per entry), `reason`, `evidence[]`, `fingerprint`, `refused`.

`groundwork workflow log RUN` prints it; refused entries are marked `REFUSED`.

## Storage and lifecycle

```
<CLAUDE_CONFIG_DIR or ~/.claude>/groundwork/tasks/<project key>/
├── <KEY>.json                         task record: plan pointer, evidence, reviews, history
├── repo.json
├── runs/<run id>.json                 run state; embeds the definition snapshot
├── runs/<run id>.transitions.jsonl    transition log
└── plans/<name>-<digest>.json         copy of a started plan
```

- `<project key>` is `<repo name>-<10 hex>`. It lives outside the repository, so a cloned repository cannot ship evidence.
- A different `CLAUDE_CONFIG_DIR` (work and personal) is a different ledger.
- Writes happen under the ledger lock; run files are written atomically. Run ids look like `<definition>-<key>-<UTC time>-<4 hex>`.
- Runs and logs are kept after completion. Uninstall keeps them.
- Runs created under an older per-worktree key are still found (read fallback).

## Project identity

The project key comes from the main worktree: the parent of `git rev-parse --git-common-dir`. Every linked worktree of a repository therefore reads and writes one ledger, and the main worktree's key is unchanged, so existing ledgers keep working. The content fingerprint, plan files and verification runs stay specific to the worktree you are in. Bare repositories and `--separate-git-dir` layouts fall back to the work tree path. Verified by `tests/test_task_lifecycle.py`.

## Progress tracker

A read-only view of the same persisted state (run files, ledger, the task's `tasks.md`). It changes nothing. Source: [`hooks/groundwork_progress.py`](../hooks/groundwork_progress.py).

```mermaid
flowchart LR
    R[runs/*.json] --> P[groundwork_progress.py]
    L[task ledger] --> P
    T[tasks.md] --> P
    P --> S[progress show / line / html / serve]
    P --> SL[status line segment]
    P --> PA[progress pane mod]
```

| View | Command | Notes |
|---|---|---|
| Terminal checklist | `groundwork progress show [--task KEY] [--json] [--light]` | percent and bar, what is running, what needs approval, next steps, decisions ahead, one line per workstream; `--light` skips the fingerprint and evidence checks (used by the pane) |
| One line | `groundwork progress line [--task KEY]` | e.g. `PRJ-7 0/3 ░░░░░░░░ ▸ a1-cache` |
| HTML file | `groundwork progress html [--out FILE]` | self-contained page; default `<config dir>/groundwork/reports/progress.html` |
| Live page | `groundwork progress serve [--port 8765]` | `127.0.0.1` only, refreshes every 3 s |
| Status line | `show_progress` setting (on by default; `groundwork statusline config set show_progress false` turns it off) | segment `GW-1 6/41 ██░░ ▸ next-step` from persisted run files |
| Pane | `plugins/groundwork-progress-pane` | beside the chat, refresh 5 s, `/progress` opens it |

How it reads state:

- Workstream names come from the plan's `groups`, else from the `## A. Title` headings of `tasks.md`.
- Items are the `tasks.md` checkboxes; the plan steps that carry an item are matched by step id prefix (`a1-...` belongs to item `A.1`).
- An item shows its steps' engine state when it has any, else its checkbox. If checkbox and engine disagree the item carries a mismatch flag, so a stale record is visible.
- With no `--task`, the open task of the current repository is used. Not found messages name the ledger path and whether `CLAUDE_CONFIG_DIR` is set.

Pane use (loads only where the mod is enabled):

```
claude --plugin-dir <groundwork>/plugins/groundwork-progress-pane
# or: export CLAUDE_CODE_PLUGIN_DIRS=<groundwork>/plugins/groundwork-progress-pane   (then start a NEW session)
# the pane reads the ledger of another config dir with: export GROUNDWORK_PROGRESS_CONFIG_DIR=~/.claude-work
# before Groundwork is installed, point it at a checkout:   export GROUNDWORK_PROGRESS_SCRIPT=<groundwork>/hooks/groundwork_progress.py
```

The pane runs `groundwork_progress.py show --json --light` with `python3 -I`: the absolute path in
`GROUNDWORK_PROGRESS_SCRIPT` if set, else `<config dir>/hooks/groundwork_progress.py` (installed by `install.sh`). It never
runs a script from the repository that is open, so opening an untrusted repository runs none of its code. The mod itself
is not yet part of the installed Groundwork plugin set (planned, E.4/H.1).

## Command reference

All commands: `groundwork workflow [--json] [--agent A] [--session S] <command>`. Checked against the `--help` output of this repository's engine.

| Command | Purpose |
|---|---|
| `workflow list` | definitions and the runs in this repository |
| `workflow start [NAME] --task KEY [--title T] [--plan FILE]` | start a run for a task (created if new) |
| `workflow plan validate FILE` | validate a project plan without starting it |
| `workflow status [RUN]` | one run, or every run |
| `workflow next [RUN]` | steps that can start now, or await approval |
| `workflow claim RUN [STEP] [--role --mode --worktree --branch --base-sha --native-session]` | claim a `READY` step |
| `workflow submit RUN STEP --summary TEXT [--evidence REF]` | submit; completes only when acceptance is met |
| `workflow fail RUN STEP --reason TEXT` | report failure; retried within the policy |
| `workflow approve RUN [STEP] [--note TEXT]` | a person approves, in their own terminal |
| `workflow resume RUN [--force]` | interrupted steps back to `READY` |
| `workflow cancel RUN [--reason TEXT]` | cancel the run |
| `workflow diagram NAME-or-RUN` | Mermaid state machine and dependency graph |
| `workflow log RUN` | transition log |
| `workflow validate` | every shipped definition against the schema |
| `progress show / line / html / serve` | [progress tracker](#progress-tracker) |

Not built (PLANNED): `workflow dispatch` (A.5), `workflow reconcile` (A.6), `workflow plan load`.

## Examples

Both were run against a scratch repository with its own `CLAUDE_CONFIG_DIR`, so nothing in a real ledger changed.

### 1. A predefined workflow (`sre-agent`)

```bash
export CLAUDE_CONFIG_DIR=$(mktemp -d)           # scratch ledger; omit to use the real one
groundwork workflow start sre-agent --task INC-42 --title "checkout 5xx"
# started sre-agent-inc-42-20261130115737-cfc6
groundwork workflow next
# sre-agent-inc-42-20261130115737-cfc6  scope  work  READY  owner=sre-engineer
R=sre-agent-inc-42-20261130115737-cfc6
groundwork workflow claim  $R scope --role sre-engineer --mode main
groundwork workflow submit $R scope --summary "checkout 5xx, one region, last 2h" --evidence "ticket INC-42"
# scope COMPLETED            (evidence becomes READY)
groundwork workflow claim  $R evidence
groundwork workflow fail   $R evidence --reason "kubectl timeout"
# evidence failed (attempt 1); READY for retry 1 of 2
groundwork workflow log $R | tail -3
# ... step evidence  RUNNING -> READY  ...  retry 1/2 after failure: kubectl timeout
groundwork progress show --task INC-42 --light
#   ████░░░░░░░░░░░░░░░░░░░░  17%  1/6 steps    next: evidence
```

The remaining steps follow the definition: `hypotheses`, `rca`, a `review` step that needs a foreground reviewer's `REVIEW RESULT` with `Must-fix: 0` on the current fingerprint, and the `knowledge-note` step. A refused move is shown by trying one: `groundwork workflow fail $R evidence --reason x` on a `READY` step prints `evidence is READY; only a claimed step can fail`, and the log gets a `REFUSED` line `READY -> FAILED is not allowed for a work step`.

### 2. A project plan

Plan file `plan.json` (two independent steps with disjoint files, then the closing note; `base_commit` is `git rev-parse HEAD`):

```json
{
  "name": "cache-rollout", "kind": "plan", "version": 1, "title": "Add a cache module", "tier": "STANDARD",
  "objective": "Add a cache module with tests and docs.",
  "scope": {"paths": ["src/**", "tests/**", "docs/**"], "out_of_scope": ["infra/**"]},
  "base_commit": "<40 hex>",
  "groups": {"a": "Code", "b": "Docs"},
  "steps": [
    {"id": "a1-cache", "kind": "work", "title": "Implement the cache", "owner": "implementer", "role": "implementer",
     "mode": "main", "risk": "medium", "needs": [], "files": ["src/cache/**", "tests/test_cache.py"],
     "acceptance": [{"type": "submission"}], "retry": {"max": 2, "idempotent": true}, "timeout_s": 3600},
    {"id": "b1-docs", "kind": "work", "title": "Write the docs", "owner": "writer", "role": "writer",
     "mode": "background", "risk": "low", "needs": [], "files": ["docs/cache.md"],
     "acceptance": [{"type": "submission"}], "retry": {"max": 1, "idempotent": true}, "timeout_s": 3600},
    {"id": "knowledge-note", "kind": "work", "title": "Knowledge note", "owner": "main",
     "needs": ["a1-cache", "b1-docs"], "acceptance": [{"type": "knowledge_note"}],
     "retry": {"max": 1, "idempotent": true}, "timeout_s": 3600}
  ]
}
```

```bash
groundwork workflow plan validate plan.json
# plan cache-rollout is valid: 3 steps, order a1-cache -> b1-docs -> knowledge-note
groundwork workflow start --plan plan.json --task PRJ-7 --title "Cache module"
groundwork workflow next            # a1-cache and b1-docs are READY together
groundwork workflow claim cache-rollout-prj-7-... b1-docs --worktree /abs/path/wt-docs \
    --branch feat/cache-docs --base-sha "$(git rev-parse HEAD)" --native-session abc123
groundwork workflow resume cache-rollout-prj-7-... --force      # b1-docs: READY (session declared gone)
```

Validation catches the mistakes a plan is for:

```
plan bad.json is invalid: steps a1-cache and b1-docs can run concurrently but both own src/cache/** ~ src/cache/x.py; add a `needs` edge or split the files
plan bad2.json is invalid: step a1-cache: file tests/test_cache.py is outside the plan scope; step b1-docs: file docs/cache.md is outside the plan scope
```

`groundwork workflow claim RUN STEP --worktree relative/path` is refused with `worktree must be an absolute path`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `no workflow run X in this repository (looked in <path>; CLAUDE_CONFIG_DIR is not set)` | the run lives in another config dir. Set `CLAUDE_CONFIG_DIR` to the one the session used (the message prints the ledger searched). Linked worktrees share one ledger, so a different worktree is not the cause |
| `progress show` says `no open tasks or active runs in <ledger>` | same check; or pass `--task KEY` |
| `X is an approval step: a person runs ...` | run `groundwork workflow approve RUN STEP` in your own terminal |
| `approve runs only in a person's own terminal ...` | the command ran under Claude Code, a pipe, or `script`; use a plain interactive terminal |
| `cannot complete yet: ...` on `submit` | the listed acceptance criteria are unmet on the current code; the step stays claimed |
| A completed gate step went back to `READY`/`PENDING` | the code changed after it completed (`stale: ...` in the log); re-run verification and review |
| Step stays `INTERRUPTED` after `resume` | it is not idempotent; check its effect, then `resume --force` |
| Run is `BLOCKED`, every step `COMPLETED` | the ledger task cannot complete (unchecked tasks, unverified commands, review); the reason is on the run and in the log |
| `no knowledge-note folder configured` | set `knowledge_notes.roots` in `config.json` or `GROUNDWORK_KNOWLEDGE_NOTE_ROOTS` |
| Plan rejected | read the message: cycle, unknown need, overlapping concurrent `files`, file outside `scope.paths` |
| Pane not showing | see [TROUBLESHOOTING.md](TROUBLESHOOTING.md#progress-pane-does-not-show) |

## Security and limits

- Local files and a local CLI. No network, no daemon, standard library only.
- Approval is a local deterrent (above). The engine does not sandbox the work a step does.
- `progress serve` binds `127.0.0.1`, serves read-only data and answers only `Host: 127.0.0.1:<port>` or `localhost:<port>`, so a website cannot read it through DNS rebinding. It has no token: any local process can read it.
- Worker sessions started with `GROUNDWORK_WORKER=1` (War Room roles, future dispatched steps) skip task intake so they do not create stray tasks.
- Hooks inside native background sessions (`claude --bg`) are RUNTIME VALIDATION REQUIRED (design.md D3).
