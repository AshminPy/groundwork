# Spec Delta: usage-telemetry

## ADDED Requirements

### Requirement: Attributed, deduplicated usage telemetry
Telemetry records SHALL carry the bound task key and, when the hook payload provides them, model and effort. Token usage SHALL be recorded once per completed turn from the Mod `turn.complete` totals, keyed by turn id, with agent id for subagent turns; per-request step usage SHALL NOT be added to turn totals. Compactions SHALL be counted per task from PreCompact. Context occupancy SHALL stay separate from cumulative tokens. Missing measurements SHALL be UNKNOWN; no cost, quota or account-wide figure SHALL be invented; no prompt content SHALL be stored and nothing SHALL be exported.

#### Scenario: Repeated event
- **WHEN** the same turn completion is delivered twice
- **THEN** one usage record exists for that turn

#### Scenario: No payload model
- **WHEN** a hook payload carries no model field
- **THEN** the record shows the model as UNKNOWN

### Requirement: Read-only context inventory
`groundwork telemetry inventory` SHALL write a Markdown report of the effective configuration's context contributors (Groundwork, other plugins, skills, agents, MCP servers, memory) and the compaction window source, and SHALL change no configuration.

#### Scenario: Inventory run
- **WHEN** the inventory runs
- **THEN** a report is written and no settings, plugins or agents change
