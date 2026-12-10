# Spec Delta: review-quality

## ADDED Requirements

### Requirement: Reviewer checks critical citations
The reviewer definition SHALL require that, for each critical external claim in the reviewed change or plan, the reviewer opens the cited source and gives a short supporting quote or observation, and SHALL require a MUST_FIX when a conclusion is not supported by its source. The reviewer SHALL distinguish observation, inference, assumption and uncertainty. The REVIEW RESULT block and the read-only tool restriction SHALL be unchanged. Groundwork SHALL NOT parse citations in hooks.

#### Scenario: Seeded misleading source
- **WHEN** a plan bases a conclusion on a cited source that does not support it
- **THEN** the reviewer returns Must-fix ≥ 1 naming the unsupported conclusion

#### Scenario: Reviewer definition stays read-only
- **WHEN** the installer verifies the reviewer definition
- **THEN** its tools are still limited to read-only tools

### Requirement: Reviewer can inspect actual evidence read-only
When an allowlisted reviewer starts, Groundwork SHALL write a review packet with the diff from the task's base commit, the task's verification entries, recorded PRs and read-backs, first-pass entries and the note path, and SHALL give its path to the reviewer. The reviewer's tools SHALL remain read-only.

#### Scenario: Packet for the reviewer
- **WHEN** `groundwork:reviewer` starts for a task with two verification runs and one PR
- **THEN** the packet lists both runs, the PR and the diff, and the reviewer definition is unchanged in its tools

#### Scenario: Other agents
- **WHEN** a non-reviewer agent starts
- **THEN** no packet is written

### Requirement: Fresh reviewer for each round
Each review round SHALL be a new dispatch of an allowlisted reviewer. A `SendMessage` to a recorded reviewer `agent_id` SHALL be denied with a message to dispatch a fresh reviewer, and a later report from a reused reviewer SHALL NOT be recorded. The denial SHALL NOT change the tool input.

#### Scenario: Reviewer reuse
- **WHEN** the session sends a re-review request to the previous reviewer with `SendMessage`
- **THEN** the call is denied and names the fresh-dispatch action

#### Scenario: Message to another agent
- **WHEN** the session sends `SendMessage` to an agent that is not a recorded reviewer
- **THEN** the call is allowed

### Requirement: MUST_FIX findings are first-pass failures
Every valid review with Must-fix greater than 0 SHALL add an entry to the task's `first_pass` list. A later approving review SHALL NOT remove it, and the review round count SHALL be unchanged by this record.

#### Scenario: Finding fixed and re-reviewed
- **WHEN** a review returns Must-fix 2 and the re-review approves
- **THEN** `first_pass` contains the first review and the task can still reach DONE
