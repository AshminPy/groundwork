# Design: Groundwork 3.0.0-rc.3

[Baseline](#baseline) · [Decision flow](#decision-flow) · [AWS and GCP](#aws-and-gcp) · [Destructive operations](#destructive-operations) · [Prompts](#prompts) · [Approval and tasks](#approval-and-tasks) · [Evidence and review](#evidence-and-review) · [Install](#install) · [Native dependencies](#native-dependencies) · [Conflicts and limits](#conflicts-and-limits) · [Migration and rollback](#migration-and-rollback)

Line numbers are at `bedb147`, whose files equal `main`.

## Owner corrections
Approved 2026-12-10. They are part of the plan and take precedence over older wording.

| # | Correction | Where |
|---|---|---|
| 1 | Test Auto mode without the bare `Bash` allow in an isolated profile; live settings changes are proposed separately | Conflicts 1, A11 |
| 2 | One GCP rule for CLI, SDK, API and direct Terraform applies | AWS and GCP, A3 |
| 3 | No bypass of a required backup; a narrow runner | Destructive operations, A4 |
| 4 | Conservative evidence when dependencies are uncertain | Evidence and review, A5 |
| 5 | Repository isolation cannot bypass task authorization | Approval and tasks, A12 |
| 6 | Measure every interruption; show unattended work and truthful tracking | tasks.md A1, A13 |
| 7 | 2026-12-11, after the third review: no exceptions for complex commands that involve protected settings, hooks or task records. Refuse them with an actionable reason; no parser growth and no list of dangerous flags | Routine corrections |

| 8 | 2026-12-11: fix what keeps interrupting the work. Review findings are fixed without the owner while there is progress; checks go stale only for a reason; the owner's tests are found in planning and done in one session; refused commands stay correctable by Claude | Evidence and review, A3, A4, A11 |

Standing limit: nothing is added to the parser, authorization or architecture beyond what these need; a native limit is documented instead.

## Baseline
Effective user settings (`~/.claude/settings.json`; no managed settings file in the standard macOS folder):
- `defaultMode` is `acceptEdits`, and `allow` contains a bare `Bash`. This session itself runs in Auto mode.
- The long `ask` and `deny` lists are the owner's.
- CLI 2.1.316.

## Decision flow
`segment_sensitive()` (647) returns a label today, and that label decides three things: the prompt, the task escalation and evidence invalidation. It will return a `Finding`:

| Field | Values |
|---|---|
| `outcome` | `ask` or `deny`; no finding means routine |
| `label` | today's text, so `label_class()` keeps working |
| `effect` | `none`, `local` or `external`: what evidence it can affect |
| `facts` | action, target, reversibility, policy: only what the command states |

```
PreToolUse -> checks that exist today (PR, push, approval) -> Finding?
   none  -> no output; Claude Code's own rules and mode decide
   ask   -> permissionDecision ask + explanation
   deny  -> permissionDecision deny + what to do instead
PostToolUse -> record an operation only when effect is external, or local inside the repository
```
Never returned: `allow`, `defer`.

Functions: `segment_sensitive`, `_script_sensitive`, `command_sensitive`, `checked_segments` and `embedded_sensitive` carry the Finding; `check_command`, `on_pre` and `on_post` use it.

Routine corrections:

| Today asks or refuses | Rule in rc.3 |
|---|---|
| any `claude` command | routine: `--version`, `--help`, `doctor`, `plugin list/validate/test`. `claude -p` and the rest still ask |
| naming `~/.claude` paths | routine: a short list of plain readers, and the task CLI with its path written out. One written-out command that changes a protected file asks. Anything else is refused with the plain form to use instead (correction 7) |
| the task CLI through a variable | refused with the written-out form (correction 7) |
| `gcloud run jobs list` | the verb is read by position, not any word |
| `gcloud auth list`, `gh auth status` | routine; commands that print a token still ask |
| a long command whose text mentions push | here-document text given to a plain file writer is not scanned as commands; everything else stays refused |
| script written and run in one command | unchanged: it cannot be read first |
| `SyntaxWarning` on every hook call (line 282) | fixed |

## AWS and GCP
**AWS.** `hooks/aws_read_operations.json` is generated from AWS's Service Reference (`servicereference.us-east-1.amazonaws.com`, the `IsWrite` and `IsPermissionManagement` fields, read 2026-12-10) and committed. No network at run time.
- Read-only: listed, and not in the override list.
- Override list, always asks: results that are secrets or credentials (`get-secret-value`, `get-session-token`, `get-login-password`, `generate-db-auth-token`, decrypted parameters), object downloads, and reads that change state (`sqs receive-message`, which AWS marks as a read).
- Not listed or unknown: asks. The generator takes the list of services.
- Why not names: AWS marks `sts GetFederationToken` as a write and `logs StartQuery` as a read.
- The prompt shows profile, region, operation and resources from the command; a missing value reads UNKNOWN. The gate never calls AWS. Claude runs the identity check itself first, as guidance.

**GCP**, by verb position:

| Kind | Result |
|---|---|
| `describe`, `list`, `get-*`, `logging read`, config reads | routine |
| infrastructure change (create, update, delete, deploy, patch, IAM, enable) | deny: "use Terraform, Git, pull request, Spacelift" |
| running something that exists (`jobs run`, `jobs execute`, `ssh`) | ask |
| unknown verb | ask |
| the owner recorded an exception for this exact command | ask, marked GCP EXCEPTION |

The exception is `groundwork task approve KEY --exception "<command>"`, in the owner's terminal (`task approve` is already refused inside Claude Code). It is stored in the approval record and used once. A plan approval never creates one, and it covers only that command in that folder. `gsutil` and `bq` follow the same table.

**GCP through other routes** gets the same denial and the same exception:

| Route | Deny when | Otherwise |
|---|---|---|
| API (`googleapis.com` over HTTP) | the method is POST, PUT, PATCH or DELETE, or a body is sent | a plain GET is routine; anything unclear asks |
| SDK (`google.cloud`, `googleapiclient`) in a script or inline program that is read | the text calls a changing method (`insert`, `create`, `update`, `patch`, `delete`, `set_iam_policy` and their prefixed forms) | asks |
| `terraform`, `tofu` or `terragrunt` `apply`, `destroy`, `import`, `state` changes, `taint` | the lock file or `.tf` files of the target folder name a Google provider, or the providers cannot be read | asks, as today, when the files show providers and none is Google |
| MCP cloud tools recognized as changing GCP | always | asks when unclear |

`plan`, `validate`, `fmt` and other reads stay as today. Spacelift runs themselves are the approved route and ask.

AWS SDK and API use (`boto3`, `botocore`, `amazonaws.com`) asks. All of this is a text match, not a parser: a compiled program or a hidden call is not seen (limit 9). Git-hosting MCP tools that write (push files, create branch, merge) are denied, like MCP pull requests.

## Destructive operations
Fact that shapes this: no documented hook runs between the owner's answer and the command. The answer can come hours later, so the recheck must be part of the command that runs.

`groundwork task guard` follows the existing `groundwork task check KEY -- CMD` runner (argument list, no shell):
1. `guard prepare KEY -- CMD`: resolves exact targets, records their state, makes and verifies a backup, stores a pending operation. No prompt.
2. `guard run KEY ID`: asks, showing targets, consequence, and the backup path or "NO BACKUP, cannot be undone". After the answer it compares the state again and runs only the recorded command.

It refuses when a target changed, appeared or vanished, the backup failed, or the ID was used. A backup is mandatory when a target holds valuable work: uncommitted, untracked or ignored files (except generated caches), commits reachable from nowhere else, or any content outside a Git repository. There is no flag, prompt answer or plan approval that skips it. If it cannot be made and verified, the operation is refused; the owner can still act in their own terminal. A target with nothing to lose needs no backup, and the prompt says so.

Covered: recursive delete outside scratch, or inside the repository when it removes unsaved work; `git worktree remove` and `prune`; `branch -D`; `reset --hard`; `clean -f`; `checkout .` and `restore .`; `stash drop` and `clear`; deleting a remote branch. `worktree prune` lists every record it would clear, so clearing two when one was approved cannot happen.

That list is complete. The runner accepts only these forms with literal targets; it refuses everything else, and operations outside the list keep today's outcome.

The direct form of a listed operation is denied with the `guard` command to use. Scratch folders and dry runs stay routine.

Rejected: a better-worded ask (does not recheck); locking every worktree (effect on the Desktop app is undocumented).

## Prompts
`ask()` (1111) takes a Finding:
```
Groundwork: <action>. Purpose: <task title, or UNKNOWN>
Where: <account, project, region, cluster or path> | Changes: <...>
Undo: <...> | Why asked: <rule>
```
Unknown fields read UNKNOWN. Text passes through `redact()`. At most about 400 characters.

While a prompt waits, a `PermissionRequest` hook records it on the task, the tracker shows it, and the next event clears it. The hook returns no decision.

`PermissionDenied` records the denial only. Its `retry` output would invite Claude to retry what Auto mode refused, so rc.3 does not use it. `denyInsteadOfPrompting` is not set (contract §10).

## Approval and tasks
- **When a task is recorded.** The prompt hook still classifies and stores the result per session. The task and its OpenSpec folder are created at the first covered operation (edit, shell write, commit, push, PR, covered MCP write, a subagent's write) or at ExitPlanMode. The first unapproved MATERIAL change is denied in that same step. Ticket-keyed prompts: unchanged. Unused stored results expire after 7 days.
- **Repository scope.** Today `pr:` lines are read live, so a repository added after approval is covered. rc.3 stores the repositories declared in the presented plan in the approval record; a new one needs a new approval. Approvals without the field keep today's behaviour. No new database.
- **Isolation that cannot be used to escape.** Two rules:
  - Other sessions: a task blocks them only in the repositories it declares.
  - The session bound to a task: while that task is open, its changes in any repository need that task approved and declaring the repository. Moving with `cd`, `git -C`, `--repo`, another worktree, an absolute path or a subagent does not change the bound task.
  - The repository is taken from the operation's real target; a target that cannot be resolved is judged against the session's task.
  - A session with no task that received a MATERIAL prompt records it in whichever repository it first changes, so switching repositories does not avoid registration.
- **No reapproval** for fixes, review findings, plan progress or a new session: already true; regression tests added.
- `waive()` refuses the printed placeholder text. `on_subagent_stop` also reads the hand-back message.

## Evidence and review
- Optional `(paths: ...)` on a `## Verification` line. A run stores one fingerprint of its paths, and one of all files no check covers, including shared configuration.
- Stale when: its paths change, an uncovered file changes (which includes every added, deleted or renamed file outside the paths), or it has no `paths:` and anything changes. Uncertain always means stale: paths that match no file, a changed path declaration, or a fingerprint that cannot be computed count as covering the whole repository. The approved plan is the only place paths come from. Acceptance results keep today's rules.
- Only an `external` operation, or a `local` one inside the repository, makes evidence stale. An `external` operation makes every check stale unless the plan marks that check `(local)`, meaning it reads only repository files.
- CI: `tests.yml` runs the full suite on each pull request. Making it required is an owner setting. Suites that cannot run on Linux or need a login stay local and are listed.
- Review: one full review. A later difference gets a delta review, unless it touches hooks, permissions, gates or installation. The gate still needs a valid review at the delivered commit. Cosmetic findings never count as must-fix (`agents/reviewer.md`).
- `skills/validate` states when a real run is required.

Interruptions (correction 8). What caused them on this task, and what changed:

| Interruption | Cause | Change |
|---|---|---|
| The task blocked after each later review | A fixed cap of two reviews with findings, which also counted findings that were fixed, and counted the same reviews again after the owner's decision | `review_stop`: the same problem after two fix attempts, a count that two more reviews do not lower, or an owner decision the reviewer names. It ends by itself: the count must fall at least every second round. A reviewer that does not say what is unresolved gets the old cap. A clean review is still required before a pull request |
| All 19 checks stale after a document or scratch script | The approved plan did not say what any check covers, so every change counted | No change to the gate, which stays conservative: the plan skill now requires `(paths: …)` and `(local)` where they are known, and stale checks wait for the final change |
| Acceptance tests that only the owner can do stopped the pull request | Nothing marked them, and three were `stage: pre` | `by: owner`, refused as `stage: pre`, listed as one session. A3, A4 and A11 of this plan move after the merge (RC2, which runs this task, cannot read the new field) |
| Harmless refused commands | Corrected by Claude already (correction 7) | Unchanged; the tests for it stay |

Also documented: a variable given more than one value is read as its last value, as in rc.2, so `D=~/.claude; cd $D && rm settings.json; D=/tmp/a` is not recognized. Following it would grow the parser.

## Install
- Setup asks once for the notes folder, only when unset; non-interactive prints how. Doctor reports configured, missing, invalid or not found, with the fix.
- Doctor also reports the permission mode, an Auto mode switch-off and a bare `Bash` allow rule. It changes nothing.
- `update`: prerelease-aware comparison. An older target or unreadable version is refused. "Stable releases only" stays, so rc.3 is installed from its tag, as rc.2 was.
- `scripts/rollback_kit.sh` with the two hardening items from the backlog.
- PR #58: run the snapshot test 20 times; raise its limit only if it fails.

## Native dependencies
| Capability | Used for | Source, read 2026-12-10 |
|---|---|---|
| `permissionDecision` ask and deny; no output means normal flow | all outcomes | code.claude.com/docs/en/hooks |
| Deny and ask rules apply whatever a hook returns | the owner's rules stay on top | /permissions, precedence |
| `permissionDecisionReason` is shown in the ask prompt | explanations | /hooks |
| Auto mode: all plans, Opus 4.6 or later on the Anthropic API; a project setting cannot make it the default | preferred mode | /permission-modes |
| Auto mode drops broad allow rules and keeps ask rules and hook asks | passed-through commands are reviewed | /permission-modes |
| `PermissionRequest`, `PermissionDenied` events | tracker records | /hooks |

## Conflicts and limits
| # | Conflict or limit | Handling |
|---|---|---|
| 1 | "No unrestricted Bash", but the owner's settings have a bare `Bash` allow with `acceptEdits`. Outside Auto mode a passed-through command can run unreviewed | Auto mode is tested without that rule in an isolated profile (A11); the exact live change is presented for separate approval. Doctor reports it; Groundwork does not edit it |
| 2 | "Zero prompts" cannot include the owner's own ask rules (`rm -r`, `terraform output`, `aws iam`) or Auto mode | The comparison counts every interruption by source: Groundwork, the owner's rules, Claude Code, questions and plan approvals. Zero is the target for Groundwork's unnecessary prompts; the total must fall |
| 3 | Existing requirement: a GCP change asks. Contract: it cannot bypass | Requirement changed to deny |
| 4 | No hook between approval and execution | Recheck inside `guard run` |
| 5 | Desktop archive and worktree cleanup have no documented hook. `WorktreeRemove` covers only worktrees made by a `WorktreeCreate` hook | Documented; not preventable here |
| 6 | Prompt display in Desktop and on mobile is not documented | Owner checks one prompt on each (A9) |
| 7 | In a `-p` run a prompt becomes a denial | Comparison counts denials; a short interactive check covers real prompts |
| 8 | An installed Mod can, on some sign-in types, approve what a hook blocked | Documented (/permissions) |
| 9 | Programs already on disk, aliases, MCP servers' own actions, other terminals, the Console | Not visible. Documented. Hooks do not make cloud credentials read-only |
| 10 | Other hooks (`git-guard.sh`, ECC) can still refuse a command | Outside Groundwork; listed in the docs |
| 11 | One task per session: this session is bound to GW-2 | RC3 runs in its own session |

Operating notes: configuration is the AWS data file and existing environment values; a new cloud service is one generator run; hooks stay offline, so no dependency can time out; ledger writes keep the existing lock; `guard run` is single use; no model calls.

## Migration and rollback
- New fields only (approval repositories and exceptions, pending operations, waiting prompt, path fingerprints). Record schema stays 5, so rc.2 can read rc.3 records; a test proves it.
- Roll back the code: revert the pull request. Roll back an install: the rollback kit, configuration only.
- Rolling back to rc.2 loses path-scoped evidence: affected checks run again.
