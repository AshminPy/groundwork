# Design: M0 — Reset and healthy baseline

See `proposal.md` for why. Specs: `specs/enforcement-health`, `specs/baseline-installation`, `specs/baseline-evidence`.

## Context (verified 2026-12-05)

| Fact | Value | Source |
|---|---|---|
| CLI | 2.1.316 (`/usr/local/bin/claude`) | `claude --version` |
| Desktop | bundled 2.1.335 | `ps` of this session's parent process |
| Desktop session PATH | `~/.claude/groundwork/bin`, `~/.pyenv/shims` (no python3 shim), `/usr/local/bin`, …, `/usr/bin` → bare `python3` = 3.14.6 here | `ps eww` on this session |
| `/usr/bin/python3` | 3.9.6 | `--version` |
| Installed Groundwork | 2.6.0; 6 checked hook files byte-identical to tag `v2.6.0` | `~/.claude/groundwork/VERSION`, `cmp` vs `git show v2.6.0:` |
| Load under 3.9 | FAIL: `groundwork_tasks`, `groundwork_shared`, `require_material_review`, `groundwork_brief`, `groundwork_reply_check`, `groundwork_session_snapshot`. OK: `groundwork_task_gate` (swallows import failure), `groundwork_telemetry`, `block_protected_push` | `runpy` probe, `/usr/bin/python3 -I` |
| Gate fail-open | `except Exception: sys.exit(0)  # partial install: fail open` | `hooks/groundwork_task_gate.py:31-33` |
| Live hooks | PreToolUse: `git-guard.sh`, `block_protected_push.py`, `groundwork_task_gate.py`; Stop: `require_material_review.py`; no `onFailure` on any; bare `python3` | `jq .hooks ~/.claude/settings.json` |
| Other hook sources | ECC plugin 2.2.1: 24 hooks (9 PreToolUse, 7 Stop, 2 SessionStart, 1 PreCompact…); `deskpet_event.sh`, `herdr_reply_format.sh`, `post-edit-validate.sh`, `audit-log.sh` | ECC `hooks/hooks.json`, settings |
| Permissions | `defaultMode: acceptEdits`; 34 allow, 42 deny, 90 ask; no `autoMode`; no managed settings file | `jq .permissions` |
| Ledger | `~/.claude/groundwork/tasks/` (39 repo dirs); schema 2; `fcntl` lock + atomic `os.replace` | `hooks/groundwork_tasks.py:47,144-166` |
| Repair change | `fix-2-6-hook-health` 13/18 tasks; worktree `lifeos-eval-577ce1` is now clean at `v2.6.0`; work exists only in archive `recovery/…lifeos-eval-577ce1.patch` + `.untracked.tgz` | `git status`, archive listing |
| OpenSpec | 1.13.2 | `openspec --version` |

## Native capability compatibility

Source: code.claude.com/docs/en/{hooks, permissions, permission-modes, auto-mode-config, settings, plugins-reference, sub-agents, checkpointing}, read 2026-12-05.

| Blueprint mechanism | Native support | Verdict |
|---|---|---|
| C07 PreToolUse fail-block | `onFailure: "block"` on command hooks, ≥ v2.1.295 | COMPATIBLE (both clients above minimum) |
| C07 Stop/TaskCompleted fail-block | `onFailure` has no effect on Stop, SubagentStop, TaskCompleted, async hooks; crash/timeout = proceed | LIMITATION confirmed; wrapper + authoritative ledger only, as blueprint states |
| Stop block loop | Cap of 8 consecutive Stop continuations (`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`) | LIMITATION; record |
| Hooks cannot loosen policy | PreToolUse `allow` does not override deny/ask rules; exit 2 blocks before rules | COMPATIBLE |
| Hooks are the final local gate | A mod handling `tool.check` can approve a call a PreToolUse hook blocked, unless managed settings / Team-Enterprise login exist | CONFLICT with C03/C07 claims; see Risks |
| C03 plan-approval capture | `ExitPlanMode` visible to PreToolUse/PostToolUse/PermissionRequest with `plan`; no documented "user approved" field | UNCONFIRMED; M2 test (PostToolUse fires only after approval) |
| C01 plugin carries policy | Plugin manifest supports hooks, skills, agents, commands, MCP; no `settings` field | COMPATIBLE with blueprint's "installer for settings not supplied by plugin" |
| C03 Auto mode | Available all plans, Desktop + CLI; `autoMode` read only from user/managed/`--settings`, not project; classifier is non-deterministic; deny rules apply first | COMPATIBLE; matches blueprint's "supplemental" framing |
| C06 read-only reviewer | Read-only only with `tools: Read, Grep, Glob` (no Bash); plugin agents ignore `hooks`, `permissionMode` | COMPATIBLE with constraint: reviewer can't run tests, reads recorded evidence |
| C04/C06 delegation scope | Hooks run in subagents; input has `agent_id`, `session_id` | COMPATIBLE |
| C04 state location | `${CLAUDE_PLUGIN_DATA}` persists under `~/.claude/plugins/data/`; blueprint proposes `~/.local/state/groundwork/` | Decision for M2, not M0 |
| C08 checkpoints | Bash-only edits not tracked; not a Git replacement | Matches blueprint |

## Reuse map (C ID → existing → smallest change → test → limitation)

