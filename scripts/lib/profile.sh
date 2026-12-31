#!/usr/bin/env bash
# Config-directory scope for Groundwork's installer scripts: an install into a config directory other than the
# default ~/.claude (CLAUDE_CONFIG_DIR) is isolated and changes nothing outside that directory.
# This file is sourced by setup.sh, install.sh and uninstall.sh after CLAUDE_DIR is set, never executed directly.

# Absolute, without "//", "/./" or a trailing "/" or "/.": none of these names another directory, and a trailing
# one would hide that the last component is a symlink.
gw_normal_path() {
  local p="$1" double='//' one='/' dot='/./'
  case "$p" in /*) ;; *) p="$PWD/$p" ;; esac
  while [[ "$p" == *"$dot"* ]]; do p="${p//$dot/$one}"; done
  while [[ "$p" == *"$double"* ]]; do p="${p//$double/$one}"; done
  while :; do
    case "$p" in
      /) break ;;
      */.) p="${p%.}" ;;
      */) p="${p%/}" ;;
      *) break ;;
    esac
  done
  printf '%s\n' "$p"
}

gw_real_dir() {  # gw_real_dir DIR: physical path of DIR, or of its parent plus its name when DIR does not exist yet
  local p
  (cd -P "$1" 2>/dev/null && pwd -P) && return
  p="$(cd -P "$(dirname "$1")" 2>/dev/null && pwd -P)" && { printf '%s/%s\n' "$p" "$(basename "$1")"; return; }
  printf '%s\n' "$1"
}

gw_same_dir() {  # gw_same_dir A B: two names of one directory
  # -ef also matches names that differ only in letter case on a case-insensitive disk.
  [ -n "$1" ] && { [ "$1" -ef "$2" ] || [ "$(gw_real_dir "$1")" = "$(gw_real_dir "$2")" ]; }
}

# A link inside an isolated profile can lead into ~/.claude, so such a profile is not supported. Links above the
# profile folder are fine. A linked profile is refused even when it points at ~/.claude itself.
gw_refuse_linked_profile() {
  local p found=""
  case "$CLAUDE_DIR/" in
    */../*)
      printf 'ERROR: %s contains "..", which can lead into another profile; nothing was changed. Name the profile directory itself.\n' "$CLAUDE_DIR" >&2
      return 1 ;;
    *$'\n'*)
      printf 'ERROR: the profile directory name contains a line break; nothing was changed.\n' >&2
      return 1 ;;
  esac
  if [ "$CLAUDE_DIR" != "$(gw_normal_path "$HOME/.claude")" ] && [ -L "$CLAUDE_DIR" ]; then
    found="$CLAUDE_DIR"
  elif [ "$GW_ISOLATED" = 1 ]; then
    for p in "$CLAUDE_DIR"/{rules,rules/harness,backups,hooks,hooks/__pycache__,groundwork,commands,output-styles} \
             "$CLAUDE_DIR"/settings.json* "$CLAUDE_DIR"/output-styles/evidence-first.md "$CLAUDE_DIR"/commands/gw-*.md \
             "$CLAUDE_DIR"/hooks/groundwork_*.py "$CLAUDE_DIR"/hooks/{block_protected_push,require_material_review}.py; do
      if [ -L "$p" ]; then found="$p"; break; fi
    done
    # everything under these two is Groundwork's own
    [ -n "$found" ] || found="$(find "$CLAUDE_DIR/rules/groundwork" "$CLAUDE_DIR/groundwork" -type l 2>/dev/null | head -n 1 || true)"
  fi
  [ -z "$found" ] && return 0
  printf 'ERROR: %s is a symlink. Groundwork does not support symlinks in a profile other than ~/.claude; nothing was changed. Replace it with a real file or folder.\n' "$found" >&2
  return 1
}

# The environment a printed command needs to act on this profile from a new terminal; empty for the default one.
gw_env_prefix() {
  if [ "$GW_ISOLATED" = 1 ]; then printf 'CLAUDE_CONFIG_DIR=%q ' "$CLAUDE_DIR"; fi
}

# shellcheck disable=SC2034  # GW_ISOLATED is read by the scripts that source this file
gw_profile_scope() {  # sets GW_ISOLATED (1 or 0); for an isolated profile, keeps launchd jobs inside it
  CLAUDE_DIR="$(gw_normal_path "$CLAUDE_DIR")"
  # Child scripts must see the same directory the guard checked.
  if [ -n "${CLAUDE_CONFIG_DIR:-}" ]; then export CLAUDE_CONFIG_DIR="$CLAUDE_DIR"; fi
  GW_ISOLATED=0
  if [ "$(gw_real_dir "$CLAUDE_DIR")" != "$(gw_real_dir "$HOME/.claude")" ]; then
    GW_ISOLATED=1
    # Scheduled jobs are written under the profile and never loaded: launchd labels are shared by every profile.
    GROUNDWORK_NO_LAUNCHCTL=1
    GROUNDWORK_LAUNCH_AGENTS_DIR="$CLAUDE_DIR/groundwork/launchagents"
    export GROUNDWORK_NO_LAUNCHCTL GROUNDWORK_LAUNCH_AGENTS_DIR
  fi
}
