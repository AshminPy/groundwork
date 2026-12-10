# Upgrade, rollback and uninstall

- [Which one do I want?](#which-one-do-i-want)
- [Upgrade](#upgrade)
- [Rollback](#rollback)
- [Uninstall](#uninstall)

## Which one do I want?

| Situation | Use | Keeps your sessions and task records active? |
|---|---|---|
| First install, or reinstall of RC2 | [Quickstart](QUICKSTART.md#2-install) | Yes |
| Move to RC2 from an older Groundwork | [Upgrade](#upgrade) | Yes |
| Stop using Groundwork | [Uninstall](#uninstall) | Yes |
| Go back from RC2 to RC1 | [Rollback to RC1](#rollback-to-rc1) | Yes |
| Restore `~/.claude` exactly as it was at a backup | [Full restore](#full-restore) | **No.** They move to a side folder |

## Upgrade

> **Do not run `groundwork update` on RC2, or to reach RC2.** It installs only stable releases, currently 2.7.0, and does not warn before downgrading. `groundwork update --version 3.0.0-rc.2` is refused, because RC2 is not a stable release. Only `groundwork update --check` is safe.

From any earlier version, in your existing clone:

```bash
git fetch --tags origin
```

```bash
git checkout v3.0.0-rc.2
```

```bash
./setup.sh
```

Then restart Claude Code and [verify](QUICKSTART.md#3-verify-the-install). No clone? Follow the [Quickstart](QUICKSTART.md#2-install).

- Setup takes a new full backup first and asks its questions again.
- **From 2.x:** the old rule files and playbooks move to `~/.claude/backups/`. ECC is no longer installed or needed; if you have it, it keeps running until you remove it. Set up the [notes folder](QUICKSTART.md#4-set-up-the-notes-folder).
- **From RC1:** task records are migrated the first time each one is saved. Tasks approved earlier finish as `UNGATED`.
- `claude plugin list` may still show the earlier plugin version. The installed files decide; `claude plugin update groundwork@groundwork` refreshes the label.

### If you ran `groundwork update` by mistake

Check with `groundwork version`. If it shows 2.7.0, do not complete or change tasks with it. Reinstall RC2 with the three commands above; your task records are kept.

### OpenSpec

```bash
npm install -g @fission-ai/openspec@latest
```

Then run `openspec update` in each project that uses it.

## Rollback

### Rollback to RC1

**Groundwork code only, keeping task records, telemetry and session history** (configuration-only rollback, rc.2 → rc.1).
`setup.sh --rollback` replaces the whole config directory, so session history and task evidence written since the
backup leave the active directory. This procedure changes only Groundwork's code paths and marks task records
readable by rc.1. It is a manual procedure; no packaged kit builder ships in rc.2.

What changes: `hooks/groundwork_*` and `groundwork/{VERSION,plugin,bin}` are replaced by the rc.1 copies, and each
schema-5 task record is marked schema 4. What stays: `projects/` (session history), `groundwork/tasks` records with
every field, `groundwork/{telemetry,briefs,investigations,reports,state,routines}`, `config.json`, `settings.json`
(rc.1 and rc.2 install the same entries) and every other file.

Save the block below as `gw-rollback.sh` and run it with bash; it stops at the first failed step. Rehearse on a copy
first: `cp -Rp ~/.claude ~/gw-rollback-rehearsal && bash gw-rollback.sh ~/gw-rollback-rehearsal`. For the real run, quit
every Claude Code session, then run `bash gw-rollback.sh ~/.claude`.
```bash
set -euo pipefail
T="${1:?usage: bash gw-rollback.sh <config dir>}"
B="$(grep -lx '3.0.0-rc.1' ~/.claude-backups/groundwork-*/claude/groundwork/VERSION 2>/dev/null | tail -1 || true)"
[ -n "$B" ] || { echo "no rc.1 backup found; nothing changed"; exit 1; }
SNAP="${B%/groundwork/VERSION}"                                                # the rc.1 backup's claude/ folder
SAVE="$HOME/.claude-backups/pre-rollback-$(date +%Y%m%d-%H%M%S)"; mkdir -m 700 -p "$SAVE/hooks" "$SAVE/groundwork"
ls "$T"/projects | wc -l > "$SAVE/sessions.count"; ls "$T"/groundwork/tasks/*/*.json | wc -l > "$SAVE/records.count"
# 1. save the current Groundwork code
cp -Rp "$T"/hooks/groundwork_* "$SAVE/hooks/"; cp -Rp "$T"/groundwork/{VERSION,plugin,bin} "$SAVE/groundwork/"
# 2. restore the rc.1 code from the setup.sh backup
rm -r "$T"/hooks/groundwork_* "$T"/groundwork/{VERSION,plugin,bin}
cp -Rp "$SNAP"/hooks/groundwork_* "$T/hooks/"; cp -Rp "$SNAP"/groundwork/{VERSION,plugin,bin} "$T/groundwork/"
# 3. integrity: the restored code is byte-identical to the backup (prints nothing when it is)
for p in "$SNAP"/hooks/groundwork_* "$SNAP"/groundwork/{VERSION,plugin,bin}; do diff -rq -x __pycache__ "$p" "$T/${p#"$SNAP"/}"; done
# 4. schema conversion: schema 5 only adds fields; keep each record as rc.2 wrote it in <KEY>.schema5.bak, mark it schema 4
python3 - "$T/groundwork/tasks" <<'PY'
import json, os, pathlib, sys, tempfile
for p in sorted(pathlib.Path(sys.argv[1]).glob("*/*.json")):
    d = json.loads(p.read_text())
    if p.name == "repo.json" or d.get("schema") != 5:
        continue
    bak = p.with_name(p.stem + ".schema5.bak")
    if not bak.exists():
        bak.write_bytes(p.read_bytes())
    d["schema"] = 4
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, indent=2, sort_keys=True)
    os.chmod(tmp, p.stat().st_mode & 0o777); os.replace(tmp, p); print("schema 4:", p.name)
PY
# 5. verify: version, nothing lost, no schema-5 record left, rc.1 reads the ledger
cat "$T/groundwork/VERSION"                                                    # 3.0.0-rc.1
diff <(ls "$T"/projects | wc -l) "$SAVE/sessions.count"; diff <(ls "$T"/groundwork/tasks/*/*.json | wc -l) "$SAVE/records.count"; echo "sessions and records kept"
python3 - "$T/groundwork/tasks" <<'PY'
import json, pathlib, sys
left = [str(p) for p in pathlib.Path(sys.argv[1]).glob("*/*.json") if json.loads(p.read_text()).get("schema") == 5]
print("\n".join(left) or "no schema-5 records left"); sys.exit(1 if left else 0)
PY
CLAUDE_CONFIG_DIR="$T" python3 "$T/hooks/groundwork_tasks.py" list --all >/dev/null; echo "rc.1 lists the ledger"
```
Then restart Claude Code. Do not restore an older `.schema4.bak` instead: it lacks the work recorded since. To undo,
copy `$SAVE/hooks/*` and `$SAVE/groundwork/*` back; re-installing rc.2 migrates the records again.

Two different pieces of evidence back this procedure:
- **Personal rehearsal (once, on the maintainer's machine):** the same steps, packaged as a local kit outside this
  repository, ran against an isolated copy of a live config directory: 60 records kept with every field, 7 marked
  schema 4, rc.1 `list --all` read them, 4,973 other files unchanged.
- **Automated test (`tests/test_acceptance_repo_gates.py`, rc.1 read compatibility):** marks one schema-5 record
  schema 4 in place and checks that the rc.1 build reads it and that every other field is unchanged. It tests the
  schema rule, not the procedure above.

Limit: the rollback to rc.1 keeps RC2 task data but cannot enforce RC2-specific acceptance controls: rc.1 ignores the added fields (acceptance items, waivers, the VERIFIED/EXCEPTIONS/UNGATED outcome, blocker kind), so a task completed under rc.1 has no acceptance gate and no such outcome. Re-install rc.2 before completing a task that has acceptance items.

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
