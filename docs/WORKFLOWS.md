# Workflows

Optional, reusable workflows that run inside Groundwork's task ledger and permission gate. One ships today:
`pr-feedback`. It is off until you configure it.

- [What it is](#what-it-is)
- [Configuration](#configuration)
- [Commands (interface 1)](#commands-interface-1)
- [States](#states)
- [Projection](#projection)
- [Pushing the fix](#pushing-the-fix)
- [Publishing and idempotency](#publishing-and-idempotency)
- [Autopilot plan approval](#autopilot-plan-approval)
- [Security model](#security-model)
- [Coverage matrix](#coverage-matrix)
- [Install, upgrade, uninstall](#install-upgrade-uninstall)
- [Known limits](#known-limits)

## What it is

`pr-feedback` helps an engineer address review feedback on one of their own open pull requests. You choose the PR;
with `"selection": "all-eligible"` Groundwork takes every outstanding human and Copilot feedback item itself (a
client may still name items). Groundwork checks everything again, records one task, and gives a first message for
an interactive Claude Code session. Claude classifies each item, fixes only valid ones, tests, gets an independent
review, then pushes with `groundwork workflow push` and publishes replies, after the owner approves each.
Groundwork refuses the push and the replies about a code change until declared tests passed and an independent
review reported zero MUST FIX, both on the current code. While a workflow is active in its worktree, a raw
`git push` there is denied; the typed push is the agent's only push route.

Manual mode is the default and is unchanged: with no workflow configured, or none active in the working directory's
worktree, every command gets the same decision as Groundwork 2.8.1, with no workflow git call or ledger read.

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
| `discover` | Version, workflow availability and reason, `enrolled` (whether config.json has a pr-feedback section; without one a client shows nothing), whether `gh` is on PATH, `capabilities` (`all-eligible`, `resume`, `cancel`) | none |
| `start pr-feedback --request <file\|->` | Validates the request, verifies everything below, reserves the PR, records the task; returns the projection and a `launch` object | GitHub reads |
| `status <ID>` / `list [--all]` | The projection (`status` adds `drafts`: the replies `publish` would post); `--all` lists every ledger, newest first, at most 50 | none |
| `context <ID>` | Re-verifies, then returns the selected items with their bodies inside `{"untrusted": true}`. The only command that prints bodies | GitHub reads |
| `record <ID> --item kind:id --outcome O [--evidence E] [--fixed] [--verify CMD] [--reply-file F]` | One item's outcome, evidence reference and the reply Claude drafted (at most 4,000 characters; credential-shaped text is refused). `--verify` declares a test command for the change, exactly as it will run (at most 5). The state follows the record: `verifying` after a fix, `awaiting_approval` once every item has an outcome, `needs_decision` when one needs the owner | none |
| `stage <ID> <stage> [--summary S] [--verify CMD]` | Optional, for a person at a terminal: legal transitions only | none |
| `push <ID> --commit <SHA>` | Pushes exactly that commit to the workflow branch (see [Pushing the fix](#pushing-the-fix)). Run from the workflow worktree (`wrong_directory` otherwise). Asks the owner first | GitHub reads + one non-force `git push` |
| `publish <ID>` | Checks readiness, then posts the recorded replies (see below). Run from the workflow worktree (`wrong_directory` otherwise). Asks the owner first | GitHub reads + 2 POST shapes |
| `finish <ID> [--failed REASON]` | Completes on evidence, or marks the run failed | none |
| `resume <ID> [--request F]` | Re-checks worktree, origin, branch, that HEAD still contains the start commit, account and the PR, then returns a new `launch` object; the worktree's own uncommitted edits are kept | GitHub reads |
| `cancel <ID> [--request F]` | Cancel; refused (`cancel_unsafe`) while a publish runs or a reply's outcome is unknown, and (`autopilot_owned`, like `resume`) for an Autopilot workflow while Autopilot is running or paused. External writes are not undone; receipts and history are kept | none |
| `plan <ID> --file <F\|->` | Autopilot workflows only: records the session's plan (1 to 20,000 characters; credential-shaped text is refused). `revision` = first 16 hex digits of the text's SHA-256. A new text is a new revision, clears any decision and moves to `awaiting_plan_approval`; the same text again keeps an approval. See [Autopilot plan approval](#autopilot-plan-approval) | none |
| `plan-show <ID>` | `{workflow_id, state, revision, text, submitted, approved, decision}`; `no_plan` before the first plan | none |
| `plan-decision <ID> --request <F\|->` | The owner's decision on the current revision. Owner only: denied to every Claude session by the task gate | none |

An ID is the ledger key (`GW-12`). Outside the worktree, add `--worktree <path>` when the same key exists in two
repositories.

Start request (schema 1). Any other field is rejected; no paths other than the worktree, no commands, no bodies.
Either `"selection": "all-eligible"` or `items` (a list of `{"kind", "id"}`), never both:

```json
{"interface": 1, "workflow": "pr-feedback", "host": "github.com", "repo": "<owner>/<name>", "number": 5,
 "selection": "all-eligible", "head_sha": "<optional 40-hex>", "account": "<login>",
 "worktree": "/absolute/path/to/worktree"}
```

`all-eligible` takes, from a fresh read of GitHub, every conversation comment, inline comment and non-empty review
summary written by a person or Copilot, except: the PR author's own comments, other bots, workflow replies, items
this account already answered after their last edit (found by the reply markers on GitHub, so a cancelled earlier
workflow is honoured), and items an earlier workflow completed or replied to at the same revision. Oldest first, at
most 100; the rest is reported as `coverage.overflow`, never dropped silently. Nothing outstanding:
`nothing_to_address`, and no launch.

An optional `"origin": "autopilot"` marks a workflow started by Autopilot (recorded as `workflow.origin`; any other
value is `bad_request`). Without it the workflow is manual and behaves exactly as before: no `origin` or `plan` in its
record or projection, the same brief, the same states and gate decisions.

Resume and cancel requests from a client name the workflow exactly (any other field is rejected;
`identity_mismatch` when a value differs):

```json
{"interface": 1, "workflow": "pr-feedback", "id": "GW-12", "host": "github.com", "repo": "<owner>/<name>",
 "number": 5, "account": "<login>", "worktree": "/absolute/path/to/worktree"}
```

`start` checks, in order, and stops at the first failure: request shape (`bad_request`), configuration
(`not_configured`), host and owner (`owner_not_allowed`), `gh` account = configured login = request account
(`wrong_account`), worktree is the top of a git work tree whose origin is the PR's repository
(`worktree_mismatch`), clean (`worktree_dirty`), not the default branch (`default_branch`), PR exists
(`not_found_on_github`), open (`pr_closed`), yours (`not_author`), not from a fork (`fork_unsupported`), head
branch = worktree branch (`branch_mismatch`), head SHA = local HEAD = requested SHA (`head_mismatch`), each item
exists on the PR (`item_not_found`), is not a workflow reply (`own_reply`), was not already processed at the same
revision (`already_processed`), no ledger of this worktree or naming this PR marks an active workflow it cannot read
(`ledger_unreadable`; an unreadable ledger elsewhere is reported in `warnings`), and no other non-terminal workflow
holds this PR in any ledger (`already_running`, with `existing`).

`launch` is `{"cwd", "argv": ["claude"], "name": "PR feedback <repo>#<n>", "task"}`. `task` is the first message
for an interactive session: the exact commands, the untrusted-data rule and the order of work. It never contains
comment text. It starts with `Groundwork pr-feedback workflow brief:`; while the workflow is active,
prompts in its worktree belong to it: task intake records no other task and creates no OpenSpec change there.

## States

```
queued → investigating → fixing → verifying → awaiting_approval → publishing → completed
                       ↘ (no valid item: fixing skipped)      ↘ partial (some writes done; resume at publish)
needs_decision (resumable) · failed · cancelled

Autopilot only:  investigating → awaiting_plan_approval → (owner approves) fixing → …
                 awaiting_plan_approval → (owner requests changes) investigating · (owner rejects) cancelled
```

Terminal: `completed`, `failed`, `cancelled`. A terminal workflow frees the PR for a later batch; the ledger task
becomes `complete` or `cancelled`. `groundwork task complete|cancel` refuses a workflow task.

`finish` completes only when every item has an outcome and evidence (`valid`, `invalid` and `already_addressed`
need `--evidence`). When the worktree differs from the start commit (a commit or an edit, whatever `--fixed`
says), it also needs readiness (below), the current HEAD pushed with the PR head on GitHub equal to it, and every
drafted reply posted. Otherwise it rejects with `evidence_missing`, `not_pushed` or `replies_pending`.

Readiness, one predicate shared by `push`, `publish` and `finish`: nothing waits for the owner's decision, each
declared verification command passed on the current content, and an independent review with `Must-fix: 0` on the
current content. The commands are the workflow's `--verify` list.
Committing does not change the content fingerprint, so tests are not rerun just
to commit or push; any content change makes the proof stale.

Reviews are read from the reports Claude Code writes for each review subagent, in every Claude session that worked on
the workflow, when readiness is checked. Whether the reviewer ran in the foreground or background does not matter.
A review subagent has "review" in its name or type; a MUST FIX counts from any subagent.

| Review | Effect on push, publish and finish |
|---|---|
| Every review of the current content is approved with `Must-fix: 0` | allowed |
| Any report about the current content has a MUST FIX, even if a later report is clean or withdraws it | refused until the content changes and the new content has passing tests and its own clean review |
| A MUST FIX report that does not name the content | refused until the same reviewer repeats its result with `Reviewed:` |
| Names other content in `Reviewed:` | ignored |
| Still running, asked again and not yet answered, stopped, or incomplete without a MUST FIX | refused until it reports, or a clean review is launched after it stopped (10 minutes of silence when Claude Code recorded no end) |
| A session's records cannot be read | refused; cancel the workflow and start again |

The next reviewer is told to confirm earlier findings; Groundwork checks only that its review of the new content is
clean. When a finding is wrong, the session moves the workflow to `needs_decision` with the evidence and stops. There is
no override: if the owner agrees, the owner pushes by hand and cancels the workflow.

Risk: a workflow keeps its own proof rules and never becomes a MATERIAL task with an OpenSpec change. When a fix would
change security controls, IAM or permissions, secrets, production or deployment, or data, the session records the item
as `needs_decision` and stops, whether it finds this while investigating or in review. `push`, and `publish` for a
change, are refused until the item is recorded again with the owner's decision.

## Projection

Returned by every command, never with comment bodies:

```json
{"interface": 1, "id": "GW-12", "task": "GW-12", "workflow": "pr-feedback", "state": "investigating",
 "pr": {"host": "github.com", "repo": "o/r", "number": 5, "url": "https://github.com/o/r/pull/5", "key": "github.com/o/r#5"},
 "head_sha": "<sha>", "branch": "<ref>", "started": 0, "updated": 0, "last_activity": 0,
 "selection": "all-eligible|explicit", "account": "<login>",
 "items": [{"kind": "inline", "id": 123, "author": "login", "author_type": "human|bot|copilot",
            "outcome": "pending|valid|invalid|already_addressed|informational|needs_decision", "fixed": false,
            "reply": "none|planned|posted|unknown", "reply_id": null, "url": "<comment url>", "revision": "<hash>"}],
 "coverage": {"complete": true, "partial": [], "overflow": 0},
 "verification": {"tests": "none|passed|failed", "review": "none|approved|changes_required"},
 "publish": {"committed": false, "pushed": false, "commit": null, "replies_planned": 0, "replies_posted": 0,
             "awaiting": null},
 "blocker": null, "summary": "", "session": {"cwd": "/abs/worktree"}}
```

`revision` is a hash of the item's `updated_at` (`submitted_at` for reviews) and body. `author_type` comes from
GitHub's `user.type`; a bot whose login starts with `copilot` is `copilot`. Bots are labelled, never excluded.
`coverage.partial` names a feedback list that reached the 1,000-entry read limit; `coverage.overflow` counts
outstanding items beyond the 100 taken. `publish.awaiting` is set once every item has an outcome:
`{"actions": ["push", "reply"], "summary": "<exact counts>"}`. `last_activity` is when the record last changed (it
is not proof that a session stopped). There is no automatic expiry: an abandoned workflow is resumed or cancelled by
its owner.

## Pushing the fix

`groundwork workflow push <ID> --commit <SHA>` takes only the task and the commit the owner approves; the remote,
branch and refspec come from the workflow record. `--commit` must be the full id of the current HEAD; it binds the
approval to one commit and is never a push target of its own. Before any write, under the workflow's publish lock,
it refuses (`push_refused`, nothing pushed) unless:

- the workflow is active and not `publishing` or `partial`; the session runs in the workflow worktree;
- the worktree still exists, its origin is the PR's repository, it is on the workflow branch (not a protected one),
  clean, and HEAD is the approved commit, a new commit that contains the start commit (no force needed);
- readiness holds on that content (passing declared tests and a clean independent review);
- the `gh` account and the PR are still the recorded ones and the PR head on GitHub is the start commit or a commit
  this workflow pushed (`wrong_account`, `head_moved` otherwise).

It then runs one fixed command, `git -C <worktree> push --no-follow-tags --recurse-submodules=no <origin push URL>
<SHA>:refs/heads/<branch>`: no force, no other ref, no tag, no submodule, no shell, git redirection variables
(`GIT_DIR`, `GIT_WORK_TREE`, `GIT_CONFIG_*`, …) removed, the repository's own pre-push hooks kept. It reads the remote
branch back from the same URL (`git ls-remote`) and records the push as confirmed only when the remote branch is
exactly that commit. A rejected push is `push_failed` with the remote head it read; a push whose result cannot be
read back is `push_unknown`, and running `push` again reconciles from the read-back before anything is pushed. When
the remote already holds the approved commit (a push already made, or one the owner made by hand), the same checks
run and the push is recorded without pushing again. After a confirmed push is recorded, `push` sets
`refs/remotes/origin/<branch>` to the commit it read back, without another network request, and reports `tracking_ref`
as `refreshed` or `stale` (the ref is symbolic or could not be written). That ref is only a local cache: it never
fails or repeats the push, no local branch is changed, and nothing reads it as proof.

The task gate asks the owner before it runs, naming the task, the commit, the branch, the PR, the proof state and
the push URL git will use, and denies it outright when the same local checks already fail. The push URL is the
first one `git remote get-url --push origin` reports after `pushurl`, `insteadOf` and `pushInsteadOf`; `push`
refuses (`push_refused`, nothing pushed) unless it is an https, ssh or scp URL of the pull request's own host and
repository and no `url.*.insteadOf` or `url.*.pushInsteadOf` setting matches its start (git would rewrite a URL
given to `git push` again), reads it again immediately before pushing and refuses if it changed, and pushes to that
one URL only (other push URLs are not used). A local path, another repository or another host is refused, including
a change made after approval in the same command. A confirmed push proves that this URL holds the commit. Whether the pull
request received it is decided by GitHub: `publish` and `finish` both require the PR head
on GitHub to equal the pushed commit (`not_pushed` otherwise). A lag in GitHub's PR head therefore delays replies
and completion and never permits them early.

## Publishing and idempotency

- `publish` refuses before any write unless every item has an outcome (`items_pending`) and every drafted reply
  for a `valid`, `invalid` or `already_addressed` item has an evidence reference (`evidence_missing`). When the
  worktree differs from the start commit, readiness must hold (`evidence_missing`, naming what is missing).
- It then re-reads the account and the PR. With a change: the worktree is clean, local HEAD is a new commit,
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
- Each reply is posted only if its comment still exists at the revision it was evaluated at. A comment deleted or
  edited since is counted as `stale`, left unposted and named in the blocker (run `context`, record it again).
- Some writes done and some not: state `partial`, rerun `publish` (no push is repeated; `push` pushes, not
  `publish`). New comments that arrive mid-run are counted, never processed.

## Autopilot plan approval

A workflow started with `"origin": "autopilot"` cannot change code, push, publish or finish until the owner approves
its current plan. Manual workflows are untouched.

1. The brief tells the session to investigate read-only, write its plan to a file outside the worktree, run
   `groundwork workflow plan <ID> --file <path>`, and stop.
2. Until the current revision is approved, the task gate denies Edit, Write, MultiEdit and NotebookEdit on paths in the
   workflow worktree, every Bash or Monitor command there that may change state (the gate's existing read-only
   classification; reads, searches and Groundwork's own task and workflow commands still run), PowerShell there, and
   `groundwork workflow push|publish`. `groundwork autopilot pause|stop` stay allowed. The module also refuses `stage`
   to `fixing`, `verifying` or `awaiting_approval`, `record --fixed`, `push`, `publish` and `finish`
   (`plan_not_approved`), and `record` does not advance the state.
3. The owner reads the plan (`plan-show`) and decides with a request file:

   ```json
   {"interface": 1, "workflow": "GW-12", "revision": "<16 hex from plan-show>",
    "decision": "approve|request_changes|reject", "note": "<optional, at most 2,000 characters>"}
   ```

   `workflow` is the workflow id. A decision on any revision but the current one is `stale_revision` (with `current`),
   and a decision while the workflow is not waiting is `not_awaiting_plan`. `approve` moves to `fixing`;
   `request_changes` moves to `investigating`, and `context` returns the owner's note under `plan.decision.note`;
   `reject` cancels the workflow with `cancel_reason: "plan_rejected"`, and a cancelled workflow is never resumed.
4. Any new plan text makes a new revision and voids the approval: the gate locks the worktree again until the new
   revision is approved.

Owner-only actions. In every session and permission mode the task gate denies any Bash or Monitor command that runs
`groundwork workflow plan-decision` or `groundwork autopilot start|enroll|unenroll`, in any spelling of the CLI
(`groundwork`, `groundwork_cli.py`, `groundwork_workflows.py`, `groundwork_autopilot.py`, `python3 -m …`), also behind
wrappers, `xargs`, `find -exec`, `eval`, `sh -c`, substitutions, shell scripts, or named in code the gate cannot
parse (`python3 -c`, a here-document). A verb the gate cannot read (`c=plan-decision; groundwork workflow $c`) or
one that `xargs` or `find` supplies counts as owner-only. Herdr's collector run with `--plan-decision`,
`--autopilot-start`, `--autopilot-enroll` or `--autopilot-unenroll` is denied the same way. Plain readers that only
mention them (`grep`, `cat`, `git log --grep`) pass. As a second line, `plan-decision` itself refuses to run when
`CLAUDECODE`, `GROUNDWORK_AUTOPILOT` or `GROUNDWORK_WORKFLOW` is set (a Claude session's environment). The owner decides from Herdr (its collector runs the CLI as a plain process) or
from their own terminal.

Autopilot state. Any Write, Edit, MultiEdit or NotebookEdit under `$CLAUDE_CONFIG_DIR/groundwork/autopilot/` or to
Herdr's `cloudops/*-request.json`, and any Bash or Monitor command that may write there or to the task ledger (a path
word that resolves there, also after a literal `cd` or with a wildcard in any part, the Groundwork folder that holds
them, or code the gate cannot parse that names them), is denied in every session. Reading them is allowed.

Pause and Stop. In a session whose environment has `GROUNDWORK_AUTOPILOT=1`, `groundwork workflow push|publish` is
denied unless `$CLAUDE_CONFIG_DIR/groundwork/autopilot/state.json` exists and its `state` is `running` (a missing or
unreadable file counts as not running). The check reads both the raw text and each parsed command, so quotes or
escapes inside the words (`pub""lish`) do not hide it. Manual sessions are unaffected. When Autopilot runs, push and publish keep
the native approval prompt.

Autopilot ownership. `workflow resume` and `workflow cancel` refuse an Autopilot workflow (`autopilot_owned`, "Autopilot
owns this workflow; stop Autopilot first") while `state.json` says `running` or `paused`, or exists but cannot be
read, so a manual action cannot open a second writer. The owner's plan reject still cancels, and manual workflows
are unaffected.

## Security model

| Control | Enforced by |
|---|---|
| Identity, repository, branch, head and feedback verified again just in time | `start`, `context`, `publish` |
| One non-terminal workflow per PR, across every ledger | a global lock plus the ledger lock in `start` |
| Comment bodies are untrusted data, printed only by `context`, never stored | module; the first message says so |
| GitHub calls: one function, argument list, no shell, timeouts, an allowlist of 5 GET and 2 POST shapes | `gh()` in the module |
| The gate is workflow-scoped: unless an active-workflow marker names the working directory's worktree, every command gets the same decision as without workflows, with no git call and no ledger read | `hooks/groundwork_task_gate.py` |
| While a workflow is active in its worktree: direct `gh` writes are denied, in any part of a command | task gate |
| Raw `git push` while active in the worktree: denied, pointing to `groundwork workflow push`. The check is the gate's existing one: a command whose git subcommand is `push`, wherever it appears in the command | task gate |
| `groundwork workflow push` asks, naming the task, commit, branch, PR, proof state and push URL, and is denied when its local checks already fail; `push` re-checks everything itself immediately before the one fixed non-force push, including that the push URL is the PR's host and repository, then reads the remote branch back | task gate and module |
| `groundwork workflow publish` asks, showing the reply count, the PR and, for a change, the commit and its test and review state; `publish` re-checks readiness itself before any write | task gate and module |
| Publish named only in program text (`python3 -c …`, a shell reading stdin) asks where a workflow is active; elsewhere such inert text is no prompt | task gate |
| Workflows module or workflow record unreadable but the ledger marker `.workflow-active` exists: its worktree is treated as active (GitHub writes and raw pushes denied; the typed push refuses because it cannot read its proof). An empty or unreadable marker makes the gate check by repository, as before | task gate and module |
| One `publish` per workflow at a time (exclusive lock); each reply is recorded as soon as it is posted | module |
| Plan decisions and `autopilot start\|enroll\|unenroll`: denied to every Claude session, in every permission mode, also through Herdr's collector; `plan-decision` also refuses in a Claude session's environment | task gate and module |
| Autopilot workflow without an approved current plan: edits and state-changing commands in its worktree denied; `push`, `publish`, `finish` refused; a new plan text voids an approval | task gate and module |
| Autopilot state, the task ledger and Herdr's `cloudops/*-request.json`: no direct writes from any Claude session | task gate |
| Autopilot paused or stopped: push and publish denied in Autopilot sessions | task gate |

Direct `gh` writes are `gh pr comment|review|merge|close|reopen|ready|lock|unlock|update-branch`,
`gh issue comment|close|reopen|lock|unlock`, `gh api` with a method other than GET, `gh api` with fields or
`--input` and no explicit GET, and `gh api graphql` with a mutation or a query read from a file. They are found
behind env assignments, `command`, `env`, `timeout`, `nohup`, `xargs`, `sh -c`, `bash -lc`, substitutions and
scripts. `tests/test_permission_boundaries.py` probes each through the real hooks.

## Coverage matrix

What the gate controls while a workflow is active in its worktree, and how that was checked. This is scoped
coverage, not a security boundary. A route marked not covered is not authorized for the agent: the brief forbids
it, and the owner does it by hand if needed, after which `push` (for a push) reads the result back. A route that is
not covered is not technically blocked and can change the remote before anything notices; the later `publish` and
`finish` checks refuse replies and completion about an unverified PR head, but they are not pre-push protection and
cannot undo a push. A scope rule is not a sandbox against OS credentials, plugins or a terminal outside Claude
Code.

| Route | While active | Checked by |
|---|---|---|
| `groundwork workflow push <ID> --commit <SHA>` (also the installed module path and `python3 hooks/groundwork_workflows.py push`) | Asks; denied when its checks already fail; the module re-checks, pushes one commit without force, reads it back | `tests/test_workflow.py` (real hooks, a real local bare remote), `tests/test_permission_boundaries.py` |
| Bash `git push` in any form the gate parses as a git `push` subcommand: plain, `-u`, refspecs, `:branch`, `--force`, `git -C`, `--git-dir`, after a `cd`, with `GIT_DIR`/`GIT_WORK_TREE` (inline, `env`, `export`, `declare -x`), inside `bash -c` | Denied | `tests/test_workflow.py`, `tests/test_permission_boundaries.py` |
| Settings that route the connection instead of the URL: `core.sshCommand` or `GIT_SSH_COMMAND`, an ssh `Host` alias or `ProxyCommand` in the ssh configuration, `http.proxy` or a proxy environment variable, a git remote or credential helper | Not checked: the typed push checks the URL, not the server the connection reaches. The read-back uses the same route, so a push routed to another server is read back as confirmed. `publish` and `finish` still refuse replies and completion unless GitHub's PR head is the pushed commit, which limits the effect to an unauthorized push; it does not prevent or undo it | none |
| `git push` run by a program (for example `subprocess.run(["git", "push", …])` or a script file), a push from a session whose directory is outside the worktree, or a push through a non-Bash tool | Not covered: not technically blocked, not authorized for the agent; owner-manual if needed | none |
| A push through a git alias (`git -c alias.p=push p …`, or an alias in `.git/config` or a global config) or the plumbing command `git send-pack` | Not covered: the gate's check is the git subcommand `push`, so these run without a denial; not authorized for the agent; owner-manual if needed | manual probe against the real hooks (2026-12-20), no automated test |
| `groundwork workflow publish`, the installed module path, `python3 -m` | Asks; the module re-checks readiness | `tests/test_workflow.py` |
| `gh pr comment\|review\|merge\|close…`, `gh issue comment\|close…`, `gh api` writes, graphql mutations | Denied | `tests/test_permission_boundaries.py` |
| `gh pr create\|edit` | The existing review gate | `tests/test_permission_boundaries.py` |
| `gh issue create\|edit\|delete`, `gh release`, `gh label`, `gh workflow run`, `gh repo` | Not covered | none |
| GitHub MCP tools and other non-Bash tools | Not covered by this gate (native permission rules apply) | none |
| `curl` or `wget` sending data | Asks (unchanged) | existing gate tests |
| A program calling the GitHub API itself, a `gh` alias or extension | Not covered | none |
| Merge, approve, resolve threads, edit or delete comments | Not part of the workflow; the `gh` forms are denied, other routes not covered | `tests/test_permission_boundaries.py` |

The native approval prompt, a real push to GitHub and real GitHub writes are validated only on a disposable
personal pull request, with the owner's separate authorization. The local tests push to a real bare repository and
read it back; they do not prove GitHub's behaviour.

## Install, upgrade, uninstall

- Install and upgrade: `install.sh` copies `hooks/*.py`, so the module arrives with the rest; add the config
  section above to turn it on.
- Uninstall: `uninstall.sh` removes the module; the ledger (`groundwork/tasks/`) is kept as your data.
- Mixed versions: a client calls `discover` first. Without the module, `groundwork workflow` reports that it is not
  installed, and the gate behaves as without workflows unless a ledger marker says a workflow is active.

## Known limits

- Not a sandbox: a program that calls the GitHub API itself (`python -c`, `curl` with a token, a `gh` alias or
  extension) is not recognised as a `gh` write. `curl` requests that send data still ask, as before.
- The active-workflow check uses the session's working directory. A session outside the worktree that runs
  `cd <worktree> && git push` (or a `gh` write) is not checked, as before workflows; inside the worktree, a `cd`
  elsewhere does not lift the denial. `push` and `publish` themselves refuse to run outside the workflow worktree.
- Pushes the gate cannot see (a program or script file that runs `git push`, a git alias for `push`,
  `git send-pack`, another session, a non-Bash tool) are
  not technically blocked and can change the remote branch. They are not authorized for the agent; `publish` and
  `finish` refuse replies and completion about an unverified PR head, which is a backstop for the reply, not
  pre-push protection.
- A command name held in a variable from outside the command (`$GH pr comment`) is not resolved.
- Transport routing is not checked. The typed push proves the push URL names the pull request's repository, not
  which server the connection reaches: an ssh command (`core.sshCommand`, `GIT_SSH_COMMAND`), an ssh `Host` alias
  or `ProxyCommand`, an HTTP proxy, or a remote or credential helper can send the approved commit elsewhere, and the
  read-back follows the same route and confirms it. Keep these settings to ones you trust in the workflow worktree
  and your ssh and git configuration. GitHub's PR head check in `publish` and `finish` is the backstop for replies
  and completion only; no new enforcement is added for this.
- The typed push checks its push URL just before it runs git; a git configuration change made by another process
  in the moment between that check and the push is not detected before the push. The read-back and GitHub's PR
  head check in `publish` and `finish` still refuse replies and completion when the PR did not receive the commit.
- Nothing classifies the diff itself: the session and the independent review recognise a high-risk change and record it
  as `needs_decision`. From then on `push` is refused by code, and the owner approves every push in any case.
- In a repository that git-ignores an existing `openspec/` folder the content fingerprint cannot be computed, so no proof
  counts and the push stays refused.
- `gh issue create|edit|delete`, `gh release`, `gh label`, `gh workflow run`, `gh repo` and similar writes are not
  classified here (see the [coverage matrix](#coverage-matrix)).
- Owner-only and Autopilot-state checks read the command text. A program or script file the gate does not read (for
  example `python3 approve.py` that calls the CLI or writes the ledger) is not recognised, as for other checks; the
  environment refusal in `plan-decision` and the plan lock (which denies running programs in the worktree before
  approval) are the backstops. After approval, the gate's usual limits apply. The same holds for a copied or linked
  CLI under another name and for wrappers the gate does not unwrap (`env -S`, `script`, `parallel`, a git alias).
- Before approval, tests and other state-changing commands in the worktree are denied as well, so investigation is
  read-only. A session started outside the worktree is not locked, as for the other active-workflow checks.
- The hard denies are in the task gate; a profile whose settings disable hooks or set `GROUNDWORK_TASK_GATE=off` has
  none of them. Autopilot's launch preflight checks for this; it is not part of this module.
- GitHub writes and pushes were validated against a fixture `gh` and a local bare repository, and once end to end
  on a disposable test PR (2026-12-27). Resume, cancel and the re-click with nothing outstanding are covered by
  automated tests only.
