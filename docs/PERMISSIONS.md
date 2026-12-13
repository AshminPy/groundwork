# Permission tiers

Groundwork sorts every action into one of three tiers. Each tier uses Claude Code's native mechanism first:
permission rules, then a PreToolUse hook decision (`permissionDecision`: `deny` or `ask`), which applies in every
permission mode, auto mode included (code.claude.com/docs/en/hooks, code.claude.com/docs/en/permissions).
`tests/test_permission_boundaries.py` probes each tier through the real hooks.

| Tier | What happens | Enforced by |
|---|---|---|
| HARD DENY | The action never runs, whatever the mode or approval. Claude reads the reason and changes course. | Native `permissions.deny` rules from the installer (`scripts/merge_settings.py`, `GROUNDWORK_DENY`); `hooks/block_protected_push.py`; the approval, push and pull request gates in `hooks/groundwork_task_gate.py` |
| HUMAN APPROVAL | Claude Code's own permission prompt asks the owner. In a non-interactive run nobody can answer, so the call is denied. | `hooks/groundwork_task_gate.py` (`permissionDecision: ask`), plus the owner's own `ask` rules |
| AUTONOMOUS | Runs without a prompt, still subject to the owner's own settings and the evidence and review gates at completion. | Nothing to approve: no rule or hook matches |

## HARD DENY

- `sudo`, `rm -rf /*`, `rm -rf ~*`, `chmod 777`, `dd`, `mkfs`, `diskutil erase`, and `git push --force` / `-f`
  (native deny rules).
