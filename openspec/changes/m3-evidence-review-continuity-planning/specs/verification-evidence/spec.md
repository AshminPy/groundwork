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

### Requirement: Compound runs without the runner are unknown
A declared command run inside `;`, `|` or `||` without the runner SHALL be recorded as an unattributed run with `ok: null` (unknown), whatever the exit status of the compound command. Groundwork SHALL NOT infer an individual command's success or failure from an ambiguous compound result. An unknown run SHALL NOT count as a pass or as a first-pass failure. A command chained only with `&&` SHALL be counted as in M2.

#### Scenario: Failing piped run
- **WHEN** `python3 -m unittest -q | tail -3` fails as a tool call without the runner
- **THEN** an entry with `attributed: false` and `ok: null` is recorded, the check is not passed and no first-pass entry is added

#### Scenario: Successful piped run
- **WHEN** the same compound command succeeds without the runner
- **THEN** an entry with `ok: null` is recorded and the check is still not passed

### Requirement: The runner cannot bypass controls
The runner SHALL execute the declared command as an argument vector without a shell. The push guard and the task gate SHALL evaluate the command after `groundwork task check <KEY> --` exactly as if it were run directly.

#### Scenario: Wrapped force push
- **WHEN** `groundwork task check A1-1 -- git push --force origin main` is attempted
- **THEN** the push guard denies it

#### Scenario: Wrapped edit before approval
- **WHEN** a MATERIAL task has no approval and a runner-wrapped command edits a file
- **THEN** the approval gate denies it

### Requirement: First-pass failures are retained
Groundwork SHALL keep an append-only, uncapped `first_pass` list on the task. It SHALL add an entry for the first failing attributed declared run (runner or standalone) after approval at each fingerprint. A later pass, a re-review or the evidence cap SHALL NOT remove an entry.

#### Scenario: Repaired failure
- **WHEN** a declared check fails, is fixed and then passes
- **THEN** `first_pass` still contains the failing run
