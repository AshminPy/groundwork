# Permission tiers

Groundwork sorts every action into one of three tiers. Each tier uses Claude Code's native mechanism first:
permission rules, then a PreToolUse hook decision (`permissionDecision`: `deny` or `ask`), which applies in every
permission mode, auto mode included (code.claude.com/docs/en/hooks, code.claude.com/docs/en/permissions).
`tests/test_permission_boundaries.py` probes each tier through the real hooks.

| Tier | What happens | Enforced by |
|---|---|---|
| HARD DENY | The action never runs, whatever the mode or approval. Claude reads the reason and changes course. | Native `permissions.deny` rules from the central policy (`policy/groundwork-policy.json`, see `docs/POLICY.md`), also staged for managed settings; `hooks/block_protected_push.py`; the review check before `gh pr create` |
| HUMAN APPROVAL | Claude Code's own permission prompt asks the owner. In a non-interactive run nobody can answer, so the call is denied. | `hooks/groundwork_task_gate.py` (`permissionDecision: ask`), plus the policy `ask` rules as the native backup |
| AUTONOMOUS | Runs without a prompt, still subject to the owner's own settings and the evidence and review gates at completion. | Nothing to approve: no rule or hook matches |

## HARD DENY

- `sudo`, `rm -rf /*`, `rm -rf ~*`, `chmod 777`, `dd`, `mkfs`, `diskutil erase`, and `git push --force` / `-f`
  (native deny rules).
- A push to `main`, `master`, `production`, `prod` or `release`, any force push (`--force`, `-f`, `+refspec`,
  `--force-with-lease`), `--all`, `--mirror`, and pushes the hook cannot resolve (`block_protected_push.py`).
- A non-draft `gh pr create` unless the most recent reviewer subagent in the session reported `Must-fix: 0` on
  exactly the commit being published (`require_material_review.py` `pr_review_problem`, called by the task gate).
  `gh pr new` is the same command, and `gh pr edit` that sets the description (`-b`, `--body`, `-F`, `--body-file`)
  is checked the same way, because the description carries the recorded review. A draft PR may open before the
  review, and `gh pr ready` is not checked locally; the GitHub `review-check` workflow checks every PR update,
  including `ready_for_review`.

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
(`status`, `diff`, `add`, `commit`, branch creation), pushing a feature branch, opening a draft PR, and running the
Groundwork task CLI.

## Decisions

- Secrets stay in HUMAN APPROVAL, not HARD DENY. The owner sometimes has to check a secret file's metadata or rotate
  a credential, and a deny rule cannot be approved case by case. The owner's rule "never print secret values" still
  applies to what Claude does after approval.
- Exit code 2 is not used. JSON `permissionDecision` and `decision: block` are documented, carry a reason Claude can
  act on, and work in every mode. Every Groundwork hook fails open on unreadable input, so a broken hook never
  locks a session; the review checks fail closed: an unreadable transcript, unreadable review evidence or an unfingerprintable working tree blocks finishing and refuses a non-draft PR.
- No new deny rules were needed for this change: every tier above was already enforced, except the review check
  before a PR.

## What the pull request review check proves

| Layer | Proves | Does not prove |
|---|---|---|
| Local task gate (`gh pr create`, `gh pr new`, `gh pr edit` of the description) | In this Claude Code session, the most recent reviewer subagent reported `Must-fix: 0` on the content fingerprint of the commit being published | That the review was thorough; anything done outside Claude Code |
| `review-check` workflow | The description records `Must-fix: 0` for the fingerprint of the PR head, recomputed by CI from the commit | Who wrote the block: anyone who can edit the description can type it, and the fingerprint is public |
| Required status check on `main` (ruleset `protect-main`, source GitHub Actions) | A PR cannot merge unless `review-check` passed on its head, and only GitHub Actions can set that status | That the workflow itself was not changed by the PR: a `pull_request` workflow runs from the PR's own code |

So the check is an enforced, independently recomputable record, not a hard guarantee of independence. A hard
guarantee needs a second identity that the author does not control, such as a required approving review from
another GitHub account or app.

To require the check on `main` (owner only; it changes a repository setting), add a `required_status_checks` rule
for `review-check` with integration 15368 (GitHub Actions) to the existing `protect-main` ruleset, resending its
existing rules:

```bash
gh api -X PUT repos/AshminPy/groundwork/rulesets/25349960 --input .github/rulesets/protect-main.json
```

