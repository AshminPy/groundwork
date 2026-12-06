# Proposal: M0 — Reset and healthy baseline

C IDs: C01 (primary), C03 and C07 (existing controls preserved, not extended), C04/C08/C09 (inventory and reuse map only).
Blueprint: `GW-3.0.md` v0.1, §4 C01, §6 M0, §7 T01/T02, §9.

## Why

GW-3.0 builds on Groundwork 2.6, but 2.6's mandatory controls are not proven healthy. Read-only checks on 2026-12-05 found that under `/usr/bin/python3` (3.9.6) three mandatory modules fail to import (`groundwork_tasks.py`, `groundwork_shared.py`, `require_material_review.py`), and the task gate catches that failure and exits 0 (`hooks/groundwork_task_gate.py:31-33`, "fail open"). Hook commands call bare `python3`, so the interpreter depends on the launching PATH. The repair work for this (`fix-2-6-hook-health`, 13/18 tasks) is no longer in its worktree and exists only as an archive patch. M1–M4 cannot be evaluated on an unproven base.

## What Changes

- Record a verified inventory: Claude Code CLI and Desktop versions, runtime PATH and interpreter, effective permissions, plugins, every registered hook (Groundwork and non-Groundwork), active rules, repo revisions and uncommitted work.
- Publish the compatibility/reuse map (C ID → existing file or native capability → smallest change → test → limitation) at `docs/m0-reuse-map.md` in the GW-3.0 code home.
- Restore the archived `fix-2-6-hook-health` work onto a branch from `v2.6.0`, then revalidate it against C01 and patch only what fails. Scope of that repair, unchanged from its own contract:
  - Hook and CLI scripts load under Python 3.9+.
  - Installer resolves one Python 3.10+ and writes its absolute path into hook commands and the CLI.
  - Mandatory PreToolUse controls use native `onFailure: "block"`; the Stop review gate uses a shell fallback that emits a block.
  - In-hook exit-0 fallbacks on mandatory paths become blocks; advisory hooks report failures without blocking.
  - A health check runs each registered hook the way Claude Code does, with inert input; it backs `doctor` and a SessionStart warning.
  - Install is idempotent, upgrade replaces old entry forms, uninstall removes every form, rollback restores the prior managed settings.
- Install the repaired baseline into an isolated profile (`CLAUDE_CONFIG_DIR`) and prove each control with real headless CLI sessions and inert negative cases. Record Desktop results separately; label any Desktop control that cannot be exercised as UNSUPPORTED or NOT TESTED.
- Record remaining limitations explicitly (Stop/TaskCompleted fail-open on crash, local hooks not tamper-proof, etc.).
- **BREAKING (behaviour, isolated profile only until owner approves live install)**: a mandatory control that cannot run blocks the actions it guards.

## Non-goals

- Anything from M1–M4: plugin packaging, new skills, plan-approval capture, state move to `~/.local/state/groundwork/`, transition validator, reviewer wiring, Obsidian read-back, new telemetry.
- Rewriting working code or changing languages.
- Removing any existing security ask or deny rule.
- Installing into the live `~/.claude`, committing, pushing, tagging or releasing without a separate owner go-ahead.
- Deleting worktrees, branches, archives or user settings.

## Capabilities

### New Capabilities
- `enforcement-health`: mandatory controls fail closed when they cannot run; advisory failures are visible; health is reported by `doctor` and at SessionStart. (Delta reused from the archived repair change.)
- `baseline-evidence`: M0 exit report with inventory, reuse map, per-client test results and explicit limitations.

### Modified Capabilities
- `harness-installation`: interpreter resolution and pinning; hook commands name the active config directory; upgrade and uninstall handle v2.6.0 entry forms. Idempotent merge and exact uninstall stay as already specified.
- `usage-telemetry`: "Fail-open, never blocking" keeps never-blocking but reports failures.

The archived `fix-2-6-hook-health` change is superseded by this change; its spec deltas are carried here unchanged and its source stays in the 2026-12-05 archive.

## Impact

- Code: Groundwork 2.6 `hooks/*.py`, `scripts/merge_settings.py`, `scripts/unmerge_settings.py`, `install.sh`, `setup.sh`, new `hooks/groundwork_health.py`, `scripts/lib/python.sh`, tests. All from the archived repair patch, revalidated.
- Runtime: isolated profile `~/.claude-gw30-m0` only. Live `~/.claude` unchanged until owner approval.
- Dependencies: Claude Code ≥ the version that supports `onFailure` (to be confirmed from official docs); Python 3.10+ for helpers (3.14.6 present at `/usr/local/bin/python3`).
