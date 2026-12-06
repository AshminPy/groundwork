# Spec Delta: external-skill-intake

## ADDED Requirements

### Requirement: External skills are inspected, pinned and adapted, never bulk-installed
For each external skill candidate, Groundwork SHALL record the upstream repository, the commit SHA inspected, the license, the files actually read, the useful behaviour, and the decision (adopt, adapt or reject) with its reason. Adopted behaviour SHALL be rewritten into a Groundwork skill with attribution in `CREDITS.md`. No external skill pack, install script or dependency SHALL be added.

#### Scenario: Intake record complete
- **WHEN** the intake record is checked
- **THEN** every candidate (Matt Pocock `grill-with-docs`/`grilling`, `tdd`, `diagnosing-bugs`, `code-review`, `implement`; ECC `tdd-workflow`, `verification-loop`) has a SHA, license, files read and a decision, and every adapted skill names its sources

#### Scenario: Overlap avoided
- **WHEN** two candidates cover the same behaviour
- **THEN** only one is adapted and the record says which and why
