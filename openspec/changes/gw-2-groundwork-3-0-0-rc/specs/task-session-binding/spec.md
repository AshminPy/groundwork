# Spec Delta: task-session-binding

## ADDED Requirements

### Requirement: One engineering task per session
A session that owns an open task SHALL NOT bind a second independent task. A prompt that names a different ticket as its work, or asks for new engineering work without naming the bound task, SHALL be blocked through UserPromptSubmit with the bound task's key and a new-session action. Questions, corrections, continuations and investigations of the bound task SHALL pass. A ticket key that is only referenced SHALL NOT create a task.

#### Scenario: Unrelated request in a bound session
- **WHEN** a session bound to KEY receives a prompt for new engineering work on another ticket
- **THEN** the prompt is blocked and the user sees "This session is bound to KEY" with the command to start a new session for the request

#### Scenario: Referenced ticket
- **WHEN** a prompt about the bound task mentions another ticket key only as a reference
- **THEN** no task is created and the session stays bound to KEY

#### Scenario: Question
- **WHEN** a bound session receives a general question that changes nothing
- **THEN** it is answered without rebinding

### Requirement: Attribution uses explicit session and task identity
PreToolUse attribution SHALL resolve the task owned by the session (or the subagent's bound task), not the most recently mentioned key, so an unrelated request cannot use another task's approval or evidence. A task MAY resume in a new session only when the prompt names its key with a continuation request. Sessions bound to several tasks before RC2 SHALL keep the RC1 resolution and show a warning.

#### Scenario: Recovery session
- **WHEN** a fresh session receives "continue KEY"
- **THEN** the session is bound to KEY and its approval and evidence apply

#### Scenario: Legacy multi-bound session
- **WHEN** a session was bound to two tasks under RC1
- **THEN** RC1 resolution applies and status warns about the multiple binding
