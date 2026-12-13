## ADDED Requirements

### Requirement: One approval covers work in its scope
An approval SHALL store the repositories its plan declares. Fixes, review findings, plan updates and new sessions SHALL need no new approval. A repository added later SHALL need one.

#### Scenario: Review fix
- **WHEN** a review finding in scope is fixed after approval
- **THEN** no approval is asked

#### Scenario: Added repository
- **WHEN** Claude adds a `pr:` line after approval and edits that repository
- **THEN** the edit is denied until the plan is approved again

### Requirement: A task governs only its repositories
A task SHALL NOT block another session's work in a repository it does not declare. While a session's own task is open, its changes in any repository SHALL need that task approved and declaring the repository, however the repository is reached.

#### Scenario: Unrelated repository
- **WHEN** an unapproved task is open in one repository and another session works in a repository it does not declare
- **THEN** that task denies nothing there

#### Scenario: Changing repository to avoid approval
- **WHEN** the session bound to an unapproved task edits a different repository
- **THEN** the edit is denied

### Requirement: Waiting approvals are visible
A pending permission prompt SHALL be recorded on the task and shown in the tracker until it is answered. A task with unresolved requirements SHALL NOT report DONE.

#### Scenario: Owner away
- **WHEN** a prompt waits for the owner
- **THEN** the tracker names it

#### Scenario: Blocked requirement
- **WHEN** the rest of the work is finished and one requirement still waits
- **THEN** the task reports what is blocked and is not DONE
