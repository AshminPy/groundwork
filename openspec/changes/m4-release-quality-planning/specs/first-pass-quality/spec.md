# Spec Delta: first-pass-quality

## ADDED Requirements

### Requirement: Implementer checks before review
`skills/validate` SHALL require the implementer of a material change to complete these checks before dispatching the independent review:
- a requirement walk: every requirement and scenario of the approved spec, including its state and ordering variants, mapped to a test that ran, with its observed result;
- for code that allows, denies, parses or records evidence, an adversarial pass over argument positions, flag spellings, wrappers and compound forms, alternate routes, malformed or failing input and stale state;
- after a defect, tests for the other variants of its class, and a re-run of the tests of the paths the fix touches.
These checks SHALL be part of the existing skill, not a new agent, hook or review stage.

#### Scenario: Skill text
- **WHEN** `skills/validate/SKILL.md` is read after this change
- **THEN** it contains the requirement walk, the adversarial pass, fixing the class and retesting neighbours, and the plugin still validates

#### Scenario: Replay finds a seeded defect
- **WHEN** the C1 implementer re-implements the M3 PR read-back parser from its original requirement
- **THEN** the trial log records whether the attached short-flag forgery (#22) was found before review

### Requirement: Material plans name negative and ordering cases
`skills/plan` SHALL require each control or state-change task in `tasks.md` to list, in its verification line, its negative cases, bypass forms and ordering variants.

#### Scenario: Plan for a state change
- **WHEN** a material plan adds a state transition
- **THEN** its task's verification line names at least one ordering variant and one negative case

### Requirement: Recognised reviewer dispatch
`skills/validate` SHALL tell the implementer to dispatch the review as `groundwork:reviewer`, or another agent whose type or name the review gate recognises, with the fingerprint. A review that the gate does not count SHALL NOT be reported as the review.

#### Scenario: Unrecognised reviewer
- **WHEN** a review is dispatched as `general-purpose`
- **THEN** the PR gate refuses the PR, and the implementer reports the dispatch as a workflow failure, not as a passed review

### Requirement: Reviewer standard not weakened
The reviewer's MUST_FIX criteria, the REVIEW RESULT block and the review gates SHALL NOT be weakened or changed to improve a quality metric. The only changes to `agents/reviewer.md` SHALL be the two strengthening lines in `design.md` § Core review and test-quality responsibilities (judging tests against the requirements, and the scope of a re-review) and the design-assessment line of the Strategic Engineering Standard (tasks A3.4), which adds design findings without qualifying the existing security and reliability criteria.

#### Scenario: Test coverage judged
- **WHEN** a change has a requirement with no test that could fail
- **THEN** the reviewer reports a MUST_FIX naming the requirement

#### Scenario: Scoped re-review
- **WHEN** a re-review is dispatched with the previous findings and the diff since the reviewed fingerprint
- **THEN** the reviewer checks each previous finding, the changed code and the code it affects, and still receives the full packet

#### Scenario: Metric pressure
- **WHEN** a C1 trial fails its first review
- **THEN** the finding is counted as given, and no reviewer instruction is changed for the trials

### Requirement: Significant investigations reviewed
`skills/reason` SHALL tell the agent to dispatch a fresh recognised reviewer before reporting a significant conclusion as verified, or to label the conclusion UNREVIEWED. No hook SHALL be added for it.

#### Scenario: Unreviewed conclusion
- **WHEN** a significant investigation ends without a review
- **THEN** its conclusion is reported as UNREVIEWED, not verified

### Requirement: Measurement against plain Claude Code
Before the stable release, and after the controlled pilot, M4 SHALL measure first-pass reviewer approval rate, material defects, review rounds, tokens and execution time for these arms: plain Claude Code, repaired 2.6, the M3 build at `9c20901`, and the accepted release candidate. All arms SHALL use the same model, Claude Code version, starting snapshot, native protections, reviewer definition and reviewer prompt, with at least 3 runs per arm per task. The report SHALL state sample sizes, the spread, every missing value as `unknown`, and that the results are pilot evidence.

#### Scenario: M3 baseline preserved
- **WHEN** the benchmark runs
- **THEN** the M3 arm runs from commit `9c20901` in the same window as the candidate, and the M3 exit report and evidence are unchanged

#### Scenario: Missing token data
- **WHEN** a transcript has no `usage` fields
- **THEN** the tokens for that run are `unknown`, not 0 and not estimated

#### Scenario: Skill change not effective
- **WHEN** C1's first-pass approval rate is not higher than C0's
- **THEN** the report says the skill change was not shown to be effective, and the replay set is not used to tune the skill
