# Spec Delta: verification-evidence

## ADDED Requirements

### Requirement: Trusted check runner records declared checks
Groundwork SHALL provide `groundwork task check <KEY> -- <command>` that runs a command declared in the task plan's `## Verification`, runs it once with standard input, output and error unchanged, records the command's actual exit status, ok flag, current fingerprint, time and `source: runner` through the existing verification record, and exits with the command's own status. The runner SHALL NOT retry, schedule, capture or alter output. It SHALL refuse a command that is not declared and record nothing.

#### Scenario: Runner inside a pipeline
- **WHEN** `groundwork task check A1-1 -- python3 -m unittest -q | tail -3` runs and the tests fail
- **THEN** a failing verification for `python3 -m unittest -q` at the current fingerprint is recorded

#### Scenario: Undeclared command
- **WHEN** the runner is given a command that is not in `## Verification`
- **THEN** it exits non-zero and no evidence is recorded

### Requirement: Compound runs without the runner are unattributed
A declared command run inside `;`, `|` or `||` without the runner SHALL be recorded as an unattributed run: `ok: false` when the tool call failed, otherwise `ok: null`. An unattributed run SHALL NOT count as a pass. A command chained only with `&&` SHALL be counted as in M2.

#### Scenario: Failing piped run
- **WHEN** `python3 -m unittest -q | tail -3` fails as a tool call without the runner
- **THEN** an entry with `attributed: false` and `ok: false` is recorded and the check is not passed

#### Scenario: Successful piped run
- **WHEN** the same compound command succeeds without the runner
- **THEN** an entry with `ok: null` is recorded and the check is still not passed

### Requirement: First-pass failures are retained
Groundwork SHALL keep an append-only, uncapped `first_pass` list on the task. It SHALL add an entry for the first failing declared run after approval at each fingerprint, attributed or not. A later pass, a re-review or the evidence cap SHALL NOT remove an entry.

#### Scenario: Repaired failure
- **WHEN** a declared check fails, is fixed and then passes
- **THEN** `first_pass` still contains the failing run
