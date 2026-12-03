## ADDED Requirements

### Requirement: Contract before file changes
A Task bound to the session SHALL NOT change files with the file tools until its contract validates, except in exempt paths.

#### Scenario: Edit before contract
- **WHEN** a session with an active Task runs Edit, Write, MultiEdit or NotebookEdit on a repository file and the contract is missing or invalid
- **THEN** the gate denies the call and names each missing contract element

#### Scenario: Exempt path
- **WHEN** the same session writes the contract, an auto-memory note, a plan-mode plan, the scratchpad or an Obsidian vault outside any repository
- **THEN** the call is not denied by the contract

#### Scenario: Git's own data
- **WHEN** a file tool writes inside a `.git` directory, a worktree's git dir or a bare repository
- **THEN** the call is denied or asks the owner, never allowed silently

### Requirement: Shell commands are not judged by their text
The core layer SHALL NOT refuse a shell command because of its text, and SHALL report a repository change a shell command made while the Task's contract was incomplete.

#### Scenario: Write through an interpreter
- **WHEN** `python3 -c` writes a file in the Task repository while the contract is incomplete
- **THEN** the call runs, the change is recorded as an Out-of-contract change, and the next reply is blocked until it reports the change

#### Scenario: No change
- **WHEN** a shell command changes nothing in the Task repository
- **THEN** nothing is reported

### Requirement: Claims backed by output
Replies SHALL NOT claim pushed, merged, tests pass, plan ran, done, fixed or verified without supporting session output.

#### Scenario: Unsupported done claim
- **WHEN** a reply says "Done." after a code edit with no test, plan or contract check succeeding after it
- **THEN** the reply is blocked naming the claim and the evidence needed

#### Scenario: Negated claim
- **WHEN** a reply says "It is not fixed yet."
- **THEN** the reply is not blocked

### Requirement: Done rules
Completion SHALL require a valid contract, every plan check passing on the current fingerprint, and no changed file outside the plan except documentation.

#### Scenario: Stray file
- **WHEN** completion is requested and a changed file is named by no plan step
- **THEN** completion is refused naming the file

### Requirement: Risk from changes
A Task SHALL become MATERIAL with high risk when its edits or commands touch IAM, security groups, firewall or network resources; documentation files SHALL NOT raise risk.

#### Scenario: Failed IAM command
- **WHEN** a shell command creating an IAM role fails part-way
- **THEN** the Task is MATERIAL with high risk

### Requirement: Review rules
A reviewer SHALL be identified by `subagent_type` only, SHALL be launched only after the plan checks pass, SHALL NOT edit files, and a review during which the repository changed SHALL NOT count.

#### Scenario: Repository changed during review
- **WHEN** the Task repository's state differs after a review subagent returns
- **THEN** the review is not recorded, the owner is told, and the next reply must report the change

### Requirement: Context bound to the session
Injected tasks and briefs SHALL belong to the session's own Tasks.

#### Scenario: Unrelated task
- **WHEN** a session starts in a repository with open Tasks it never received
- **THEN** the snapshot shows them only as a count and no brief from them is injected

### Requirement: Off switches
Each piece SHALL have an off switch honoured only inside hook processes and logged when used.

#### Scenario: CLI ignores the switch
- **WHEN** `groundwork task complete` runs with `GROUNDWORK_CONTRACT=off`
- **THEN** completion still requires a valid contract
