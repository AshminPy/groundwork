## ADDED Requirements

### Requirement: Verification evidence belongs to the tested repository and code
The task gate SHALL record a test run or declared verification only for open tasks of the repository or worktree the
command ran in, and only when it is certain that the files did not change after the run within the same command. When
either cannot be determined, it SHALL record nothing and say why, without blocking the command.

#### Scenario: Test in another repository
- **WHEN** a session in repository A runs `cd ../B && python3 -m pytest` and it passes
- **THEN** no evidence is recorded for A's open task

#### Scenario: Change after the test
- **WHEN** `python3 -m pytest && sed -i '' s/a/b/ app.py` passes and changes `app.py`
- **THEN** the run is not recorded as evidence for the changed code

#### Scenario: Monorepo subdirectory
- **WHEN** `cd services/api && python3 -m pytest` passes inside the same repository
- **THEN** the run is recorded for that repository's open task

#### Scenario: Read-only follow-up
- **WHEN** `python3 -m pytest && git status` passes and no file changes
- **THEN** the run is recorded

### Requirement: Migration acknowledgement
Installing over Groundwork 2.7.x, or over a newer version outside the 2.8 line, SHALL list the capabilities that will be
removed and SHALL proceed only after explicit acknowledgement; without it, nothing SHALL be changed.

#### Scenario: No acknowledgement
- **WHEN** the installed version is 2.7.0, there is no terminal, and `GROUNDWORK_ACCEPT_REMOVALS` is unset
- **THEN** the install exits non-zero and the installed files are unchanged

#### Scenario: Upgrade from 2.6
- **WHEN** the installed version is 2.6.0
- **THEN** no acknowledgement is asked
