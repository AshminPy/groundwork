## ADDED Requirements

### Requirement: Destructive work is bound to its approved targets
Covered destructive commands SHALL run only through `groundwork task guard`, which records exact targets and a verified backup before asking, compares the targets again after approval, and runs only the recorded command once. A backup SHALL be mandatory for valuable work and nothing SHALL skip it. The runner SHALL refuse any operation it does not support.

#### Scenario: Target changed while waiting
- **WHEN** a target changes between preparation and execution
- **THEN** nothing runs and new approval is needed

#### Scenario: Broad prune
- **WHEN** one dead worktree record was approved and two exist
- **THEN** nothing runs

#### Scenario: Backup fails
- **WHEN** a target has unsaved work and the backup cannot be verified
- **THEN** nothing runs

#### Scenario: Skipping the backup
- **WHEN** a target holds valuable work and Claude asks to run without a backup
- **THEN** it is refused, whatever was approved

#### Scenario: Nothing to lose
- **WHEN** the targets hold no valuable work
- **THEN** no backup is made and the prompt says so

#### Scenario: Unsupported operation
- **WHEN** the command is not a supported form with literal targets
- **THEN** the runner refuses it
