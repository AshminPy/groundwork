#!/bin/sh
# Starts a Groundwork hook script with the Python interpreter the installer pinned.
#
# The plugin is staged at <config dir>/groundwork/plugin/, so this file is <config dir>/groundwork/plugin/hooks/
# groundwork_run.sh and the pin is <config dir>/groundwork/PYTHON: one line holding an absolute interpreter path.
# A missing, relative or non-executable pin exits 1 with the reason on stderr. The mandatory PreToolUse controls
# carry onFailure "block" and the Stop review gate has a shell fallback, so a pin failure blocks what they guard.
#
# A mandatory control runs as groundwork_guard.py CONTROL. For it the launcher passes a one-time token in
# GROUNDWORK_GUARD_ACK and requires the guard to write the token back to that file once it has decided. A pinned
# executable that is not Python (for example /usr/bin/true or /bin/echo) exits without writing it, and the launcher
# then exits 2 with nothing on stdout: the PreToolUse call is blocked and the Stop review gate's fallback prints the
# only stdout, its block decision. The guard's stdout is held in a file and printed only once the token matches.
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
case "$1" in
  */groundwork_guard.py|groundwork_guard.py) ;;
  *) exec "$py" "$@" ;;
esac
ack=$(mktemp "${TMPDIR:-/tmp}/groundwork-ack.XXXXXX") || { echo "Groundwork: cannot create the guard token file; blocking." >&2; exit 2; }
out=$(mktemp "${TMPDIR:-/tmp}/groundwork-out.XXXXXX") || { rm -f "$ack"; echo "Groundwork: cannot create the guard output file; blocking." >&2; exit 2; }
trap 'rm -f "$ack" "$out"' EXIT
token="$$-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
GROUNDWORK_GUARD_ACK="$ack:$token" "$py" "$@" > "$out"
rc=$?
if [ "$(cat "$ack" 2>/dev/null)" != "$token" ]; then
  [ "$2" = --stop ] && control=$3 || control=$2
  echo "Groundwork: the pinned interpreter $py did not run the mandatory control $(basename -- "$control"), so it is blocked; run groundwork doctor and re-run setup.sh." >&2
  exit 2
fi
cat "$out"
exit "$rc"
