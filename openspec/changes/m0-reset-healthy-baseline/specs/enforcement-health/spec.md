# Spec Delta: enforcement-health

## Purpose
Groundwork's mandatory controls must never fail silently: a control that cannot run blocks what it guards, advisory hooks report their failures, and the owner can see at a glance whether enforcement is healthy.

## ADDED Requirements

### Requirement: Mandatory controls fail closed
The mandatory controls SHALL block the action they guard when they cannot run. That covers an interpreter that is missing or cannot load the script, a crash, a missing or broken Groundwork module, a timeout, or invalid output. The controls are: the protected-branch push guard, the task gate (sensitive-action authorization, pull-request review check, task-ledger protection), and the material-change review gate. On a tool call, the call is denied. On finishing a turn, finishing is blocked, within Claude Code's own limit on consecutive Stop blocks. The block reason SHALL name the control and point to `groundwork doctor`.

#### Scenario: Broken interpreter on a guarded tool call
- **WHEN** the interpreter in the push guard's or task gate's hook command does not exist and Claude runs a Bash command
- **THEN** the command does not run, and the session shows that the hook failed

#### Scenario: Malformed control output
- **WHEN** a mandatory PreToolUse control exits 0 and prints output that is not a JSON object
- **THEN** the tool call is blocked (exit 2) and the reason names the control

#### Scenario: Broken Groundwork module
- **WHEN** a module the task gate imports is missing or raises at import, and Claude calls any tool
- **THEN** the tool call is blocked

#### Scenario: Broken review gate at Stop
- **WHEN** the review gate cannot run and Claude tries to finish its turn
- **THEN** finishing is blocked with a reason naming the review gate and the exit status

#### Scenario: Review evidence unreadable
- **WHEN** an uncommitted OpenSpec change has every task checked, and the transcript or the code fingerprint cannot be read
- **THEN** finishing is blocked; a pull request for a commit whose fingerprint or transcript cannot be read is denied

#### Scenario: Nothing to gate
- **WHEN** the working directory has no repository, no OpenSpec change, or nothing uncommitted
- **THEN** the review gate does not block

### Requirement: Advisory hook failures are reported, never blocking
The snapshot, brief, telemetry and reply-check hooks SHALL never block. When one fails for any reason other than unreadable input, it SHALL exit with a non-zero, non-blocking status and write the failure to stderr, so Claude Code shows a hook-failed notice. Unreadable input SHALL stay silent with exit 0.

#### Scenario: Unwritable brief directory
- **WHEN** the brief hook cannot write its file
- **THEN** it exits 1 with the error on stderr, and the session continues

#### Scenario: Malformed input
- **WHEN** an advisory hook receives input that is not JSON
- **THEN** it exits 0 with no output

### Requirement: Hook health check
Groundwork SHALL provide a health check. It SHALL execute every Groundwork hook command registered in the active `settings.json` the way Claude Code runs it, with a harmless input for its event, in an empty temporary directory and with a temporary config directory, so nothing is recorded in the real installation. A problem SHALL be reported when:
- a command does not exit 0, prints invalid JSON, or blocks the harmless input;
- its interpreter is not an absolute path, does not run, or is older than Python 3.10;
- a mandatory control is not registered, or is registered without its fail-closed setting.

#### Scenario: Healthy install at session start
- **WHEN** a session starts and every check passes
- **THEN** the health check adds nothing to the session

#### Scenario: Unhealthy install at session start
- **WHEN** a session starts and any check fails
- **THEN** the user sees a warning naming each problem and `groundwork doctor`, and Claude receives the same summary

#### Scenario: Doctor
- **WHEN** the owner runs `groundwork doctor` or `setup.sh --verify`
- **THEN** a "Hook health" row shows PASS with the number of entries run and the interpreter, or FAIL with every problem listed, and a FAIL makes the overall verification fail

#### Scenario: Mandatory control not run through the output guard
- **WHEN** a mandatory PreToolUse entry runs its control without `groundwork_guard.py`
- **THEN** the health check reports that malformed output from that control is not blocked
