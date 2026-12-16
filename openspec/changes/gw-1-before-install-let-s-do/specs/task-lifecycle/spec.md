## ADDED Requirements

### Requirement: Routine reads and status checks are left to native permissions
Groundwork SHALL return no permission decision for commands that only read Groundwork's files or only report credential or Claude Code status, so Claude Code's own permission flow decides, and SHALL keep asking for writes, risky flags, interpreters, unknown programs, session launches and credential use.

#### Scenario: Read-only command on Groundwork's hooks
- **WHEN** the command is `sed -n 1,20p ~/.claude/hooks/x.py`
- **THEN** Groundwork returns no decision

#### Scenario: Write to Groundwork's hooks
- **WHEN** the command is `sed -i s/a/b/ ~/.claude/hooks/x.py`, a redirect into that directory, `bash -c` around it, or a full-path `/usr/bin/sed -i`
- **THEN** Groundwork asks

#### Scenario: Status commands
- **WHEN** the command is `gh auth status`, `gcloud auth list` or `claude --version`
- **THEN** Groundwork returns no decision

#### Scenario: Token printing and session launch
- **WHEN** the command is `gh auth status -t`, `gh auth token` or `claude -p hi`
- **THEN** Groundwork asks

### Requirement: Approval prompts explain themselves
Every Groundwork approval prompt SHALL state what was found, the target when known, the expected change, the risk and why approval is required, and SHALL NOT print a field it cannot know.

#### Scenario: Infrastructure change prompt
- **WHEN** Groundwork asks for `terraform destroy`
- **THEN** the reason contains `Target:`, `Expected change:`, `Risk:` and `Approval required:` and no `UNKNOWN`
