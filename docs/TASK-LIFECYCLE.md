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
| Bind | the PreToolUse hook | Before a session's first change in a repository (an Edit/Write on a file in it, or a command there that is not known to only read), the session is bound to a task. With no open task bound, a keyless `GW-n` task is recorded. Reads and conversation record nothing. See [Continuity](#continuity). |
| Plan | Claude, with the owner | The native OpenSpec artifacts are the plan. Add an un-numbered `## Verification` section (in `design.md`, `proposal.md` or `tasks.md`) with one line per command, each starting with the command in backticks (`` - `pytest -q` — unit tests ``). Revise any artifact at any time. Groundwork reads them fresh on every check. |
| Implement | Claude | Ordinary edits, builds, tests, commits and pushes run without prompts. Sensitive actions show Claude Code's permission prompt (below). |
| Evidence | the hook | Records each run of a declared verification command (passed or failed, on which version of the code), each foreground review's `REVIEW RESULT`, and each sensitive operation that ran. |
| Complete | Claude runs `groundwork task complete <KEY>`, or archives natively | MATERIAL: every task in `tasks.md` is checked, each declared verification passed on the current code after the last sensitive operation, and the latest review reports `Must-fix: 0`. STANDARD: on request. A native archive (`openspec archive`, `/opsx:archive`) completes the task when this evidence is in place. Otherwise it reports what is missing. |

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

## Commands

```bash
groundwork task list            # open tasks in this repository (--all: every repository)
groundwork task show COR-123    # one task: phase, progress, verification state, review, history
groundwork task complete COR-123
groundwork task cancel COR-123
groundwork task block COR-123 "waiting for the network team"   # or --clear
groundwork task intake "deploy the cache to production"        # record work the intake missed
groundwork task update GW-4 --next "run the suite" --decision "ledger first, see hooks/groundwork_tasks.py:120"
groundwork task note COR-123 "the retry helper has a stale TODO"  # record an unrelated finding; no task, no change
groundwork task fingerprint     # the content fingerprint a reviewer reports as `Reviewed:` (--commit REV for a commit)
```

`show` and `complete` also print scope warnings: changed files the plan never names, and TODO or FIXME lines added
since the task started. They are warnings only. A file changed to clear a genuine blocker is fine once the plan says
why; otherwise revert it and record it as a note. Running several tasks at once: [COORDINATION.md](COORDINATION.md).

A new session sees each open task as one line: `KEY [phase n/m] title · evidence: … · next: …`.

## Evidence receipts

Every tool result leaves a receipt: tool, target (the repository path, or the cloud project, cluster or resource a command names), status and exit code, code revision (HEAD plus the content fingerprint) and time. Receipts are kept per session in `~/.claude/groundwork/state/receipts/<session>.jsonl` (owner-only, about the last 300, for 8 days; written only by Groundwork) and, for commands, on the bound task. A command run as `cd DIR && …` belongs to `DIR`. They never hold tool output.

- **Replies**: a reply that declares `validation: verified`, or cites evidence in `Evidence & references` after using tools, must be backed. Code claims (metadata evidence `repo`, `code`, `tests`, or a cited repository file) need a successful receipt on the current code; `tests` needs a command. `runtime` (or `environment`) is local execution and needs a successful command on the current code. Live claims (metadata evidence `live`, `cloud`, `cluster`, `logs`, `metrics`, `traces`, `api` or `mcp`) need a successful live receipt from this turn or the last 30 minutes, naming each identifier listed under `Resource / environment` (a local path or version there is not a live claim). Otherwise the reply is blocked once with the reason. `validation: partial` or `not verified` with the gap stated passes. A conceptual answer with no tools and no verification claim is never checked.
- **Freshness window**: `{"evidence": {"live_fresh_minutes": 30}}` in `~/.claude/groundwork/config.json`.
- **Completion and pull requests**: `groundwork task complete` needs each declared verification (MATERIAL; the receipt of the call it was recorded from), or at least one command (STANDARD), to have succeeded on the final code. `gh pr create` and `gh pr ready` need a successful command on the published commit's content.

## Continuity

The task record is the record of a tracked task; the branch is a field, not its key.

- **Owner's words**: each prompt of a bound session is kept word for word. One prompt is cut at 4,000 characters with a visible `[truncated: N more characters not kept]` marker. Past 16,000 characters in all, the oldest are removed and counted; `show` names the count. Prompts before the first change wait (up to 5, in a folder only Groundwork's prompt hook writes) and go into the task the session selects next. Recovered prompts are context, never an approval.
- **Claude's fields**: `groundwork task update KEY --next "…"` replaces the next step; `--goal`, `--constraint`, `--decision`, `--rejected` and `--progress` record the rest. A decision must cite a link, `file:line` or path, or it is refused.
- **Next-step ask**: at Stop, a tracked task with no next step is asked for one, once per task. Untracked turns are never asked.
- **Active task**: each session has one active task per repository: the ticket its prompt last named as the work (the key starts the prompt or a clause, or follows continue, resume, back to, switch to or work on), or the one chosen with `groundwork task select KEY`; a key that is only mentioned never switches or escalates a ticket; else the GW task its first change recorded. A later update to another task never changes it. When the selected task closes, the session has no task until it selects one or its next change records a new one; it never falls back to an older task. A selection that cannot be recorded (ledger busy, or the task is no longer open) says so at once, names the task that stays active and the `groundwork task select KEY` retry, and the prompt waits for that task. After a task closes, only commit, push, tag, archive or pull-request commands skip recording a new task.
- **Reload**: after compaction (SessionStart `compact`) and on resume (`resume`), the active task is loaded first, at most 1 KB: next step, then the latest instruction (cut with a pointer to the full record), then optional fields, then one line naming the other open tasks. Closed tasks are never loaded. A branch brief that was not imported into the bound task, or that no longer names only that task, is named as history and not loaded; the branch decision log is not part of a task reload. Instructions deferred while the ledger was busy belong to the task they were given for; the reload records them first, or shows them when the ledger is still busy, and they never move to another task. An instruction given while selecting a task that closed meanwhile is held for that closed task, and Claude is told the task needs an explicit reopen.
- **Brief**: on compact or resume, the branch brief's Goal, Decisions and Next step are imported once into the active task when the brief names its key and no other; a finished workflow's brief, and a brief on a branch whose key had an earlier, closed task, is never imported; the brief hook keeps maintaining and loading the brief. Its retirement waits for the criteria in `openspec/changes/core-task-continuity/design.md`.

## Where state lives

- The plan is the OpenSpec change in the repository, or in an OpenSpec store when one is configured (below).
- The ledger is `~/.claude/groundwork/tasks/<repo>-<hash>/<KEY>.json`, outside the repository, so a cloned repository cannot ship evidence.
- There is one ledger per repository. A separate `CLAUDE_CONFIG_DIR` (for example work and personal) has its own ledgers.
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
- **Not verified:** how the `ask` decision behaves under `bypassPermissions` mode.
