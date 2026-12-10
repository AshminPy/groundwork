# Spec Delta: engineering-skills

## ADDED Requirements

### Requirement: Requirements clarification resolves from evidence first
The `clarify` skill SHALL read the relevant repository docs, specs and code before asking, resolve every question the evidence answers, and ask the owner only material unresolved decisions, one round at a time, each with a recommended answer. It SHALL NOT ask the owner for facts it can look up.

#### Scenario: Ambiguous requirement
- **WHEN** the request has one material unresolved decision and several questions the repository answers
- **THEN** the skill states the evidence-resolved answers with sources and asks only the one material question

### Requirement: One planning system
The `plan` skill SHALL produce, for every plan, the objective, scope and non-goals, affected repositories, operations, approach, dependencies, risks, acceptance tests and deliverables. Small changes SHALL get a compact in-chat plan. Material changes SHALL use native Plan mode for read-only planning and an OpenSpec change (proposal, design, tasks, delta specs) validated with `openspec validate <change> --strict`. No other planning or spec format SHALL be introduced.

#### Scenario: Small change
- **WHEN** the change touches one file with an obvious test
- **THEN** the plan is a few lines covering the fields above and no OpenSpec change is created

### Requirement: Evidence-driven engineering reasoning
The `reason` skill SHALL follow: understand the requirement, inspect actual state, discover approved standards and existing patterns, form testable hypotheses, gather evidence, choose the smallest safe solution, validate. Source priority SHALL be approved company standards and patterns, then official vendor documentation, then other credible sources; repository and runtime evidence decide factual correctness. Output SHALL distinguish fact, assumption, conclusion and uncertainty, and record sources for material decisions.

#### Scenario: Repository precedent exists
- **WHEN** the task needs a name or format that the repository already uses
- **THEN** the skill finds and cites the precedent (repo and path) and follows it instead of inventing one

#### Scenario: Conflicting convention
- **WHEN** an observed convention conflicts with official documentation or verified safety
- **THEN** the conflict is stated with both sources and not silently resolved

### Requirement: Validation follows the GW-3.0 testing standards
The `validate` skill SHALL apply `docs/VALIDATION.md` § GW-3.0 testing standards: map each test to a requirement, state expected behaviour before testing, include positive and meaningful negative tests proven to fail for the intended reason, verify fixtures and environment, classify every failure before any retry, run targeted tests after each fix and the applicable regression once at the end, and reuse still-valid evidence. It SHALL NOT mandate TDD for every change, and SHALL prefer deterministic local tests over repeating Claude sessions.

#### Scenario: Failure classification
- **WHEN** a test fails
- **THEN** the failure is classified as implementation defect, test defect or environment failure with evidence before anything is rerun

### Requirement: Systematic debugging
The `debug` skill SHALL build a reproducible failing signal before hypothesising, rank testable hypotheses, use targeted diagnostics that each test one prediction, name the root cause with evidence, apply the minimal fix, and add a regression test at a seam that reproduces the defect. It SHALL NOT apply repeated speculative fixes.

#### Scenario: Planted defect
- **WHEN** a fixture repository has one planted defect and a symptom report
- **THEN** the skill reproduces it with one command, names the root cause, fixes it minimally and shows the regression test failing before and passing after the fix
