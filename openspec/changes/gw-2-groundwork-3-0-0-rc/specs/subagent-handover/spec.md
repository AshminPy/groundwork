# Spec Delta: subagent-handover

## ADDED Requirements

### Requirement: Assignment frame and handover capture
Every subagent bound to a task SHALL receive at start the task key, the step when named, the completion condition and the required `HANDOVER RESULT` format. At stop, the block (task, step, result completed|partial|blocked|failed, deliverables, files changed, verification, risks) SHALL be recorded in the task; a missing block SHALL be recorded as unknown. Reviewer framing and capture SHALL be unchanged.

#### Scenario: Handover recorded
- **WHEN** a bound subagent ends with a valid `HANDOVER RESULT`
- **THEN** the task records it and the tracker shows the step as REPORTED COMPLETE

#### Scenario: Missing handover
- **WHEN** a bound subagent ends without the block
- **THEN** the handover is recorded as unknown

### Requirement: Finished agents are not resumed without a reason
A message to an agent whose recorded handover is completed SHALL be denied unless it starts with `Follow-up:` and a reason. Assigning a step that already has an active agent SHALL produce a warning. Messages to recorded reviewers SHALL stay denied.

#### Scenario: Polling a finished agent
- **WHEN** the lead session messages an agent that handed over completed
- **THEN** the message is denied with the instruction to start a fresh agent or give a follow-up reason
