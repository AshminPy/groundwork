## ADDED Requirements

### Requirement: One record per task key
The system SHALL keep one Markdown record per task key, named `<KEY> - <title> - decisions.md`, in the folder chosen by
`decision_records` configuration, with Decisions, Rejected and Standing rules entries numbered and append-only.

#### Scenario: Create and add
- **WHEN** `groundwork decision create COR-1 --title "X"` then `groundwork decision add COR-1 rejected "Y"` run
- **THEN** the record exists with `R-1` under Rejected

#### Scenario: Neutral default folder
- **WHEN** no `decision_records` configuration exists
- **THEN** records are written under `~/.claude/groundwork/decisions`

### Requirement: Record loads into the session
The system SHALL add the active key's record to the session context at SessionStart and on the first prompt that names
the key as work, listing Rejected before other sections.

#### Scenario: Session start with a record
- **WHEN** a session starts on a branch whose key has a record
- **THEN** the context contains the record's Rejected entries first

### Requirement: Missing record blocks Stop once
The system SHALL block Stop once when the session works on a task key that has no record, naming the create command.

#### Scenario: No record
- **WHEN** a turn on key COR-1 ends and COR-1 has no record
- **THEN** Stop is blocked once with the `create` command

### Requirement: Entries are protected
The system SHALL ask the owner before Claude adds an entry or edits a record, and SHALL deny an edit that changes or
removes an existing `D-`, `R-` or `S-` entry.

#### Scenario: Editing an existing entry
- **WHEN** Claude edits a record so that `R-1` changes
- **THEN** the edit is denied

### Requirement: Publishing needs a current record
The system SHALL deny `git push` and the `gh pr` subcommands that publish or change a pull request while the active key
has no record, or its record was last updated before the owner's latest message, unless the record is closed.

#### Scenario: Owner wrote after the last update
- **WHEN** the owner's latest message is newer than the record's `last_updated` and Claude runs `git push`
- **THEN** the push is denied and the denial lists Rejected and Standing rules

#### Scenario: Not an outward action
- **WHEN** Claude runs a Jira CLI or sends an email
- **THEN** decision records do not gate it
