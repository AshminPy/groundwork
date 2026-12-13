# Upgrade, rollback and uninstall

- [Which one do I want?](#which-one-do-i-want)
- [Upgrade](#upgrade)
- [Rollback](#rollback)
- [Uninstall](#uninstall)

## Which one do I want?

| Situation | Use | Keeps your sessions and task records active? |
|---|---|---|
| First install, or reinstall of RC3 | [Quickstart](QUICKSTART.md#2-install) | Yes |
| Move to RC3 from an older Groundwork | [Upgrade](#upgrade) | Yes |
| Stop using Groundwork | [Uninstall](#uninstall) | Yes |
| Go back from RC3 to RC2 or RC1 | [Rollback](#rollback-to-rc2-or-rc1) | Yes |
| Restore `~/.claude` exactly as it was at a backup | [Full restore](#full-restore) | **No.** They move to a side folder |

## Upgrade

> **Do not use `groundwork update` to reach RC3.** It installs only stable releases. On RC3 it refuses an older release; on RC2 and earlier it does not, and would install 2.7.0.

From any earlier version, in your existing clone:

```bash
git fetch --tags origin
```

```bash
git checkout v3.0.0-rc.3
```

```bash
./setup.sh
```

Then restart Claude Code and [verify](QUICKSTART.md#3-verify-the-install). No clone? Follow the [Quickstart](QUICKSTART.md#2-install).

- Setup takes a new full backup first and asks its questions again.
- **From 2.x:** the old rule files and playbooks move to `~/.claude/backups/`. ECC is no longer installed or needed; if you have it, it keeps running until you remove it. Set up the [notes folder](QUICKSTART.md#4-set-up-the-notes-folder).
- **From RC2:** nothing to migrate. A task approved on RC2 keeps its approval.
- **From RC1:** task records are migrated the first time each one is saved. Tasks approved earlier finish as `UNGATED`.
- `claude plugin list` may still show the earlier plugin version. The installed files decide; `claude plugin update groundwork@groundwork` refreshes the label.

### If you ran `groundwork update` by mistake

Check with `groundwork version`. If it shows 2.7.0, do not complete or change tasks with it. Reinstall RC3 with the three commands above; your task records are kept.

### OpenSpec

```bash
npm install -g @fission-ai/openspec@latest
```

Then run `openspec update` in each project that uses it.

## Rollback

### Rollback to RC2 or RC1

**Groundwork code only.** `scripts/rollback_kit.sh` puts the earlier hooks, plugin and commands back from the backup `setup.sh` made, and leaves sessions, task records, telemetry and settings alone. (`setup.sh --rollback` replaces the whole config folder instead.)

Quit every Claude Code session. From your Groundwork clone:

```bash
bash scripts/rollback_kit.sh ~/.claude
```

For RC1, add the version:

```bash
bash scripts/rollback_kit.sh ~/.claude 3.0.0-rc.1
```

Then restart Claude Code. To rehearse first, copy the folder and name the copy instead of `~/.claude`.

- It checks that the backup is complete before it changes anything, and puts the current code back if a step fails.
- Backups are read from `GROUNDWORK_BACKUP_DIR`, or `~/.claude-backups`. The replaced code is kept in `pre-rollback-<timestamp>/` there; running RC3's `./setup.sh` again undoes the rollback.
- **RC2** reads RC3's task records as they are. Checks limited with `(paths: …)` run again, and RC3's guarded commands, Google Cloud rules and repository limits no longer apply. RC2 does not know `by: owner` in a plan: remove that line before working on such a task.
- **RC1** needs task records marked schema 4, which the kit does, keeping each record as it was in `<KEY>.schema5.bak`. Do not restore an older `.schema4.bak`: it lacks later work. RC1 has no acceptance gate, so reinstall before completing a task that has acceptance items.

### Full restore

> **This replaces your whole `~/.claude`.** Every session, task record and setting made since the backup leaves active use. The current folder is moved to `~/.claude-groundwork-disabled-<timestamp>/`, not deleted. To remove Groundwork, use [Uninstall](#uninstall) instead.

Quit every Claude Code session. List the backups; `BACKUP-INFO.txt` in each says what it holds:

```bash
ls -d ~/.claude-backups/groundwork-*
```

Name the one you want. Without a folder, the newest is used, which may already contain Groundwork:

```bash
./setup.sh --rollback ~/.claude-backups/groundwork-<timestamp>
```

`groundwork rollback` does the same as `./setup.sh --rollback`.

## Uninstall

From the `groundwork` folder, with Claude Code closed:

```bash
./setup.sh --uninstall
```

| Removed | Kept |
|---|---|
| The rule file, hooks, plugin, `groundwork` command, report job and scheduled Routines | Session history, `CLAUDE.md`, your own skills, plugins and MCP servers |
| Groundwork's entries in `settings.json` | Every other entry in `settings.json` |
| `~/.claude/groundwork/config.json` (Routines choices) | `telemetry`, `reports`, `investigations`, `tasks` and `briefs` under `~/.claude/groundwork/` |
| | Backups in `~/.claude-backups/`, OpenSpec, and `openspec/` folders in your projects |

- A setting of yours identical to one Groundwork adds (such as a `Bash(sudo *)` deny rule) is removed too. Add it back if you want it.
- If you turned on Agent Teams, run `./uninstall.sh --agent-teams` instead to remove that setting as well.
- Installed into a separate folder? Put the same `CLAUDE_CONFIG_DIR=…` before the command.
- To remove OpenSpec too: `npm uninstall -g @fission-ai/openspec`.

Restart Claude Code afterwards.

## If something is broken rather than unwanted

Start with [Troubleshooting](TROUBLESHOOTING.md). To switch one part off without uninstalling, see [Turning things off](USER-GUIDE.md#turning-things-off).
