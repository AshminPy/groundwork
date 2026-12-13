# Groundwork

Groundwork is a plugin and set of hooks for [Claude Code](https://code.claude.com/docs/en/setup). It makes Claude plan before it changes things, ask before risky actions, prove the result with checks and an independent review, and report honestly what was not verified.

**Version `3.0.0-rc.3`** is a release candidate for a controlled pilot, not a stable release. It is for engineers who use Claude Code on real repositories and want enforced planning, review and evidence.

**On this page:** [Components](#components) · [What installing changes](#what-installing-changes) · [How a task flows](#how-a-task-flows) · [Enforced vs advisory](#enforced-vs-advisory) · [Not in this version](#not-in-this-version) · [Requirements and install](#requirements-and-install) · [Everyday commands](#everyday-commands) · [Docs map](#docs-map)

## Components

| Component | What it is | Details |
|---|---|---|
| Task-intake hook | `groundwork_task_gate.py` on `UserPromptSubmit`: records or finds the task for each prompt | [Task intake](docs/USER-GUIDE.md#4-task-intake-and-ledger) |
| Approval and permission hooks | `groundwork_task_gate.py` on `PreToolUse`, `PermissionRequest`, `PermissionDenied`: blocks edits until the plan is approved, returns ask or deny for permission policy (destructive commands, settings and hook edits), records permission prompts and denials | [Plan approval](docs/USER-GUIDE.md#6-plan-approval), [Permissions](docs/PERMISSIONS.md) |
| Push guard | `block_protected_push.py` on `PreToolUse` (Bash): blocks pushes to protected branches and force-pushes | [Push guard](docs/USER-GUIDE.md#9-protected-branch-push-guard) |
| Evidence and review capture | `groundwork_task_gate.py` on `PostToolUse`, `PostToolUseFailure`, `SubagentStart`, `SubagentStop`, `TaskCompleted`: records check results, binds and captures the reviewer | [Checks and evidence](docs/USER-GUIDE.md#11-checks-and-evidence), [Independent review](docs/USER-GUIDE.md#12-independent-review) |
| Review gate | `require_material_review.py` on `Stop`: objects when a task looks finished without evidence | [Independent review](docs/USER-GUIDE.md#12-independent-review) |
| Session hooks | `groundwork_session_snapshot.py` and `groundwork_health.py` on `SessionStart`; `groundwork_brief.py` on `SessionStart`, `PreCompact` and `Stop`: repository facts, hook-health warning, task brief | [Continuity](docs/USER-GUIDE.md#19-continuity-between-sessions) |
| Telemetry hook | `groundwork_telemetry.py` on `PostToolUse`, `PostToolUseFailure` and `Stop`: local usage records | [Telemetry](docs/USER-GUIDE.md#22-usage-telemetry-and-dashboard) |
| Task CLI | `groundwork task …`: list, show, status, step, check, complete, block and more | [Task commands](docs/TASK-LIFECYCLE.md#commands) |
| Skills | `clarify`, `debug`, `plan`, `reason`, `status`, `validate`, loaded on demand | [On-demand skills](docs/USER-GUIDE.md#3-on-demand-skills) |
| Reviewer agent | `groundwork:reviewer`, a read-only reviewer for material changes | [Independent review](docs/USER-GUIDE.md#12-independent-review) |
| OpenSpec | A separate tool that holds the plan as files in `openspec/changes/` | [OpenSpec plans](docs/USER-GUIDE.md#5-openspec-plans) |
| Status line and tracker | A Claude Code status line (set only if you have none) and the `/gw-status` task pane | [Beyond Core](docs/USER-GUIDE.md#beyond-core), [Workflow tracker](docs/USER-GUIDE.md#18-workflow-tracker) |
| Setup, doctor, update, rollback | `./setup.sh`, `groundwork doctor`, `groundwork update`, `./setup.sh --rollback`, `scripts/rollback_kit.sh` | [Installer](docs/USER-GUIDE.md#1-installer-and-health-checks), [Upgrade and rollback](docs/UPGRADE-ROLLBACK.md) |

Every hook starts through `groundwork_run.sh`. Hook detail: [Architecture](docs/ARCHITECTURE.md#hooks).

## What installing changes

`./setup.sh` takes a backup first, then runs `install.sh`.

| Where | What changes |
|---|---|
| `~/.claude-backups/groundwork-<timestamp>/` | A full copy of your `~/.claude` before any change |
| `~/.claude/rules/groundwork/core.md` | One rule file, loaded in every session |
| `~/.claude/hooks/` | Groundwork hook scripts |
| `~/.claude/groundwork/` | The staged plugin (`plugin/`), the `groundwork` command and helpers (`bin/`), the version and Python pin. Task records, reports and config appear here as you use it |
| Claude Code plugin registry | Plugin `groundwork@groundwork`, installed at user scope from `~/.claude/groundwork/plugin/`. It carries the skills, the reviewer agent and the hook registration |
| `~/.claude/settings.json` | Merged, never replaced (below) |
| Shell rc files | A marked line that puts `groundwork` on your PATH, added only to `~/.bashrc`, `~/.zshrc` and `~/.profile` if they already exist |
| `~/Library/LaunchAgents/` (macOS) | A launchd job that regenerates the usage and health dashboard. Setup asks for the schedule: weekly is the default, and Disabled is an option |
| Global npm | The OpenSpec CLI, if it is missing |

**Settings merged** by `scripts/merge_settings.py`:

- `permissions.deny`: Groundwork's destructive-command patterns, added if not already present.
- `env`: `GATEGUARD_EXEMPT_GLOBS` and `NODE_USE_SYSTEM_CA`, only if you have not set them; the notes-folder variables when you choose a notes folder.
- `statusLine`: only if you have none. Yours is never replaced.
- `outputStyle`: `Concise`, only if you have none.
- Hooks are not written to `settings.json`. Any earlier Groundwork hook entries there are removed.

**Undo:**

| Goal | Command | Details |
|---|---|---|
| Go back to RC2 or RC1 (Groundwork code only) | `bash scripts/rollback_kit.sh ~/.claude` | [Rollback to RC2 or RC1](docs/UPGRADE-ROLLBACK.md#rollback-to-rc2-or-rc1) |
| Restore the whole config from a backup | `./setup.sh --rollback` | [Full restore](docs/UPGRADE-ROLLBACK.md#full-restore) |
| Remove Groundwork, keep sessions and task records | `./setup.sh --uninstall` | [Uninstall](docs/UPGRADE-ROLLBACK.md#uninstall) |

## How a task flows

```mermaid
flowchart TD
    A[Your prompt] --> B{Task intake}
    B -->|Question or small untracked work| C[Claude answers or edits]
    B -->|Ticket key, standard work| D[Tracked task]
    B -->|Material work| E[OpenSpec plan]
    E --> F{You approve the plan}
    F -->|Not yet| E
    F -->|Approved| G[Implement]
    D --> G
    G --> H[Declared checks]
    H --> I[Independent review, material work]
    I -->|Must-fix found| G
    I -->|0 must-fix| J[Pull request]
    J --> K[You merge]
    K --> L[Acceptance tests and task note]
    L --> M[DONE]
```

Throughout: risky actions show Claude Code's permission prompt, and pushes to protected branches are blocked. Details: [Architecture](docs/ARCHITECTURE.md).

### Task states

```mermaid
stateDiagram-v2
    [*] --> PLANNING
    PLANNING --> APPROVED: plan approved
    APPROVED --> EXECUTING: first in-scope change
    EXECUTING --> CHECKING: checklist done
    CHECKING --> EXECUTING: check failed or code changed
    CHECKING --> VERIFYING: checks and review passed
    CHECKING --> AWAITING_EXTERNAL: waiting on a merge or deployment
    AWAITING_EXTERNAL --> VERIFYING: outcome seen
    AWAITING_EXTERNAL --> EXECUTING: check failed or code changed
    VERIFYING --> EXECUTING: check failed or code changed
    VERIFYING --> AWAITING_EXTERNAL: external outcome pending
    VERIFYING --> DOCUMENTING: outcome confirmed
    DOCUMENTING --> EXECUTING: check failed or code changed
    DOCUMENTING --> AWAITING_EXTERNAL: external outcome pending
    DOCUMENTING --> DONE: evidence complete and task note recorded
    VERIFYING --> BLOCKED: outcome check failed
    EXECUTING --> CANCELLED: cancelled (from any open state)
    EXECUTING --> BLOCKED: blocker recorded
    BLOCKED --> PLANNING: cleared, approval no longer current
    DONE --> [*]
    CANCELLED --> [*]
```

Not drawn, to keep it readable:

- **Blocked:** any open state can be blocked. Clearing the blocker returns the task to the state it left, or to `PLANNING` if its approval is no longer current.
- **Cancelled:** any open state can be cancelled.
- **Revoked approval:** any open state except `BLOCKED` returns to `PLANNING`.
- **Standard tasks:** they go from `EXECUTING` to `CHECKING` when you ask to complete them, not automatically.
- `DONE` and `CANCELLED` are final.

Why it matters: a task's status moves on verified evidence (checks, review, outcome, task note), not on Claude saying a step is done. Exact rules: [Task lifecycle](docs/TASK-LIFECYCLE.md).

**Example.** In a git repository, start Claude Code and type:

```text
DEMO-1: add a deployment config for the staging server
```

1. Groundwork records task `DEMO-1`. The words "deployment" and "server" make it **material** (higher risk).
2. Claude plans. Edits, commits and pushes are refused until you approve the plan in Plan mode.
3. Claude implements, then runs the checks the plan declared.
4. The read-only `groundwork:reviewer` agent reviews the result.
5. Only then can Claude open a pull request. You merge it.
6. The task reaches DONE when the evidence is complete.

## Enforced vs advisory

| Status | Meaning |
|---|---|
| **Enforced** | A hook blocks the action. Claude cannot skip it. |
| **Implemented** | Works automatically or on command, but does not block anything. |
| **Advisory** | Guidance Claude is asked to follow. |
| **Experimental** | Off by default; not yet proven. |

| # | Capability | Status |
|---|---|---|
| 1 | [Installer and health checks](docs/USER-GUIDE.md#1-installer-and-health-checks) | Implemented |
| 2 | [Core rule and task sizing](docs/USER-GUIDE.md#2-core-rule-and-task-sizing) | Advisory |
| 3 | [On-demand skills](docs/USER-GUIDE.md#3-on-demand-skills) | Advisory |
| 4 | [Task intake and ledger](docs/USER-GUIDE.md#4-task-intake-and-ledger) | Implemented |
| 5 | [OpenSpec plans](docs/USER-GUIDE.md#5-openspec-plans) | Implemented |
| 6 | [Plan approval](docs/USER-GUIDE.md#6-plan-approval) | Enforced |
| 7 | [One task per session](docs/USER-GUIDE.md#7-one-task-per-session) | Enforced |
| 8 | [Permission prompts](docs/USER-GUIDE.md#8-permission-prompts) | Enforced |
| 9 | [Protected-branch push guard](docs/USER-GUIDE.md#9-protected-branch-push-guard) | Enforced |
| 10 | [Fail-closed hooks](docs/USER-GUIDE.md#10-fail-closed-hooks) | Enforced |
| 11 | [Checks and evidence](docs/USER-GUIDE.md#11-checks-and-evidence) | Enforced |
| 12 | [Independent review](docs/USER-GUIDE.md#12-independent-review) | Enforced |
| 13 | [Pull request and push gates](docs/USER-GUIDE.md#13-pull-request-and-push-gates) | Enforced |
| 14 | [Cross-repository tasks](docs/USER-GUIDE.md#14-cross-repository-tasks) | Enforced |
| 15 | [Acceptance tests](docs/USER-GUIDE.md#15-acceptance-tests) | Enforced |
| 16 | [Completion and outcomes](docs/USER-GUIDE.md#16-completion-and-outcomes) | Enforced |
| 17 | [Blockers](docs/USER-GUIDE.md#17-blockers) | Implemented |
| 18 | [Workflow tracker](docs/USER-GUIDE.md#18-workflow-tracker) | Implemented |
| 19 | [Continuity between sessions](docs/USER-GUIDE.md#19-continuity-between-sessions) | Implemented |
| 20 | [Subagent handover](docs/USER-GUIDE.md#20-subagent-handover) | Implemented |
| 21 | [Model routing](docs/USER-GUIDE.md#21-model-routing) | Experimental |
| 22 | [Usage telemetry and dashboard](docs/USER-GUIDE.md#22-usage-telemetry-and-dashboard) | Implemented |
| 23 | [Scope warnings and task notes](docs/USER-GUIDE.md#23-scope-warnings-and-task-notes) | Implemented |

Not yet proven in the pilot, and planned work: [Unverified and future](docs/USER-GUIDE.md#unverified-and-future). Optional extras: [Beyond Core](docs/USER-GUIDE.md#beyond-core).

**What Groundwork is not:** it is not a sandbox. Its hooks read commands and confirm intent; they do not contain programs. See [Permissions](docs/PERMISSIONS.md#limits).

## Not in this version

rc.3 is Core only ([blueprint](docs/GW-3.0.md), `implementation_scope: core-only`). As the [blueprint](docs/GW-3.0.md) puts it, no new AWS, Jira, Teams, Kubernetes or root-cause-analysis plugin is built, and there is no daemon, external database, hosted gateway or full dashboard.

- **No domain or business workflows.** Git, pull request and notes-folder handling are generic. Existing authorised CLI and MCP tools are used as they are.
- **No scheduler or daemon for tasks.** There is no second execution scheduler. The usage dashboard is regenerated by a launchd job (macOS, weekly by default; choose Disabled at setup). [Routines](docs/ROUTINES.md) are opt-in.
- **No model calls for permission decisions.** Groundwork's hooks are plain Python ([Architecture](docs/ARCHITECTURE.md#parts)). Its plain-code rules decide when to ask; Claude Code shows the prompt.
- **Not a sandbox.** See [Permissions](docs/PERMISSIONS.md#limits).

Planned or being evaluated: [domain capabilities](docs/FUTURE-SCOPE.md#22-domain-capabilities--loaded-only-when-relevant) and [engineering skills to evaluate](docs/FUTURE-SCOPE.md#15-engineering-skills-to-evaluate-after-gw-30-core-recorded-2026-12-06) in [Future scope](docs/FUTURE-SCOPE.md).

## Requirements and install

You need Claude Code 2.1.295 or newer (signed in), git, Node 20.19.0 or newer with npm, and Python 3.10 or newer, on macOS or Linux. Setup offers to install whatever is missing, except Claude Code itself.

**Install RC3 from the `v3.0.0-rc.3` tag and read the documentation on `main`.** `groundwork update` installs stable releases only, so it cannot install RC3 and refuses one older than RC3. See [Upgrade](docs/UPGRADE-ROLLBACK.md#upgrade).

```bash
git clone https://github.com/AshminPy/groundwork.git
```

```bash
cd groundwork
```

```bash
git checkout v3.0.0-rc.3
```

```bash
./setup.sh
```

Then restart Claude Code and continue with [Verify the install](docs/QUICKSTART.md#3-verify-the-install) and [Set up the notes folder](docs/QUICKSTART.md#4-set-up-the-notes-folder). Without a notes folder, tracked tasks cannot be completed.

- **New here?** Follow the [Quickstart](docs/QUICKSTART.md) (about 15 minutes).
- **Already use Claude Code?** Your settings are kept and backed up: [Existing Claude Code users](docs/QUICKSTART.md#existing-claude-code-users).
- **Already use Groundwork?** Read [Upgrade](docs/UPGRADE-ROLLBACK.md#upgrade) first.

## Everyday commands

| Command | What it does |
|---|---|
| `/gw-status` | In Claude Code: opens the read-only task pane |
| `groundwork task status <KEY>` | Task progress, evidence and acceptance (add `--json` for the full projection) |
| `groundwork task list` | Open tasks in this repository |
| `groundwork doctor` | Read-only health check, same as `./setup.sh --doctor` |
| `groundwork update` | Updates to the latest stable release. Not for installing RC3: [Upgrade](docs/UPGRADE-ROLLBACK.md#upgrade) |
| `groundwork rollback` | Same as `./setup.sh --rollback`: [Full restore](docs/UPGRADE-ROLLBACK.md#full-restore) |

More task commands: [Task commands](docs/TASK-LIFECYCLE.md#commands).

## Docs map

| I want to… | Read |
|---|---|
| Install and run my first task | [Quickstart](docs/QUICKSTART.md) |
| Understand each capability | [User guide](docs/USER-GUIDE.md) |
| Get a quick answer | [FAQ](docs/FAQ.md) |
| Fix a problem | [Troubleshooting](docs/TROUBLESHOOTING.md) |
| Upgrade, roll back or uninstall | [Upgrade, rollback and uninstall](docs/UPGRADE-ROLLBACK.md) |
| Check a new or managed laptop | [New-machine checks](docs/NEW-MACHINE-CHECKS.md) |
| Know exactly how tasks behave | [Task lifecycle](docs/TASK-LIFECYCLE.md) |
| Know what is blocked or prompts | [Permissions](docs/PERMISSIONS.md) |
| Run several tasks at once | [Coordination](docs/COORDINATION.md) |
| Learn the internals | [Architecture](docs/ARCHITECTURE.md) |
| Use optional extras | [Routines](docs/ROUTINES.md), [Integrations](docs/INTEGRATIONS.md) |
| See what changed | [Changelog](CHANGELOG.md) |
| See reports on older versions | [Historical records](CHANGELOG.md#historical-records) |

## License

MIT, © Ashmin ([@AshminPy](https://github.com/AshminPy)). See [LICENSE](LICENSE). OpenSpec is a separate MIT project installed from its own source. Attribution: [CREDITS.md](CREDITS.md).
