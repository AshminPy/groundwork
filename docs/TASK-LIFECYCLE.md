# Task tracking

Groundwork records engineering tasks, keeps them across sessions and ties completion to evidence. Native OpenSpec stays the workflow: explore, propose, apply, sync and archive work as they always do.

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
| Intake | the prompt hook, then the first change | Material work without a key is recorded at its first change (edit, shell write, commit, push, pull request or a helper's write) or when a plan is presented, so a question or a summary leaves no task. That first change is refused until the plan is approved. A ticket key (`COR-123`) or MATERIAL engineering work becomes a task. Questions, slash commands and keyless STANDARD work do not. MATERIAL when cloud, infrastructure, data, security, production or deployment words appear. MATERIAL tasks get a native OpenSpec change (`openspec new change <key>-<slug>`). Claude is told to plan and implement it the native way. |
| Approve | the owner, in native Plan mode | Claude presents the plan with `ExitPlanMode` naming the key. The approval is recorded only when the owner approves that same call in Plan mode (same `tool_use_id`, session and plan text). Until then, edits outside the task's own OpenSpec change, shell edits, commits, pushes and pull requests are denied. Fallback: `groundwork task approve <KEY>` in the owner's own terminal; Claude cannot run it. The approval lasts until the task is cancelled, revoked or approved again: fixes, review findings and a new session need no new one. It covers the repositories the plan lists; adding a repository needs a new approval. |
| Plan | Claude, with the owner | The native OpenSpec artifacts are the plan. Add an un-numbered `## Verification` section (in `design.md`, `proposal.md` or `tasks.md`) with one line per command, each starting with the command in backticks (`` - `pytest -q` — unit tests ``). Revise any artifact at any time. Groundwork reads them fresh on every check. |
| Implement | Claude | Ordinary edits, builds, tests, commits and pushes run without prompts. Sensitive actions show Claude Code's permission prompt (below). |
| Evidence | the hook | Records each run of a declared verification command, run on its own (passed or failed, on which version of the code), each `groundwork:reviewer` result captured at SubagentStop (foreground or background), and each sensitive operation that ran. |
| Pull request | the hook | `gh pr create` (also `--draft`, `gh pr new`, `gh pr ready`) is denied until every declared verification passed and a valid review reports `Must-fix: 0` at the fingerprint of the commit the PR carries: the `--head` branch (or the current branch) of this worktree's origin, pushed as it is locally; the branch is read from origin at the time of the call. Another repository, another owner, a non-local or unresolved head, a detached HEAD, an unpushed commit, a branch tracking another remote or an unreadable origin is denied; nothing falls back to HEAD. `gh api …/pulls`, MCP `create_pull_request` and `gh pr ready <PR>` are always denied, because their target cannot be matched to the reviewed commit; use `gh pr create`. An error in the check denies. A command that commits and opens the pull request in one step is denied: commit and push first, then run `gh pr create` on its own. The message says whether the recorded evidence is still current. |
| Complete | Claude runs `groundwork task complete <KEY>`, or archives natively | MATERIAL: every task in `tasks.md` is checked, each declared verification passed on the current code after the last sensitive operation, the latest review reports `Must-fix: 0`, the `## Outcome` is met, and every acceptance item is resolved. STANDARD: on request. Both need a [task note](USER-GUIDE.md#23-scope-warnings-and-task-notes) in the configured folder. Run it inside Claude Code: a plain terminal does not read the folder from Claude's settings. A native archive (`openspec archive`, `/opsx:archive`) completes the task when this evidence is in place. Otherwise it reports what is missing. |

A DONE or cancelled task is never reopened. A reminder, a duplicate or a continuation request (`continue`, `resume`, `check on …`) shows it. New work on its ticket becomes a new task (`GW-N`, `follows: <KEY>`).

Phase comes from the native artifacts: **planning** (no `tasks.md` yet), **implementing** (unchecked tasks), **verifying** (all checked), **archived** (moved to `openspec/changes/archive/`).

Evidence follows the content of the code, not the plan:
- Editing the proposal, design, specs or tasks, syncing specs, archiving, staging and committing never make a passed verification stale.
- Changing a file does.
- A check can name what it covers: `` - `pytest api` (paths: api/, shared/) ``. It then goes stale only when those files, or files no check covers, change. Without `(paths: …)` any change makes it stale, and so does anything uncertain. A stale check needs no rerun until the pull request.
- A cloud change makes every check stale, except one marked `(local)`, which reads only repository files. Reading the cloud or deleting scratch files makes nothing stale.
- The latest run on the current code decides. In one command, a verification counts only when it ran after any sensitive operation in that command.

## What asks for authorization

Groundwork returns Claude Code's native `ask` decision, which shows the usual permission prompt. It does this in every repository, task or no task, for:

- cloud, cluster, Terraform and Helm changes, database clients, `ssh`, and HTTP requests that send data. Google Cloud infrastructure changes are refused rather than asked: [Permissions](PERMISSIONS.md#hard-deny);
- destructive commands outside the [guarded list](PERMISSIONS.md#destructive-commands), such as `checkout -f`/`switch -f`, `filter-branch`, `update-ref -d` and `reflog expire`. Those on the list run through `groundwork task guard`;
- credential access: `.env`, SSH keys, cloud credential files, `gh auth`, `aws configure`, `kubectl get secret`, `vault`, and similar;
- `sudo`, `doas`, `su` and `pkexec` (also behind `env`, `time`, `timeout`, `xargs`), commands that cannot be checked (piped into a shell, computed, PowerShell), and changes to Claude Code settings, Groundwork's hooks or the task ledger. Running the task CLI never asks, unless its output is redirected into one of those files.

Commands are checked inside wrappers, nested shells, scripts run directly, command substitutions and here-documents. File tools cannot write the task ledger. Pushes to protected branches are still blocked by `block_protected_push.py`.

## Commands

```bash
groundwork task list            # open tasks in this repository (--all: every repository)
groundwork task show COR-123    # one task: phase, progress, verification state, review, history
groundwork task complete COR-123
groundwork task cancel COR-123
groundwork task block COR-123 "waiting for the network team" --on external   # --on owner|external|claude (default claude); or --clear
groundwork task intake "deploy the cache to production"        # record work the intake missed
groundwork task note COR-123 "the retry helper has a stale TODO"  # record an unrelated finding; no task, no change
groundwork task fingerprint     # the content fingerprint a reviewer reports as `Reviewed:` (--commit REV for a commit)
groundwork task check COR-123 -- <command>                      # run a declared check or acceptance command
groundwork task check COR-123 --observe A2 --evidence "<source + what was seen>"   # record an observation
groundwork task waive COR-123 A12 "<reason>"                    # owner only, from your own terminal
groundwork task guard prepare COR-123 -- <command>              # destructive command: fix targets, back up
groundwork task guard run COR-123 <id>                          # ask, check again, run it once
groundwork task status COR-123 --json                           # versioned read-only projection: steps, evidence, acceptance
groundwork task step COR-123 2.1 start                          # step checkpoint: start | done | block "<reason>"
groundwork task acceptance-report COR-123                       # redacted report under ~/.claude/groundwork/reports/
```

## One task per session

A session that records or resumes a task owns it (`session_bound` in the record). The existing classifier decides what a
new prompt in that session is:

| Request | What happens |
|---|---|
| General question | Answered. The task, its tracker and its binding do not change. |
| Related work (corrections, continuations, investigations, the next step) | Continues the owned task. Claude asks for a new plan approval in Plan mode only when the approved requirements, scope or risk materially change; routine corrections and progress do not. |
| Independent engineering task (another ticket as the work, or new tracked work) | Blocked (UserPromptSubmit `decision: "block"`) with the owned task's key and the command for a new session: `cd <repo> && claude "<request>"`, or a new Desktop session. A hook cannot start a session itself. The new session classifies it as SMALL or MATERIAL and gives it its own workflow, tracker, approval and evidence. |
| Ambiguous | Routed to clarify only when the answer changes the result. |

- **References:** another key that is only referenced (`as part of COR-1; COR-2 has the sizing`) creates no task.
- **Recovery:** a fresh session resumes a task only when the prompt names its key with a continuation (`continue COR-1`). Naming a key in a question binds nothing.
- **Attribution:** tools resolve the session's own task, so one session never uses another task's approval or evidence.
- **After completion:**
  - A session whose task closed resolves no other task.
  - Housekeeping of the finished task (archive, commit, push, pull) passes as in rc.1.
  - While another MATERIAL task is open in the same worktree, its covered operations outside its own OpenSpec change are denied. A task in another worktree never affects it.
- **Before rc.2:** a session bound to several tasks keeps the rc.1 resolution (newest bound task).
- **Repositories:** a task blocks other sessions only in the repositories its plan lists. The session that owns the task cannot leave it by changing folder, worktree or repository, or by using a helper agent.
- **Isolation:** a separate session or worktree isolates files and task records only, never credentials or cloud resources.

## Subagent handover

- **Assignment frame:** a subagent bound to a task (other than a reviewer) is told its task and the handover format at SubagentStart.
- **Handover:** the agent ends with `HANDOVER RESULT` and one field per line: Status (completed, partial, blocked or failed), Step `N.M`, Deliverables, Files, Verification, Risks, Next.
  - SubagentStop records it in `handovers[]`. A completed step becomes REPORTED COMPLETE, and a blocked step becomes BLOCKED with the agent's reason.
  - Without the block, the hand-back message is read instead; without that too, the outcome is `unknown`.
  - The agent's verification is a report; only the declared checks are evidence.
- **Step assignment:** an Agent prompt with a line `Step: N.M` starts that step for the agent type. Assigning a step that is already running or reported complete is warned, not refused.
- **Follow-up:** a finished agent is messaged again only with `Follow-up: <reason>`; new work goes to a fresh agent. Reviewers are never resumed.

## Workflow tracker

The task's workflow is its approved `tasks.md`: `## N. <phase>` headings and `- [ ] N.M <step>` lines (ids are stable). A step may end with `(repo: owner/name)`, `(after: N.M)` or `(owner)`; a backticked command links it to a declared check.
- **States** (derived, never stored): PENDING, RUNNING (a `step … start` checkpoint), REPORTED COMPLETE (ticked or `step … done`), VERIFIED (ticked and its linked check passed at the current code), FAILED, STALE (rework since the check), BLOCKED, WAITING (owner step). Progress can move backward. No percentages or ETAs.
- **Projection:** `groundwork task status KEY --json` (`"version": 1`) is read-only; `status KEY` prints the same step tree as text.
- **Pane:** the Groundwork Mod opens a read-only pane at session start when the session is linked to a task (another task open in the same folder is not shown; `continue KEY` links one), and `/gw-status [KEY]` reopens it without a Claude turn. It refreshes after each turn and every 15 seconds while open, renders the last good projection with its time, and marks it stale when a refresh fails. Sections: **Needs you** (owner steps, blockers recorded `--on owner`, a plan to approve or a PR to merge), **Waiting on others** (`--on external`), **Claude to fix** (FAILED, STALE and non-owner BLOCKED steps, Claude's own and unclassified older blockers) and **In progress**. A failed or stale check is never shown as the owner's. It makes no model calls and writes no task record. Without Mods (policy, older client), use `status KEY`.

## Acceptance tests

Acceptance tests prove the task's workflow works in the real environment. Code-level tests stay under `## Verification`.
- **Where:** a `## Acceptance` section in the change's `tasks.md` or `design.md`, items `A<n>` (format: the plan skill) each with `req:` (the requirement it proves), or `- none: <reason>`. Items never count as tasks.
- **Recording:** `run:` items only through `groundwork task check KEY -- <command>`, so the gate classifies the real command; PASS needs exit 0 and the `expect:` match, and only the matched line is kept, redacted. `observe:` items with `--observe … --evidence …`, which runs nothing and needs a source.
- **States:** passed, observed, waived, failed, stale, pending (a `post` item before the merge read-back, an `after:` item before its time, an item whose `needs:` prerequisites are not resolved) and untested. A result recorded before its prerequisites were resolved is stale. A result goes stale when its item text changes, the plan is re-approved, or a newer merged change of its repository touches its `paths:` (default: the files the task changed there). Unrelated commits do not invalidate it.
- **The owner's items:** `by: owner` marks one only the owner can do. It cannot be `stage: pre`, so it never holds up a pull request; `show` lists all of them as one test session after the merge, and they still stand between the task and DONE. An item without the mark is not recognized as the owner's.
- **Completion gate:** a MATERIAL task approved under schema 5 needs the section and every item passed, observed or waived. Waivers are owner-only. Tasks approved earlier show a warning in `status` until they are re-approved.
- **How it completed:** DONE records an outcome, shown by `complete`, `status`, `status --json`, the pane and the usage report: `VERIFIED` (every item passed or observed, or `- none: <reason>`), `EXCEPTIONS` (one or more items waived by the owner; each is listed with its reason) or `UNGATED` (a MATERIAL plan approved before schema 5, so acceptance was not checked). Only `VERIFIED` means the acceptance criteria were proven.
- **Limitation:** a manual cloud change made outside git does not invalidate a result; `env:` and `resource:` are kept for audit.

## Tasks that span repositories

- A `## Verification` command for another repository's PR ends with `(repo: owner/name)`; untagged commands check the home repository. The tag must be the home repository or declared as `pr: owner/name` in `## Outcome`.
- The PR gate, the push gate and the task's state changes all check only the checkout's own repository: its tagged checks, its `pre` acceptance items and a review at its fingerprint. A declared repository with no checks of its own is refused.
- In the other repository, the record with the same key uses the home plan and its approval only when the home plan declares that repository and the approval is current. Its check runs and reviews stay in its own record. DONE at home needs, for every declared repository, the PR merged at its validated head, that repository's checks and review at the merged head, and every acceptance item resolved.
- A check declared for another repository is refused (nothing runs) when run from the wrong checkout.

`show` and `complete` also print scope warnings: changed files the plan never names, and TODO or FIXME lines added
since the task started. They are warnings only. A file changed to clear a genuine blocker is fine once the plan says
why; otherwise revert it and record it as a note. Running several tasks at once: [COORDINATION.md](COORDINATION.md).

A new session sees each open task as one line: `KEY [phase n/m] title · evidence: … · next: …`.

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
- Store mode applies only when the repository has no `openspec/` folder of its own; an in-repo `openspec/` (tracked or not) always wins.
- `/opsx:*`: the OpenSpec skills already pass `--store <id>` when told the work lives in a store (their "Store selection" rule). The intake message names the store, so Claude carries `--store` through propose, apply and archive. Running `openspec` by hand, add `--store <id>` yourself.

## Switching it off

Set `"GROUNDWORK_TASK_GATE": "off"` in the `env` of `~/.claude/settings.json`. Edits to settings ask first.

## Limits

- **Evidence freshness.** The evidence fingerprint covers the repository's files only. It does not see installed copies (`~/.claude`), cloud or cluster state, environment variables, credentials or external services, so a change there does not make a check or acceptance result stale. `observe:` evidence is a point-in-time observation and is not re-checked; a waiver is never re-validated. Re-run the relevant check or observation after such a change.
- **Desktop cleanup.** Archiving a session or cleaning up a worktree in the Desktop app cannot be intercepted.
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
- **Review rounds.** Claude fixes findings and gets a new review without asking while that makes progress. The task is blocked for the owner when the same problem remains after two fix attempts, two more reviews do not lower the Must-fix count, or the reviewer names an owner decision. The reviewer reports this in its `Unresolved:` and `Owner decision:` lines; a re-review without `Unresolved:` counts as no progress. A clean review, or the owner's decision, starts the count again.
- **Reviews** count only from the `groundwork:reviewer` agent, ending with a `REVIEW RESULT` block naming the fingerprint. A verification run inside a compound command (`cmd; other`, `cmd | tail`) is not recorded: run each declared command on its own.
- **Approval gate reads shell edits conservatively.** `sed -i ''` and `perl -pi -e` can be denied before approval even for a file outside the repository, and credential reads are denied before approval (after approval, the usual ask applies).
- **Evidence fingerprint.** Untracked, non-ignored files count, so an untracked folder (`docs/`) makes the working tree differ from the commit a PR carries. The PR gate then names the paths: commit them, or exclude them locally in `.git/info/exclude`, then re-run the checks and one review. Untracked files larger than 5 MB count by size and modification time, not content, so staging such a file changes the fingerprint once. A change inside a git submodule's working tree is not seen until the submodule's commit changes.
- **Not verified:** how the `ask` decision behaves under `bypassPermissions` mode.
