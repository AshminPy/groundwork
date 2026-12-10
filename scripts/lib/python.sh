#!/usr/bin/env bash
# Python runtime resolution for Groundwork's installer: finds a Python 3.10+ for the hooks, the CLI and setup itself.
# This file is sourced by setup.sh and install.sh, never executed directly.

GW_PY_MIN_MAJOR=3
GW_PY_MIN_MINOR=10
GW_PY_MAX_MINOR=30  # newest 3.x minor probed by versioned name; names that don't exist are skipped

gw_python_qualifies() {  # gw_python_qualifies PATH: true when PATH runs Python 3.10 or newer
  [ -n "${1:-}" ] && [ -x "$1" ] && \
    "$1" -c "import sys; sys.exit(0 if sys.version_info >= ($GW_PY_MIN_MAJOR, $GW_PY_MIN_MINOR) else 1)" 2>/dev/null
}

gw_resolve_python() {  # prints the absolute path of the first qualifying interpreter; returns 1 when there is none
  local c p d v
  local minors=() named=() known=()
  v=$GW_PY_MAX_MINOR
  while [ "$v" -ge "$GW_PY_MIN_MINOR" ]; do minors+=("$v"); v=$((v - 1)); done  # newest first
  for v in "${minors[@]}"; do named+=("python3.$v"); done
  for d in /opt/homebrew /usr/local /home/linuxbrew/.linuxbrew; do
    known+=("$d/bin/python3")
    for v in "${minors[@]}"; do known+=("$d/bin/python3.$v" "$d/opt/python@3.$v/bin/python3.$v"); done
  done
  known+=(/Library/Frameworks/Python.framework/Versions/Current/bin/python3)
  for v in "${minors[@]}"; do known+=("/Library/Frameworks/Python.framework/Versions/3.$v/bin/python3.$v"); done
  for c in "${GROUNDWORK_PYTHON:-}" python3 "${named[@]}" "${known[@]}"; do
    [ -n "$c" ] || continue
    case "$c" in
      /*) p="$c" ;;
      *) p="$(command -v "$c" 2>/dev/null)" || continue ;;
    esac
    if gw_python_qualifies "$p"; then
      printf '%s\n' "$p"
      return 0
    fi
  done
  return 1
}

gw_use_python() {  # resolves the interpreter, exports GROUNDWORK_PYTHON and puts a `python3` wrapper first on PATH
  local py
  py="$(gw_resolve_python)" || return 1
  GROUNDWORK_PYTHON="$py"
  export GROUNDWORK_PYTHON
  if [ -z "${GW_PY_SHIM_DIR:-}" ]; then
    GW_PY_SHIM_DIR="$(mktemp -d "${TMPDIR:-/tmp}/groundwork-python.XXXXXX")" || return 1
    export GW_PY_SHIM_DIR
    GW_PY_SHIM_CREATED=1  # not exported: only the script that created the wrapper removes it
    PATH="$GW_PY_SHIM_DIR:$PATH"
    export PATH
  fi
  # A script that execs the interpreter, not a symlink: sys.executable stays the real interpreter, which the
  # launchd jobs record.
  printf '#!/bin/sh\nexec %q "$@"\n' "$py" > "$GW_PY_SHIM_DIR/python3"
  chmod +x "$GW_PY_SHIM_DIR/python3"
}

gw_python_cleanup() {  # removes the wrapper directory when this shell created it
  if [ "${GW_PY_SHIM_CREATED:-}" = 1 ] && [ -n "${GW_PY_SHIM_DIR:-}" ]; then rm -rf "$GW_PY_SHIM_DIR"; fi
}
