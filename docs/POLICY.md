# Central policy

Groundwork keeps every permission rule it installs in one file, `policy/groundwork-policy.json` in the Groundwork
repository. Edit it there, re-run `install.sh` (which copies it to `~/.claude/groundwork/policy.json` and applies it),
and check the result with `groundwork policy doctor`. An edit to the installed copy is replaced on the next install.

## The three lists

| List | Meaning | Where it is enforced |
|---|---|---|
| `deny` | Never runs, not even with approval | Managed settings, after you install the staged file. Also user settings. |
| `ask` | Runs only after you approve | The task gate (parser-based). This list holds one native backup rule per gate category (18 rules), plus `chmod -R` and `chown -R`, which the gate does not ask for |
| `allow` | The bare `Bash` rule (everything not denied or asked runs), plus read-only commands | User settings |
| `approved` | Hooks (script file names) and plugins (`name@marketplace`) outside Groundwork that you accept | `doctor` only |

The read-only allow rules matter in auto mode, which ignores a bare `Bash` allow. A wildcard in the middle of an
allow rule can match a mutating call (`Bash(aws * describe*)` also matches `aws ec2 terminate-instances … describe`).
The ask rule `Bash(aws * terminate*)` wins natively here; for calls with no ask rule, the task gate still asks.
Native Bash rules match command text, not the program, so they are a backup and not a boundary
([permissions](https://code.claude.com/docs/en/permissions), "What a Bash rule doesn't match").

## Company base and personal layer

`policy/groundwork-policy.json` is the company base: company rules and company extensions only. Each engineer can add
`~/.claude/groundwork/policy.personal.json` (format: `policy/personal.example.json`; override the path with
`GROUNDWORK_POLICY_PERSONAL`). It holds the same lists and only adds to the base:

- its rules are installed into user settings next to the base rules;
- its `approved` hooks and plugins are not drift;
- a rule that is already in a different base list is an error, so it cannot loosen the base;
- an invalid file is an error, and a missing one adds nothing;
- it never reaches managed settings, and install and uninstall never write or delete it.

Claude Code evaluates deny, then ask, then allow, and the first match wins
([permissions](https://code.claude.com/docs/en/permissions.md)). A managed-settings deny rule cannot be overridden by
any other settings level.

Pattern note: a trailing ` *` (space, star) is a word boundary. `Bash(git merge *)` matches `git merge` and
`git merge main`, but not `git merge-base`. `Bash(git merge*)` matches all three.

## Commands

```bash
groundwork policy show                  # print the policy
groundwork policy doctor                # read-only drift report (exit 1 on drift)
groundwork policy apply                 # add missing policy rules to settings.json
groundwork policy apply --prune         # also remove Bash allow/ask rules the policy does not list (backup first)
groundwork policy apply --prune --include-deny   # also remove Bash deny rules the policy does not list
groundwork policy managed               # stage the managed-settings file and print the sudo command
```

`doctor` reports:
- policy rules missing from settings;
- Bash rules outside the policy;
- hooks that are neither Groundwork's nor approved (a hook matches an approved name only when its script runs from a
  `hooks/` directory);
- enabled plugins that ship hooks and are not approved;
- bypass mode;
- `disableAllHooks`;
- the managed file's state.

`apply --prune` never removes non-Bash rules (Read, MCP, WebFetch), hooks, or deny rules (removing a deny rule
loosens security; add `--include-deny` to do it). `--policy` and `--settings` go before or after the subcommand.
Hooks count as Groundwork's only when the command is exactly the one the installer registers. An approved hook must
be one plain invocation of the script (no `;`, `&&`, pipes, redirects or `$(…)`, and no `X=…` or option before the
script). A hook that is not a command (`http`, `prompt`, `agent`) is always drift; an `http` hook shows its URL.
`doctor` reads user `settings.json` only, not `settings.local.json` or project settings.

## Managed settings

`groundwork policy managed` writes `~/.claude/groundwork/managed-settings.json`. It keeps every deny rule an existing
managed file already has (an organisation's own) and adds the company base's (never the personal layer's), keeps
every other key, and sets `permissions.disableBypassPermissionsMode: "disable"` so no session can enter
bypass-permissions mode. `doctor` checks both. It never writes the system path. You install the
file yourself with the printed command, because it needs your password:

```bash
sudo mkdir -p "/Library/Application Support/ClaudeCode" && sudo install -m 0644 ~/.claude/groundwork/managed-settings.json "/Library/Application Support/ClaudeCode/managed-settings.json"
```

On Linux the target is `/etc/claude-code/managed-settings.json`. The file is root-owned, so Claude cannot change it.

Groundwork does not set `allowManagedHooksOnly` or `allowManagedPermissionRulesOnly`. Those switches would block
plugin hooks, the "always allow" button and repository rules, and `allowManagedPermissionRulesOnly` would also drop
the personal layer. `doctor` reports them if they are present.

OS-level Bash sandboxing (`sandbox.*` settings) is the real boundary for `bash -c`, scripts and file reads by other
programs. It is a separate change, because its network allowlist starts empty and must list every cloud API the CLIs
use ([sandboxing](https://code.claude.com/docs/en/sandboxing)).

## What the gate covers

The task gate (`hooks/groundwork_task_gate.py`) asks before:
- cloud, cluster and Terraform changes;
- deletes outside the working tree;
- discarding Git history or work;
- credential access (`gh auth`, `gcloud auth`, secret reads);
- elevated privileges;
- edits to Groundwork's hooks and settings;
- commands it cannot check (`eval`, piping into a shell, a script written and run in one command).

Its tables are code, not policy entries. The policy `ask` list is the native backup for the same actions.

Uninstall removes only the rules the installer recorded adding, plus the ten deny rules Groundwork 2.6 added without
a record. Deny rules you had before are kept.

## Rollback

```bash
groundwork rollback                                                  # restore the settings backup taken by setup.sh
sudo rm "/Library/Application Support/ClaudeCode/managed-settings.json"   # remove the managed file
```
