# Spec Delta: guidance-evidence

## ADDED Requirements

### Requirement: M1 acceptance task set with plain Claude Code comparison
M1 SHALL be accepted on seven realistic cases: general question, read-only investigation, ambiguous requirement, small change, material change needing OpenSpec, debugging with a planted defect, and repository-specific standards discovery. Each case SHALL record expected and observed skill selection, evidence accuracy, planning quality, testing quality, unnecessary prompts and token use, with and without the plugin. Results SHALL be reported as a test matrix (requirement, scenario, expected, actual, status, evidence).

#### Scenario: Comparison recorded
- **WHEN** the cases run with the plugin and with a no-plugin baseline arm on the same model
- **THEN** the exit report shows both arms per case, with unknown values marked unknown and no general productivity claim

### Requirement: Per-client plugin proof on the isolated profile
Native plugin loading and behaviour SHALL be proven separately in the CLI and in Desktop on the isolated profile, with live `~/.claude` unchanged. Unchanged M0 controls SHALL reuse M0 evidence.

#### Scenario: Desktop
- **WHEN** Desktop is relaunched with the isolated profile
- **THEN** the skills and reviewer are listed, one routing case and one control case behave as in the CLI, and the result is recorded in its own rows
