## ADDED Requirements

### Requirement: Tool receipts
The PostToolUse hook SHALL save a receipt for every tool result except bookkeeping tools: tool name, target, status (`ok`, `error` with exit code, `interrupted`, or `started` for background commands), code revision (HEAD and content fingerprint) for repository targets, timestamp and turn. A command acting on a cloud, cluster, database or remote system SHALL record that system's identity flags and resource words as a live target. Receipts SHALL be kept per session (owner-only) and on the task bound to the session.

#### Scenario: Failed command
- **WHEN** a Bash command fails with exit code 2
- **THEN** its receipt has status `error` and exit 2, and it never backs a claim

#### Scenario: Cloud command
- **WHEN** a command `gcloud … --project=my-proj-1` runs
- **THEN** its receipt is a live target whose identity names `project=my-proj-1`

### Requirement: Verified replies are backed by receipts
At Stop, when the final reply declares `validation: verified`, or (in a turn that used tools) cites evidence in an `Evidence & references` section, the hook SHALL check the claims against the session's receipts and block once with the reason when one is not backed. Code claims (metadata evidence `repo`, `code`, `tests`, … or a cited repository file) SHALL need a successful receipt at the current content fingerprint, and a command receipt when tests or `runtime` (local execution) are claimed. Live claims (metadata evidence `live`, `cloud`, `cluster`, `logs`, `metrics`, `traces`, `api`, `mcp`; `runtime` is never live; a `Resource / environment` field names the target and never makes a claim live by itself) SHALL need a successful live receipt from this turn or within the configured freshness window, naming each identifier listed. A reply with `validation: partial` or `not verified` SHALL pass. A reply with no tools and no `validation: verified` SHALL pass untouched. No keyword in the reply prose is matched.

#### Scenario: Stale code evidence
- **WHEN** the tests passed, a file then changed, and the reply declares `validation: verified` with evidence `tests`
- **THEN** the reply is blocked once, naming the current fingerprint

#### Scenario: Limitation reported
- **WHEN** the reply declares `validation: partial` and states the gap
- **THEN** it passes

#### Scenario: Conceptual answer
- **WHEN** a turn uses no tools and the reply makes no verification claim
- **THEN** nothing is checked and Claude is never asked to call tools

### Requirement: Protected transitions need receipts
`groundwork task complete` SHALL refuse a task recorded with receipts unless each declared verification (MATERIAL), through the receipt of the tool call it was recorded from, or at least one command (STANDARD) succeeded at the current fingerprint. A non-draft `gh pr create`, or `gh pr edit` of the description, after its review gate, and `gh pr ready` SHALL be denied when the session has receipts but none from a successful command at the published commit's fingerprint.

#### Scenario: File write only
- **WHEN** a STANDARD task's only receipt is a file write
- **THEN** `groundwork task complete` refuses it and says no command ran on the current code
