# Spec Delta: harness-installation

## MODIFIED Requirements

### Requirement: Idempotent, additive settings merge
`install.sh` SHALL install the Groundwork plugin from the local marketplace and merge only the settings the plugin cannot supply, without duplicating entries on re-run and without modifying any key it does not own. It SHALL NOT write Groundwork hook entries into `settings.json`; it SHALL remove earlier Groundwork hook entries it finds.

#### Scenario: Run twice
- **WHEN** the installer runs twice against the same profile
- **THEN** the second run reports nothing to do, `settings.json` is byte-identical to the first result, and the plugin and marketplace are each registered once

#### Scenario: User override present
- **WHEN** the user has already set an `env` key or `hook_profile` Groundwork would otherwise default
- **THEN** the user's value is preserved

### Requirement: Legacy rule copy is migrated, not duplicated
The installer SHALL detect earlier Groundwork rule files (the pre-Groundwork `~/.claude/rules/harness/` copy and the five 2.x files under `rules/groundwork/`) and the installed playbooks, move them to a timestamped backup directory, and install only `rules/groundwork/core.md`.

#### Scenario: Legacy copy exists
- **WHEN** the five 2.x rule files and the playbooks are installed
- **THEN** they are moved (not deleted) to the profile's backup directory and only `core.md` remains under `rules/groundwork/`

#### Scenario: No legacy copy
- **WHEN** no earlier rule file exists
- **THEN** nothing is moved and nothing is printed about migration

### Requirement: Uninstall reverses exactly what install added
`uninstall.sh` SHALL uninstall the Groundwork plugin and remove its marketplace, remove `rules/groundwork`, the interpreter pin, any Groundwork hook entries, the Groundwork deny rules and the Groundwork env defaults, leaving every other key and plugin untouched.

#### Scenario: Round trip
- **WHEN** install then uninstall run against a profile that had user content and another plugin
- **THEN** the resulting settings equal the original except for key ordering, and the other plugin is still installed

## ADDED Requirements

### Requirement: ECC is not a dependency
The installer SHALL NOT install, update or require ECC. When ECC is already enabled, `doctor` SHALL report it as advisory (competing hooks) without failing and without changing it.

#### Scenario: Clean install
- **WHEN** setup runs on a profile without ECC
- **THEN** no ECC marketplace or plugin command is run and verification passes

#### Scenario: ECC present
- **WHEN** ECC is enabled in the profile
- **THEN** `doctor` prints an advisory row naming ECC and its hook count and the overall result is unaffected

### Requirement: Plugin installs into the isolated profile
When the config directory is isolated, the installer SHALL install the Groundwork plugin into that profile and SHALL still change nothing outside the profile and its backups directory.

#### Scenario: Isolated install with plugin
- **WHEN** setup runs with `CLAUDE_CONFIG_DIR=~/.claude-gw30-m0`
- **THEN** the plugin is enabled in that profile only, `$HOME` outside the profile and its backups is byte-identical before and after, and ECC is not installed
