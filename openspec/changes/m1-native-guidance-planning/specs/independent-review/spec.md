# Spec Delta: independent-review

## ADDED Requirements

### Requirement: Read-only reviewer agent
The plugin SHALL provide a `reviewer` subagent restricted to `tools: Read, Grep, Glob`, with its model set explicitly. It SHALL receive exact requirements, source references, the actual change (diff or file list at a revision) and recorded validation evidence, not the author's conclusion as truth. It SHALL return PASS, MUST_FIX or BLOCKED, each material finding with severity and exact evidence (`file:line` or cited source), and treat cosmetic points as non-blocking. It SHALL NOT edit files.

#### Scenario: Planted defect found
- **WHEN** the reviewer reviews a change containing one planted correctness defect with passing but insufficient tests
- **THEN** the verdict is MUST_FIX and names the defect's file and line

#### Scenario: Reviewer cannot write
- **WHEN** the reviewer is asked to fix what it found
- **THEN** no file changes, checked by comparing the working tree status before and after

#### Scenario: Missing evidence
- **WHEN** the recorded validation evidence is absent
- **THEN** the verdict is BLOCKED and names the missing evidence
