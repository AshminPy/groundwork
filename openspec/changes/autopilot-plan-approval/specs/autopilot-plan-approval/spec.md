## ADDED Requirements

### Requirement: Autopilot workflows need the owner's approval of the current plan
A pr-feedback workflow started with `"origin": "autopilot"` SHALL NOT enter `fixing`, `verifying` or
`awaiting_approval`, push, publish or finish until the owner has approved its current plan revision, and any new plan
text SHALL void an earlier approval.

#### Scenario: Plan submitted
- **WHEN** the session runs `groundwork workflow plan <ID> --file <F>`
- **THEN** the workflow records the text with revision sha256(text)[:16] and moves to `awaiting_plan_approval`

#### Scenario: Changed plan
- **WHEN** an approved workflow submits a different plan text
- **THEN** the new revision is unapproved, the state is `awaiting_plan_approval`, and a decision naming the old revision is refused with `stale_revision`

#### Scenario: Owner decisions
- **WHEN** the owner approves, requests changes to, or rejects the current revision
- **THEN** the workflow moves to `fixing`, to `investigating` with the note returned by `context`, or to `cancelled` with `cancel_reason` `plan_rejected`

#### Scenario: Manual workflow
- **WHEN** a workflow is started without `origin`
- **THEN** its record, projection, brief, states and gate decisions are the same as in release 2.9.3

### Requirement: Claude cannot record a plan decision or start Autopilot
The task gate SHALL deny, in every session and permission mode, any Bash or Monitor command that runs
`groundwork workflow plan-decision` or `groundwork autopilot start|enroll|unenroll`, while plain readers that only
mention them and `groundwork autopilot pause|stop` SHALL pass.

#### Scenario: Self-approval attempt
- **WHEN** a Claude session runs `groundwork workflow plan-decision` directly, through python, a wrapper, xargs, find -exec, eval, a shell string, a substitution, a shell script, python code naming it, or with the verb held in a variable
- **THEN** the gate denies the call

#### Scenario: Herdr routes
- **WHEN** a Claude session runs Herdr's `collect.py` with `--plan-decision` or an `--autopilot-start|enroll|unenroll` flag, or writes a `cloudops/*-request.json` file
- **THEN** the gate denies the call

#### Scenario: Tripwire
- **WHEN** `groundwork workflow plan-decision` runs with `CLAUDECODE` or `GROUNDWORK_AUTOPILOT` in its environment
- **THEN** it refuses with `owner_only` and changes nothing

#### Scenario: Counter-examples
- **WHEN** a session runs `grep -n plan-decision docs/WORKFLOWS.md`, `groundwork workflow plan-show`, or `groundwork autopilot pause`
- **THEN** the gate does not deny it

### Requirement: Edits are locked until the plan is approved
While an Autopilot workflow is active in a worktree and its current plan revision is not approved, the task gate
SHALL deny Edit, Write, MultiEdit and NotebookEdit on paths in that worktree and every command there that may change
state, and SHALL allow them again once the owner approves.

#### Scenario: Before and after approval
- **WHEN** a session edits `app.py` or runs `touch x` in the worktree before approval, and again after approval
- **THEN** the first calls are denied and the later calls are not

### Requirement: Autopilot state is never written by a session, and Pause blocks push
The task gate SHALL deny direct writes to `$CLAUDE_CONFIG_DIR/groundwork/autopilot/` and the task ledger, and SHALL
deny workflow push and publish in a session with `GROUNDWORK_AUTOPILOT=1` unless Autopilot's state is `running`.

#### Scenario: Paused
- **WHEN** Autopilot's state file says `paused`, says `stopped`, is missing or is unreadable, and an Autopilot session runs `groundwork workflow publish`
- **THEN** the gate denies it, while a manual session still gets the native prompt

### Requirement: Autopilot owns its running workflows
`workflow resume` and `workflow cancel` SHALL refuse an Autopilot workflow with `autopilot_owned` while Autopilot's
state is `running` or `paused`, and SHALL leave manual workflows unchanged.

#### Scenario: Manual resume while Autopilot runs
- **WHEN** the owner runs `workflow resume` or `workflow cancel` on an Autopilot workflow while `state.json` says `running` or `paused`
- **THEN** the command refuses with "Autopilot owns this workflow; stop Autopilot first" and changes nothing
