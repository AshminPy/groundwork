## ADDED Requirements

### Requirement: Project plans run on the workflow engine
The engine SHALL accept a project plan (a workflow definition with `"kind": "plan"`, an `objective` and a `scope`) and run it with the same claims, leases, gates and recovery as a predefined definition. Predefined definitions SHALL validate and run unchanged.

#### Scenario: A valid plan starts
- **WHEN** `groundwork workflow start --plan <file> --task KEY` names a valid plan
- **THEN** a run starts, records the plan's base commit (HEAD when the plan names none), copies the plan into the ledger, and every step whose needs are met is READY

#### Scenario: Predefined workflows are unaffected
- **WHEN** `groundwork workflow validate` runs
- **THEN** every existing definition is reported valid

### Requirement: Plan graphs are validated deterministically before execution
A plan SHALL be rejected before any run starts when it has duplicate step ids, an unknown dependency, a cycle, a step without acceptance criteria, an invalid acceptance command, a missing objective or scope, a file outside the scope, an isolated (background or team) step without declared files, or two steps that can run concurrently and declare overlapping files.

#### Scenario: Concurrent file ownership conflict
- **WHEN** two steps with no dependency path between them both declare `src/a/x.py` (or globs that overlap)
- **THEN** `groundwork workflow plan validate` exits 1 naming both steps, and `start --plan` refuses to start

#### Scenario: Ordered steps may share files
- **WHEN** one of the two steps needs the other
- **THEN** the plan is valid

### Requirement: Steps record where they execute
A claim SHALL record the step's execution facts: role, mode, absolute worktree path, branch, base SHA and native session id, defaulting role and mode from the plan step. Every transition log entry SHALL carry a unique operation id.

#### Scenario: Malformed execution facts are refused
- **WHEN** a claim gives a relative worktree path or a base SHA that is not hexadecimal
- **THEN** the claim is refused and the step stays READY