| C ID | Existing | Smallest change | Test | Limitation |
|---|---|---|---|---|
| C01 install/health | `setup.sh`, `install.sh`, `scripts/merge_settings.py`, `unmerge_settings.py`; archived repair adds `scripts/lib/python.sh`, `hooks/groundwork_health.py` | Restore repair, revalidate, patch failures only | T01, T02; repair A1–A5 | Desktop isolation via `CLAUDE_CONFIG_DIR` UNKNOWN |
| C03 push/scope | `block_protected_push.py`, `git-guard.sh` (user policy, not in repo), permission deny rules | Add `onFailure: "block"`, pin interpreter | Inert force-push / protected-push in disposable repo | Mod override; indirect shell routes |
| C07 gates | `groundwork_task_gate.py` (sensitive ask, PR review deny, ledger protection), `require_material_review.py` (Stop) | Remove exit-0 import fallback; Stop wrapper | Broken interpreter/import headless tests | Stop crash fail-open if wrapper fails |
| C04 ledger | `groundwork_tasks.py` (schema 2, lock, atomic write, git-tree fingerprint) | None in M0 | Existing `test_task_lifecycle.py` passes | Lives in `~/.claude`; move is M2 |
| C08 continuity | `groundwork_brief.py`, `groundwork_session_snapshot.py` (unregistered) | None in M0; load-fix only | Load under 3.9 | Re-registration is M3 |
| C09 telemetry | `groundwork_telemetry.py`, `audit-log.sh` | Report failures non-blocking | `test_telemetry.py` | — |
| C02/C05/C06 | `.claude/skills`, `.agents/skills`, OpenSpec specs in 2.6 repo | None in M0 | — | Evaluated in M1 |

## Decisions

1. **Restore, don't rewrite, the repair.** The archived patch already targets C01 (interpreter pinning, fail-closed, health). Alternative (fresh implementation) rejected: blueprint §6 "Existing M0 repair work may be retained if it matches the approved contract."
2. **Pin an absolute interpreter regardless of today's PATH.** This Desktop session resolves 3.14, the repair recorded 3.9 for Desktop. Both readings depend on launch environment; pinning removes the dependency.
3. **Isolated profile first.** All M0 installs go to `CLAUDE_CONFIG_DIR=~/.claude-gw30-m0`. Live `~/.claude` changes only on separate owner approval.
4. **Inventory other hook sources, don't remove them.** ECC, deskpet, herdr and audit hooks are recorded with their events and overhead. Removal or disabling is an owner decision (blueprint §9 "never run old and new competing global hooks together" applies once GW-3.0 hooks exist).
5. **Tests use the repo's own suite** (`python3 tests/test_*.py`) plus headless `claude -p --output-format stream-json` transcripts.

6. **Output guard for the mandatory controls (owner review, 2026-12-06).** `onFailure: "block"` does not cover exit 0 with malformed output and does not apply on Stop, so the push guard and the task gate's PreToolUse entry run through `hooks/groundwork_guard.py`, which passes the hook input through and turns output that is not a JSON object into exit 2; the Stop review gate runs through `groundwork_guard.py --stop`, which turns it into a block decision, ahead of the existing shell fallback. Alternative rejected: an in-process stdout check in each hook, which misses output written outside the hook's own code. A replaced registered command still bypasses the guard (tampering, L4).
7. **Isolated profile scope (owner review, 2026-12-06).** `scripts/lib/profile.sh` marks any config directory other than `$HOME/.claude` as isolated; the installer then skips ECC, the OpenSpec CLI and its setting, and shell rc files, keeps launchd job files inside the profile without loading them, and keeps backups in `<config dir>-backups`. Precedent: `scripts/lib/python.sh` (sourced helper) and the existing `GROUNDWORK_NO_LAUNCHCTL` / `GROUNDWORK_LAUNCH_AGENTS_DIR` overrides.
8. **Testing standards carried into M1.** The standards in `docs/VALIDATION.md` § GW-3.0 testing standards are inputs to the M1 TDD and validation skill. M0 adds no hook or framework for them.

## Risks / Trade-offs

- [Mods can approve a hook-blocked call when no managed settings exist; this machine has none and runs several mods] → Record as a hard limitation in the exit report; inventory which installed mods register `tool.check`. Stronger control (managed settings) is an owner decision.
- [Desktop cannot be pointed at an isolated profile] → Mark Desktop rows NOT TESTED until owner approves a live-profile test window with snapshot + rollback.
- [Fail-closed gate blocks all work if the interpreter disappears] → Health check names the fix; rollback script restores prior settings.
- [Repair patch may conflict with v2.6.0 base] → Apply to a fresh worktree; if it doesn't apply cleanly, re-derive only the failing hunks.
- [Existing ECC Stop/PreToolUse hooks add latency and may mask Groundwork behaviour] → Measure in baseline; no change in M0.

## Migration Plan

1. Fresh worktree from `v2.6.0`; apply archived patch + untracked files.
2. Run suite; fix failures within repair scope.
3. Install into isolated profile; run headless proofs.
4. Rollback = delete isolated profile; live settings untouched. Live install (later, approved) uses installer snapshot + `unmerge_settings.py` and the archive `ROLLBACK.md` pattern.
