# Spec Delta: effective-instructions

## ADDED Requirements

### Requirement: Instruction loading cause confirmed by controlled test
Before M2 behavioural acceptance, a controlled test on the isolated profile, on CLI and Desktop, SHALL record loaded instruction files with an `InstructionsLoaded` recorder for: cwd under `$HOME` without exclusion, cwd under `$HOME` with the exclusion, and cwd outside `$HOME`. Earlier evidence rows from sessions that loaded the live instructions SHALL be listed; behavioural rows SHALL be retested, and hook-enforcement rows SHALL NOT be retested.

#### Scenario: Cause confirmed
- **WHEN** the three cases run on CLI and Desktop
- **THEN** the live `~/.claude/CLAUDE.md` loads as a Project instruction only in the first case

#### Scenario: Affected evidence
- **WHEN** an earlier behavioural row ran with the live instructions loaded
- **THEN** it is retested and the new result replaces it in the M2 report

### Requirement: Test sessions record their effective instructions
Every M2 runtime acceptance run SHALL record the instruction files the session loaded (path, memory type, load reason), and the acceptance row SHALL list them. A behavioural result from a run that loaded instruction files outside the isolated profile and the fixture SHALL NOT be reported as Groundwork behaviour.

#### Scenario: Recorded instruction set
- **WHEN** an acceptance run starts in a fixture outside `$HOME`
- **THEN** its record lists the profile's `rules/groundwork/core.md` and the fixture's files only

### Requirement: The isolated profile excludes the live user instructions
When Groundwork is installed with `CLAUDE_CONFIG_DIR` different from `~/.claude`, the installer SHALL add `<HOME>/.claude/CLAUDE.md` to that profile's `claudeMdExcludes` without touching the live configuration, and uninstall SHALL remove only the entry it added.

#### Scenario: Session under HOME on the isolated profile
- **WHEN** a session on the isolated profile starts under `$HOME`
- **THEN** the live `~/.claude/CLAUDE.md` is not loaded

#### Scenario: Live configuration untouched
- **WHEN** the isolated install runs
- **THEN** the live `~/.claude` checksum snapshot is unchanged
