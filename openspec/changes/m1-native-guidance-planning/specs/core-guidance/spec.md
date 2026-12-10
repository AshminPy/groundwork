# Spec Delta: core-guidance

## ADDED Requirements

### Requirement: One concise core instruction
Groundwork SHALL install exactly one always-loaded instruction file, `rules/core.md`, of at most 60 lines, and no other always-loaded Groundwork rule, playbook or prompt-time instruction injection. It SHALL NOT restate content that a skill, the reviewer agent or a hook already carries.

#### Scenario: Installed guidance inventory
- **WHEN** the plugin and installer have run on a clean profile
- **THEN** `rules/groundwork/` holds only `core.md`, no playbook directory is installed, and no Groundwork hook returns `additionalContext` on UserPromptSubmit other than task intake

#### Scenario: No duplicate instructions
- **WHEN** the core file, the five skills and the reviewer are compared
- **THEN** each instruction appears in one place only, checked by a test that lists rule topics per file

### Requirement: Routing by task and risk
The core instruction SHALL route: a general question to a direct answer with no workflow; a read-only investigation to the `reason` skill; a small change to a compact plan and the `validate` skill; a material change to native Plan mode, the `plan` skill and an OpenSpec change; material ambiguity to the `clarify` skill; a defect to the `debug` skill; and a material change or significant conclusion to the `reviewer` agent after author checks pass. It SHALL define small and material in one sentence each.

#### Scenario: General question
- **WHEN** the prompt is a conceptual question with no repository action
- **THEN** the answer is direct, no Groundwork skill is invoked and no OpenSpec change or plan is produced

#### Scenario: Material change
- **WHEN** the prompt asks for a change to approved product behaviour across several files
- **THEN** Claude uses Plan mode and the `plan` skill, produces an OpenSpec change that validates with `--strict`, and makes no implementation edit before the owner approves

### Requirement: Native skill discovery, never bulk injection
Groundwork skills SHALL be discovered natively from precise descriptions that say when to use and when not to use each skill. No Groundwork mechanism SHALL load skill bodies into every session.

#### Scenario: Context overhead
- **WHEN** a session starts with the plugin installed
- **THEN** the Groundwork skill listing adds only names and descriptions, and the base context measured from the stream-json result event is recorded and compared with the M0 baseline
