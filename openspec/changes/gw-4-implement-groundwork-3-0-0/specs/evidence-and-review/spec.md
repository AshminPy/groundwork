## ADDED Requirements

### Requirement: Checks go stale by what they cover
A verification with declared paths SHALL go stale when a covered file, or any file no check covers, changes. One without declared paths, or whose paths cannot be relied on, SHALL go stale on any change. An operation on an external system SHALL make every check stale except one the plan marks `(local)`.

#### Scenario: Unrelated file
- **WHEN** a file covered only by another check changes
- **THEN** this check stays current

#### Scenario: Paths match nothing
- **WHEN** the declared paths match no file
- **THEN** any change makes the check stale

#### Scenario: Uncovered file
- **WHEN** a file no check covers changes
- **THEN** every check is stale

### Requirement: Review matches the delivered revision
One full review SHALL cover the completed change. A later difference SHALL get a review of the difference, or a full review when it changes hooks, permissions, gates or installation. A valid review SHALL exist at the delivered commit.

#### Scenario: Gate change after review
- **WHEN** a fix after the full review changes a hook
- **THEN** a full review is required

### Requirement: Review findings are fixed without the owner while there is progress
A review with MUST FIX findings SHALL NOT block the task while fixing them makes progress. The task SHALL be blocked for the owner when a re-review reports the same problem after two fix attempts, when two more reviews do not lower the number of findings, or when the reviewer names a decision that is the owner's. A re-review that does not say what is unresolved SHALL count as no progress. A pull request SHALL still need a review without findings.

#### Scenario: Progress
- **WHEN** a third review has findings, none of them reported before, and fewer than the first
- **THEN** the task is not blocked

#### Scenario: Same problem
- **WHEN** two re-reviews in a row report a problem an earlier review reported
- **THEN** the task is blocked for the owner

#### Scenario: Stalled
- **WHEN** two more reviews do not lower the lowest number of findings so far
- **THEN** the task is blocked for the owner

#### Scenario: After the owner's decision
- **WHEN** the owner decides and the blocker is cleared
- **THEN** the next review starts a new count

#### Scenario: Another review before the owner's decision
- **WHEN** a review with findings arrives while the task is blocked
- **THEN** the task stays blocked and Claude is told to report to the owner

### Requirement: The owner's acceptance tests are one session
An acceptance item only the owner can do SHALL be marked `by: owner` in the plan. It SHALL NOT be a prerequisite of a pull request, SHALL be listed with the others as one session after the merge, and SHALL be resolved before the task is DONE.

#### Scenario: Pull request
- **WHEN** everything but the owner's items is proven
- **THEN** the pull request can be opened and the task is not DONE

#### Scenario: Owner item before the pull request
- **WHEN** a plan marks an item `by: owner` and `stage: pre`
- **THEN** the plan is reported as invalid
