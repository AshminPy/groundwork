# Core layer (2.8.0)

The checks Groundwork runs under every Task. Terms: [GLOSSARY.md](../GLOSSARY.md). Decisions: [ADR 0001](adr/0001-build-2-8-from-2-6.md), [0002](adr/0002-no-command-lists-for-bash.md), [0003](adr/0003-detect-changes-by-git-status.md). Change record: `openspec/changes/gw-2-8-core-layer-on-2-6/`.

- [Task or Request](#task-or-request)
- [Pieces and switches](#pieces-and-switches)
- [Shell commands](#shell-commands)
- [Exempt paths](#exempt-paths)
- [Where to look](#where-to-look)
- [Limits](#limits)

## Task or Request
| Prompt | Kind | Gated |
|---|---|---|
| Names a ticket key (`COR-123`, `FD-23453`) and asks for work | Task, bound to this session | yes |
| Starts with `task:` | Task, bound to this session | yes |
| Anything else | Request | never |

A keyless follow-up in a session that already has a Task continues that Task.

## Pieces and switches
Each piece turns off with `GROUNDWORK_<PIECE>=off` in the environment or settings `env`. Only hooks honour it, and each use is logged to `<config>/groundwork/core-layer.log`. The task CLI (`groundwork task complete|cancel`) never honours a switch.

| Piece | Switch | What it does |
|---|---|---|
| Claims | `CLAIMS` | In a session with a bound Task only, blocks a reply that claims a result without session output behind it. Claims checked: pushed, merged, tests pass, plan ran, deployed/applied/live, done, fixed, resolved, verified. "Done", "fixed" and "resolved" need a passing test or plan check after the last edit, but only when the session edited code. "Verified" needs any successful command or read after the last edit. These are not claims: passive descriptions ("backups are done at 02:00"); results by others or from before ("deployed by the platform team last week", "already merged upstream", "live in prod per the console"); and statements about the contract itself. Requests and untracked sessions are never claim-checked. Cited `file:line` references are checked across every repository the session touched |
| Contract | `CONTRACT` | File tools wait for a valid contract; shell changes while it is incomplete are Out-of-contract changes |
| Done rules | `DONE` | Completion needs a valid contract, passing plan checks on the current code, and no changed file the plan does not name. Files already changed when the Task began and still unchanged, and commits by other authors (a pull), do not count |
| Risk raise | `RISK` | File-tool content touching IAM, security groups, firewall or network resources makes the Task MATERIAL with high risk. Shell commands never raise risk |
| Review rules | `REVIEW` | Reviewer launch waits for a valid contract with at least one plan check, all passing, and no unreported Out-of-contract change. In a Task session a review must run in the foreground (a background review is denied). A review during which the repository changed does not count |
| Session context | `SESSION_CONTEXT` | Snapshot and brief show only this session's Tasks; briefs expire after 7 days |
| All core-layer checks | `GROUNDWORK_WORKER=1` | Reserved for headless worker sessions; nothing in this release sets it. When it is set, the session has no active Task, so none of the pieces above apply and replies are not claim-checked. Each use is logged. Like every switch, the task CLI ignores it |
| Whole hooks | `GROUNDWORK_TASK_GATE=off`, `GROUNDWORK_REPLY_CHECK=off` | Turn off the task gate (including every core-layer check that runs inside it) or the reply check. Each use is logged |

Every hook runs as `python3 -I -S` (isolated, no `site`): no `PYTHON*` variables, no user or system site-packages, no `.pth` file or `sitecustomize` at start-up, and no script or current directory on the import path. The hooks use the standard library only. File tools ask before writing `sitecustomize.py`, `usercustomize.py` or any `.pth` file, and before writing anything under `<config>/groundwork` except briefs, investigations and contracts.

A Task recorded since 2.8.0 is marked `contract_required` in the ledger. Deleting its contract file never turns the gates off; the Task then reads as "no contract yet".

Inside the active Task's repository, nothing is exempt from the contract except the Task's own OpenSpec change folder. Even there, the exemption needs three things:
- the path, as written, lies inside that folder;
- no component from the repository root to it is a symbolic link;
- an existing file has no other hard link.

Swapping a change folder for a link is itself detected as an Out-of-contract change. Outside the repository, the scratchpad, temporary folders and Obsidian vaults are exempt only when no `.git` entry (valid or not) appears in the path or any parent.

Claim evidence comes from what a command executed, never from text inside it:
- the runner must be the executed program, not `echo` or `grep`, with no `||` that could hide its exit status;
- a dry run or a `plan` never counts as a deploy;
- "plan ran" needs an executed terraform, tofu or terragrunt plan;
- "merged" needs `gh pr view|merge` output for the same PR number;
- "tests pass" and "done" need a passing test run recorded by the gate on the current code (by fingerprint), so a change made after the run, by any tool, makes them unsupported.

Sensitive operations are stored in the ledger, and reported to Claude, only as their shape: program, subcommands and flags, with every value replaced by `<redacted>`.

Always on: `.git` writes by file tools ask the owner; cancelling a Task asks the owner; wrapped task commands (`sh -c`, `eval`, `xargs`, substitutions) are denied.

## Shell commands
The core layer never refuses a shell command because of its text ([ADR 0002](adr/0002-no-command-lists-for-bash.md)). While the Task's contract is incomplete, the hook records the Task repository's state before each Bash call and compares after it ([ADR 0003](adr/0003-detect-changes-by-git-status.md)). The state is:
- the checked-out commit and branch;
- `git status` with untracked files, and the size and modification time of each listed file;
- files the index marks assume-unchanged or skip-worktree;
- the ignore rules kept outside the work tree (`.git/info/exclude`, `core.excludesFile`, `submodule.*.ignore`).

In every tracked session, each Bash call also compares Groundwork's own records before and after the call: the task's state, risk, OpenSpec change, sessions, plan-check and Out-of-contract records, the contract, and `settings.json`. The before-state is also kept in a per-session file outside the ledger, so a command that clears the watch is still compared. Groundwork's own task CLI, run on its own and written out (`groundwork task contract|show|note|complete …`), changes these records by design and is not reported; wrapped or compound forms are. A report names only the paths the call changed, never files that were already changed before it, and only naming those paths counts as reporting them. When the state after a call cannot be read, nothing is recorded and the gap is logged.

When either changed:
1. The change is recorded on the Task and in `core-layer.log`.
2. Claude is told at once, in the tool result.
3. Replies are blocked until one reports the change. A reply reports it by naming a changed path, or by calling it an out-of-contract change in a sentence that does not deny it. This holds even if the change was undone in the meantime.
4. A reviewer cannot be launched while a change is unreported.
5. The reply that answers a block is never blocked again. Anything it still leaves unreported is shown to the owner as a system message.

The same repository comparison runs around each review subagent; a changed repository means that review is not recorded. The fingerprint clears assume-unchanged and skip-worktree flags in its temporary index, so those flags cannot hide an edit from evidence or reviews. A sparse checkout's files left off disk are the exception.

## Exempt paths
File tools may write these while the contract is incomplete: the contract, `<config>/groundwork/{briefs,investigations,contracts}`, auto-memory (`<config>/projects/*/memory/`), plan-mode plans (`<config>/plans/`), the session scratchpad and temporary folders outside a repository, Obsidian vaults outside a repository, and the Task's own OpenSpec change folder. Nothing inside `.git` is exempt.

## Where to look
```
groundwork task contract <KEY>     # contract path and what is missing
groundwork task show <KEY>         # history, plan checks, Out-of-contract changes
groundwork progress                # where the current Task stands
tail <config>/groundwork/core-layer.log
```

## Limits
- Detection, not prevention, for shell commands: the change has happened when it is reported.
- Not detected: files ignored by `.gitignore` rules already in place, refs other than HEAD, changes outside the Task repository, and a background command's later writes.
- Without git, the state cannot be read and nothing is reported.
- **A shell command can tamper with Groundwork's own records.** The ledger, contract, per-session watch file and settings live in the user's config directory, which shell commands can write. A change made during a Bash call is reported, but the records are not protected. Edits made outside any watched call are not detected; for example, forged plan-check evidence written by a background process can open the review gate. So are edits made in a way that restores what the comparison reads, and deleting both the ledger and the watch file. The future fix is an OS sandbox that denies shell writes to `<config>/groundwork` (ADR 0002 keeps that option open, adopted only if it works with the network left open).
- **Parallel calls.** Two Bash calls running at the same time can make each other's record writes look like tampering, so a parallel call may be reported as an Out-of-contract change by mistake.
