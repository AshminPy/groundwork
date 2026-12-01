# Task tracking

Groundwork records engineering tasks, keeps them across sessions and ties completion to evidence. Native OpenSpec stays the workflow: explore, propose, apply, sync and archive work as they always do. OpenSpec change: [`openspec/changes/add-task-lifecycle-gate/`](../openspec/changes/add-task-lifecycle-gate/).

```
prompt ──► intake ──► planning ──► implementing ──► verifying ──► complete ──► archived
           (hook)     /opsx:propose  /opsx:apply      checks pass   groundwork task complete,
                                                      + review      or the native archive
```

## Pilot scope

This is a controlled pilot.
- **Permissions.** Run it with Claude Code's normal permission modes: default, or `acceptEdits`. Do not use `bypassPermissions` or `--dangerously-skip-permissions`. The install sets neither, and Groundwork's authorization prompt is not verified under them.
- **No unattended production or destructive operations.** Production, cloud, cluster, destructive and credential-related actions need a person to answer the permission prompt in an interactive session. Unattended runs — `claude -p`, scheduled routines, background agents — must not perform them. In a headless run nobody can answer the prompt, so such an action is denied.
- **Guards still apply.** The protected-branch guard (`block_protected_push.py`) still blocks direct pushes to protected branches. Merges, tags and releases still need the owner's approval.
- **Not a sandbox.** Groundwork's checks confirm intent. They do not contain programs (see Limits).

## What happens

| Step | Who | What Groundwork does |
|---|---|---|
| Intake | the prompt hook | A ticket key (`COR-123`) or MATERIAL engineering work becomes a task. Questions, slash commands and keyless STANDARD work do not. MATERIAL when cloud, infrastructure, data, security, production or deployment words appear. MATERIAL tasks get a native OpenSpec change (`openspec new change <key>-<slug>`). Claude is told to plan and implement it the native way. |
| Plan | Claude, with the owner | The native OpenSpec artifacts are the plan. Add an un-numbered `## Verification` section (in `design.md`, `proposal.md` or `tasks.md`) with one line per command, each starting with the command in backticks (`` - `pytest -q` — unit tests ``). Revise any artifact at any time. Groundwork reads them fresh on every check. |
| Implement | Claude | Ordinary edits, builds, tests, commits and pushes run without prompts. Sensitive actions show Claude Code's permission prompt (below). |
| Evidence | the hook | Records each run of a declared verification command (passed or failed, on which version of the code), each foreground review's `REVIEW RESULT`, and each sensitive operation that ran. |
| Complete | Claude runs `groundwork task complete <KEY>`, or archives natively | MATERIAL: every task in `tasks.md` is checked, each declared verification passed on the current code after the last sensitive operation, and the latest review reports `Must-fix: 0`. STANDARD: on request. A native archive (`openspec archive`, `/opsx:archive`) completes the task when this evidence is in place. Otherwise it reports what is missing. |

### Per-role review

Review evidence is kept per role, so a later reviewer cannot hide an earlier finding.

- Roles: `code` is always required; `security` too when the task's risk categories include security.
- A review's role is the `Role:` line of its `REVIEW RESULT` block, else `security` when the reviewer's name contains "secur", else `code`.
- For every required role, the latest review on the current fingerprint must say `approve` with `Must-fix: 0`. A missing role fails closed. A `changes-required` verdict with `Must-fix: 0` counts as unresolved.
- The Stop gate, `groundwork task complete` and the `gh pr create` check use the same rule.

### Worker sessions

A session started with `GROUNDWORK_WORKER=1` records no task at intake. The War Room sets it for every role session
([WAR-ROOM.md](WAR-ROOM.md)), so a role's prompt never becomes a stray task. All other checks still apply in a worker session.

Phase comes from the native artifacts: **planning** (no `tasks.md` yet), **implementing** (unchecked tasks), **verifying** (all checked), **archived** (moved to `openspec/changes/archive/`).

Evidence follows the content of the code, not the plan:
- Editing the proposal, design, specs or tasks, syncing specs, archiving, staging and committing never make a passed verification stale.
- Changing a file does.
- The latest run on the current code decides. In one command, a verification counts only when it ran after any sensitive operation in that command.

## What asks for authorization

Groundwork returns Claude Code's native `ask` decision, which shows the usual permission prompt. It does this in every repository, task or no task, for:

