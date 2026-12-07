# Spec Delta: quality-metrics

## ADDED Requirements

### Requirement: Task metrics record with sources
On each terminal transition (DONE, CANCELLED, BLOCKED, and PARTIAL at Stop) Groundwork SHALL append a local metrics record with the task key, tier, outcome, elapsed time, verification counts (passed, failed, unattributed), review rounds, first-pass failures, owner prompts after approval, compaction events and token usage. Each value SHALL carry its source (ledger, transcript or hook) or be `unknown`. Groundwork SHALL NOT record cache hits, quota, account-wide totals or accuracy scores, and SHALL NOT export metrics.

#### Scenario: Tokens not exposed
- **WHEN** the transcript has no usage fields
- **THEN** tokens are `unknown`

#### Scenario: Corrected defect
- **WHEN** a task had a MUST_FIX review that was fixed before DONE
- **THEN** the record counts one first-pass failure

#### Scenario: Reconciliation
- **WHEN** the metrics record is compared with the task ledger
- **THEN** verification counts, review rounds and outcome match
