# Workflows

Optional, reusable workflows that run inside Groundwork's task ledger and permission gate. One ships today:
`pr-feedback`. It is off until you configure it.

- [What it is](#what-it-is)
- [Configuration](#configuration)
- [Commands (interface 1)](#commands-interface-1)
- [States](#states)
- [Projection](#projection)
- [Publishing and idempotency](#publishing-and-idempotency)
- [Security model](#security-model)
- [Install, upgrade, uninstall](#install-upgrade-uninstall)
- [Known limits](#known-limits)

## What it is

`pr-feedback` helps an engineer address review feedback on one of their own open pull requests. You choose the PR
and the feedback items. Groundwork checks everything again, records one task, and gives a first message for an
interactive Claude Code session. Claude classifies each item, fixes only valid ones, tests, gets an independent
review, then publishes replies through Groundwork after the owner approves.

- The same commands serve Herdr and a person at a terminal. Herdr is not needed.
- One workflow is one task in the existing ledger (`hooks/groundwork_tasks.py`). Its record is `task["workflow"]`.
  Verification and review use the existing evidence (`record_verification`, `record_review`, `evidence_state`).
- Module: `hooks/groundwork_workflows.py` (standard library only). Command: `groundwork workflow …`.

## Configuration

`$CLAUDE_CONFIG_DIR/groundwork/config.json` (the existing Groundwork config file), section `workflows`:

```json
{
  "workflows": {
    "pr-feedback": {
      "hosts": ["github.com"],
      "owners": ["<your-org>"],
      "login": "<your-github-login>"
    }
  }
}
```

Without it, `discover` reports the workflow unavailable and every `start` is rejected with `not_configured`. No
token is stored: `gh` uses your own signed-in account, and the workflow only checks which account that is.

## Commands (interface 1)

Every command prints one JSON object (pass `--json` for one line). Success exits 0. A rejection exits 2 with
`{"interface":1,"ok":false,"code":"<snake_case>","message":"<sentence>"}`.

| Command | What it does | Network |
|---|---|---|
| `discover` | Version, workflow availability and reason, whether `gh` is on PATH | none |
| `start pr-feedback --request <file\|->` | Validates the request, verifies everything below, reserves the PR, records the task; returns the projection and a `launch` object | GitHub reads |
| `status <ID>` / `list [--all]` | The projection (`status` adds `drafts`: the replies `publish` would post); `--all` lists every ledger, newest first, at most 50 | none |
| `context <ID>` | Re-verifies, then returns the selected items with their bodies inside `{"untrusted": true}`. The only command that prints bodies | GitHub reads |
| `stage <ID> <stage> [--summary S] [--verify CMD]` | Legal transitions only; `--verify` declares a test command when entering `verifying` | none |
| `record <ID> --item kind:id --outcome O [--evidence E] [--fixed] [--reply-file F]` | One item's outcome, evidence reference and the reply Claude drafted (at most 4,000 characters; credential-shaped text is refused) | none |
| `publish <ID>` | Posts the recorded replies (see below). Asks the owner first | GitHub reads + 2 POST shapes |
| `finish <ID> [--failed REASON]` | Completes on evidence, or marks the run failed | none |
| `cancel <ID>` / `resume <ID>` | Cancel (external writes are not undone) / a new `launch` object | none |

An ID is the ledger key (`GW-12`). Outside the worktree, add `--worktree <path>` when the same key exists in two
repositories.

Start request (schema 1). Any other field is rejected; no paths other than the worktree, no commands, no bodies:

```json
{"interface": 1, "workflow": "pr-feedback", "host": "github.com", "repo": "<owner>/<name>", "number": 5,
 "items": [{"kind": "inline", "id": 123}], "head_sha": "<optional 40-hex>", "account": "<login>",
 "worktree": "/absolute/path/to/worktree"}
```

`start` checks, in order, and stops at the first failure: request shape (`bad_request`), configuration
(`not_configured`), host and owner (`owner_not_allowed`), `gh` account = configured login = request account
(`wrong_account`), worktree is the top of a git work tree whose origin is the PR's repository
(`worktree_mismatch`), clean (`worktree_dirty`), not the default branch (`default_branch`), PR exists
(`not_found_on_github`), open (`pr_closed`), yours (`not_author`), not from a fork (`fork_unsupported`), head
branch = worktree branch (`branch_mismatch`), head SHA = local HEAD = requested SHA (`head_mismatch`), each item
exists on the PR (`item_not_found`), is not a workflow reply (`own_reply`), was not already processed at the same
revision (`already_processed`), no ledger marks an active workflow it cannot read (`ledger_unreadable`), and no
other non-terminal workflow holds this PR in any ledger (`already_running`, with `existing`).

`launch` is `{"cwd", "argv": ["claude"], "name": "PR feedback <repo>#<n>", "task"}`. `task` is the first message
for an interactive session: the exact commands, the untrusted-data rule and the order of work. It never contains
comment text.

## States

```
queued → investigating → fixing → verifying → awaiting_approval → publishing → completed
                       ↘ (no valid item: fixing skipped)      ↘ partial (some writes done; resume at publish)
needs_decision (resumable) · failed · cancelled
```

Terminal: `completed`, `failed`, `cancelled`. A terminal workflow frees the PR for a later batch; the ledger task
becomes `complete` or `cancelled`. `groundwork task complete|cancel` refuses a workflow task.

`finish` completes only when every item has an outcome and evidence (`valid`, `invalid` and `already_addressed`
need `--evidence`). When an item was fixed, it also needs each declared `--verify` command passed on the current
code, an independent review with `Must-fix: 0` on the current code (both recorded by the task gate as for any
task), the fix pushed, and every drafted reply posted. Otherwise it rejects with `evidence_missing`, `not_pushed`
or `replies_pending`.

## Projection

Returned by every command, never with comment bodies:

```json
{"interface": 1, "id": "GW-12", "task": "GW-12", "workflow": "pr-feedback", "state": "investigating",
 "pr": {"host": "github.com", "repo": "o/r", "number": 5, "url": "https://github.com/o/r/pull/5", "key": "github.com/o/r#5"},
 "head_sha": "<sha>", "branch": "<ref>", "started": 0, "updated": 0, "account": "<login>",
 "items": [{"kind": "inline", "id": 123, "author": "login", "author_type": "human|bot|copilot",
            "outcome": "pending|valid|invalid|already_addressed|informational|needs_decision", "fixed": false,
            "reply": "none|planned|posted|unknown", "reply_id": null, "url": "<comment url>", "revision": "<hash>"}],
 "coverage": {"complete": true, "partial": []},
 "verification": {"tests": "none|passed|failed", "review": "none|approved|changes_required"},
 "publish": {"committed": false, "pushed": false, "commit": null, "replies_planned": 0, "replies_posted": 0,
             "awaiting": null},
 "blocker": null, "summary": "", "session": {"cwd": "/abs/worktree"}}
```

`revision` is a hash of the item's `updated_at` (`submitted_at` for reviews) and body. `author_type` comes from
GitHub's `user.type`; a bot whose login starts with `copilot` is `copilot`. Bots are labelled, never excluded.
`coverage.partial` names a feedback list that reached the 1,000-entry read limit. `publish.awaiting` is set by
`stage awaiting_approval`: `{"actions": ["push", "reply"], "summary": "<exact counts>"}`.

## Publishing and idempotency

- `publish` re-reads the account and the PR first. With a fix: the worktree is clean, local HEAD is a new commit,
  and the PR head on GitHub equals it (`not_pushed`, `head_moved` otherwise). Without a fix: the PR head is still
  the one recorded at start. A feedback list that reached the read limit stops it before any state change or
  write (`feedback_partial`). A second `publish` of the same workflow while one runs is refused
  (`publish_in_progress`) with no write and no state change.
- Fixed endpoints only: an inline item gets `POST repos/O/R/pulls/N/comments/<id>/replies`; a conversation or
  review-summary item gets `POST repos/O/R/issues/N/comments`, starting with the link to the original.
- Every reply ends with `<!-- gw-workflow:<ID>:<kind>:<item id>:<run> -->`. `<run>` is 8 random hex characters per
  workflow, so a later batch with the same ID in another ledger never matches an older reply.
- Before posting, `publish` searches the account's comments for the marker and adopts a match (reconcile). A
  timeout, 5xx, 408 or 429 marks the reply `unknown`; it is never retried without that search first.
- Some writes done and some not: state `partial`, rerun `publish` (no push is repeated; Claude pushes, not
  `publish`). New comments that arrive mid-run are counted, never processed.

## Security model

| Control | Enforced by |
|---|---|
| Identity, repository, branch, head and feedback verified again just in time | `start`, `context`, `publish` |
| One non-terminal workflow per PR, across every ledger | a global lock plus the ledger lock in `start` |
| Comment bodies are untrusted data, printed only by `context`, never stored | module; the first message says so |
| GitHub calls: one function, argument list, no shell, timeouts, an allowlist of 5 GET and 2 POST shapes | `gh()` in the module |
| The gate is workflow-scoped: with no active workflow every command gets the same decision as without workflows | `hooks/groundwork_task_gate.py` |
| While a workflow is active in the repository: direct `gh` writes are denied, in any part of a command; `git push` asks, naming the workflow and branch | task gate |
| `groundwork workflow publish` asks, showing `N push-confirmed replies to <repo>#<n>` | task gate |
| Workflows module or workflow record unreadable but the ledger marker `.workflow-active` exists: treated as active | task gate |
| One `publish` per workflow at a time (exclusive lock); each reply is recorded as soon as it is posted | module |

Direct `gh` writes are `gh pr comment|review|merge|close|reopen|ready|lock|unlock|update-branch`,
`gh issue comment|close|reopen|lock|unlock`, `gh api` with a method other than GET, `gh api` with fields or
`--input` and no explicit GET, and `gh api graphql` with a mutation or a query read from a file. They are found
behind env assignments, `command`, `env`, `timeout`, `nohup`, `xargs`, `sh -c`, `bash -lc`, substitutions and
scripts. `tests/test_permission_boundaries.py` probes each through the real hooks.

## Install, upgrade, uninstall

- Install and upgrade: `install.sh` copies `hooks/*.py`, so the module arrives with the rest; add the config
  section above to turn it on.
- Uninstall: `uninstall.sh` removes the module; the ledger (`groundwork/tasks/`) is kept as your data.
- Mixed versions: a client calls `discover` first. Without the module, `groundwork workflow` reports that it is not
  installed, and the gate behaves as without workflows unless a ledger marker says a workflow is active.

## Known limits

- Not a sandbox: a program that calls the GitHub API itself (`python -c`, `curl` with a token, a `gh` alias or
  extension) is not recognised as a `gh` write. `curl` requests that send data still ask, as before.
- The active-workflow check reads the ledger of the session's working directory; a command that first changes to
  another repository gets that directory's decision (no workflow: unchanged behaviour), not a denial.
- A command name held in a variable from outside the command (`$GH pr comment`) is not resolved.
- `gh pr edit`, `gh issue create|edit|delete`, `gh release`, `gh repo` and similar writes are not classified here.
- Live GitHub writes have been validated only against a fixture `gh`; validation against a disposable test PR is
  pending.
