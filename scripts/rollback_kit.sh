#!/usr/bin/env bash
# Configuration-only rollback: put an earlier release candidate's Groundwork code back from a setup.sh backup and keep
# everything else (sessions, task records, telemetry, settings). See docs/UPGRADE-ROLLBACK.md.
#
#   bash rollback_kit.sh <config dir> [version]     version: 3.0.0-rc.2 (default) or 3.0.0-rc.1
#
# Backups are read from $GROUNDWORK_BACKUP_DIR (default ~/.claude-backups). Every check runs before the first change;
# the replaced code is moved to <backups>/pre-rollback-<timestamp>/ and put back if a later step fails.
set -euo pipefail

T="${1:-}"
VERSION="${2:-3.0.0-rc.2}"
BACKUPS="${GROUNDWORK_BACKUP_DIR:-$HOME/.claude-backups}"
CODE=(hooks/block_protected_push.py hooks/require_material_review.py groundwork/VERSION groundwork/plugin groundwork/bin)

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
stop() { die "$* Nothing was changed."; }
code_of() {  # the Groundwork code paths present under a config folder, relative to it
  local p
  for p in "$1"/hooks/groundwork_*; do [ -e "$p" ] && printf '%s\n' "${p#"$1"/}"; done
  [ -e "$1/hooks/aws_read_operations.json" ] && printf '%s\n' hooks/aws_read_operations.json
  for p in "${CODE[@]}"; do [ -e "$1/$p" ] && printf '%s\n' "$p"; done
  return 0
}
count() { find "$@" 2>/dev/null | wc -l | tr -d ' '; }
sessions() { count "$T/projects" -mindepth 1 -maxdepth 1; }
records() { count "$T/groundwork/tasks" -mindepth 2 -maxdepth 2 -name '*.json'; }

# ---------------------------------------------------------------- checks
[ -n "$T" ] || stop "usage: bash rollback_kit.sh <config dir> [version]."
T="${T%/}"
[ -f "$T/groundwork/VERSION" ] || stop "$T holds no Groundwork installation."
[ "$(cat "$T/groundwork/VERSION")" != "$VERSION" ] || stop "$T is already at $VERSION."
case "$VERSION" in 3.0.0-rc.1|3.0.0-rc.2) ;; *) stop "this kit goes back to 3.0.0-rc.2 or 3.0.0-rc.1, not $VERSION." ;; esac
SNAP=""
for b in "$BACKUPS"/groundwork-*/claude; do  # names carry the time, so the last match is the newest
  [ -f "$b/groundwork/VERSION" ] && [ "$(cat "$b/groundwork/VERSION")" = "$VERSION" ] && SNAP="$b"
done
[ -n "$SNAP" ] || stop "no backup of $VERSION under $BACKUPS."
for p in groundwork/plugin/hooks/hooks.json groundwork/bin/setup.sh hooks/groundwork_task_gate.py \
         hooks/groundwork_tasks.py hooks/groundwork_guard.py hooks/block_protected_push.py; do
  [ -f "$SNAP/$p" ] || stop "the backup $SNAP is incomplete: it has no $p."
done
PY="$(head -1 "$T/groundwork/PYTHON" 2>/dev/null || true)"
[ -x "$PY" ] || PY="$(command -v python3)" || stop "no Python was found."

# ---------------------------------------------------------------- change
SAVE="$BACKUPS/pre-rollback-$(date +%Y%m%d-%H%M%S)-$$"
mkdir -p "$SAVE"; chmod 700 "$SAVE"
BEFORE="$(sessions) $(records)"
restore() {
  trap - ERR INT TERM
  echo "ERROR: the rollback failed; putting the current code back." >&2
  code_of "$T" | while IFS= read -r p; do
    [ -e "$SAVE/code/$p" ] || continue
    mkdir -p "$SAVE/partial/$(dirname "$p")"; mv "$T/$p" "$SAVE/partial/$p"
  done
  (cd "$SAVE/code" && find . -mindepth 2 -maxdepth 2 | while IFS= read -r p; do mv "$p" "$T/$p"; done)
  exit 1
}
trap restore ERR INT TERM
code_of "$T" > "$SAVE/current.txt"
code_of "$SNAP" > "$SAVE/earlier.txt"
while IFS= read -r p; do mkdir -p "$SAVE/code/$(dirname "$p")"; mv "$T/$p" "$SAVE/code/$p"; done < "$SAVE/current.txt"
while IFS= read -r p; do cp -Rp "$SNAP/$p" "$T/$p"; done < "$SAVE/earlier.txt"
while IFS= read -r p; do diff -rq -x __pycache__ "$SNAP/$p" "$T/$p"; done < "$SAVE/earlier.txt"

# Schema 5 only adds fields. rc.2 reads it; rc.1 reads schema 4, so each record is marked 4 and kept as it was in
# <KEY>.schema5.bak.
if [ "$VERSION" = 3.0.0-rc.1 ]; then
  "$PY" - "$T/groundwork/tasks" <<'PY'
import json, os, pathlib, sys, tempfile
for p in sorted(pathlib.Path(sys.argv[1]).glob("*/*.json")):
    if p.name == "repo.json" or p.parent.name.startswith("_"):
        continue
    d = json.loads(p.read_text())
    if d.get("schema") != 5:
        continue
    bak = p.with_name(p.stem + ".schema5.bak")
    if not bak.exists():
        bak.write_bytes(p.read_bytes())
    d["schema"] = 4
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, indent=2, sort_keys=True)
    os.chmod(tmp, p.stat().st_mode & 0o777)
    os.replace(tmp, p)
PY
fi

# ---------------------------------------------------------------- proof
[ "$(cat "$T/groundwork/VERSION")" = "$VERSION" ]
[ "$(sessions) $(records)" = "$BEFORE" ]
CLAUDE_CONFIG_DIR="$T" "$PY" "$T/hooks/groundwork_tasks.py" list --all > "$SAVE/ledger.txt"
trap - ERR INT TERM
echo "Rolled back to $VERSION from $SNAP."
echo "Kept: $(sessions) session folders, $(records) task records."
echo "The replaced code is in $SAVE/code. Restart Claude Code."