- cloud, cluster, Terraform and Helm changes (`gcloud … create`, `kubectl apply`, `terraform apply`, …), database clients, `ssh`, and HTTP requests that send data;
- recursive deletes of, or outside, the working directory (`rm -rf .`, `rm -rf ~/x`, `rm -rf "$VAR"`, `cd /other && rm -rf data`). Deletes inside it and in temporary directories do not ask;
- destructive Git, also behind `git -C dir` or `-c k=v`: forced or deleting push, `reset --hard`, `clean -f`, `branch -D`, `stash drop`/`clear`, `checkout .`/`restore .`, `checkout -f`/`switch -f`, `filter-branch`, `update-ref -d`, `reflog expire`;
- credential access: `.env`, SSH keys, cloud credential files, `gh auth`, `aws configure`, `kubectl get secret`, `vault`, and similar;
- `sudo`, `doas`, `su` and `pkexec` (also behind `env`, `time`, `timeout`, `xargs`), commands that cannot be checked (piped into a shell, computed, PowerShell), and changes to Claude Code settings, Groundwork's hooks or the task ledger. Running the task CLI never asks, unless its output is redirected into one of those files.

Commands are checked inside wrappers, nested shells, scripts run directly, command substitutions and here-documents. File tools cannot write the task ledger. Pushes to protected branches are still blocked by `block_protected_push.py`.

`command claude --version`, `--help`, `plugin validate <dir>`, `plugin test <dir>` and `plugin list` start no session and do not ask; so does a bare `claude --version` or `--help`, which exit at once whatever a wrapper adds. A bare read-only subcommand (`claude plugin validate …`) is turned back, without a prompt, with the `command claude` form to use: a shell function or alias named `claude` may add options that start a session. Any other `claude` command asks.

Reading protected files does not stop the owner. A command that names Claude Code settings, Groundwork's hooks or the task ledger and shows no sign of changing anything is denied without a prompt, and Claude is told to read with `cat`, `head`, `grep`, `jq` or `groundwork task show`, which pass. A command that may change them (a redirect, `cp`, `mv`, `rm`, `sed -i`, a script that writes, `export`, a Groundwork or Claude command) still asks.

### Session approvals and scopes

The owner approves a kind of action once per session, not each command (`hooks/groundwork_scope.py`).

| Action | Prompt |
|---|---|
| Irreversible only in principle, with a complete backup taken first (local deletes and overwrites; Git work other than pushes, `gc`, `reflog expire`) | none: it runs |
| An approvable kind: `config` (Claude settings, hooks, ledger), `credentials`, `claude-session`, `remote`, `docker`, `database`, `ansible`, `sudo` | the first one asks; approving it approves that kind for the rest of the session (4 h), and later ones run |
| Irreversible with no backup possible (a forced push, a delete of a computed path, an unparseable command), a production change | asks every time |
| Reading protected files | none: a command that only reads them runs |

A scope can be approved up front in one prompt: `python3 ~/.claude/hooks/groundwork_scope.py request config credentials --target 'aws:<account>=nonprod' --why "<task>"`. An approval is recorded by the gate's PostToolUse handler after the approved call ran, so Claude cannot record one itself, and it belongs to the session that approved it.

Nothing is hidden: every refusal, prompt, approval and approved use is a line in `$CLAUDE_CONFIG_DIR/groundwork/stops.log` (`groundwork_scope.py log`). `GROUNDWORK_STOP=ask` prompts for every stop with no session approvals; `GROUNDWORK_STOP=deny` refuses with the reason instead of prompting.

### Cloud and cluster targets

Changes made with `aws`, `gcloud`, `gsutil`, `bq`, `az`, `kubectl`, `helm`, `terraform` or `tofu` are decided by where they land (`hooks/groundwork_targets.py`). Reads (`get`, `describe`, `list`, `plan`) are not gated.

| Target | Change |
|---|---|
| Local cluster (API server on `127.0.0.1` or `localhost`) | runs, with the usual export backup |
| Tool on the `git` channel | refused: make the change in the repository and open a pull request |
| Not confirmed (or confirmed more than 90 days ago) | refused, naming the `confirm` command; Claude runs it and the owner gets one prompt to record the target as non-production or production |
| Confirmed non-production | runs; an irreversible change (delete, terminate, destroy, any `terraform`/`tofu` apply) asks every time |
| Confirmed production | a prompt for each change |
| Target cannot be determined (computed profile or context, a cluster chosen by a flag, failed login, unknown directory) | asks every time, saying the target could not be checked |

