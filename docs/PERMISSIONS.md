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

- Cloud, cluster, infrastructure, production or data changes (`gcloud`/`aws`/`az` mutations, `kubectl` mutations,
  `terraform apply`/`destroy`, `helm` changes, database writes).
- Deletes outside the working tree and temporary directories.
- Discarding Git history or work (`git reset --hard`, `git clean -f`, `git checkout -- .`, `git branch -D`,
  `git stash drop`, forced or deleting pushes).
- Credential access: reading a credential file with the Read tool or a shell reader (`cat .env`,
  `~/.aws/credentials`, `~/.ssh/`), and credential commands (`gh auth`, `gcloud auth`, `kubectl get secret`).
- Elevated privileges (`sudo` also has a deny rule).
- Changes to Claude Code settings, Groundwork's hooks or the task ledger, including `disableAllHooks`.
- Any command the gate cannot parse.

## AUTONOMOUS

Reading and searching the repository, editing files in the working tree, running tests and linters, local Git
(`status`, `diff`, `add`, `commit`, branch creation), pushing a feature branch, and running the Groundwork task CLI.
A MATERIAL task needs its plan approved first.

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
- The gate does not inspect programs such as `python -c`; see `docs/TASK-LIFECYCLE.md`.
