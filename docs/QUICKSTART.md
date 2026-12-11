# Quickstart

From nothing to a first engineering task with Groundwork `3.0.0-rc.3`, in about 15 minutes.

1. [Check the requirements](#1-check-the-requirements)
2. [Install](#2-install)
3. [Verify the install](#3-verify-the-install)
4. [Set up the notes folder](#4-set-up-the-notes-folder)
5. [Restart Claude Code](#5-restart-claude-code)
6. [Run your first task](#6-run-your-first-task)
7. [Undo](#7-undo)

> **RC3 is installed from its tag.** `groundwork update` only installs stable releases, and refuses to replace RC3 with an older one.

## 1. Check the requirements

| Need | Version | Check |
|---|---|---|
| Claude Code, signed in | 2.1.295 or newer | `claude --version` |
| git | any recent | `git --version` |
| Node with npm | 20.19.0 or newer | `node --version` |
| Python | 3.10 or newer | `python3 --version` |
| GitHub CLI (optional, for pull requests) | any recent | `gh --version` |

macOS or Linux. If Claude Code is missing, [install it](https://code.claude.com/docs/en/setup) and sign in first. Setup offers to install the other tools. An older `python3` first on PATH is fine if a newer one is also installed; setup finds it.

On a company-managed laptop, do [New-machine checks, step 0](NEW-MACHINE-CHECKS.md#0-is-anything-stopping-hooks-on-this-machine) first. A company policy can turn hooks off, and then nothing is enforced.

## 2. Install

The tag matters: without it you get whatever is on `main`.

```bash
git clone https://github.com/AshminPy/groundwork.git
```

```bash
cd groundwork
```

```bash
git checkout v3.0.0-rc.3
```

Git prints a "detached HEAD" notice. That is normal for a tag.

```bash
./setup.sh
```

Setup first copies your whole `~/.claude` to `~/.claude-backups/groundwork-<timestamp>/`. Keep that folder private: it can contain settings and secrets. Then it asks:

| Question | Suggested answer |
|---|---|
| Profile | Work or Personal. A label only. |
| Agent Teams | 1, No. It is experimental. |
| Dashboard schedule | 1, Weekly. Or 5, Disabled. |
| Optional capabilities | 1, No. You can add them later. |

At the end it prints a rollback command. For RC3, prefer [uninstall](#7-undo); the [difference is explained here](UPGRADE-ROLLBACK.md#which-one-do-i-want).

### Existing Claude Code users

- **Kept:** your `CLAUDE.md`, settings, skills, plugins, MCP servers, permissions and session history. Groundwork adds its own entries to `settings.json` and overwrites none of yours.
- **Added:** one rule file, its hook scripts, the Groundwork plugin, some `permissions.deny` rules (such as `sudo` and forced pushes), the `groundwork` command on your PATH, and, only if you have none set, a status line and the Concise output style (shorter replies).
- **What you will notice:** ticketed or risky work is tracked, plans need your approval, and more actions ask permission.
- **Other plugins:** they keep running. If you use ECC, verification shows an `ADVISORY` row; its hooks run beside Groundwork's.

Already running an older Groundwork? Follow [Upgrade](UPGRADE-ROLLBACK.md#upgrade).

## 3. Verify the install

From the `groundwork` folder:

```bash
./setup.sh --verify
```

```bash
./setup.sh --doctor
```

Both are read-only. Expect:

- `Groundwork version  PASS  3.0.0-rc.3`
- `Overall  PASS`
- `ADVISORY` and `NOT CONFIGURED` on optional rows are fine.

Any `FAIL`: run `./setup.sh` again, then see [Troubleshooting](TROUBLESHOOTING.md#installation).

## 4. Set up the notes folder

**Required once.** A tracked task cannot reach DONE until it has a short written note, and Groundwork must know which folder notes live in. Any folder works; Obsidian is not needed. Setup asks for it once; if you answered, skip this step. `groundwork doctor` shows what is set. To set it by hand:

```bash
mkdir -p ~/groundwork-notes
```

Open `~/.claude/settings.json` in an editor and add these two lines inside the existing `"env"` block. Keep everything else, and keep the commas valid.

```json
"GROUNDWORK_NOTE_VAULTS": "notes=~/groundwork-notes",
"GROUNDWORK_NOTE_VAULT_MAP": "*=notes"
```

`notes` is a name you choose. `*=notes` means every repository uses it. To separate work and personal notes, see [Task notes](USER-GUIDE.md#23-scope-warnings-and-task-notes).

## 5. Restart Claude Code

Quit Claude Code completely and open it again. Hooks and settings load only at startup. Open a new terminal too, so the `groundwork` command is found:

```bash
groundwork version
```

It should print `3.0.0-rc.3`. If the command is not found, run this and try again:

```bash
source ~/.claude/groundwork/env
```

## 6. Run your first task

Use a scratch repository, not production code.

```bash
mkdir ~/groundwork-demo && cd ~/groundwork-demo && git init && git commit --allow-empty -m "start"
```

```bash
claude
```

### A small task

```text
DEMO-1: add hello.sh that prints "hello" and exits 0
```

Starting the prompt with a ticket key (`DEMO-1`) is what makes Groundwork track it. Claude implements it straight away, because a small request is its own approval.

In a second terminal, in the same folder:

```bash
groundwork task status DEMO-1
```

To finish, ask Claude: `Commit this, write the task note for DEMO-1 and complete the task.` It should end with `DEMO-1 is DONE`.

### A material task

Open a **new** Claude Code session in the same folder. A session owns one task.

```text
DEMO-2: add a config file for the staging server and a script that validates it
```

| Step | What you see | What you do |
|---|---|---|
| Recorded | Claude says `DEMO-2` is MATERIAL, because of "server" | Nothing |
| Plan | Claude reads, then shows a plan. If it does not, switch to Plan mode with Shift+Tab and ask for the plan | Read it, then **approve** it |
| Implement | Edits and checks run; `/gw-status` shows progress | Answer permission prompts |
| Review | The `groundwork:reviewer` agent runs | Nothing |
| Pull request | Needs a GitHub remote; this demo has none | Skip |
| Finish | `groundwork task status DEMO-2` lists anything missing | Stop when you have seen enough: `groundwork task cancel DEMO-2` |

Before you approve, ask Claude to edit the file anyway. The edit should be refused. That is the plan gate working.

### In a real repository

- Start each task in a new session, with its ticket key first: `COR-123: …`.
- Claude can open a pull request only for a tracked task, so always use a key when you want one.
- You approve plans and merge pull requests. Claude does neither.

## 7. Undo

From the `groundwork` folder:

```bash
./setup.sh --uninstall
```

This removes Groundwork and keeps your sessions, task records and other settings. Details, and the other options: [Upgrade, rollback and uninstall](UPGRADE-ROLLBACK.md).

## Next

- [User guide](USER-GUIDE.md): what each capability does.
- [FAQ](FAQ.md): permissions, approvals, blocked tasks and more.
- **Reporting a problem:** send the `./setup.sh --verify` output and what you typed. Never send the backup folder or `settings.json`; they can contain secrets.