A target is keyed by what cannot be renamed: the AWS account ID (`aws sts get-caller-identity`), the GCP project ID, the Kubernetes API server address, the Terraform directory and workspace. Kubernetes and GCP lookups run on every change, so `kubectl config use-context` or `gcloud config set project` between calls is always seen; the AWS identity is cached for 5 minutes per profile and is looked up again when the AWS config, credentials, SSO login or credential variables change. A cluster or identity chosen by a flag (`--server`, `-s`, `--cluster`, `--user`, `--token`, `--kube-apiserver`) asks every time; the project named in `gcloud projects <verb> <project>` is the one checked. The registry is `$CLAUDE_CONFIG_DIR/groundwork/targets.json` (mode 0600). Writing Groundwork's own records under `$CLAUDE_CONFIG_DIR/groundwork` (anything but `investigations/` and `briefs/`) asks every time, and no scope covers it: whatever writes them can approve itself. `confirm`, `forget`, `channel` and `groundwork_scope.py request` each prompt the owner; these scripts in any other form (another copy, an interpreter option, a second command in the same call) also ask every time.

Refusals are only the owner's own rules: a change on a git-only tool, and a target not confirmed yet (followed by the one confirm prompt). Everything else that is not allowed asks. Every decision is in the log.

Known limits: a target named only inside a resource path or URL (`gs://` buckets and `projects/<other>/…` paths in another project) is judged by the active project; a script Claude writes runs with the owner's file access, so protection against it is by text only (the sandbox's `denyWrite` makes it OS-enforced).

```bash
python3 ~/.claude/hooks/groundwork_targets.py list
python3 ~/.claude/hooks/groundwork_targets.py channel gcloud git      # gcloud changes only through the repository
python3 ~/.claude/hooks/groundwork_targets.py forget aws:111111111111
```

Not covered: a script or tool that chooses its own target is not checked as a cloud change; its local effects are still backed up.

### Automatic backup before irreversible actions

The gate takes the backup itself, before the prompt, whatever the command, so it does not depend on Claude remembering (`hooks/groundwork_backup.py`). Work Git can already bring back (tracked, unchanged files; commits, pushes and pull requests) is not copied again.

| Action | What is backed up | Prompt |
|---|---|---|
| Any command that deletes or overwrites local files: `rm`, `find -delete`, `>` (not `>>`), `mv`/`cp`/`install`/`ln -f` onto a file, `sed -i`/`perl -i`, `truncate`, `dd of=`, `tee`, `shred`, `git checkout`/`restore`/`rm` of a path, also inside `sh -c` and `eval` | the files Git cannot restore: untracked files (ignored ones too: local state, databases, `.env`), modified files, nested repositories (whole, `.git` included), and everything outside a repository | none, unless the action is gated anyway or the backup fails |
| Edit, Write and NotebookEdit on an existing file | the file, when Git cannot restore it | none, unless the backup fails |
| Destructive Git (list above), also inside `sh -c` and `eval` | uncommitted changes (`git stash create`) and every branch, remote-tracking, tag and stash tip in `repo.bundle` (only commits no remote-tracking branch has; nothing is left under `refs/`, so a later `push --mirror` cannot publish it), and untracked files (ignored ones too for `clean -x`); before a push the tips are only listed (`refs.txt`); over 2,000 refs only branches are kept. Git aimed elsewhere by `--git-dir`, `-c core.worktree`, `GIT_DIR`/`GIT_WORK_TREE` (on the command, exported in it, or in the environment) or an unfollowable `cd` gets no backup, and the prompt says so | asks, naming each backup |
| `kubectl` mutations, `helm upgrade/uninstall/rollback`, state-changing `terraform` | `kubectl get … -o yaml` of the named objects, `helm get all <release>`, `terraform state pull` (mode 0600), run with the `KUBECONFIG`, `HELM_*` and `TF_WORKSPACE`/`TF_DATA_DIR`/`TF_CLI_ARGS*` the command sets. Partial output (some objects missing) is kept and marked incomplete; "nothing existed" only when every error is a not-found. A computed target, or an earlier `terraform workspace select/new` or `kubectl config use-context` in the same command, gets no backup | asks, naming the backup, or saying it failed |
| Paths from variables or command output (`rm "$X"`, `… \| xargs rm`), or where the directory is unknown | cannot be resolved first; a variable assigned only from `mktemp` in the same command is a temporary file and is skipped; brace expansion and `$OLDPWD` are not resolved; a name assigned twice counts as computed | asks: "no backup" |
| `git worktree remove --force`, `git submodule deinit --force`, `git gc --prune=now` | the worktree (as a Git backup) or the submodule directories; nothing for `gc` | asks |
| Cloud APIs (`gcloud`, `aws`, `az`), databases, remote hosts | no automatic backup | asks, saying so |

