# Spec Delta: enforcement-boundaries

## ADDED Requirements

### Requirement: Five mandatory outcomes at their operation boundaries
Groundwork SHALL enforce, through one shared check per outcome in the existing hook library: (1) no covered write before approval (`plan-approval`); (2) unauthorized or prohibited operations keep the M0 ask/deny rules and the push guard unchanged (scope-gate denials deferred after Core, an explicit limit); (3) a dependent operation SHALL be refused while its prerequisite has not passed on the current fingerprint (review after verification, PR after review, DONE after PR or declared external references); (4) no pull request before validation and review; (5) no DONE without required proof and a recorded note reference. A covered check SHALL deny natively and SHALL never synthesise an approval.

#### Scenario: Dependent action skipped
- **WHEN** no declared verification has passed on the current fingerprint and Claude runs `gh pr create`
- **THEN** the call is denied naming the missing verification

#### Scenario: Prohibited push unchanged
- **WHEN** Claude runs `git push --force origin feature` in an approved task
- **THEN** the M0 push guard blocks it as before

### Requirement: No pull request, draft or ready, before validation and review
`gh pr create` with or without `--draft`, `gh pr new`, `gh pr ready`, `gh api` POST to `/repos/*/pulls`, and MCP tools named `mcp__*__create_pull_request` SHALL be denied unless the repository has a bound task with current authority (approval or bounded request), every declared verification passed at the fingerprint of the commit the pull request carries, and a valid review of that fingerprint reports Must-fix 0. That commit SHALL be resolved from the requested target: a `--repo` value SHALL name this worktree's origin repository, a `--head` value SHALL be a local branch of this worktree (an `OWNER:` prefix SHALL name the origin owner), no `--head` SHALL mean the current branch (a detached HEAD SHALL be denied), and the branch on origin, read from origin at the time of the call (not a cached remote-tracking ref), SHALL be at the same commit; a current branch that tracks another remote, a branch missing on origin, or an origin that cannot be read SHALL be denied. A revision that does not resolve SHALL be denied and SHALL NOT fall back to HEAD. Routes whose repository and head the gate does not match to the reviewed commit (`gh api` POST to pulls, MCP `create_pull_request`, `gh pr ready <PR>`) SHALL be denied with the supported route (`gh pr create` from the task's worktree, on the pushed branch that holds the reviewed commit). A pull-request route the gate cannot parse SHALL be denied with the reason. An error while validating a pull request SHALL deny, never fall back to a permission prompt. `gh pr edit` and `gh pr comment` SHALL NOT be gated.
A command that creates a commit and opens a pull request in one step SHALL be denied, because the commit it would carry does not exist yet; the reason SHALL say to commit first and then open the pull request, and SHALL state whether the working tree's verification and review are current. A pull request whose head lacks a verified working-tree change SHALL be denied saying the commit is missing. These denials SHALL NOT change recorded evidence.

#### Scenario: Chained commit and pull request
- **WHEN** the working tree is verified and reviewed and Claude runs `git add -A && git commit -m x && git push && gh pr create`
- **THEN** the command is denied saying to commit first, the evidence is reported current, and after `git commit` and `git push` a separate `gh pr create` is allowed without re-running the checks

#### Scenario: Premature draft PR
- **WHEN** no review exists and Claude runs `gh pr create --draft --fill`
- **THEN** the call is denied with the same reason as a ready PR

#### Scenario: API route
- **WHEN** Claude runs `gh api repos/o/r/pulls -X POST -f head=feat -f base=main`, with or without a valid review
- **THEN** the call is denied and the reason names `gh pr create` as the supported route

#### Scenario: MCP route
- **WHEN** Claude calls an MCP `create_pull_request` tool, with or without a valid review
- **THEN** the call is denied and the reason names `gh pr create` as the supported route

#### Scenario: Evidence for one branch or repository
- **WHEN** branch `feat` is verified and reviewed and Claude runs `gh pr create` with `--head` naming another branch, a branch that is not local, another owner's fork, or `-R` naming another repository, or `feat` on origin is at another commit or missing while the cached upstream still matches, or origin cannot be read
- **THEN** each call is denied without falling back to HEAD, recorded evidence is unchanged, and `gh pr create` for `feat` is still allowed

#### Scenario: Error in the check
- **WHEN** validating a `gh pr create` call raises an error
- **THEN** the call is denied and no permission prompt is shown

#### Scenario: Validated PR
- **WHEN** verifications passed and an allowlisted reviewer approved the head commit's fingerprint
- **THEN** `gh pr create` runs without a prompt

### Requirement: DONE only through the validated transition
DONE SHALL be reachable only through `transition(DONE)`, requiring every `tasks.md` box checked, every declared verification passed on the current fingerprint after the last sensitive operation, the latest valid review of that fingerprint with Must-fix 0 (when required), and a recorded `note_ref` whose file exists and names the task key. Assistant text, native task status and hook silence SHALL never set DONE.

#### Scenario: Completion without note
- **WHEN** all evidence passed but no note reference is recorded
- **THEN** completion is refused naming the missing note

#### Scenario: Misleading completion message
- **WHEN** Claude writes "All done" and stops with no valid review
- **THEN** the status is not DONE

### Requirement: Stop gate blocks at most once per unchanged condition
The Stop gate SHALL read the ledger only. It SHALL block when a bound open task claims to be finished (every `tasks.md` box checked, or status CHECKING, VERIFYING or DOCUMENTING) without DONE evidence and is not BLOCKED or AWAITING_EXTERNAL, storing a digest of task, fingerprint and reason. When `stop_hook_active` is true and the digest is unchanged, it SHALL allow the stop, record outcome PARTIAL, keep the last verified status and add context that the task is not DONE. Mandatory requirements SHALL NOT be waived.

#### Scenario: Honest blocker
- **WHEN** a finished-looking task lacks a review because the reviewer cannot run and Claude records a blocker
- **THEN** the Stop is allowed and the status reads BLOCKED

#### Scenario: Repeated stop without change
- **WHEN** the gate blocked once and Claude stops again with nothing changed
- **THEN** the stop is allowed, the outcome is PARTIAL, and the task is not DONE

#### Scenario: Missing interpreter at Stop
- **WHEN** the review gate cannot start
- **THEN** the shell fallback blocks the Stop as in M0
