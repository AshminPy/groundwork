#!/usr/bin/env bash
# Config-directory scope for Groundwork's installer scripts: an install into a config directory other than the
# default ~/.claude (CLAUDE_CONFIG_DIR) is isolated and changes nothing outside that directory.
# This file is sourced by setup.sh, install.sh and uninstall.sh after CLAUDE_DIR is set, never executed directly.

gw_real_dir() {  # gw_real_dir DIR: physical path of DIR, or of its parent plus its name when DIR does not exist yet
  local p
  (cd "$1" 2>/dev/null && pwd -P) && return
  p="$(cd "$(dirname "$1")" 2>/dev/null && pwd -P)" && { printf '%s/%s\n' "$p" "$(basename "$1")"; return; }
  printf '%s\n' "$1"
}

# shellcheck disable=SC2034  # GW_ISOLATED is read by the scripts that source this file
gw_profile_scope() {  # sets GW_ISOLATED (1 or 0); for an isolated profile, keeps launchd jobs inside it
  GW_ISOLATED=0
  if [ "$(gw_real_dir "$CLAUDE_DIR")" != "$(gw_real_dir "$HOME/.claude")" ]; then
    GW_ISOLATED=1
    # Scheduled jobs are written under the profile and never loaded: launchd labels are shared by every profile.
    GROUNDWORK_NO_LAUNCHCTL=1
    GROUNDWORK_LAUNCH_AGENTS_DIR="${GROUNDWORK_LAUNCH_AGENTS_DIR:-$CLAUDE_DIR/groundwork/launchagents}"
    export GROUNDWORK_NO_LAUNCHCTL GROUNDWORK_LAUNCH_AGENTS_DIR
  fi
}
