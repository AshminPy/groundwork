# Spec Delta: usage-telemetry

## MODIFIED Requirements

### Requirement: Fail-open, never blocking
The hook SHALL never block and SHALL print nothing on stdout. Malformed input SHALL leave the task unaffected with exit 0. An unreadable transcript SHALL still record with empty observed facts. An unwritable path or any other exception SHALL leave the task unaffected, but the hook SHALL report it on stderr and exit 1, a non-blocking status that Claude Code shows as a hook-failed notice. `GROUNDWORK_TELEMETRY=off` SHALL disable recording.

#### Scenario: Unwritable path
- **WHEN** the telemetry path cannot be created
- **THEN** the hook exits 1 with the failure on stderr, nothing on stdout, and the task completes normally

#### Scenario: Malformed input
- **WHEN** the hook input is not JSON
- **THEN** the hook exits 0 with no output
