## ADDED Requirements

### Requirement: Background reviewer reports are read wherever they are delivered
The review gate SHALL read a background reviewer's final report from the latest of its plain-text messages and its `SubagentHandback` report, and SHALL apply the same `REVIEW RESULT`, fingerprint and most-recent-review rules to it as to a foreground reviewer's result.

#### Scenario: Approval delivered only through the hand-back report
- **WHEN** a background reviewer's only `REVIEW RESULT` block is in its `SubagentHandback` report, with `Must-fix: 0` and the current fingerprint
- **THEN** the gate allows finishing

#### Scenario: Hand-back report with must-fix findings
- **WHEN** the hand-back report says `Must-fix: 2`
- **THEN** the gate blocks finishing

#### Scenario: Hand-back report on stale code
- **WHEN** the hand-back report names a fingerprint other than the current one
- **THEN** the gate blocks finishing

#### Scenario: Later report wins
- **WHEN** a plain-text message approves and a later hand-back report says `Must-fix: 1`
- **THEN** the gate blocks finishing

#### Scenario: Invalid latest hand-back after an approval
- **WHEN** an approval is followed by a later hand-back whose message is missing, empty, whitespace or not a string
- **THEN** the gate blocks finishing

#### Scenario: Unreadable reviewer transcript
- **WHEN** the reviewer's transcript is malformed or its hand-back report has no text
- **THEN** the gate blocks finishing
