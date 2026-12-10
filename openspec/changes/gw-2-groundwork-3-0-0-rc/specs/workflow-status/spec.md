# Spec Delta: workflow-status

## ADDED Requirements

### Requirement: Versioned read-only status projection
`groundwork task status KEY --json` SHALL print a versioned projection with task and session identity, lifecycle status and phase, hierarchical steps from the approved `tasks.md` (stable ids `N` and `N.M`, repository tags), step states, active and ready steps, blockers, owner actions, verification, review, PR and acceptance summaries, elapsed time, last update and usage (null when unknown). It SHALL NOT change any record. Step states SHALL be derived from existing lifecycle and evidence records as PENDING, RUNNING, REPORTED COMPLETE, VERIFIED, FAILED, STALE, BLOCKED, WAITING, WAIVED or UNKNOWN; no percentage or time estimate SHALL be shown.

#### Scenario: Stale evidence moves a step back
- **WHEN** a step was VERIFIED and its linked check goes stale
- **THEN** the step shows STALE

#### Scenario: File access
- **WHEN** Claude reads files that a step concerns
- **THEN** the step state does not change

### Requirement: Explicit step checkpoint
A step SHALL become RUNNING only through `groundwork task step KEY N.M start` or a subagent assignment that names the step; several steps MAY be RUNNING at once. Agent-reported completion SHALL be shown as REPORTED COMPLETE and kept apart from VERIFIED.

#### Scenario: Two agents
- **WHEN** two subagents are assigned steps 2.1 and 2.2
- **THEN** both steps show RUNNING with their agents

### Requirement: Read-only progress pane with fallback
The Groundwork Mod SHALL open a task pane at session start when the session has a bound task, SHALL show only the task linked to the session (never another open task of the same folder), reopen it with `/gw-status` without a Claude turn, refresh on turn and agent events and a bounded timer, render only from the last successful projection, show its timestamp, and show a stale indicator after a failed refresh. It SHALL make no model calls and SHALL NOT write task records. When Mods are unavailable, `groundwork task status KEY` SHALL print the same step tree. The pane's Needs you section SHALL list only owner work: owner steps, blockers recorded as waiting on the owner, and the owner action; failed and stale checks and other blockers SHALL be listed under Claude to fix or Waiting on others.

#### Scenario: Refresh failure
- **WHEN** the status command fails during a refresh
- **THEN** the pane keeps the last projection and shows it as stale with its timestamp

#### Scenario: Session not linked to a task
- **WHEN** a session linked to no task runs `/gw-status` in a folder with one open task
- **THEN** the pane shows no task, and after `continue KEY` in that session it shows that task

#### Scenario: A failed check is not the owner's action
- **WHEN** a step's linked check fails, or a blocker is recorded without `--on owner`
- **THEN** Needs you does not list it and the owner action is not set by it

#### Scenario: Mod disabled
- **WHEN** Mods are disabled by policy
- **THEN** enforcement is unchanged and the terminal status shows the step tree
