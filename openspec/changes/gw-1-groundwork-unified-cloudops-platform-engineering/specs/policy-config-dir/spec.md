## ADDED Requirements

### Requirement: Credential deny rules follow CLAUDE_CONFIG_DIR
For each Read/Edit/Write policy rule naming `~/.claude/...`, the effective policy SHALL also contain the same rule for the configured `CLAUDE_CONFIG_DIR`: `~/<relative>` when it is under the home directory, else the `//<absolute>` form. Managed settings SHALL keep the company base deny list only.

#### Scenario: Config directory under home
- **WHEN** `CLAUDE_CONFIG_DIR=~/.claude-work`
- **THEN** the deny list contains `Read(~/.claude-work/.credentials.json)` as well as `Read(~/.claude/.credentials.json)`