Then confirm it: `gh api repos/AshminPy/groundwork/rulesets/25349960 --jq '[.rules[].type]'` lists
`required_status_checks`. Every open PR then needs a recorded review of its head before it can merge.

## Boundaries added in GW-1

| Boundary | What it does | Enforced by | Limit |
|---|---|---|---|
| Credential deny follows `CLAUDE_CONFIG_DIR` | every policy file rule naming `~/.claude/...` is also written for the configured config directory (`~/x/...`, or `//abs/...` outside the home directory) | `scripts/groundwork_policy.py` (`config_dir_rules`), `tests/test_policy.py` | applies when `groundwork policy apply` runs with that `CLAUDE_CONFIG_DIR` set |
| Gateway never reads Secrets | `kubernetes.denied_kinds` (`secret`, `secrets`, `all`) is checked in every spelling: case, plural, `kind/name`, `kind.version.group`, comma lists | `gateway/core.py`, `tests/test_gateway.py` | protects gateway calls only; direct `kubectl` is separate (the guard hook is not registered yet) |
| Gateway cluster pin | `contexts.expected_ca_sha256` maps a context to its cluster CA hash; a mismatch is denied before any read | `gateway/core.py`, `gateway/adapters/kubernetes.py` | off until you set a hash ([demo/RUNBOOK.md](../demo/RUNBOOK.md)) |
| Read-only demo identity | ServiceAccount with get/list/watch and no Secrets, and a 0600 kubeconfig whose token is never printed | `demo/k8s/readonly-rbac.yaml`, `demo/k8s/readonly-kubeconfig.sh` | demo `kind` clusters only; it can read pod logs and ConfigMaps cluster-wide, and logs can contain secrets |
| Approval only by a person | `workflow approve` refused under Claude Code markers, a Claude ancestor process or a non-terminal stdin; the task gate also denies it on Claude's command tools | `hooks/groundwork_engine.py`, `hooks/groundwork_task_gate.py` | a deterrent: a program Claude starts could open its own terminal ([STATE-ENGINE.md](STATE-ENGINE.md#human-approvals)) |
| War Room roles | `plan` mode for brainstorming roles; QA in `dontAsk` with an exact-command allow list (`git status`, `git diff`, `git diff --stat`, `git log --oneline -20`); loopback server, per-process token, `Origin` and `Host` checks | `warroom/server.py`, `warroom/roles.json`, `tests/test_warroom.py` | roles can read any file your account can; any local process can read the chat and fetch the token from the page ([WAR-ROOM.md](WAR-ROOM.md#security-and-limits)) |
| Session approvals and scopes | a kind of action (settings, credentials, nested sessions, remote, …) is approved once per session or up front as a scope; an action whose complete backup was taken first runs; irreversible actions with no backup and production changes ask each time; every decision is logged (`docs/TASK-LIFECYCLE.md#session-approvals-and-scopes`) |
| Backup before irreversible actions | the task gate backs up whatever a command or file tool would delete or overwrite that Git cannot restore, before it runs, and names the backup in the prompt | `hooks/groundwork_backup.py`, `hooks/groundwork_task_gate.py`, `tests/test_backup.py` | local files, Git, cluster objects, Helm releases and Terraform state (50 MB, 7 s caps); cloud APIs, databases and programs that write files themselves are not backed up ([TASK-LIFECYCLE.md](TASK-LIFECYCLE.md#automatic-backup-before-irreversible-actions)) |
| Progress views | read-only; `progress serve` binds `127.0.0.1` and checks `Host` (DNS rebinding); the pane runs only the configured or installed script, with `python3 -I` | `hooks/groundwork_progress.py`, `plugins/groundwork-progress-pane` | no token: any local process can read task progress |

## Limits

- Hooks and permission rules load only where Claude Code loads the user's settings: local sessions, background
  sessions and Remote Control. Claude Projects cloud threads do not load repository hooks or permission rules
  (code.claude.com/docs/en/claude-projects), so governed work does not run there.
- `disableAllHooks` can switch every hook off, and only a managed policy can prevent that. The task gate asks before
  a settings change, but a setting changed outside Claude Code is not seen.
- Auto mode ignores broad allow rules such as a bare `Bash` (code.claude.com/docs/en/auto-mode-config); deny rules
  and hook decisions still apply.
- The gate does not inspect programs such as `python -c`; see `docs/TASK-LIFECYCLE.md`.
