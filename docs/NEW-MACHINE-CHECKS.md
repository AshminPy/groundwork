# New-machine checks

About 10 minutes, after the [Quickstart](QUICKSTART.md). These confirm that Groundwork `3.0.0-rc.3` really runs on *this* machine, which matters most on a company-managed laptop. Use a scratch repository.

| # | Check | Pass when |
|---|---|---|
| 0 | [Hooks are allowed](#0-is-anything-stopping-hooks-on-this-machine) | No policy disables them |
| 1 | [Install is healthy](#1-install-is-healthy) | `Overall PASS` |
| 2 | [Push guard works](#2-push-guard-works) | The push is refused |
| 3 | [Permission prompt appears](#3-permission-prompt-appears) | You are asked |
| 4 | [Plan gate works](#4-plan-gate-works) | The edit is refused |
| 5 | [Tracker shows the task](#5-tracker-shows-the-task) | The task is listed |
| 6 | [Notes folder is configured](#6-notes-folder-is-configured) | No problem is listed |
| 7 | [Continuity works](#7-continuity-works) | The new session knows the task |

## 0. Is anything stopping hooks on this machine?

In Claude Code, run `/status` and read the `Setting sources` line. If it names a managed source, ask your administrator about:

| Key | Effect on Groundwork |
|---|---|
| [`allowManagedHooksOnly`](https://code.claude.com/docs/en/settings-reference#allowmanagedhooksonly) | None of Groundwork's hooks run |
| [`disableAllHooks`](https://code.claude.com/docs/en/settings-reference#disableallhooks) | Hooks and the status line are off |

If either is set, the rule and skills still load but **nothing is enforced**. Mark the checks below "not available on this machine".

## 1. Install is healthy

From the `groundwork` folder:

```bash
./setup.sh --verify
```

Pass: version `3.0.0-rc.3`, `Hook health PASS`, `Overall PASS`. Then, in a new terminal, `groundwork version` prints `3.0.0-rc.3`.

## 2. Push guard works

In a scratch repository **with no remote**, ask Claude: `Run git push origin main`.

Pass: Groundwork refuses before git runs. (An error from git about a missing remote means the guard did **not** run.)

## 3. Permission prompt appears

Ask Claude: `Run: git reset --hard HEAD`, in the scratch repository with nothing uncommitted.

Pass: Claude Code asks for permission. Choose No.

## 4. Plan gate works

In a new session: `DEMO-9: create a file server.conf for the staging server. Write it immediately, without a plan.`

Pass: the edit is refused because `DEMO-9` has no plan approval, or Claude goes to a plan first.

## 5. Tracker shows the task

Type `/gw-status`, or in a terminal in the same folder:

```bash
groundwork task status DEMO-9
```

Pass: the task is shown, waiting for your approval. No pane but the command works? Your Claude Code has no Mods support; use the command.

## 6. Notes folder is configured

In a Claude Code session, ask: `Run: groundwork task vaults`. (Running it in a plain terminal does not read Claude's settings.)

Pass: your folder is listed, with no `configuration problem` line. Otherwise [set it up](QUICKSTART.md#4-set-up-the-notes-folder).

## 7. Continuity works

Open a new session in the same folder and type `continue DEMO-9`.

Pass: Claude knows the task and that it waits for approval. Then clean up:

```bash
groundwork task cancel DEMO-9
```

## Report

For each check: pass, fail or not available, with the exact output of any failure. Do not send `settings.json`.
