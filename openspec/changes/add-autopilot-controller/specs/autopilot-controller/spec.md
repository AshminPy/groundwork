## ADDED Requirements

### Requirement: Autopilot runs only in an isolated profile after a fail-closed preflight
The controller SHALL refuse every state-changing verb unless `CLAUDE_CONFIG_DIR` names a profile other than
`~/.claude`, and SHALL refuse `start` and return no launch from `next` while any preflight check fails.

#### Scenario: No isolated profile
- **WHEN** `CLAUDE_CONFIG_DIR` is unset or resolves to `~/.claude`
- **THEN** start, enroll, unenroll, launched and released are refused and nothing is written

#### Scenario: A preflight check fails
- **WHEN** a loaded settings file sets `disableAllHooks`, registers a `PermissionRequest` hook, an enrolled worktree's settings add hooks, permissions, plugins or environment, a mandatory
  PreToolUse hook is missing, a credential variable is set, the profile is not a `/login` profile, or an enrolled
  repository is not disposable
- **THEN** `start` is refused with the reason and `next` returns `action: none`

### Requirement: One writer and no duplicate launch
`next` SHALL return at most one launch, and SHALL return none while any Autopilot workflow holds a live lease or an
unconfirmed launch offer. `launched` SHALL be refused without a current offer or while a live lease exists.

#### Scenario: Second call while the first launch is pending
- **WHEN** `next` returned a launch and no `launched` was recorded yet
- **THEN** a second `next` returns `action: none`

### Requirement: Bounded recovery of interrupted sessions
An active workflow with no live lease that is not waiting on the owner SHALL get a resume launch at most once per 10
minutes and at most 3 times, then SHALL be marked blocked for the owner. Workflows that are cancelled, failed or
waiting on the owner SHALL NOT be relaunched.

#### Scenario: Interrupted session with a known session id
- **WHEN** the lease was released and the transcript has not changed for 20 minutes
- **THEN** `next` returns `claude --resume <uuid> --permission-mode auto` with an empty task

#### Scenario: Resume limit reached
- **WHEN** three resume launches did not finish the workflow
- **THEN** the workflow is blocked with "Needs owner" and no further launch is returned

### Requirement: Pending permission prompt in the projection
The hook SHALL record `pending.kind = permission` for an Autopilot session's permission prompt and clear it on the
next tool result or when the lease is released.

#### Scenario: Prompt then tool result
- **WHEN** a `Notification` with `notification_type: permission_prompt` arrives, then a `PostToolUse`
- **THEN** the projection shows `permission` after the first and `none` after the second
