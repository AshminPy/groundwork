# Architecture

How Groundwork `3.0.0-rc.2` is built. For how to use it, see the [User guide](USER-GUIDE.md).

- [Parts](#parts)
- [Life of a request](#life-of-a-request)
- [Hooks](#hooks)
- [Task states](#task-states)
- [What is enforced](#what-is-enforced)
- [Files on disk](#files-on-disk)
- [Design limits](#design-limits)

## Parts

```mermaid
flowchart LR
    U[You] -->|prompts, approvals| CC[Claude Code]
    subgraph G[Groundwork plugin]
        R[Core rule, 6 skills: guidance]
        H[Hooks: enforcement]
        V[groundwork:reviewer agent]
        M[Task pane]
    end
    CC --> R
    CC -->|every prompt and tool call| H
    CC -->|review| V
    H <--> L[(Task ledger)]
    H -->|reads| O[OpenSpec plan in the repository]
    V -->|result captured by hooks| H
    M -->|reads| L
    CLI[groundwork command] <--> L
```

| Part | Owns |
|---|---|
| Claude Code | Running the model, tools, permission prompts, Plan mode, subagents, plugins |
| OpenSpec | The plan: why, what, design, checklist. Plain files in `openspec/changes/` |
| Groundwork rule, skills, reviewer | Guidance on how to work. Not enforcement |
| Groundwork hooks | Enforcement, recording and context. Plain Python, no model calls |
| Task ledger | One JSON record per task, outside the repository so a cloned repository cannot ship fake evidence |
| You | Approving plans, answering prompts, waiving acceptance, merging |

No server, no database, no daemon.

## Life of a request

```mermaid
sequenceDiagram
    participant Y as You
    participant C as Claude Code
    participant H as Groundwork hooks
    participant R as Reviewer agent
    Y->>C: COR-123: change the staging cluster
    C->>H: prompt submitted
    H-->>C: recorded as MATERIAL, plan first
    C->>Y: plan (Plan mode)
    Y->>C: approve
    C->>H: approval recorded
    C->>H: edits, commands
    H-->>Y: permission prompt, if sensitive
    C->>H: declared checks run and recorded
    C->>R: review this fingerprint
    R-->>H: REVIEW RESULT, must-fix 0
    C->>H: gh pr create
    H-->>C: allowed, evidence matches the commit
    Y->>C: pull request merged
    C->>H: acceptance results, task note, complete
    H-->>Y: DONE
```

## Hooks

The plugin's `hooks/hooks.json` registers 17 hook entries. **Mandatory** hooks block when they fail; the others fail open so they can never lock a session.

| Event | Script | Purpose | Mandatory |
|---|---|---|---|
| PreToolUse | `block_protected_push.py` | Push guard | Yes |
| PreToolUse | `groundwork_task_gate.py` | Approval, permission prompts, push and pull request gates | Yes |
| Stop | `require_material_review.py` | Objects once when a task looks finished without evidence | Yes |
| UserPromptSubmit, PostToolUse, PostToolUseFailure, SubagentStart, SubagentStop, TaskCompleted | `groundwork_task_gate.py` | Intake, evidence, handover | No |
| SessionStart, PreCompact, Stop | `groundwork_brief.py` | Task brief | No |
| SessionStart | `groundwork_session_snapshot.py` | Repository facts | No |
| SessionStart | `groundwork_health.py` | Warns about broken hooks | No |
| Stop, PostToolUse, PostToolUseFailure | `groundwork_telemetry.py` | Local usage records | No |

- Every hook starts through `groundwork_run.sh`, using the Python recorded at install in `<config dir>/groundwork/PYTHON`.
- Mandatory PreToolUse hooks run inside `groundwork_guard.py` with `onFailure: "block"` (Claude Code 2.1.295 or newer). The Stop hook has a shell fallback that blocks.
- `groundwork_mod.tsx` draws the task pane and applies opt-in model routing.

## Task states

```mermaid
stateDiagram-v2
    [*] --> PLANNING
    PLANNING --> APPROVED: you approve
    APPROVED --> EXECUTING: first change
    EXECUTING --> CHECKING: checklist done
    CHECKING --> VERIFYING: checks and review passed
    CHECKING --> AWAITING_EXTERNAL: waiting for a merge or deployment
    AWAITING_EXTERNAL --> VERIFYING: seen to be done
    VERIFYING --> DOCUMENTING: outcome confirmed
    DOCUMENTING --> DONE: task note recorded
    EXECUTING --> BLOCKED: blocker recorded
    BLOCKED --> EXECUTING: cleared
```

Simplified: any open task can be blocked or cancelled, and new edits send it back. DONE and cancelled are final. Exact rules: [Task lifecycle](TASK-LIFECYCLE.md).

## What is enforced

| Behaviour | How |
|---|---|
| Plan approval, one task per session, checks, review, pull request and push gates, completion | **Enforced** by the task gate, ledger and Stop hook |
| Pushes to protected branches, forced pushes | **Enforced** by the push guard, within [its limits](#push-guard-known-limits) |
| Sensitive actions | **Enforced** as a permission prompt; you decide |
| `sudo` and similar | **Enforced** by native `permissions.deny` rules |
| Whether work is tracked and material | Keyword-based, so it can be wrong |
| Sizing, skills, evidence labels, tone, when to ask | **Advisory** |
| Scope | **Warning** only |
| Quality of a review | Not provable. The gate proves a reviewer reported 0 must-fix on this exact code |

## Files on disk

| Path under `~/.claude/` | Content |
|---|---|
| `rules/groundwork/core.md` | The rule |
| `hooks/` | Hook scripts |
| `groundwork/plugin/` | The installed plugin |
| `groundwork/bin/` | The `groundwork` command |
| `groundwork/tasks/` | Task ledger |
| `groundwork/briefs/`, `investigations/` | Saved context |
| `groundwork/telemetry/`, `reports/` | Local usage data and dashboard |
| `settings.json` | Groundwork's deny rules, environment values and plugin entry, beside yours |

Set `CLAUDE_CONFIG_DIR` to use another folder. Each has its own ledger.

## Design limits

Groundwork reads commands; it does not contain programs. Full list: [Task lifecycle limits](TASK-LIFECYCLE.md#limits) and [Permissions limits](PERMISSIONS.md#limits).

### Push guard: known limits

`block_protected_push.py` is defense-in-depth, not the authoritative branch boundary. It reads command text, so a
push the text does not show is outside what it can stop. These limits are accepted and documented (owner decision
on PR #61, under roadmap design D2), not open defects:

- a push run by another program (`python -c`, a script file, `env -S`) or fed to a shell on stdin (`echo … | bash`,
  `bash <<< …`, `source <(…)`);
- a command assembled at run time and run through a variable (`read C; $C`, `C=(git push); "${C[@]}"`,
  `set -- git push; "$@"`, names built by concatenation or `printf -v`);
- deliberately obfuscated shell syntax: `case` patterns that hide text outside double quotes, and some bracket and
  `((` spellings;
- a destination or alias set in a git config file, pushes whose run order differs from their text order, and
  non-exact branch names.

Where it cannot check a command that mentions push (unparseable, over 10 KB, or over its 20-second budget), it denies.

The authoritative boundary for `main` on GitHub is the repository's `protect-main` ruleset: pull requests required,
deletion and non-fast-forward updates blocked, and the `review-check` status check required. It requires **zero
approving reviews**, so GitHub does not enforce an independent human review; the owner approves each change. Claude
Code's permission prompt remains the backstop on the local machine.
