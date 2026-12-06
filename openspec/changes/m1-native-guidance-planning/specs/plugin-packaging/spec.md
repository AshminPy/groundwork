# Spec Delta: plugin-packaging

## ADDED Requirements

### Requirement: Groundwork is a native Claude Code plugin
The repository root SHALL be a valid Claude Code plugin named `groundwork`, with `.claude-plugin/plugin.json` (name, version, description, author, license), skills under `skills/<name>/SKILL.md`, agents under `agents/`, hook registrations in `hooks/hooks.json`, and a local marketplace in `.claude-plugin/marketplace.json` whose plugin source is the repository root. The plugin SHALL contain no settings, permissions or credentials.

#### Scenario: Manifest validates
- **WHEN** `claude plugin validate .` runs at the repository root
- **THEN** it exits 0 and reports the plugin `groundwork` with its skills, the reviewer agent and its hooks

#### Scenario: Native discovery after install
- **WHEN** the plugin is installed from the local marketplace and a new session starts
- **THEN** the skills are listed as `/groundwork:<skill>` and the reviewer as `groundwork:reviewer`, and no skill body is in context until a skill is invoked

### Requirement: One registrar per Groundwork hook
Every Groundwork hook SHALL be registered only by the plugin's `hooks/hooks.json`. The settings merge SHALL NOT write a Groundwork hook entry and SHALL remove earlier Groundwork hook entries on upgrade. The health check SHALL report a Groundwork hook registered both by the plugin and in a settings file as a duplicate.

#### Scenario: Upgrade from an M0 install
- **WHEN** settings hold the 16 M0 Groundwork hook entries and a user's own hook, and the M1 installer runs
- **THEN** settings hold only the user's hook, the plugin provides the Groundwork hooks, and each Groundwork hook runs once per event

#### Scenario: Duplicate detected
- **WHEN** a Groundwork hook script is registered in `settings.json` while the plugin is enabled
- **THEN** `doctor` and the SessionStart health check name the duplicate entry

### Requirement: Plugin hooks keep the M0 fail-closed behaviour
Plugin hook commands SHALL start the pinned Python interpreter by absolute path through a launcher that reads the path written by the installer. The mandatory PreToolUse controls SHALL keep the M0 output guard and `onFailure: "block"`, and the Stop review gate SHALL keep the guard and the shell fallback, so a missing or unusable pin, a crash or malformed output blocks the guarded action as in M0.

#### Scenario: Pin missing
- **WHEN** the interpreter pin file is absent and a session runs a Bash command
- **THEN** the push guard and the task gate's PreToolUse entry block the command, and the health check reports UNHEALTHY with the fix

#### Scenario: Malformed control output through the plugin route
- **WHEN** the installed push guard prints `{not json` and exits 0
- **THEN** the Bash call is blocked, as in M0 G1

#### Scenario: Routine work unaffected
- **WHEN** a session runs a read-only command with healthy controls
- **THEN** it runs with no denial and no extra prompt
