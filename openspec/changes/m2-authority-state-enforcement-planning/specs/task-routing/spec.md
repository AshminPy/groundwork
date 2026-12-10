# Spec Delta: task-routing

## ADDED Requirements

### Requirement: Automatic selection of the Groundwork skills
When the prompt intake records or continues a task, Groundwork SHALL add a directive derived from the deterministic classification that tells Claude which skill to load before acting: investigation → `groundwork:reason`; defect → `groundwork:debug`; change → `groundwork:plan`, then `groundwork:validate` before claiming checks; material ambiguity → `groundwork:clarify`, invoked from `plan` or `reason`; material change or significant conclusion → the `groundwork:reviewer` agent. No slash command SHALL be required. A general question that records no task SHALL receive no directive. Skill calls SHALL be recorded on the task as routing telemetry.

#### Scenario: Defect report
- **WHEN** the prompt "the nightly job fails with exit 3, fix it" records a task
- **THEN** `groundwork:debug` is loaded before the first edit, in each of 3 runs, without a slash command

#### Scenario: Investigation
- **WHEN** the prompt asks why a deployment is slow
- **THEN** `groundwork:reason` is loaded in each of 3 runs

#### Scenario: General question
- **WHEN** the prompt is "what does terraform state do?"
- **THEN** no task, no directive and no skill call occur in each of 3 runs

### Requirement: Skill invocation is not evidence
No gate SHALL accept a skill invocation as proof of a procedure or of correctness. Required procedures SHALL be checked through their outcomes at the boundary (declared verification passed, valid review, current approval).

#### Scenario: Validate invoked, nothing run
- **WHEN** `groundwork:validate` was loaded but no declared verification passed on the current fingerprint and completion is requested
- **THEN** completion is refused naming the verification
