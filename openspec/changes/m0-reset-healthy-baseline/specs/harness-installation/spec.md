# Spec Delta: harness-installation

## ADDED Requirements

### Requirement: Hook interpreter resolved automatically and pinned
Setup, install and the update path SHALL choose a Python 3.10+ interpreter without manual configuration, in this order:
1. `GROUNDWORK_PYTHON` when it is set and qualifies;
2. `python3` on PATH;
3. versioned `python3.N` on PATH, newest minor first, down to `python3.10`;
4. the platform's known install locations (Homebrew on macOS and Linux, python.org on macOS).

When none qualifies, the existing prerequisite flow SHALL offer the official install (consented, or `--install-prereqs`), and otherwise stop with the exact command. Every Groundwork hook command and the installed `groundwork` CLI SHALL name the chosen interpreter by absolute path. Setup's own Python steps SHALL run under it. Every Groundwork hook and CLI script SHALL also load under Python 3.9, so an older interpreter reached any other way fails visibly rather than at import.

#### Scenario: System Python first on PATH
- **WHEN** `python3` on PATH is 3.9 and a Python 3.12 is installed at a known location
- **THEN** setup completes without asking, and every hook command and the CLI start with that 3.12 interpreter's absolute path

#### Scenario: No qualifying Python
- **WHEN** no Python 3.10+ can be found and `--no-install-prereqs` is given
- **THEN** setup stops before changing the installation and prints the official install command

### Requirement: Hook commands name the active config directory
When `CLAUDE_CONFIG_DIR` points to a directory other than `~/.claude`, the hook commands SHALL name that directory's absolute path, so its own hooks run. The default directory SHALL stay written as `~/.claude`.

#### Scenario: Trial config directory
- **WHEN** install runs with `CLAUDE_CONFIG_DIR=~/.claude-trial`
- **THEN** every hook command runs scripts under `~/.claude-trial/hooks/`

### Requirement: Upgrade and uninstall handle earlier hook entries
Merge SHALL replace any Groundwork hook entry that differs from the current one in interpreter, config prefix, event or fail-closed setting, keep entries that are not Groundwork's, and stay idempotent. Uninstall SHALL remove every entry that runs a Groundwork hook script, whatever interpreter or prefix it was written with.

#### Scenario: Upgrade from 2.6.0
- **WHEN** settings hold 2.6.0 entries (`python3 ~/.claude/hooks/...`, no `onFailure`) and a user's own hook
- **THEN** after merge only current Groundwork entries remain, the user's hook is untouched, and a second merge changes nothing

#### Scenario: Uninstall after upgrade
- **WHEN** settings hold current and earlier Groundwork entries and a user's own hook
- **THEN** after uninstall only the user's hook remains

### Requirement: Isolated profile changes nothing outside its config directory
When the config directory is not the default `$HOME/.claude`, `setup.sh`, `install.sh` and `uninstall.sh` SHALL change nothing outside that directory and its `<config dir>-backups` directory: no shell rc file, plugin, global npm package or setting, launchd job or `~/.claude-backups` entry.

#### Scenario: Install into an isolated profile
- **WHEN** setup runs with `CLAUDE_CONFIG_DIR` set to a directory other than `$HOME/.claude` and a weekly report schedule
- **THEN** `$HOME` is byte-identical before and after, no plugin install, npm or launchctl call is made, the schedule's job file is written under the config directory only, and verification passes with ECC reported as skipped

#### Scenario: Uninstall from an isolated profile
- **WHEN** uninstall runs for an isolated profile and a shell rc file holds the default profile's PATH block
- **THEN** the rc file and every other file under `$HOME` are unchanged and no launchctl call is made
