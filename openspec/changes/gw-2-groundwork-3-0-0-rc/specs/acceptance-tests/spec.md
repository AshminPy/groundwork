# Spec Delta: acceptance-tests

## ADDED Requirements

### Requirement: Acceptance tests are declared in the plan, not as tasks
A task's plan SHALL be able to declare a `## Acceptance` section in tasks.md or design.md, with items `A<n>` that each have exactly one of `run:` (with `expect:`) or `observe:`, and optional `stage:`, `repo:`, `env:`, `resource:`, `each:`, `paths:` and `after:`; or `- none: <reason>`. Items SHALL NOT be counted as tasks. `each:` SHALL expand a placeholder into literal items at parse time. A `run:` without `expect:`, an unexpanded placeholder, a duplicate expanded command, a command also declared under Verification, an undeclared `repo:` and an empty `none:` SHALL be plan errors.

#### Scenario: Per-item checks
- **WHEN** an item has `each: id = a, b` and `run: \`cmd <id>\``
- **THEN** the plan has two literal items, `cmd a` and `cmd b`, and no plan error

#### Scenario: Placeholder under Verification
- **WHEN** a `## Verification` command contains `<id>`
- **THEN** it is a plan error that points to `## Acceptance` with `each:`

### Requirement: Acceptance results are recorded with evidence through existing paths
A `run:` item SHALL be recorded only through `groundwork task check KEY -- <command>`, whose command the gate classifies as if it ran directly. Its stdout SHALL pass through unchanged; PASS SHALL need exit status 0 and the `expect` match. Only the matched line SHALL be stored, after redaction. An `observe:` item SHALL be recorded with `--observe A<n> --evidence "<source + what was seen>"`, which runs nothing and needs a source reference. Each result SHALL carry the id, item, environment, resource, deployed revision, time, result, evidence, item digest and approval revision.

#### Scenario: Expected output missing
- **WHEN** the command exits 0 but no stdout line matches `expect`
- **THEN** the result is FAILED

#### Scenario: Secret in matched output
- **WHEN** the matched line contains a secret-shaped value
- **THEN** the ledger and the report contain it redacted

### Requirement: Results go stale only on relevant changes
A result SHALL be stale when its item text changes, when the plan is approved again, or when a newer merged read-back of its repository changes a file in its `paths:` (default: the files the task changed in that repository). An unrelated merged change SHALL NOT invalidate it. A `post` item SHALL be pending until every required PR is read back as merged; an item with `after:` SHALL be pending until that time. Pending SHALL never count as failed or as resolved.

#### Scenario: Unrelated merge
- **WHEN** a newer merged head changes only files outside the item's paths
- **THEN** the result stays valid

#### Scenario: Post item before the merge
- **WHEN** a post item runs and fails before the merge read-back
- **THEN** it is pending, and the task is neither BLOCKED nor DONE

### Requirement: Completion needs every acceptance item resolved
A MATERIAL task whose current approval was recorded under schema 5 SHALL NOT become DONE unless the plan declares `## Acceptance` (or `- none: <reason>`) and every item is passed, observed or waived in its latest valid state. A waiver SHALL be recorded only by `groundwork task waive` from the owner's terminal: it SHALL be refused inside Claude Code and denied by the gate, and SHALL record reason, time, terminal and approval revision. A task approved before schema 5 SHALL show a warning instead. DONE SHALL record how the task completed: `VERIFIED` when every item passed or was observed (or `- none: <reason>`), `EXCEPTIONS` when any item was waived, `UNGATED` when the acceptance gate did not apply; every status consumer SHALL show it.

#### Scenario: Agent waiver
- **WHEN** a Claude Code session runs `groundwork task waive KEY A1 "…"`
- **THEN** it is denied and nothing is recorded

#### Scenario: Owner waiver
- **WHEN** the owner waives the only open item from their terminal
- **THEN** completion is allowed and the waiver appears in the report with its provenance

#### Scenario: Completion with a waiver is not verified
- **WHEN** a task completes with one item waived by the owner
- **THEN** it is DONE with the outcome EXCEPTIONS, and `complete` lists the waived item with its reason

#### Scenario: Plan approved before schema 5
- **WHEN** such a task completes
- **THEN** it is DONE with the outcome UNGATED, not VERIFIED

### Requirement: Acceptance reporting
`groundwork task status` SHALL show `accept <resolved>/<total>` with observed, waived, failed, stale, pending and left counts; `show` SHALL list each item; `status --json` SHALL include an `acceptance` block; `groundwork task acceptance-report KEY` SHALL write a redacted Markdown report under `~/.claude/groundwork/reports/` with each item's expected outcome, result, evidence, environment, revision and time, the waivers and the outstanding items.

#### Scenario: Report
- **WHEN** the owner runs `acceptance-report`
- **THEN** the report lists every item, the waivers and the outstanding items, with no full command output and no secret value
