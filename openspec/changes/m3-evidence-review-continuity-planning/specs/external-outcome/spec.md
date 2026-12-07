# Spec Delta: external-outcome

## ADDED Requirements

### Requirement: Declared outcomes
A task plan SHALL declare its applicable outcomes in `## Outcome` as `pr: merged` and `check: <command>` for each deployment or runtime verification. When a task uses a PR route and declares no PR outcome, the outcome SHALL be `pr: merged`. An opened, validated PR SHALL move the task to AWAITING_EXTERNAL and SHALL NOT make it DONE.

#### Scenario: Default outcome
- **WHEN** a MATERIAL task opens a PR and its plan has no `## Outcome`
- **THEN** its required outcome is `pr: merged`

#### Scenario: PR opened
- **WHEN** a validated PR is opened
- **THEN** the task is AWAITING_EXTERNAL, not DONE

### Requirement: PR identity and read-back
Groundwork SHALL record a created PR as repository, number, URL and head commit. A PR outcome SHALL be met only by an observed read-back: the output of `gh pr view <number> --repo <repo> --json state,headRefOid,mergedAt` for the recorded PR, where `headRefOid` equals the reviewed commit and `mergedAt` is set. A CLI flag SHALL NOT satisfy an outcome.

#### Scenario: Head commit differs
- **WHEN** the read-back shows a `headRefOid` other than the reviewed commit
- **THEN** the outcome is not met and the reason names both commits

#### Scenario: PR still open
- **WHEN** the read-back state is OPEN
- **THEN** the outcome is not met and the task stays AWAITING_EXTERNAL

### Requirement: No DONE with an outcome pending
The AWAITING_EXTERNAL → VERIFYING transition and DONE SHALL require every declared outcome to be met, and DONE SHALL also require the verified note. A PR not yet merged, or a declared deployment or runtime check not yet passed, SHALL leave the task AWAITING_EXTERNAL. A failed declared outcome check SHALL set the task BLOCKED with the reason.

#### Scenario: PR pending
- **WHEN** completion is attempted while the PR read-back is missing
- **THEN** completion is refused and the task stays AWAITING_EXTERNAL

#### Scenario: Runtime check failed
- **WHEN** the declared `check:` command fails after the PR read-back
- **THEN** the task is BLOCKED and never DONE
