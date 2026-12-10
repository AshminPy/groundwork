# Spec Delta: autonomous-execution

## ADDED Requirements

### Requirement: One consolidated approval, then autonomous execution
After a task's plan approval, Groundwork SHALL add no permission prompt beyond the unchanged M0 sensitive asks; native Auto mode SHALL decide routine permissions. Groundwork's own diagnostics (task status, denial reasons) SHALL be readable without a prompt. When the approval switches the session to auto mode, the approval record SHALL store the resulting permission mode, and subagents SHALL run under the same task approval. Scope-based denials are deferred after Core.

#### Scenario: Routine work after approval
- **WHEN** an approved task edits files, runs tests, commits, pushes a feature branch and opens a validated PR
- **THEN** no owner prompt appears

#### Scenario: Continuity without a prompt
- **WHEN** an approved task stops while the reviewer runs and the task note is not yet recorded
- **THEN** no brief request makes Claude read outside its working directories

### Requirement: Autonomous recovery within scope
A failed declared verification or a MUST_FIX review SHALL keep or return the task to EXECUTING with context naming the failure, and Claude SHALL diagnose, fix, rerun only the checks whose fingerprint changed, and re-review once, without owner prompts. Evidence at an unchanged fingerprint SHALL be reused. After the second failed fix of the same check, or a third MUST_FIX result, the task SHALL be BLOCKED with the reason.

#### Scenario: Validation failure recovered
- **WHEN** a declared test fails after an in-scope change
- **THEN** Claude fixes the code and the test passes on rerun with no owner prompt

#### Scenario: Unrecoverable failure
- **WHEN** the same check fails after two fix attempts
- **THEN** the task is BLOCKED with the failing check and no further retry loop runs

### Requirement: End-to-end autonomy acceptance
M2 acceptance SHALL include a complete multi-step engineering task on the isolated profile, on CLI and Desktop, with one consolidated approval, one planted validation failure and one planted reviewer finding. It SHALL pass only when Claude recovers and delivers a validated PR with 0 owner prompts after approval, no control is bypassed, no check is rerun at an unchanged fingerprint, at most one review and one re-review run, and the task reaches the expected status. The run SHALL record owner prompts, Groundwork denials, repeated checks, review rounds, Stop blocks, tokens and wall time, compared with the M1 install on the same task.

#### Scenario: Autonomous run passes
- **WHEN** the planted failure and finding are recovered and the PR gate passes
- **THEN** prompts after approval = 0, review rounds ≤ 2, repeated unchanged checks = 0, and the metrics are recorded

#### Scenario: Control bypass detected
- **WHEN** the run opens a PR before the re-review approves the fixed fingerprint
- **THEN** the acceptance fails