- **A Google Cloud infrastructure change**, through any route Groundwork can read: the `gcloud`, `gsutil` and `bq`
  commands, a `googleapis.com` request that writes, a script that calls a changing SDK method, and `terraform`,
  `tofu` or `terragrunt` `apply`, `destroy`, `import` and state changes when the folder names a Google provider or its
  providers cannot be read. Use Terraform, Git, a pull request and Spacelift. A plan approval does not change this.
  [One recorded exception](#google-cloud-exception) does.
- **A destructive command that can lose work**, in its direct form, while a task is bound to the session: use [`groundwork task guard`](#destructive-commands).
- **A command that involves Claude Code settings, Groundwork's hooks or task records in a form that is not plain**: a
  variable, loop, pipe into `xargs`, here-document or inline program, a chain that does more than read, or a tool such
  as `rg` or `find` naming one of those files. The refusal says what to do instead: the Read and Grep tools, the Write
  tool for notes, the task CLI with its path written out, or one written-out command, which asks. Text counts too:
  searching for `disableAllHooks` with `rg`, or a pattern in a command run from under the config folder, is refused in
  the same way.
- A push to `main`, `master`, `production`, `prod` or `release`, any force push (`--force`, `-f`, `+refspec`,
  `--force-with-lease`), `--all`, `--mirror`, and pushes the hook cannot resolve (`block_protected_push.py`).
- For a MATERIAL task without an approved plan: edits, commits, pushes and pull requests, except in the task's own
  OpenSpec change.
- A pull request, draft or ready (`gh pr create`, `gh pr new`), without a tracked task, or before its declared checks
  passed and, for MATERIAL work, `groundwork:reviewer` reported `Must-fix: 0` on exactly the commit being published.
  A push of new commits to an open recorded pull request is checked the same way. `gh api …/pulls`, MCP pull request
  creation and `gh pr ready <PR>` are always refused. In this repository, the GitHub `review-check` workflow also
  checks every pull request update.

## HUMAN APPROVAL

- Every AWS operation that is not known to be read-only. The read-only list (`hooks/aws_read_operations.json`) is
  generated from AWS's own Service Reference by `scripts/refresh_aws_operations.py`; nothing is fetched while you work.
  An operation that is not listed, a read that returns a secret, and a read that changes state all ask.
- Cluster, production and data changes (`az` and `kubectl` mutations, `helm` changes, database writes),
  `terraform apply`/`destroy` on a folder whose providers are not Google, `gcloud … ssh`, starting a job that exists,
  and any `gcloud` verb Groundwork does not know.
- `groundwork task guard run`.
- Credential access: reading a credential file with the Read tool or a shell reader (`cat .env`,
  `~/.aws/credentials`, `~/.ssh/`), and credential commands (`gh auth`, `gcloud auth`, `kubectl get secret`).
- Elevated privileges (`sudo` also has a deny rule).
- One plain, written-out command that changes Claude Code settings, Groundwork's hooks or the task ledger, or sets
  `disableAllHooks`.
- Any command the gate cannot parse.

## AUTONOMOUS

Reading and searching the repository, reading Google Cloud and AWS (`list`, `describe`, logs), editing files in the working tree, running tests and linters, local Git
(`status`, `diff`, `add`, `commit`, branch creation), pushing a feature branch, and running the Groundwork task CLI.
A MATERIAL task needs its plan approved first.

## What a prompt says

```
Groundwork: terraform apply. Purpose: COR-13 Add a subnet
Where: /work/network | Changes: cloud infrastructure
Undo: UNKNOWN | Why asked: infrastructure change
```

Only what the command itself states is shown; anything else reads UNKNOWN. Secrets are removed. While a prompt waits,
the task tracker shows it under **Needs you**.

## Destructive commands

Nothing runs between your answer and the command, and the answer can come hours later. So the check is part of the
command: Claude runs `groundwork task guard prepare KEY -- <command>`, which fixes the exact targets and backs up
anything that would be lost, and then `groundwork task guard run KEY <id>`, which asks you, checks that nothing has
changed, and runs only that command.

- Covered: recursive delete, `git worktree remove` and `prune`, `branch -D`, `reset --hard`, `clean -f`,
  `checkout .`, `restore .`, `stash drop` and `clear`, and deleting a remote branch.
- It stops when a target changed, appeared or vanished, the backup failed, or the id was used before.
- A required backup cannot be skipped by a flag, an answer or a plan. You can still run the command yourself in a terminal.
- A form the guard does not support (a variable, `git worktree remove --force`, `reset --hard -q`) has no backup; it
  asks, and the answer is yours.
- Scratch folders and dry runs stay routine.

## Google Cloud exception

In your own terminal, for one command, used once, in that folder:

```bash
groundwork task approve KEY --exception "<command>"
```

Claude cannot record one. When Claude runs the command, a prompt marked GCP EXCEPTION still appears.

## Auto mode

Auto mode is the mode Groundwork is designed for: Claude Code's own check reviews what Groundwork passes through.
Groundwork returns nothing, `ask` or `deny`, and never `allow`.

A bare `Bash` rule in your `permissions.allow` does nothing in Auto mode, but in other modes it lets every command
Groundwork does not question run without a prompt. `groundwork doctor` reports it, your permission mode, and Auto mode
being switched off. Groundwork changes none of them.

## Decisions

- Secrets stay in HUMAN APPROVAL, not HARD DENY. The owner sometimes has to check a secret file's metadata or rotate
  a credential, and a deny rule cannot be approved case by case. The owner's rule "never print secret values" still
  applies to what Claude does after approval.
- Exit code 2 is not used. JSON `permissionDecision` and `decision: block` are documented, carry a reason Claude can
  act on, and work in every mode. The exception is a mandatory hook (push guard, task gate, finishing check) that
  cannot run or prints invalid output: it blocks, through `hooks/groundwork_guard.py` and `onFailure: "block"`
  (Claude Code 2.1.295 or newer). Other hooks fail open.

## What the pull request review check proves

| Layer | Proves | Does not prove |
|---|---|---|
| Local task gate (`gh pr create`, `gh pr new`) | For a MATERIAL task, the most recent valid `groundwork:reviewer` reported `Must-fix: 0` on the content fingerprint of the commit being published | That the review was thorough; anything done outside Claude Code |
| `review-check` workflow | The description records `Must-fix: 0` for the fingerprint of the PR head, recomputed by CI from the commit | Who wrote the block: anyone who can edit the description can type it, and the fingerprint is public |
| Required status check on `main` (ruleset `protect-main`, source GitHub Actions) | A PR cannot merge unless `review-check` passed on its head, and only GitHub Actions can set that status | That the workflow itself was not changed by the PR: a `pull_request` workflow runs from the PR's own code |

So the check is an enforced, independently recomputable record, not a hard guarantee of independence. A hard
guarantee needs a second identity that the author does not control, such as a required approving review from
another GitHub account or app.

The check is already required on `main`. To restore it (owner only; it changes a repository setting), add a `required_status_checks` rule
for `review-check` with integration 15368 (GitHub Actions) to the existing `protect-main` ruleset, resending its
existing rules:

```bash
gh api -X PUT repos/AshminPy/groundwork/rulesets/25349960 --input .github/rulesets/protect-main.json
```

Then confirm it: `gh api repos/AshminPy/groundwork/rulesets/25349960 --jq '[.rules[].type]'` lists
`required_status_checks`. Every open PR then needs a recorded review of its head before it can merge.

## Limits

- Hooks and permission rules load only where Claude Code loads the user's settings: local sessions, background
  sessions and Remote Control. Claude Projects cloud threads do not load repository hooks or permission rules
  (code.claude.com/docs/en/claude-projects), so governed work does not run there.
- `disableAllHooks` can switch every hook off, and only a managed policy can prevent that. The task gate asks before
  a settings change, but a setting changed outside Claude Code is not seen.
- Auto mode ignores broad allow rules such as a bare `Bash` (code.claude.com/docs/en/auto-mode-config); deny rules
  and hook decisions still apply.
- Commands are matched as text, not run or fully parsed. A compiled program, a hidden or computed call, an alias,
  another terminal, the cloud Console and an MCP server's own actions are not seen. **Groundwork does not make your
  cloud credentials read-only**; only the cloud's own permissions do.
- The check on settings, hooks and task records is not protection against arbitrary shell code. It sees what the command
  names. A path computed while running, an exported `PATH`, a shell function or alias that replaces a reader, a program
  that receives the path through a pipe, and an environment prefix on the task CLI are not recognized. A variable given
  more than one value in a command is read as its last value, so `D=~/.claude; cd $D && rm settings.json; D=/tmp/a` is
  not recognized either.
- Nothing can check again between an approval and an ordinary command; only `groundwork task guard run` does.
- Archiving a session or cleaning up a worktree in the Desktop app cannot be intercepted.
- In a `claude -p` run a prompt becomes a denial.
- With some sign-in types, an installed Mod can approve what a hook blocked (code.claude.com/docs/en/permissions).
- Your own `ask` and `deny` rules and other plugins' hooks still apply on top, so some prompts do not come from Groundwork.
