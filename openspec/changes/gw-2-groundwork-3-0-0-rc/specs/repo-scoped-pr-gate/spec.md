# Spec Delta: repo-scoped-pr-gate

## ADDED Requirements

### Requirement: Checks are scoped to the repository whose PR they check
A `## Verification` command MAY carry `(repo: owner/name)`; an untagged command SHALL check the home repository. A tag SHALL be accepted only for the home repository or a repository declared in `## Outcome` as `pr: owner/name`; any other tag SHALL be a plan error. The PR gate, the push gate and the task's state transitions SHALL use one scoped check for the checkout's origin repository, so they give one verdict. A declared repository with zero checks of its own SHALL be refused.

#### Scenario: Another repository's check
- **WHEN** the home plan tags a check for repository B and the home repository's own checks and review pass
- **THEN** the home repository's PR is allowed

#### Scenario: Zero checks
- **WHEN** a declared repository has no tagged checks
- **THEN** its checks report "no verification declared for <repo>"

### Requirement: Repository identity is validated
A runner call SHALL refuse, and record nothing, when the command is declared for a repository other than the checkout's origin. A record of the same task key in another repository SHALL read the home plan only when that plan declares the repository as a required PR and the home approval is current; its reviews and check runs SHALL stay in its own record. A matching task key alone SHALL NOT be enough.

#### Scenario: Wrong checkout
- **WHEN** repository B's check is run from repository A's checkout
- **THEN** nothing runs and nothing is recorded

#### Scenario: Unrelated repository
- **WHEN** a repository not declared by the home plan has a record with the same key
- **THEN** it inherits no plan

### Requirement: Untracked-only differences get a precise refusal
When the working tree's checks and review pass but the commit differs from the tree only by untracked, non-ignored paths, the PR refusal SHALL name those paths and the two remedies: commit them, or exclude them locally in `.git/info/exclude`, then re-run the checks and one review. The fingerprint's treatment of untracked files SHALL NOT change.

#### Scenario: Untracked docs folder
- **WHEN** `docs/` is untracked and the review matched the tree
- **THEN** the refusal names `docs/…` and `.git/info/exclude`; after excluding it the tree and commit fingerprints match
