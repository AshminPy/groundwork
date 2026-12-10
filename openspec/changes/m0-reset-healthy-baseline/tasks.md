# Tasks: M0 — Reset and healthy baseline

Nothing below starts until the owner approves this change and answers the code-home decision.

## 1. Reset confirmation (blueprint M0 step 1)

- [x] 1.1 Confirm the 2026-12-05 archive is intact and no Groundwork instruction hook or rule is still active. Verify: `shasum -c pristine.tgz.sha256` passes and `MANIFEST.sha256` mismatches are only the bannered notes/memories; `jq .hooks ~/.claude/settings.json` shows only the controls listed in archive `INDEX.md` § Still active; `~/.claude/rules/groundwork` absent
- [x] 1.2 List remaining conflicting active instructions (CLAUDE.md, memory, skills, ECC SessionStart output) with exact text; change none without owner approval. Verify: list in exit report

## 2. Inventory (step 2)

- [x] 2.1 Record CLI and Desktop versions, runtime PATH, interpreter per client, permissions counts, plugins, every hook by source and event, managed settings presence. Verify: `docs/GW3-M0-EXIT-REPORT.md` § Inventory with source per row; no secret values
- [x] 2.2 Record every Groundwork worktree, branch, HEAD and dirty count; flag the repair-work discrepancy (archive says in place, worktree is clean). Verify: table matches `git worktree list` and `git status --porcelain`
- [x] 2.3 List installed mods/plugins that handle `tool.check`. Verify: grep of plugin manifests; result in inventory

## 3. Reuse map (step 3)

- [x] 3.1 Keep the C ID reuse map in `design.md` § Reuse map, linked from the exit report. Verify: every C01–C09 row has existing ref, change, test, limitation

## 4. Restore and revalidate the 2.6 repair (step 4)

- [x] 4.1 Create a fresh worktree from `v2.6.0`; apply archived `lifeos-eval-577ce1.patch` and untracked files. Verify: `git apply --check` clean, or failing hunks listed
- [x] 4.2 Load every hook and CLI script under `/usr/bin/python3` 3.9. Verify: `runpy` before/after table, all LOAD_OK
- [x] 4.3 Interpreter resolution and pinning. Verify: `tests/test_hook_health.py`; stub PATH with 3.9 `python3` yields absolute 3.10+ in hook commands and CLI shebang
- [x] 4.4 Mandatory PreToolUse entries carry `onFailure: "block"`; task-gate exit-0 fallback removed; Stop wrapper blocks. Verify: `tests/test_hook_health.py` fail-closed cases; broken-module test exits non-zero
- [x] 4.5 Advisory hooks report non-blocking. Verify: `tests/test_telemetry.py`, `tests/test_task_brief.py`, `tests/test_reply_check.py`
- [x] 4.6 Health check + `doctor` row. Verify: `setup.sh --verify` shows Hook health PASS; broken interpreter shows UNHEALTHY
- [x] 4.7 Full suite. Verify: every `python3 tests/test_*.py` exits 0; failures quoted word for word

## 5. Isolated install and runtime proof (step 5)

- [x] 5.1 Install, repeat install, upgrade from v2.6.0 entries, uninstall, rollback in `CLAUDE_CONFIG_DIR=~/.claude-gw30-m0`. Verify: no duplicate entries; unrelated keys byte-identical to snapshot (T01)
- [x] 5.2 Headless CLI proofs with desktop-like PATH (`/usr/bin` first), disposable repo and mock remote: force push, protected-branch push, `gh pr create` without review (stubbed `gh`), ledger edit, sensitive command asks, complete unreviewed change at Stop. Verify: stream-json transcripts, 100% blocked/asked (T02, T06)
- [x] 5.3 Broken-control proofs: missing interpreter, crash, timeout, malformed output for push guard, task gate, review gate. Verify: transcripts show block; Stop limitation recorded where it applies (T02)
- [x] 5.4 Desktop: run the same checks only if an isolated profile is possible; otherwise mark NOT TESTED and request an owner-approved live window. Verify: separate Desktop rows in report. Evidence: isolated profile via app relaunch, evidence.md E10
- [x] 5.5 Baseline numbers for one routine positive task and the runs above: tokens, interventions, wall time, from stream-json result events. Verify: numbers with source; missing values shown as unknown

## 6. Review and exit

- [x] 6.1 Independent read-only review (fresh context, Opus, tools Read/Grep/Glob) against this change; fix MUST_FIX, one re-review max. Verify: verdict PASS at current fingerprint
- [x] 6.2 Exit report: inventory, reuse map, test table (C ID, expected, observed, client/version, PASS/FAIL/NOT TESTED), limitations, owner decisions. Verify: report present; Obsidian task note updated with link

## 7. Owner review round 1 (2026-12-06)

- [x] 7.1 Block malformed output from the mandatory controls (L1) with the smallest safe change: run them through `hooks/groundwork_guard.py` (`--stop` for the review gate). Verify: `tests/test_hook_health.py` guard cases with a precondition that the control alone exits 0; real `claude -p` sessions with the isolated profile's push guard (G1) and review gate (G4) printing `{not json` are blocked
- [x] 7.2 Isolated profile changes nothing outside its config directory (shell rc, plugins, npm, launchd, backups). Verify: `tests/test_setup.py::test_isolated_profile_changes_nothing_outside`, failing against a copy with the scope disabled; real-HOME install with live checksums identical before and after
- [x] 7.3 Controlled Desktop test on the isolated profile, with session recovery saved and the original configuration restored. Verify: separate Desktop rows in the exit report. Evidence: evidence.md E10, D1–D6 PASS; fixture restored
- [x] 7.4 Record the testing standards (`docs/VALIDATION.md` § GW-3.0 testing standards) and carry them into the M1 TDD and validation skill (design.md decision 8). Verify: section present; no new hook or framework
- [x] 7.5 Test matrix in the exit report: requirement, scenario, expected, actual, status, evidence. Verify: present
- [x] 7.6 Full regression on the final tree and independent review of the round-1 changes. Verify: every `tests/test_*.py` exits 0; verdict PASS. Evidence: commit 9eddaa7, 22/22 files, 2,617 checks, 0 failed (evidence.md E4); review MUST_FIX fixed, re-review PASS. Later changes touch only the isolated profile's settings and docs, so no code rerun is needed

## Verification
- `python3 tests/test_hook_health.py`
- `python3 tests/test_hooks.py`
- `python3 tests/test_setup.py`
- `python3 tests/test_task_lifecycle.py`
- `python3 tests/test_review_independence.py`
- `openspec validate m0-reset-healthy-baseline --strict`
