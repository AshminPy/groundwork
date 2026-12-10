# Upgrade and rollback

## Upgrading

```bash
# ECC
claude plugin update ecc@ecc
# then restart Claude Code, or run /reload-plugins in an active session

# OpenSpec CLI (global)
npm install -g @fission-ai/openspec@latest
# then, per project that uses it:
cd your-project && openspec update

# Groundwork itself — preferred: no repo clone needed, works from any installed Groundwork
groundwork update --check              # non-mutating: current vs. latest published release
groundwork update                      # installs the latest published, stable GitHub Release
groundwork update --version 2.3.0      # installs that exact published release

# or, from a repo clone — the wrapper backs up ~/.claude first, then re-installs and verifies
cd groundwork && git pull
./setup.sh                   # asks profile / Agent Teams / schedule again (answers are idempotent)
./setup.sh --non-interactive --profile work --schedule weekly   # scripted; add --agent-teams if you use it

# or the installer alone (no backup, no questions)
./install.sh                 # idempotent — re-copies rules/hooks/playbooks/generator, re-merges settings.json
./install.sh --agent-teams   # same, plus opt in to Claude Code's experimental Agent Teams
```

`groundwork update` never invents an installer of its own: it fetches the target release's source
from GitHub (never `origin/main`, a branch, or an arbitrary commit — always a real, published,
non-draft, non-prerelease release) and then runs *that* release's own `setup.sh --non-interactive`,
explicitly re-passing the installation's current profile, report schedule, and Agent-Teams setting
so they survive the non-interactive run unchanged. It never installs OS packages itself
(`--no-install-prereqs` is always passed) and stores no credential of any kind.

Every `./setup.sh` run — whether invoked directly or via `groundwork update` — leaves a new complete backup under `~/.claude-backups/groundwork-<timestamp>/` (owner-only, never overwritten). Check the result any time with `./setup.sh --verify` or `groundwork doctor`. Prerequisites that went missing (git, Node 20.19+, npm, Python 3.10+) are offered for installation by `setup.sh` when run directly; Claude Code itself is never installed by it.

After upgrading ECC specifically, check `claude plugin details ecc@ecc` for changes to its hook list or context cost before assuming nothing else needs attention — see [docs/VALIDATION.md](VALIDATION.md) for what "normal" looks like.

### Upgrading from 1.0.0 (or from the pre-Groundwork personal harness)

`install.sh` now looks for the pre-Groundwork copy of the two rules under `~/.claude/rules/harness/`. If found, they are **moved, not deleted**, to `~/.claude/backups/groundwork-legacy-<timestamp>/`, because Claude Code loads every `*.md` under `~/.claude/rules/` recursively and would otherwise load each rule twice. The installer prints a notice if `~/.claude/CLAUDE.md` still points at `rules/harness` — update that pointer yourself to `~/.claude/rules/groundwork/`; the installer never edits a user-authored file.

Nothing else changes for a 1.0.0 install: the same keys are merged, plus the `hooks.SessionStart` snapshot entry (1.1.0), the `hooks.Stop` telemetry entry (1.3.0), the report generator and its launchd schedule (1.4.0), and `env.GROUNDWORK_PROFILE` when a profile is chosen (1.5.0).

## Rolling back

**Back to exactly the `~/.claude` you had before Groundwork** (time machine):
```bash
groundwork rollback                    # preferred — no repo clone needed
groundwork rollback --version 2.2.0    # restores the backup taken right before 2.2.0 was installed

# equivalent, from a repo clone:
cd groundwork && ./setup.sh --rollback                                   # latest setup.sh backup
cd groundwork && ./setup.sh --rollback ~/.claude-backups/groundwork-20260921-144500   # a specific one
```
`groundwork rollback` dispatches to the same `setup.sh --rollback` mechanism described below — it
introduces no new backup format or restore logic. `--version VERSION` looks up the specific backup
whose `BACKUP-INFO.txt` records it was taken immediately before that version was installed (every
`setup.sh`/`groundwork update` run already writes this); if no such backup exists, it refuses
rather than restoring a different one.

The current `~/.claude` is moved to `~/.claude-groundwork-disabled-<timestamp>/` first (never deleted), the launchd report job is removed, the backup is copied back and checked for readability, and the script prints exactly what it restored. It refuses to guess when two backups share a timestamp or when a backup was taken from a different config directory. Restart Claude Code afterwards. Anything written to `~/.claude` after the backup — newer telemetry, session history — is in the disabled copy, not lost.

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

**Groundwork only, keep everything else as it is now** (eraser):
```bash
cd groundwork && ./setup.sh --uninstall           # same as ./uninstall.sh
cd groundwork && ./uninstall.sh                   # removes rules/groundwork, playbooks, the 4 hooks, the report generator and its launchd job, our settings entries
cd groundwork && ./uninstall.sh --agent-teams     # also removes CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS when it is "1"
```
Removes `~/.claude/rules/groundwork/`, `~/.claude/groundwork/playbooks/`, `bin/` and `VERSION`, the four hook files, the `com.groundwork.report` launchd job, and the specific `settings.json` entries `install.sh`/`setup.sh` added (including `env.GROUNDWORK_PROFILE`); keeps `~/.claude/groundwork/telemetry/` and `reports/` (your data) — leaves everything else in `settings.json` untouched (see `scripts/unmerge_settings.py`). One documented limitation: a value you had set yourself that equals the installer's default — a `permissions.deny` rule that is also one of Groundwork's (for example `Bash(sudo *)`), an env default with the same value, or `pluginConfigs["ecc@ecc"].options.hook_profile: "standard"` — is removed too, because the unmerge is stateless; re-add it afterwards. A migrated legacy copy is not restored automatically — it is in `~/.claude/backups/`.

**Everything** (ECC and OpenSpec too):
```bash
./uninstall.sh
claude plugin uninstall ecc@ecc
claude plugin marketplace remove ecc
npm uninstall -g @fission-ai/openspec
```

None of this touches your projects' own `openspec/` directories or their committed history — those are ordinary files in your repos, not managed by any of the above.

## If something's actually broken, not just unwanted

1. Confirm which layer is responsible: `claude --debug` shows `Registered N hooks from M plugins` at startup — Groundwork's four hooks appear as plain `settings.json` entries (not attributed to a plugin), ECC's appear attributed to the `ecc` plugin.
2. Temporarily disable just one Groundwork hook without uninstalling: remove its entry from `hooks.PreToolUse` / `hooks.Stop` / `hooks.SessionStart` / `hooks.PostToolUse` / `hooks.PostToolUseFailure` in `settings.json` by hand (the telemetry hook is registered on `Stop`, `PostToolUse` and `PostToolUseFailure` — remove all three, or just set `GROUNDWORK_TELEMETRY=off`), or set `GROUNDWORK_SNAPSHOT=off` for the snapshot hook. If the issue is actually an ECC hook, use `ECC_DISABLED_HOOKS` (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md) — the two projects' hooks are easy to mistake for each other).
3. File Groundwork-specific issues (rules/hooks/scripts/docs under this repo) against this repository. File ECC or OpenSpec issues against their own repositories — this project has no ability to fix bugs upstream.
