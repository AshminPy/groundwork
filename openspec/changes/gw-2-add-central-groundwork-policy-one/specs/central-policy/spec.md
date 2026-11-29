# central-policy Specification

## Purpose
One Groundwork-owned policy file defines the permission rules Groundwork installs: what never runs, what runs after the owner approves, and that everything else runs. It is rendered into Claude Code settings and checked for drift.

## ADDED Requirements

### Requirement: The policy file is the single source of Groundwork permission rules
Groundwork SHALL keep its permission rules in `policy/groundwork-policy.json` with the lists `deny`, `ask` and `allow`. `merge_settings.py` SHALL take every permission rule it installs from that file and SHALL NOT hard-code any. A rule SHALL NOT appear in more than one list. Each rule SHALL be a non-empty string of the form `Tool` or `Tool(specifier)`.

#### Scenario: An invalid policy writes nothing
- **WHEN** the policy file is missing, is not valid JSON, has a non-string rule, or lists one rule in two lists
- **THEN** `merge_settings.py` and `groundwork policy` exit non-zero with the reason, and the settings file is unchanged

#### Scenario: Merge installs every policy rule
- **WHEN** `merge_settings.py` runs on a settings file
- **THEN** every policy `deny`, `ask` and `allow` rule is present in the matching `permissions` list, and existing rules are kept

### Requirement: Allow holds bare Bash plus read-only commands
The policy `allow` list SHALL start with the bare `Bash` rule. Every other entry SHALL be a read-only command pattern, so that read-only work keeps a fast path in auto mode, which ignores a bare `Bash` allow. A pattern with a wildcard in the middle (`Bash(aws * list*)`) can also match a mutating call with a later `list` word; such calls SHALL remain covered by the task gate, which asks for every `aws` call whose operation is not a describe, list, get or wait.

#### Scenario: A file-rewriting command is not allowed
- **WHEN** the policy is loaded
- **THEN** `allow` contains `Bash(terraform fmt -check)` and no `Bash(terraform fmt...*)`, `Bash(tflint...)` or `Bash(terraform providers...)` pattern

### Requirement: Company base plus personal layer
The policy SHALL be the company base `policy/groundwork-policy.json` plus an optional personal layer at `$CLAUDE_CONFIG_DIR/groundwork/policy.personal.json` (or `GROUNDWORK_POLICY_PERSONAL`) with the same format. The personal layer SHALL only add rules and approvals. A personal rule that is already in a different base list SHALL be an error. A missing personal file SHALL add nothing; an invalid one SHALL be an error.

#### Scenario: A personal deny rule stays out of managed settings
- **WHEN** the personal layer lists a deny rule and `groundwork policy managed` runs
- **THEN** the staged managed file does not contain that rule, and `merge_settings.py` installs it into user settings

#### Scenario: A personal rule cannot loosen the base
- **WHEN** the personal layer lists a base deny rule under `allow`
- **THEN** loading the policy fails and nothing is written

### Requirement: Ask is one backup rule per gated category
The policy `ask` list SHALL hold at most 20 rules, one or two per category the task gate enforces, plus rules for actions the gate does not ask for (`chmod -R`, `chown -R`).

#### Scenario: The ask list stays small
- **WHEN** the policy is loaded
- **THEN** `ask` has at most 20 rules and includes `Bash(terraform apply*)`, `Bash(kubectl delete*)` and `Bash(kubectl get *secret*)`

### Requirement: Uninstall does not depend on the policy
`unmerge_settings.py` SHALL remove the hooks and recorded rules without reading the policy, so that uninstall completes when the policy file is missing or invalid.

#### Scenario: Missing policy at uninstall
- **WHEN** the policy file is missing and `unmerge_settings.py` runs after a merge
- **THEN** it exits 0 and removes every Groundwork hook and recorded rule

### Requirement: Approved extensions are not drift
The policy MAY list `approved.hooks` (script file names) and `approved.plugins` (`name@marketplace`). Doctor SHALL NOT report as drift a hook whose script runs from a `hooks/` directory under an approved name, or an enabled plugin with an approved name. Entries SHALL be plain names, without paths.

#### Scenario: Same name outside a hooks directory is drift
- **WHEN** `approved.hooks` contains `audit-log.sh` and a hook runs `/tmp/elsewhere/audit-log.sh`
- **THEN** doctor reports that hook as drift

### Requirement: Uninstall removes only rules Groundwork added
`merge_settings.py` SHALL record in `<settings>.groundwork-owned.json` the `deny`, `ask` and `allow` rules it added because they were absent. `unmerge_settings.py` SHALL remove only those rules, plus the ten deny rules Groundwork 2.6 added without a record.

#### Scenario: A pre-existing deny rule survives uninstall
- **WHEN** the settings already contained `Read(~/.aws/credentials)` in `permissions.deny` before merge, and unmerge runs
- **THEN** `Read(~/.aws/credentials)` is still in `permissions.deny`

#### Scenario: A pre-existing Bash allow survives uninstall
- **WHEN** the settings already contained `Bash` in `permissions.allow` before merge, and unmerge runs
- **THEN** `Bash` is still in `permissions.allow`

### Requirement: Managed settings receive the base deny list and the bypass lock
`groundwork policy managed` SHALL write a staged managed-settings file. In it, `permissions.deny` contains every deny rule of an existing managed file followed by the policy deny rules it lacked, and every other key is kept. It SHALL set `permissions.disableBypassPermissionsMode` to `"disable"`. It SHALL take deny rules from the company base only, never from the personal layer. It SHALL NOT add `allowManagedHooksOnly` or `allowManagedPermissionRulesOnly`. It SHALL NOT write the system managed-settings path. It SHALL print the `sudo` command that installs the staged file.

#### Scenario: Staging keeps an existing managed key
- **WHEN** the current managed file contains another key
- **THEN** the staged file contains that key unchanged, and `permissions.deny` keeps the existing rules and contains the policy deny list

### Requirement: Doctor reports drift read-only
`groundwork policy doctor` SHALL read the settings, the managed file and the enabled plugins without writing anything. It SHALL report:
- missing policy rules;
- `Bash` rules in allow, ask or deny that the policy does not list;
- hooks whose command is not exactly one Groundwork registers and not one plain invocation of an approved script (the script is the first word, with no environment assignment or option before it);
- hook entries that are not command hooks (`http`, `prompt`, `agent`), showing an `http` hook's URL;
- enabled plugins that ship hooks and are not approved;
- whether the managed file is absent, lacks a policy deny rule, or sets a lock switch.

It SHALL exit 0 when there is no drift, and 1 otherwise.

#### Scenario: A hand-added Bash ask rule is reported
- **WHEN** `permissions.ask` contains a `Bash(...)` rule that the policy does not list
- **THEN** doctor prints it as drift and exits 1

### Requirement: Prune is explicit, backed up and limited to Bash rules
`groundwork policy apply` SHALL add the missing policy rules. Only with `--prune` SHALL it remove `Bash(...)` allow and ask rules the policy does not list, and only with `--include-deny` as well SHALL it remove such deny rules. Before writing, it SHALL write a backup copy of the settings file. It SHALL never remove non-`Bash` permission rules or any hook.

#### Scenario: Prune keeps a non-Bash allow rule
- **WHEN** `apply --prune` runs on settings with `WebFetch(domain:example.com)` in allow and an extra `Bash(ls *)` in allow
- **THEN** `Bash(ls *)` is removed, `WebFetch(domain:example.com)` is kept, and a backup file exists
