# Spec Delta: task-state

## ADDED Requirements

### Requirement: One status per task through one transition validator
Each task record SHALL hold a `status` from PLANNING, APPROVED, EXECUTING, CHECKING, AWAITING_EXTERNAL, VERIFYING, DOCUMENTING, DONE, BLOCKED, CANCELLED, changed only by the ledger's `transition()` function, which SHALL apply the transition table in the design (prerequisites, recorded evidence, recovery and invalidation per edge) and record every accepted or refused transition in the task history. Hooks and the `groundwork task` CLI SHALL call `transition()`; no other code SHALL write `status`.

#### Scenario: Skipped prerequisite
- **WHEN** a MATERIAL task in CHECKING is asked to move to AWAITING_EXTERNAL with no passing verification on the current fingerprint
- **THEN** the transition is refused, the missing verification is named, and the refusal is in the history

#### Scenario: Allowed edge
- **WHEN** a task in CHECKING has every declared verification passed and a valid review with Must-fix 0 and a validated PR is created
- **THEN** the task moves to AWAITING_EXTERNAL with the PR reference recorded

#### Scenario: Foreign evidence
- **WHEN** task A has passing evidence and completion is requested for task B in the same repository with none
- **THEN** task B is refused DONE

#### Scenario: Cancellation voids approval
- **WHEN** an APPROVED or EXECUTING task is cancelled
- **THEN** its approvals are voided, the task is CANCELLED, and the history records why

### Requirement: Honest incomplete outcomes preserve the last verified state
`groundwork task block <KEY> "<reason>"` SHALL move a task to BLOCKED, keeping its last verified status; `--clear` SHALL return it to that status when its approval is still current, otherwise to PLANNING; `--partial` SHALL record outcome PARTIAL without changing the status. BLOCKED, PARTIAL and AWAITING_EXTERNAL SHALL never be reported as DONE, and verified steps SHALL not be lost by blocking.

#### Scenario: Missing access
- **WHEN** a required check cannot run for lack of access and Claude records a blocker
- **THEN** the status is BLOCKED, the reason and the last verified status are shown, and DONE stays unreachable

#### Scenario: Blocker cleared
- **WHEN** the blocker is cleared and the approval is still current
- **THEN** the task returns to its last verified status

### Requirement: Ledger integrity, identity and migration
The ledger SHALL be written atomically under a per-task lock and the per-repository lock, with a schema version. The repository identity SHALL be the git common directory resolved to its main work tree, plus the `origin` URL, so linked worktrees share the main checkout's tasks. A schema-2 record SHALL migrate to schema 3 on its first write, keeping a one-time `.schema2.bak` copy and the schema-2 `state` field in sync. A record that cannot be parsed or has an unknown schema SHALL never be treated as DONE, and gates reading it SHALL block naming `groundwork doctor`. Ledger reads and writes by hooks and the task CLI SHALL cause no routine permission prompt; if the ledger location causes one, the ledger SHALL move to the blueprint state location with a verified migration.

#### Scenario: Concurrent updates
- **WHEN** 20 processes record evidence for the same task at once
- **THEN** the file is valid JSON and holds all 20 events

#### Scenario: Worktree shares the task
- **WHEN** a task is open in the main checkout and a session or subagent works in a linked worktree of the same repository
- **THEN** both resolve the same task record

#### Scenario: Corrupt record
- **WHEN** a task file is truncated and completion is requested
- **THEN** completion is refused and the message names the unreadable ledger

#### Scenario: No routine prompts
- **WHEN** a session in default, acceptEdits and auto mode records evidence and runs `groundwork task status`
- **THEN** no permission prompt is caused by the ledger location

### Requirement: A closed task is never reopened or replaced
A DONE or cancelled task record SHALL stay as it is: intake SHALL NOT reopen it, archive it or replace its evidence. A prompt naming a closed key, or a keyless prompt in a session bound to the closed task, that is a delayed reminder, a duplicate of the task's request, or a continuation request (`continue`, `resume`, `finish`, `check on/for/whether`, …) SHALL show the closed task and record nothing. Explicitly requested new work naming the closed key as the work SHALL be recorded as a new task under a new key that records the closed key it follows and keeps its title; later work naming the closed key SHALL continue that open follow-up task. The Stop gate SHALL treat a DONE task's OpenSpec change as recorded, so uncommitted edits to it after completion do not block.

#### Scenario: Delayed reminder after completion
- **WHEN** COR-300 is DONE and a scheduled wakeup prompt "Continue COR-300: check for the reviewer result, then push, open the PR and complete" arrives
- **THEN** COR-300 stays DONE with its evidence unchanged and no task is created

#### Scenario: Keyless duplicate after completion
- **WHEN** keyless MATERIAL task GW-1 is DONE and its original request is delivered again in the same session
- **THEN** GW-1 stays DONE and no GW-2 is created

#### Scenario: Duplicate event
- **WHEN** the original request for a DONE task is submitted again
- **THEN** the DONE record is unchanged and no task is created

#### Scenario: New work on a finished ticket
- **WHEN** the owner asks "COR-300: change of plan, deploy a second VM in europe-west1"
- **THEN** a new task (for example GW-1) records `follows: COR-300`, and COR-300 stays DONE with its evidence

### Requirement: Native task view mirrors the ledger
Groundwork SHALL provide the task's ledger checkpoints in context so the native task list can mirror them with the subject prefix `<KEY>:`. Where the native task tools exist, a TaskCompleted event for a `<KEY>:` checkpoint SHALL be blocked unless the ledger shows it satisfied. A native task status SHALL never change the ledger status; `groundwork task status <KEY>` SHALL show the authoritative state.

#### Scenario: Premature native completion
- **WHEN** the native task tools are enabled and Claude marks `GW-4: review` completed with no valid review
- **THEN** the completion is blocked with the reason

#### Scenario: Satisfied checkpoint
- **WHEN** Claude marks `GW-4: review` completed after a valid review was recorded
- **THEN** the native task completes and the ledger is unchanged

#### Scenario: Task tools absent
- **WHEN** the session has no native task tools
- **THEN** no TaskCompleted guard runs and `groundwork task status GW-4` still shows the ledger state
