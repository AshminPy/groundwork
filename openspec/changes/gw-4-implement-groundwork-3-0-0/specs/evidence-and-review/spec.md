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
