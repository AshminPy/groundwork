#!/usr/bin/env bash
# Groundwork installer.
#
# Installs, in order:
#   1. ECC (github.com/affaan-m/ECC) as a Claude Code plugin — the official,
#      single supported install path (do NOT also run ECC's own manual installer;
#      see ECC's README "Pick one path only").
#   2. OpenSpec CLI (github.com/Fission-AI/OpenSpec) globally via npm.
#   3. Groundwork's own rules, hooks and task playbooks into ~/.claude/, and merges the required
#      settings.json entries (never overwrites your existing settings — see
#      scripts/merge_settings.py for exactly what it touches). A pre-Groundwork
#      copy of the rules under ~/.claude/rules/harness/ is moved to a backup so
#      nothing is loaded twice (scripts/migrate_legacy_rules.py).
#   4. The groundwork-workflows plugin (from this clone's marketplace) and the groundwork-gateway
#      MCP server (user scope, run from ~/.claude/groundwork/gateway/).
#
# Options:
#   --agent-teams   also set CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1 in settings.json
#                   (Claude Code's experimental Agent Teams; opt-in, never default —
#                   it changes how named subagents launch, see docs/en/agent-teams).
#
# Safe to re-run: every step is idempotent.
#
# What this script does NOT do: it does not run `openspec init` in any project —
# that's a per-repo step you run yourself (see README.md "Per-project setup").
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
MERGE_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --agent-teams) MERGE_ARGS+=("--agent-teams") ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (see --help)"; exit 1 ;;
  esac
done

echo "== Groundwork installer =="
echo "Target: $CLAUDE_DIR"
echo ""

# ---- 0. Preconditions -------------------------------------------------------
command -v claude >/dev/null 2>&1 || { echo "ERROR: 'claude' (Claude Code) not found on PATH. Install it first: https://claude.com/claude-code"; exit 1; }
NODE_MIN_MAJOR=20; NODE_MIN_MINOR=19   # OpenSpec's actual engines.node requirement (>=20.19.0); ECC itself only needs >=18
command -v node >/dev/null 2>&1 || { echo "ERROR: Node.js not found on PATH. Groundwork needs Node >=$NODE_MIN_MAJOR.$NODE_MIN_MINOR.0 (the OpenSpec CLI requires it; ECC's own floor is lower, >=18)."; exit 1; }
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
NODE_MINOR="$(node -p 'process.versions.node.split(".")[1]' 2>/dev/null || echo 0)"
if [ "$NODE_MAJOR" -lt "$NODE_MIN_MAJOR" ] || { [ "$NODE_MAJOR" -eq "$NODE_MIN_MAJOR" ] && [ "$NODE_MINOR" -lt "$NODE_MIN_MINOR" ]; }; then
  echo "ERROR: Node.js $(node --version) is older than $NODE_MIN_MAJOR.$NODE_MIN_MINOR.0. The OpenSpec CLI requires it. Upgrade with your Node version manager (nvm/asdf/volta) or from https://nodejs.org/en/download."
  exit 1
