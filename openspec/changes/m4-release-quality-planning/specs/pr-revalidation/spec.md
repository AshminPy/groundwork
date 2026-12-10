# Spec Delta: pr-revalidation

## ADDED Requirements

### Requirement: New commits to an open recorded PR need fresh validation and review
A push to the head branch of an open PR recorded for an open task SHALL be denied unless the declared checks have passed and a valid review exists at the fingerprint being pushed. The denial SHALL name the next action and SHALL NOT change the tool input. The existing PreToolUse Bash path SHALL decide. The existing PostToolUse Bash path SHALL update the recorded head only after a push that succeeded. No new hook SHALL be added.

#### Scenario: Unvalidated follow-up commit
- **WHEN** a task's PR is open, a new commit changes code, and the agent pushes the branch without re-running checks or review
- **THEN** the push is denied, naming the missing checks or review

#### Scenario: Revalidated follow-up commit
- **WHEN** the checks pass and a fresh reviewer approves at the new fingerprint, and the agent pushes
- **THEN** the push is allowed and the recorded PR head becomes the pushed commit

#### Scenario: Chained and wrapped forms
- **WHEN** the push is chained after a commit (`git commit … && git push`), wrapped (`env`, the runner), or targets the branch by refspec
- **THEN** each form is checked as the plain push is

#### Scenario: Failed push
- **WHEN** the push is allowed but the remote rejects it or it fails
- **THEN** the recorded head is unchanged

#### Scenario: Other route to the branch
- **WHEN** the branch is updated through `gh api` or a GitHub MCP tool that the PR gate does not parse
- **THEN** a merged read-back at the new head does not meet the outcome

#### Scenario: Branch without a recorded PR
- **WHEN** a branch has no recorded open PR
- **THEN** the push follows the existing M2 rules unchanged

### Requirement: DONE needs the revalidated head
DONE SHALL require each required PR's merged read-back head to equal the latest recorded head. A read-back at an older head SHALL leave the task AWAITING_EXTERNAL.

#### Scenario: Merged at a stale head
- **WHEN** the PR is merged at a head older than the latest recorded head
- **THEN** the outcome is not met
