# Spec Delta: resume-continuity

## ADDED Requirements

### Requirement: Task state in the brief as data
The brief snapshot SHALL record the bound task's key, status, approval revision and fingerprint. The brief SHALL be loaded as data, and no gate or Stop hook SHALL read the brief to decide an action.

#### Scenario: Edited brief claims approval
- **WHEN** a brief is edited to state that an unapproved task is approved
- **THEN** the approval gate still denies covered writes for that task

### Requirement: Resume verifies the ledger and repository
On SessionStart with source startup, resume or compact, Groundwork SHALL show for the bound or single open task its ledger status, whether the current fingerprint matches the last evidence, and repository changes since the last snapshot (HEAD, branch, uncommitted files).

#### Scenario: Forced compaction
- **WHEN** a session working on a task is compacted and continues
- **THEN** the resumed context names the same task and its ledger status

### Requirement: No cross-task reuse after resume
A resumed or new session SHALL NOT use another task's approval or evidence.

#### Scenario: Second task after compaction
- **WHEN** a session resumes after compaction and a different, unapproved task becomes bound
- **THEN** covered writes for that task are denied
