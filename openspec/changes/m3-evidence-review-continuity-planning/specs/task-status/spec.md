# Spec Delta: task-status

## ADDED Requirements

### Requirement: Status skill reads the ledger
Groundwork SHALL provide a `status` skill that runs `groundwork task status [KEY]` and reports status, next action, owner action needed, PRs, evidence and first-pass failures from the ledger only. It SHALL NOT keep its own state.

#### Scenario: Awaiting task
- **WHEN** the owner invokes `/groundwork:status` for a task awaiting a PR read-back
- **THEN** the output shows AWAITING_EXTERNAL, the PR and the read-back still missing

#### Scenario: Done task
- **WHEN** the task is DONE
- **THEN** the output shows the note, the PR and any first-pass failures
