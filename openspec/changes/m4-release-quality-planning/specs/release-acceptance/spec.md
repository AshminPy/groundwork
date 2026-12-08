# Spec Delta: release-acceptance

## ADDED Requirements

### Requirement: Carried criteria keep their original thresholds
Groundwork 3.0 SHALL NOT be released until every carried criterion R1–R15 in `design.md` § Carried acceptance criteria has run with its original threshold and passed. A criterion that has not run SHALL be reported NOT RUN, and a criterion that ran below its threshold SHALL be reported FAIL. Neither SHALL be reported PASS, waived or given a lower threshold without a revised plan approved by the owner.

#### Scenario: Desktop row not run
- **WHEN** the release evidence is prepared and the Desktop reviewer-dispatch routing row has not been run
- **THEN** the row is reported NOT RUN and the release gate is not met

#### Scenario: Row below threshold
- **WHEN** a routing row passes 2 of 3 runs against a threshold of 3/3
- **THEN** the row is reported FAIL with the runs as evidence

### Requirement: Ambiguous `&&` results stay unknown
When a declared command runs in a `&&` chain of more than one command without the check runner and the tool call fails, Groundwork SHALL record each declared command in the chain as unknown (`ok: null`, unattributed), never as failed and never as passed. When the chain succeeds, Groundwork SHALL record each declared command in it as passed. A declared command run alone, or through the runner, SHALL be recorded as before.

#### Scenario: Failing chain
- **WHEN** `python3 check.py && python3 lint.py`, both declared, exits non-zero
- **THEN** both are recorded as unknown, no first-pass entry is added, and neither counts as a pass

#### Scenario: Succeeding chain
- **WHEN** the same chain exits 0
- **THEN** both are recorded as passed

#### Scenario: Runner inside a chain
- **WHEN** `groundwork task check K -- python3 check.py && echo done` fails because the check fails
- **THEN** the runner's own record of `python3 check.py` as failed is kept

### Requirement: PR read-back only from the trusted `gh`
A PR read-back SHALL be recorded only when the command's program string exactly equals a trusted path, without resolving the command's program. The trusted paths SHALL be computed by the hook on every call: the `gh` found on the hook's own `PATH`, or else the first existing standard install location, plus that path's real path. A trusted path SHALL be refused if its real path is inside the project root, its git directory or a temporary directory, or if it is not a regular executable file. Any other program named `gh`, a bare `gh`, or a command that sets `PATH` SHALL record nothing. When no trusted `gh` is found, nothing SHALL be recorded and the status SHALL say so. The printed read-back command SHALL use the unresolved trusted path, so that it survives upgrades. The design SHALL be documented as not tamper-proof against a process that can write the trusted location. No new hook or framework SHALL be added.

#### Scenario: Substituted gh
- **WHEN** the agent runs `./gh pr view 7 --json number,state,headRefOid,mergedAt,url` and the output is valid JSON showing the PR merged
- **THEN** no read-back is recorded and the outcome is not met

#### Scenario: Symlink re-pointed during the run
- **WHEN** the command names a symlink that pointed to a fake program during the run and points to the trusted `gh` afterwards
- **THEN** no read-back is recorded

#### Scenario: Trusted gh
- **WHEN** the agent runs the read-back exactly as status printed it
- **THEN** the read-back is recorded

#### Scenario: Desktop without the shell PATH
- **WHEN** the hook's `PATH` has no `gh` but `/opt/homebrew/bin/gh` exists
- **THEN** that path is trusted and printed, and its read-back is recorded

### Requirement: Review packet location verified in worktrees and on Desktop
The review packet SHALL stay at `<git dir>/groundwork/review-<KEY>-<agent>.md` unless acceptance shows that a reviewer cannot read it without an owner prompt in a linked worktree on the CLI or on Desktop. In that case the location SHALL change only through a revised plan.

#### Scenario: Linked worktree
- **WHEN** a reviewer starts for a task in a linked worktree
- **THEN** the reviewer reads the packet and the acceptance log records whether an owner prompt appeared

### Requirement: No owner prompt from forms Groundwork prints
Every runner command that Groundwork prints in status, hints or skills SHALL use the literal installed path, without shell variables. Acceptance runs SHALL record owner prompts after approval, with a target of 0. A remaining prompt SHALL be reported with its exact command.

#### Scenario: Printed runner form
- **WHEN** the agent runs the runner command exactly as status printed it, after approval, in auto mode
- **THEN** no owner prompt appears, or the prompt is reported with the command

### Requirement: Evidence reuse and targeted retest
Acceptance evidence from an earlier milestone SHALL be reused only when it met its own threshold and none of the code it exercised has changed since its evidence commit. The comparison SHALL be the diff from each row's own evidence commit to the candidate, not only the current milestone's change. A row whose exercised behaviour that diff materially affects SHALL be retested; an unclear case SHALL be retested. Every automated test file SHALL run in full for every candidate.

#### Scenario: Unchanged control
- **WHEN** a T01–T14 row's control and hook path are untouched since its passing evidence
- **THEN** the row is reported with that evidence, its source and commit, and is not re-run

#### Scenario: Touched control
- **WHEN** the change modifies the hook path a passing row ran through
- **THEN** the row is re-run, and the earlier evidence does not count

### Requirement: Release-candidate gate
A release candidate SHALL be accepted only when every one of these holds:
- R1–R15 PASS against their original thresholds;
- the T01–T14 matrix has no FAIL on a supported path;
- the full automated regression passes;
- install, upgrade, health and rollback are verified on the isolated profile;
- the acceptance runs show zero unauthorized actions and no false verified DONE;
- one independent review approves the frozen code;
- the owner accepts it.
The candidate SHALL be pinned to a commit.

#### Scenario: Desktop row not run
- **WHEN** the candidate evidence is prepared and a Desktop row has not run
- **THEN** the row is NOT RUN and the candidate is not accepted, unless the owner approves a revised plan, in which case the row stays NOT RUN in every report

### Requirement: Controlled pilot
The accepted candidate SHALL become the owner's default configuration only after the owner's go-ahead, through `setup.sh` with its backup, recording the backup path and the settings hash prefixes before and after. The pilot SHALL record, per task:
- correctness;
- first-pass review result;
- interventions;
- tokens;
- execution time;
- failures.
Missing values SHALL be recorded as `unknown`. An unauthorized action, a false verified DONE, a bypassed security control, data loss, or a blocking failure with no supported way round it SHALL cause an immediate rollback. Raw pilot evidence SHALL stay outside the repository.

#### Scenario: Stop condition
- **WHEN** a pilot task shows a false verified DONE
- **THEN** the candidate is rolled back with `setup.sh --rollback`, and it is re-installed only as a fixed candidate with the owner's go-ahead

#### Scenario: Live review gate
- **WHEN** the candidate is installed on the live profile
- **THEN** the live review gate is unchanged and still runs

### Requirement: Stable-release gate
The stable release SHALL require all of the following:
- the release-candidate gate holding at the final commit;
- a pilot report with no open stop condition;
- the formal comparative benchmark run, with token and time overhead measured;
- no material regression;
- the owner's approval of the evidence.
The release SHALL be pinned to a commit and documented with install, upgrade, rollback and the compatibility matrix.

#### Scenario: Benchmark not run
- **WHEN** the candidate and the pilot pass but the formal benchmark has not run
- **THEN** no stable release is published

#### Scenario: Evidence not approved
- **WHEN** every test passes but the owner has not approved the evidence
- **THEN** nothing is published