fi
command -v npm >/dev/null 2>&1 || { echo "ERROR: npm not found on PATH."; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 not found on PATH (Groundwork's own hooks are Python)."; exit 1; }

CLAUDE_VERSION="$(claude --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)"
if [ -n "$CLAUDE_VERSION" ]; then
  echo "Claude Code version: $CLAUDE_VERSION (Groundwork requires >= 2.1, matching ECC's own requirement)"
fi

# ---- 1. ECC -------------------------------------------------------------
# Pinned to a real, tested release tag (Groundwork 2.1) rather than floating `main` — `claude plugin
# marketplace add owner/repo#ref` pins the clone to that ref (confirmed current on Claude Code's
# plugin-marketplace path, 2026-09-28). Bump ECC_REF only after re-testing clean install/upgrade/
# rollback/uninstall against the new tag; set GROUNDWORK_ECC_REF to override for a specific machine
# (e.g. to track `main` again: GROUNDWORK_ECC_REF=main ./install.sh).
ECC_REF="${GROUNDWORK_ECC_REF:-v2.2.1}"
echo ""
echo "-- Installing ECC (github.com/affaan-m/ECC, pinned to $ECC_REF) --"
if claude plugin list 2>/dev/null | grep -q "ecc@ecc"; then
  echo "ECC already installed — skipping (run 'claude plugin update ecc@ecc' to upgrade within the pinned ref)."
else
  claude plugin marketplace add "affaan-m/ECC#$ECC_REF"
  claude plugin install ecc@ecc --scope user --config hook_profile=standard
fi

# ---- 2. OpenSpec ----------------------------------------------------------
echo ""
echo "-- Installing OpenSpec CLI (github.com/Fission-AI/OpenSpec) --"
if command -v openspec >/dev/null 2>&1; then
  echo "OpenSpec already installed ($(openspec --version 2>/dev/null || echo 'version unknown')) — skipping."
else
  npm install -g @fission-ai/openspec@latest
fi
openspec config set telemetry.enabled false >/dev/null 2>&1 || true

# ---- 3. Groundwork's own rules and hooks -----------------------------------
echo ""
echo "-- Installing Groundwork rules and hooks --"
python3 "$HERE/scripts/migrate_legacy_rules.py" "$CLAUDE_DIR"
mkdir -p "$CLAUDE_DIR/rules/groundwork" "$CLAUDE_DIR/hooks" "$CLAUDE_DIR/groundwork/playbooks"
cp "$HERE"/rules/*.md "$CLAUDE_DIR/rules/groundwork/"
cp "$HERE"/hooks/*.py "$CLAUDE_DIR/hooks/"
# Task playbooks are read on demand by rules/task-routing.md; they live outside rules/ so
# Claude Code never auto-loads them (see docs/ARCHITECTURE.md "Task routing").
cp "$HERE"/playbooks/*.md "$CLAUDE_DIR/groundwork/playbooks/"
# Workflow definitions for the state engine; hooks/groundwork_engine.py reads them from here
# when it does not run from a clone.
mkdir -p "$CLAUDE_DIR/groundwork/workflows"
cp "$HERE"/workflows/*.json "$CLAUDE_DIR/groundwork/workflows/"
chmod +x "$CLAUDE_DIR"/hooks/block_protected_push.py \
         "$CLAUDE_DIR"/hooks/require_material_review.py \
         "$CLAUDE_DIR"/hooks/groundwork_session_snapshot.py \
         "$CLAUDE_DIR"/hooks/groundwork_telemetry.py \
         "$CLAUDE_DIR"/hooks/groundwork_task_gate.py \
         "$CLAUDE_DIR"/hooks/groundwork_tasks.py \
         "$CLAUDE_DIR"/hooks/groundwork_reply_check.py \
         "$CLAUDE_DIR"/hooks/groundwork_brief.py
# Earlier builds installed owner commands /gw-approve and /gw-cancel; task tracking no longer uses them.
rm -f "$CLAUDE_DIR/commands/gw-approve.md" "$CLAUDE_DIR/commands/gw-cancel.md"
# Health dashboard generator (no server, no LLM): installed beside the playbooks; the configured
# launchd schedule (default weekly) is applied idempotently — one job, replaced on every install.
mkdir -p "$CLAUDE_DIR/groundwork/bin" "$CLAUDE_DIR/groundwork/reports"
cp "$HERE/scripts/groundwork_report.py" "$CLAUDE_DIR/groundwork/bin/groundwork_report.py"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork_report.py"
SCHED=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('schedule','weekly'))" "$CLAUDE_DIR/groundwork/report.json" 2>/dev/null || echo weekly)
if [ "$(uname -s)" = "Darwin" ]; then
  python3 "$CLAUDE_DIR/groundwork/bin/groundwork_report.py" schedule "$SCHED" >/dev/null && echo "  report schedule: $SCHED via launchd (change: python3 ~/.claude/groundwork/bin/groundwork_report.py schedule <disabled|daily|weekly|monthly|yearly>)"
else
  python3 "$CLAUDE_DIR/groundwork/bin/groundwork_report.py" schedule "$SCHED" >/dev/null && echo "  report schedule: $SCHED recorded, but automatic runs need macOS launchd — on this OS run 'python3 ~/.claude/groundwork/bin/groundwork_report.py generate --snapshot' manually or from cron"
fi
# Capability configuration and Routines (Groundwork 2.1) — installed unconditionally, dormant
# until a config.json exists (setup.sh's optional capability-selection flow writes one; without
# it, groundwork_config.py falls back to the minimal profile and every routine stays disabled).
cp "$HERE/scripts/groundwork_config.py" "$HERE/scripts/groundwork_routines.py" "$CLAUDE_DIR/groundwork/bin/"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork_config.py" "$CLAUDE_DIR/groundwork/bin/groundwork_routines.py"

# Integration Catalog (Groundwork 2.1) — a structured, read-only catalog of known external-system
# integrations and their truthfully-observed readiness (see docs/INTEGRATIONS.md). Installs
# nothing itself and stores no credentials; dormant/NOT CONFIGURED for everything until a
# config.json exists.
cp "$HERE/scripts/groundwork_integrations.py" "$CLAUDE_DIR/groundwork/bin/"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork_integrations.py"

# groundwork CLI (Phase 1, openspec/changes/groundwork-cli-foundation/) — a single discoverable
# entry point (`groundwork --help`/`version`/`doctor`) that dispatches to existing functionality;
# it does not reimplement it. `doctor` needs a copy of setup.sh itself alongside it so it can
# invoke `--doctor` with byte-identical output to running ./setup.sh --doctor from the repo — that
# mode, and --rollback (see below), are fully self-contained against $CLAUDE_DIR (confirmed by
# reading setup.sh: verify_install/verify_capabilities/run_rollback/latest_backup never touch a
# $HERE-relative path), so the installed copy is safe to run with --doctor or --rollback; its other
# modes (--setup/--configure/--uninstall) depend on $HERE-relative files not copied here and are
# never invoked from this location.
cp "$HERE/setup.sh" "$CLAUDE_DIR/groundwork/bin/setup.sh"
chmod +x "$CLAUDE_DIR/groundwork/bin/setup.sh"
cp "$HERE/scripts/groundwork_cli.py" "$CLAUDE_DIR/groundwork/bin/groundwork"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork"

# Version/update lifecycle (Phase 3, openspec/changes/groundwork-update-lifecycle/) — `groundwork
# update`/`rollback` dispatch here; this script fetches a published GitHub Release and re-invokes
# the fetched tree's own setup.sh (never reimplementing installer logic), or dispatches rollback to
# the installed setup.sh --rollback above. Stores no credentials, installs nothing itself.
cp "$HERE/scripts/groundwork_update.py" "$CLAUDE_DIR/groundwork/bin/"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork_update.py"

# PATH registration — the exact idempotent-env-script pattern already used by uv/rustup (see
# DECISION 2 in openspec/changes/groundwork-cli-foundation/design.md for the live evidence this
# was copied from, not invented): a small conditional-prepend script, sourced by one guarded,
# marked line appended only to shell rc files that already exist. Never requires sudo, never
# creates an rc file that doesn't already exist, never duplicates the line on re-install.
GW_BIN_DIR="$CLAUDE_DIR/groundwork/bin"
cat > "$CLAUDE_DIR/groundwork/env" <<ENVEOF
#!/bin/sh
# Groundwork CLI PATH registration — added by install.sh, removed by uninstall.sh.
case ":\${PATH}:" in
    *:"$GW_BIN_DIR":*)
        ;;
    *)
        export PATH="$GW_BIN_DIR:\$PATH"
        ;;
esac
ENVEOF
GW_ENV_MARK_BEGIN="# >>> groundwork CLI PATH (added by Groundwork's install.sh) >>>"
GW_ENV_MARK_END="# <<< groundwork CLI PATH <<<"
PATH_RC_TOUCHED=()
for rc in "$HOME/.bashrc" "$HOME/.zshrc" "$HOME/.profile"; do
  if [ -f "$rc" ] && ! grep -qF "$GW_ENV_MARK_BEGIN" "$rc" 2>/dev/null; then
    { echo ""; echo "$GW_ENV_MARK_BEGIN"; echo "[ -f \"$CLAUDE_DIR/groundwork/env\" ] && . \"$CLAUDE_DIR/groundwork/env\""; echo "$GW_ENV_MARK_END"; } >> "$rc"
    PATH_RC_TOUCHED+=("$rc")
  fi
done
# One best-effort cache refresh so the statusLine (below) has real data from the first render —
# never repeated on a timer; the only other refreshes are setup.sh's --configure/--doctor
# (openspec/changes/add-statusline/design.md Decision 1: lifecycle-driven, not scheduled).
python3 "$CLAUDE_DIR/groundwork/bin/groundwork_integrations.py" refresh >/dev/null 2>&1 || true

# statusLine (Groundwork 2.1) — a Claude Code `statusLine` command rendering Groundwork-specific
# state (capability profile, last-completed-turn playbook/validation, cached Integration Catalog
# readiness, live git branch/dirty). Reads only cached/local data; never probes integrations
# itself (see docs/ARCHITECTURE.md and openspec/changes/add-statusline/).
cp "$HERE/scripts/groundwork_statusline.py" "$CLAUDE_DIR/groundwork/bin/"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork_statusline.py"

# Groundwork Copilot (`groundwork copilot explain`): read-only help with what happened in the terminal
# it is typed in. Dispatched to by the groundwork CLI; runs nothing, stores nothing, starts no daemon.
cp "$HERE/scripts/groundwork_copilot.py" "$CLAUDE_DIR/groundwork/bin/"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork_copilot.py"

# Central policy (deny / ask / allow): the file merge_settings.py renders into settings.json, and the command that
# checks drift and stages the managed-settings file (openspec/changes/gw-2-add-central-groundwork-policy-one/).
cp "$HERE/policy/groundwork-policy.json" "$CLAUDE_DIR/groundwork/policy.json"
cp "$HERE/scripts/groundwork_policy.py" "$CLAUDE_DIR/groundwork/bin/"
chmod +x "$CLAUDE_DIR/groundwork/bin/groundwork_policy.py"

# Installed version (top CHANGELOG entry) — shown in the session snapshot and stamped on telemetry.
grep -m1 -oE '^## [0-9]+\.[0-9]+\.[0-9]+' "$HERE/CHANGELOG.md" | sed 's/^## //' > "$CLAUDE_DIR/groundwork/VERSION"

# ---- 4. Workflows plugin and gateway ----------------------------------------
# The groundwork-workflows plugin comes from this clone's own marketplace (.claude-plugin/marketplace.json,
# relative plugin source). The gateway runs from an installed copy as a user-scope MCP server named
# groundwork-gateway, the name the plugin commands pre-approve (mcp__groundwork-gateway__*).
echo ""
echo "-- Installing groundwork-workflows plugin and groundwork-gateway MCP server --"
if ! claude plugin marketplace list --json 2>/dev/null | grep -qE '"name": *"groundwork"'; then
  claude plugin marketplace add "$HERE" --scope user
fi
if claude plugin list --json 2>/dev/null | grep -qE '"id": *"groundwork-workflows@groundwork"'; then
  echo "groundwork-workflows already installed — skipping (local marketplace: edits apply on the next session)."
else
  claude plugin install groundwork-workflows@groundwork --scope user
fi
rm -rf "$CLAUDE_DIR/groundwork/gateway"
cp -R "$HERE/gateway" "$CLAUDE_DIR/groundwork/gateway"
find "$CLAUDE_DIR/groundwork/gateway" -name __pycache__ -type d -prune -exec rm -rf {} +
claude mcp remove groundwork-gateway --scope user >/dev/null 2>&1 || true
# Started by absolute script path (not -m), so a gateway/ package in the project directory is never imported.
claude mcp add groundwork-gateway --scope user -e "PYTHONPATH=$CLAUDE_DIR/groundwork" \
  -e "GROUNDWORK_GATEWAY_AUDIT=$CLAUDE_DIR/groundwork/telemetry/gateway-audit.jsonl" \
  -- python3 "$CLAUDE_DIR/groundwork/gateway/server.py"

python3 "$HERE/scripts/merge_settings.py" "${MERGE_ARGS[@]+"${MERGE_ARGS[@]}"}" "$CLAUDE_DIR/settings.json"
# Stage (never install) the managed-settings file holding the policy deny list; installing it needs sudo, so the
# owner runs the printed command.
echo ""
python3 "$CLAUDE_DIR/groundwork/bin/groundwork_policy.py" managed || echo "Managed-settings staging failed; see 'groundwork policy doctor'."

echo ""
echo "== Groundwork installed. =="
echo ""
case ":${PATH}:" in
  *:"$GW_BIN_DIR":*)
    echo "The 'groundwork' command is ready: try 'groundwork --help'." ;;
  *)
    echo "The 'groundwork' command is installed but not yet on PATH in this shell."
    echo "Run:  source \"$CLAUDE_DIR/groundwork/env\""
    echo "...or open a new terminal — then 'groundwork --help' will work." ;;
esac
if [ "${#PATH_RC_TOUCHED[@]}" -gt 0 ]; then
  echo "Updated to load it automatically in new shells: ${PATH_RC_TOUCHED[*]}"
fi
echo ""
echo "Next steps:"
echo "  1. In any project you want spec-driven MATERIAL work in, run: openspec init --tools claude"
echo "  2. Read README.md and docs/ARCHITECTURE.md for how the harness behaves."
echo "  3. Optional sanity check: python3 $HERE/tests/test_hooks.py"
if [ ${#MERGE_ARGS[@]} -eq 0 ]; then
  echo "  4. Agent Teams stay off. To opt in later: ./install.sh --agent-teams (interactive sessions only)."
fi
