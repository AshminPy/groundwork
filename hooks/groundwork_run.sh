#!/bin/sh
# Starts a Groundwork hook script with the Python interpreter the installer pinned.
#
# The plugin is staged at <config dir>/groundwork/plugin/, so this file is <config dir>/groundwork/plugin/hooks/
# groundwork_run.sh and the pin is <config dir>/groundwork/PYTHON: one line holding an absolute interpreter path.
# A missing, relative or non-executable pin exits 1 with the reason on stderr. The mandatory PreToolUse controls
# carry onFailure "block" and the Stop review gate has a shell fallback, so a pin failure blocks what they guard.
#
# Usage: groundwork_run.sh SCRIPT [ARG...]
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd) || exit 1
pin="$here/../../PYTHON"
if [ ! -f "$pin" ]; then
  echo "Groundwork: interpreter pin $pin is missing; run groundwork doctor and re-run setup.sh." >&2
  exit 1
fi
IFS= read -r py < "$pin" || [ -n "$py" ] || { echo "Groundwork: interpreter pin $pin is empty." >&2; exit 1; }
case "$py" in
  /*) ;;
  *) echo "Groundwork: interpreter pin holds '$py', not an absolute path; re-run setup.sh." >&2; exit 1 ;;
esac
if [ ! -x "$py" ]; then
  echo "Groundwork: pinned interpreter $py is not executable; re-run setup.sh." >&2
  exit 1
fi
if [ "$#" -lt 1 ]; then
  echo "Groundwork: groundwork_run.sh needs a script path." >&2
  exit 1
fi
exec "$py" "$@"
