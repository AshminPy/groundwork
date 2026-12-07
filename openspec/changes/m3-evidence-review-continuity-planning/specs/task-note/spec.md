# Spec Delta: task-note

## ADDED Requirements

### Requirement: Note read-back before completion
Vault roots SHALL be configured only through `GROUNDWORK_NOTE_VAULTS` (`name=path` entries) and `GROUNDWORK_NOTE_VAULT_MAP` (`repo-prefix=name` entries, `*` default) in the owner's own settings, never in the repository. Verified completion SHALL require both to be set and valid. Completion SHALL require the recorded note to be under the vault the task's repository maps to, to contain no path of another configured vault and no `obsidian://` link naming another vault, to contain the task key and the sections Outcome, Evidence, Decisions and Limitations, to name the final commit (12-character prefix) or the PR URL recorded in the ledger, to be modified after the last evidence entry, and to contain no secret pattern known to the Groundwork guard. Each unmet condition SHALL be reported as a named completion problem.

#### Scenario: Missing section
- **WHEN** the note has no Limitations section
- **THEN** completion is refused naming the missing section

#### Scenario: Stale note
- **WHEN** the note was last modified before the final verification
- **THEN** completion is refused

#### Scenario: Secret pattern
- **WHEN** the note contains a value matching a guard secret pattern
- **THEN** completion is refused without printing the value

#### Scenario: Complete note
- **WHEN** the note meets every condition
- **THEN** completion proceeds

### Requirement: Vault configuration required
When `GROUNDWORK_NOTE_VAULTS` or `GROUNDWORK_NOTE_VAULT_MAP` is missing or invalid, or the task's repository maps to no configured vault, completion SHALL be refused with the reason.

#### Scenario: Configuration unset
- **WHEN** `GROUNDWORK_NOTE_VAULTS` is not set
- **THEN** completion is refused naming the missing configuration

#### Scenario: Work note in the personal vault
- **WHEN** a repository mapped to the work vault records a note under the personal vault
- **THEN** completion is refused

#### Scenario: Link to the other vault
- **WHEN** the note contains an `obsidian://` link naming the other configured vault
- **THEN** completion is refused

### Requirement: Vault unavailable blocks completion
When the configured vault cannot be read, completion SHALL be refused and the task SHALL stay DOCUMENTING.

#### Scenario: Vault missing
- **WHEN** the vault root does not exist
- **THEN** the task stays DOCUMENTING with the reason
