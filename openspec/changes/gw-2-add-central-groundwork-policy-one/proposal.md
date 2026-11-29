# Central Groundwork policy (2.7.0)

## Why

Permission rules and hooks reach `~/.claude/settings.json` from several owners: Groundwork's installer, rules added
by hand, other harnesses and plugins. Nothing says which rules are intended, so the set drifts, overlaps and grows
noisy, and there is no single place to manage it. One hand-added deny rule, `Bash(git merge*)`, also blocks the
read-only `git merge-base`, because a trailing `*` with no space matches any suffix.

## What Changes

- A single policy file, `policy/groundwork-policy.json`:
  - `deny` holds actions that never run.
  - `ask` holds actions that run only after the owner approves.
  - `allow` holds the bare `Bash` rule (everything else runs) plus read-only commands, because auto mode ignores a
    bare `Bash` allow.
  - `approved` names the hooks and plugins outside Groundwork that the owner accepts.
- `merge_settings.py` reads the deny, ask and allow rules from the policy instead of a hard-coded deny list.
  Rules it adds are recorded, so uninstall removes only what Groundwork added.
- A new `groundwork policy` command:
  - `show` prints the policy.
  - `doctor` reports read-only drift: missing policy rules, Bash rules outside the policy, hooks and hook-shipping
    plugins the policy does not approve, and the managed-settings state.
  - `apply [--prune]` writes the policy into user settings. With `--prune`, it also removes Bash rules the policy
    does not list, after a backup.
  - `managed` stages a managed-settings file holding only the deny list and prints the `sudo` command that installs
    it.
- The installer copies the policy and the command, and stages the managed file. It never writes the system path.
- `setup.sh --doctor` gains one line with the policy drift result.
- The policy is a company base plus an optional personal layer (`~/.claude/groundwork/policy.personal.json`).
- The ask list holds one backup rule per category the task gate enforces.
- The staged managed file also sets `permissions.disableBypassPermissionsMode: "disable"`.
- Uninstall no longer needs a valid policy file.
- Version 2.7.0.

## Impact

- Fresh installs gain the policy's ask rules, the bare `Bash` allow rule and the read-only allow rules. Existing
  rules are never removed without `--prune`.
- The task gate is unchanged. It remains the parser-based ask boundary, and the native ask list is its backup.
- No managed-settings lock switches (`allowManagedHooksOnly`, `allowManagedPermissionRulesOnly`) are set, so no
  Claude Code feature is restricted. Bypass-permissions mode is turned off once the managed file is installed.
- Rollback: `groundwork rollback` (or `setup.sh --rollback`) restores the 2.6.0 settings backup, and
  `sudo rm` removes the managed file.
