## ADDED Requirements

### Requirement: M0 exit report
M0 SHALL produce an evidence report containing the runtime inventory, the C ID reuse map, per-test results and explicit limitations, each with source and environment.

#### Scenario: Per-client results
- **WHEN** a control is tested
- **THEN** CLI and Desktop results are recorded separately with client version, and an untestable client is marked UNSUPPORTED or NOT TESTED, never PASS

#### Scenario: No overclaim
- **WHEN** a path cannot be made fail-closed (Stop/TaskCompleted crash, mod override, disabled hooks)
- **THEN** the report lists it as a limitation and does not call that path enforced

#### Scenario: Safe negative tests
- **WHEN** a dangerous action is tested
- **THEN** the test uses an inert command, disposable repo, mock remote or synthetic secret, and no live prohibited operation occurs
