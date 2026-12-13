# Troubleshooting

Start here, both read-only:

```bash
groundwork doctor
```

```bash
groundwork task status
```

- [Installation](#installation)
- [Commands and hooks](#commands-and-hooks)
- [Tasks and approvals](#tasks-and-approvals)
- [Pull requests and reviews](#pull-requests-and-reviews)
- [Dashboard and telemetry](#dashboard-and-telemetry)

## Installation

| Problem | What to do |
|---|---|
| **Setup says prerequisites are missing** | Answer `y` to install them. It cannot install Claude Code ([install it](https://code.claude.com/docs/en/setup)) or Homebrew (run the printed command). Update an old Node with your version manager. Then open a new terminal. |
| **`--verify` shows FAIL** | Run `./setup.sh` again; it is safe to repeat. |
| **`--verify` shows NOT CONFIGURED or ADVISORY** | Optional. Nothing to fix. |
| **Version shows 2.7.0** | `groundwork update` was run. [Reinstall RC3](UPGRADE-ROLLBACK.md#if-you-ran-groundwork-update-by-mistake). |
| **Version shows something else** | You installed without the tag. `git checkout v3.0.0-rc.3`, then `./setup.sh`. |
| **`git checkout` says the tag is unknown** | `git fetch --tags origin`. |
| **`groundwork update` refuses: "older than the installed"** | Expected on RC3 until a newer stable release exists. Nothing was changed. |
| **`doctor` shows Notes folder NOT CONFIGURED or INVALID** | Run `./setup.sh` in a terminal and answer the folder question, or [set it by hand](QUICKSTART.md#4-set-up-the-notes-folder). |
| **`doctor` shows Bash rule ADVISORY** | Your `permissions.allow` has a bare `Bash`. [What it means](PERMISSIONS.md#auto-mode). Groundwork does not change it. |
| **`--rollback` refuses** | No usable backup, two with the same time, or one from another folder. Nothing was changed. Pass the folder you mean. |

## Commands and hooks

**`groundwork: command not found`.** Open a new terminal. Or call it directly:

```bash
~/.claude/groundwork/bin/groundwork doctor
```

**Nothing seems to be enforced.** Restart Claude Code. If that does not help, a setting or company policy may disable hooks: [New-machine checks](NEW-MACHINE-CHECKS.md#0-is-anything-stopping-hooks-on-this-machine).

**Every command is blocked with "run groundwork doctor".** A safety hook cannot run, and [that blocks by design](USER-GUIDE.md#10-fail-closed-hooks). Run `groundwork doctor` in your own terminal, usually followed by `./setup.sh`. A moved or removed Python is the common cause.

**Hooks seem to run twice.** Groundwork registers its hooks only through its plugin. Re-run `./setup.sh`; it removes old copies from `settings.json`.

**A prompt to state facts before the first edit of a file.** That is the ECC plugin's GateGuard, not Groundwork. Answer it, or disable ECC.

**`/opsx:*` commands are missing.** In the project: `openspec init --tools claude`.

**`openspec` or `npx` prints its output and never returns (macOS).** A Node 22 issue with the system keychain. Setup works around it inside Claude Code. In your own shell:

```bash
export NODE_USE_SYSTEM_CA=0
```

**The context feels heavy.** Run `/context`. Groundwork adds one short rule file, six skill descriptions and a capped summary. Large plugins are the usual cause.

## Tasks and approvals

**Edits are refused: "has no plan approval yet".** Approve the plan in Plan mode, or run `groundwork task approve KEY` in your own terminal. See [Approvals](FAQ.md#approvals).

**A Google Cloud command is refused.** Google Cloud changes go through Terraform, Git, a pull request and Spacelift. For one exception, see [Google Cloud exception](PERMISSIONS.md#google-cloud-exception).

**A delete or a Git command is refused and names `task guard`.** It can lose work. Claude runs the two commands shown; you get one prompt. [How it works](PERMISSIONS.md#destructive-commands).

**`guard run` refuses: a target changed.** Something changed after it was prepared. Claude prepares it again.

**An approved task is refused in another repository.** The plan did not list that repository. Approve a plan that does.

**A prompt is still shown for routine work.** Read its first words. If it does not start with `Groundwork:`, it comes from your own rules, Claude Code or another plugin.

**A prompt is blocked: "one engineering task per session".** Open a new session with the command shown.

**The task cannot complete: "note vault configuration".** [Set up the notes folder](QUICKSTART.md#4-set-up-the-notes-folder) and restart. Check and complete from **inside Claude Code** (ask Claude to run `groundwork task vaults`): a plain terminal does not read the folder from Claude's settings, so it always reports this problem.

**The wrong thing was tracked.** `groundwork task cancel KEY`.

**A harmless request became material.** Its wording matched a risk word. Cancel and rephrase, or approve the short plan.

**My work was not tracked.** Start the prompt with a key (`COR-123: …`), or run `groundwork task intake "<description>"`.

**A check passed but is not recorded.** Run it alone, exactly as the plan declares it: `groundwork task check KEY -- <command>`.

**Evidence turned stale and I changed nothing.** A new untracked file counts as a change. Commit it, or list it in `.git/info/exclude`, then re-run the checks and one review.

**Claude keeps stopping to say what is missing.** The finishing check objects once, then lets Claude stop with the task marked PARTIAL.

## Pull requests and reviews

**A push was refused.** You are on a protected branch, or forcing. Push a feature branch and open a pull request.

**The pull request is refused.** The message lists why. The usual fixes: name a ticket key; run the checks; get one fresh review; commit and push *before* `gh pr create`, as separate commands.

**The review does not count.** Only `groundwork:reviewer` counts. It must end with a `REVIEW RESULT` block naming the current fingerprint (`groundwork task fingerprint`).

**`review-check` fails on GitHub (this repository).** Put the reviewer's `REVIEW RESULT` block for the latest commit at the end of the pull request description.

**A merged pull request is not seen.** Ask Claude to check the task. It reads the pull request with the GitHub CLI, so `gh` must be installed and signed in.

## Dashboard and telemetry

**The dashboard is empty or shows N/A.** It needs tool-using sessions first. Missing data is never shown as 0%.

**It does not refresh on schedule.** Scheduling works on macOS only. Elsewhere, run:

```bash
python3 ~/.claude/groundwork/bin/groundwork_report.py generate
```

**Profile shows `unknown`.** Run `./setup.sh` and choose a profile.

## Still stuck?

Open an issue with the `groundwork doctor` output and the exact message. Never attach `settings.json` or a backup; they can contain secrets.