Prompts say exactly what the backup covers: Git work "backup saved first"; a push "local branch tips listed", because commits only the remote has are not saved; cluster and Terraform changes "configuration exported", because data in deleted volumes, databases or cloud resources is not saved. A `.git` directory, or any tree holding one (nested repository, submodule), is backed up whole. `$(…)` and backtick commands are checked like the rest.

Directory tracking follows literal `cd`/`pushd` and `env -C`/`sudo -D`. A `cd` inside `( … )`, a pipeline or the background ends there. The directory becomes unknown after `popd`, `cd -`, a computed target, a `cd` after `||`, a `cd` after `&&` once that chain ends, a `cd` at the end of a pipeline (zsh runs it in the current shell), or a `cd` into a missing directory not followed by `&&`. An earlier cluster, context or workspace switch in the same command (`get-credentials`, `update-kubeconfig`, `kubectx`, `kubens`, `kubectl config use-context`/`set-context`/`set current-context`, `terraform workspace select/new`, also inside `sh -c`) means no backup. `helm uninstall` of several releases at once is not backed up; `terraform workspace delete X` exports X's state.

Each backup is `$CLAUDE_CONFIG_DIR/groundwork/backups/<id>/` (mode 0700) with `manifest.json` and `RESTORE.txt` (the restore commands). Limits: 50 MB and 20,000 files per backup, and 7 s for all backups of one call (inside the hook's 10 s timeout); over that the backup is refused and the prompt says approving is unrecoverable (for example `rm -rf node_modules`). A failed backup leaves no partial directory. The newest 200 Edit/Write backups and the newest 50 of every other kind are kept. `python3 ~/.claude/hooks/groundwork_backup.py list` / `show <id>`.

Not covered: programs that change files themselves (`python3 x.py`, `make`, scripts run directly), and extractors and sync tools that overwrite files (`rsync`, `tar -x`, `unzip -o`).

## Commands

```bash
groundwork task list            # open tasks in this repository (--all: every repository)
groundwork task show COR-123    # one task: phase, progress, verification state, review, history
groundwork task complete COR-123
groundwork task cancel COR-123
groundwork task block COR-123 "waiting for the network team"   # or --clear
groundwork task intake "deploy the cache to production"        # record work the intake missed
groundwork task note COR-123 "the retry helper has a stale TODO"  # record an unrelated finding; no task, no change
groundwork task fingerprint     # the content fingerprint a reviewer reports as `Reviewed:` (--commit REV for a commit)
```

`show` and `complete` also print scope warnings: changed files the plan never names, and TODO or FIXME lines added
since the task started. They are warnings only. A file changed to clear a genuine blocker is fine once the plan says
why; otherwise revert it and record it as a note. Running several tasks at once: [COORDINATION.md](COORDINATION.md).

A new session sees each open task as one line: `KEY [phase n/m] title · evidence: … · next: …`.

## Where state lives

- The plan is the OpenSpec change in the repository, or in an OpenSpec store when one is configured (below).
- The ledger is `~/.claude/groundwork/tasks/<repo>-<hash>/<KEY>.json`, outside the repository, so a cloned repository cannot ship evidence.
- There is one ledger per repository, shared by all its linked worktrees: the key comes from the main worktree (the parent of `git rev-parse --git-common-dir`). A task recorded under an older per-worktree key is still found, and wins when both hold the same key. The code fingerprint stays specific to the worktree you are in.
- A separate `CLAUDE_CONFIG_DIR` (for example work and personal) has its own ledgers. Run `groundwork` commands with the same `CLAUDE_CONFIG_DIR` the session used, or they look in the other ledger.
- Workflow runs, plans and War Room rooms live in the same ledger directory: [STATE-ENGINE.md](STATE-ENGINE.md#storage-and-lifecycle).
- Uninstall keeps the ledger. Records from the earlier approval-code build are read as open tasks.

### Keeping OpenSpec files out of the repository (opt-in)

By default a MATERIAL task in a repository without `openspec/` runs `openspec init` there and adds `openspec/changes/<change>/`. To keep company or shared repositories clean, put the changes in one OpenSpec store instead:

```bash
openspec store setup gw-tasks --path ~/groundwork-tasks
```

```bash
python3 -c 'import json,pathlib; p=pathlib.Path.home()/".claude/groundwork/config.json"; c=json.loads(p.read_text()) if p.exists() else {}; c["openspec_store"]="gw-tasks"; p.write_text(json.dumps(c, indent=2, sort_keys=True)+"\n")'
```

- `openspec_store` in `~/.claude/groundwork/config.json` is the store id (kebab-case). Unset means today's behaviour.
- A repository without its own `openspec/` gets its changes in the store as `<repo>-<hash>-<key>-<slug>`, so repositories never clash. Groundwork runs `openspec new change … --store <id>` and never `openspec init` in the repository. The task snapshot, the review gate and `groundwork task status` read the store, and list only this repository's changes.
- A repository that already has `openspec/` keeps its changes in-repo.
- `openspec store setup` makes the store its own git repository (pass `--no-init-git` to skip). The review gate uses git there to see uncommitted changes, so keep it a git repository and commit finished changes in it.
- If the store id is not registered, nothing is created and the intake message says so.
- `/opsx:*`: the OpenSpec skills already pass `--store <id>` when told the work lives in a store (their "Store selection" rule). The intake message names the store, so Claude carries `--store` through propose, apply and archive. Running `openspec` by hand, add `--store <id>` yourself.

## Switching it off

Set `"GROUNDWORK_TASK_GATE": "off"` in the `env` of `~/.claude/settings.json`. Edits to settings ask first.

## Limits

- **Headless runs.** In a non-interactive `claude -p` run nobody can answer the prompt, so sensitive actions are denied, and Claude sees the reason. Run them interactively.
- **Not a sandbox.** Programs such as Python or Node are not inspected. A script Claude writes can call a cloud API that the shell check cannot see. MCP tools are left to Claude Code's own permission rules.
- **Intake is keyword-based.** It can miss MATERIAL work or flag harmless work. Use `groundwork task intake` or `groundwork task cancel`.
- **Shell checking is conservative.** What cannot be parsed asks. After a `cd`, a recursive delete is judged in every directory the command may be in, so `cd frontend && … && cd .. && rm -rf frontend/dist` asks. This includes `xargs … sh -c '…'`, `sh -c "$(…)"`, `eval "$(…)"` and a script written and run in the same command. A command name taken from a computed variable (`TF=$(command -v terraform); $TF apply`) is not resolved.
- **Parsed the way bash parses.** `[[` is a test only where bash reads a command name, a carriage return is part of a
  word (it never starts a comment), and credential directories count with or without a trailing slash (`~/.ssh`, all of
  `~/.aws` and `~/.config/gcloud`). A `cd` into the Claude config directory is followed through earlier `cd`s and
  assignments in the same command. After a `cd` the gate cannot compute (`cd "$(…)"`, `cd -`, a glob, or CDPATH
  set), a `cd` whose target names the config directory (`.claude`, also as a glob such as `.cl*`) counts as
  entering it; the computed directory itself counts as inside when the command names the config directory's full
  path or `~/.claude`. A relative path is resolved against every directory the command may be in (`cd ~ && rm
  .claude/hooks/x`, a session started in the config directory, `env -C`, `of=PATH`), `sh -c` / `eval` strings
  are checked the same way, and removing or moving the config directory itself asks. Not followed: a path built
  at run time other than through a `cd` (a glob, a brace expansion, `$(…)`), names read from stdin (`xargs rm`),
  and deleting a directory above the config directory, which the delete checks cover (2026-10-12 security scan,
  F7, F8, F11, F12).
- **Reviews must run in the foreground** and end with a `REVIEW RESULT` block. Background reviews and background verification runs are not evidence.
- **Evidence fingerprint.** Untracked files larger than 5 MB count by size and modification time, not content, so staging such a file changes the fingerprint once. A change inside a git submodule's working tree is not seen until the submodule's commit changes.
- **Worker sessions are not tracked.** `GROUNDWORK_WORKER=1` skips only task intake; permission prompts and review gates still apply. A session started with it (for example `GROUNDWORK_WORKER=1 claude -p ...`) does work that no task records.
- **Not verified:** how the `ask` decision behaves under `bypassPermissions` mode.
