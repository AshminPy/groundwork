# Groundwork

Groundwork is a plugin and set of hooks for [Claude Code](https://code.claude.com/docs/en/setup). It makes Claude plan before it changes things, ask before risky actions, prove the result with checks and an independent review, and report honestly what was not verified.

**Current version: `3.0.0-rc.2`**, a release candidate for a controlled pilot. It is not a stable release.

- **New here?** Follow the [Quickstart](docs/QUICKSTART.md) (about 15 minutes).
- **Already use Claude Code?** Your settings are kept and backed up: [Existing Claude Code users](docs/QUICKSTART.md#existing-claude-code-users).
- **Already use Groundwork?** Read [Upgrade](docs/UPGRADE-ROLLBACK.md#upgrade) first.

> **Do not run `groundwork update` on RC2.** It installs the latest *stable* release (2.7.0), which would downgrade you. `groundwork update --check` is safe. See [Upgrade](docs/UPGRADE-ROLLBACK.md#upgrade).

> **Install from the `v3.0.0-rc.2` tag, and read the documentation on `main`.** The tag was cut before this documentation was written, so the docs inside a tag checkout are older.

## Install

You need Claude Code 2.1.295 or newer (signed in), git, Node 20.19.0 or newer with npm, and Python 3.10 or newer, on macOS or Linux. Setup offers to install whatever is missing, except Claude Code itself.

```bash
git clone https://github.com/AshminPy/groundwork.git
```

```bash
cd groundwork
```

```bash
git checkout v3.0.0-rc.2
```

```bash
./setup.sh
```

Then restart Claude Code and continue with [Verify the install](docs/QUICKSTART.md#3-verify-the-install) and [Set up the notes folder](docs/QUICKSTART.md#4-set-up-the-notes-folder). Without a notes folder, tracked tasks cannot be completed.

## Quick example

In a git repository, start Claude Code and type:

```text
DEMO-1: add a deployment config for the staging server
```

1. Groundwork records task `DEMO-1`. The words "deployment" and "server" make it **material** (higher risk).
2. Claude plans. Edits, commits and pushes are refused until you approve the plan in Plan mode.
3. Claude implements, then runs the checks the plan declared.
4. The read-only `groundwork:reviewer` agent reviews the result.
5. Only then can Claude open a pull request. You merge it.
6. The task reaches DONE when the evidence is complete.

Watch it with `/gw-status` in Claude Code, or `groundwork task status DEMO-1` in a terminal.

## How it works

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

## Capabilities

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

## Documentation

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

**Historical records** (kept as evidence; they describe older versions): release reports [2.0](docs/RELEASE-REPORT-2.0.md), [2.1](docs/RELEASE-REPORT-2.1.md), [2.2](docs/RELEASE-REPORT-2.2.md), [2.3](docs/RELEASE-REPORT-2.3.md), [2.4](docs/RELEASE-REPORT-2.4.md), [2.5](docs/RELEASE-REPORT-2.5.md), [2.6](docs/RELEASE-REPORT-2.6.md); 3.0 exit reports [M0](docs/GW3-M0-EXIT-REPORT.md), [M1](docs/GW3-M1-EXIT-REPORT.md), [M2](docs/GW3-M2-EXIT-REPORT.md), [M3](docs/GW3-M3-EXIT-REPORT.md), [M4A](docs/GW3-M4A-EXIT-REPORT.md); [3.0 blueprint](docs/GW-3.0.md); [validation log](docs/VALIDATION.md); [future scope](docs/FUTURE-SCOPE.md); [context engineering](docs/CONTEXT-ENGINEERING.md); [macOS smoke test](docs/MACOS-SMOKE-TEST.md).

## License

MIT, © Ashmin ([@AshminPy](https://github.com/AshminPy)). See [LICENSE](LICENSE). OpenSpec is a separate MIT project installed from its own source. Attribution: [CREDITS.md](CREDITS.md).
