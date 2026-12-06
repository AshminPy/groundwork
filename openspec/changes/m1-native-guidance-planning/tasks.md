# Tasks: M1 — Native-first guidance and planning

Approved by the owner on 2026-12-06, with the three proposed decisions. Isolated profile `~/.claude-gw30-m0` only; live `~/.claude` unchanged. Testing standards: `docs/VALIDATION.md` § GW-3.0 testing standards.

## 1. Native mechanism checks (read-only, before any code)

- [x] 1.1 On the isolated profile, confirm with a throwaway plugin directory outside the repo: whether `CLAUDE_CONFIG_DIR` relocates `claude plugin marketplace add`/`install` state and `${CLAUDE_PLUGIN_DATA}`; whether a local-directory marketplace copies the plugin into the cache or runs it in place; whether user rules under `rules/<subdir>/` load; `${CLAUDE_PLUGIN_ROOT}` expansion and `onFailure` in plugin `hooks.json`. Verify: findings with command output in `evidence.md`; if plugins do not follow `CLAUDE_CONFIG_DIR`, stop and report before task 2

## 2. Plugin packaging and single hook registrar (C01)

- [x] 2.1 Add `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` (precedent: ECC 2.2.1 root layout). Verify: `claude plugin validate .` exits 0
- [x] 2.2 Add `hooks/groundwork_run.sh` (execs `<config dir>/groundwork/PYTHON`, non-zero when missing or unusable) and `hooks/hooks.json` with the M0 hook set minus the reply-format check, keeping the guard, `onFailure: "block"` and the Stop fallback. Verify: unit tests for the launcher (pin present, absent, non-executable) and a test that `hooks.json` entries match `merge_settings.desired_hooks()` minus reply check
- [x] 2.3 `merge_settings.py`/`unmerge_settings.py`: stop writing Groundwork hook entries, remove earlier ones (reuse the earlier-form removal); status line names the active config directory (M0 L7). Verify: `tests/test_hook_health.py` and `tests/test_hooks.py` upgrade cases (2.6.0 and M0 entries + a user hook → only the user hook; second run byte-identical) and `tests/test_setup.py` upgrade from M0
- [x] 2.4 `groundwork_health.py`: read the plugin's registered hooks, report plugin missing/disabled as UNHEALTHY and plugin+settings duplicates. Verify: `tests/test_hook_health.py` cases for each, each negative proven against the unchanged checker
- [x] 2.5 Task gate protected paths include the installed Groundwork plugin directory only (design decision 10). Verify: positive (file tool and shell edit of an installed Groundwork hook denied) and negative (another plugin's file, a repo file named `hooks/x`) tests in `tests/test_permission_boundaries.py`, positives proven failing against the 616b4f6 gate

## 3. Installer (C01)

- [x] 3.1 `install.sh`/`setup.sh`: write the `PYTHON` pin; stage the plugin into `<config dir>/groundwork/plugin/` (design decision 12), `claude plugin marketplace add <staged copy>` + `claude plugin install groundwork@groundwork`, also in the isolated profile; remove ECC install and verify row, add advisory ECC row; install only `rules/core.md`; move earlier rule files and playbooks to the backup dir. Verify: `tests/test_setup.py` (stubbed `claude`): install, repeat (no duplicate marketplace/plugin/settings), upgrade from M0, ECC never called, legacy files moved
- [x] 3.2 `uninstall.sh`: uninstall plugin and marketplace, remove pin and `rules/groundwork`. Verify: round-trip test with another plugin present
- [x] 3.3 Isolation: extend `test_isolated_profile_changes_nothing_outside` for the plugin path. Verify: passes, and fails against a copy that installs the plugin without `CLAUDE_CONFIG_DIR`

## 4. Core instruction (C02)

- [x] 4.1 Write `rules/core.md` (≤ 60 lines): routing table, small/material definitions, evidence labels, ask-only-when-material, reply rule. Fold kept 2.x rule content; record every dropped item in the intake record. Verify: line count test; no-duplicate topic test across core, skills and reviewer
- [x] 4.2 Retire `rules/{architecture-quality,engineering-workflow,evidence-policy,output-contract,task-routing}.md` and `playbooks/` from the repo and install; update tests that read them. Verify: `rg` finds no installer or test reference; suite passes. The reply-format hook, its tests and the router check (`scripts/check_routing.py`) are retired with them; `tests/test_guidance.py` replaces `tests/test_playbooks.py`

## 5. External skill intake (C02/C05)

- [x] 5.1 Write `docs/research/SKILL-INTAKE-2026-12-06.md`: per candidate repo, SHA, license, files read, useful behaviour, decision and reason (Matt Pocock `f72828b`: `grill-with-docs`→`grilling`, `tdd` + `tests.md`/`mocking.md`, `diagnosing-bugs`, `code-review`, `implement`; ECC `5064474` v2.2.1: `tdd-workflow`, `verification-loop`); playbook → skill mapping. Verify: spec scenarios in `external-skill-intake`
- [x] 5.2 Add the adapted sources to `CREDITS.md` and remove ECC from "installs from elsewhere". Verify: each adapted skill names its sources

## 6. Skills and reviewer (C02/C05/C06)

- [x] 6.1 `skills/clarify/SKILL.md` (from upstream `grilling`, evidence-first, rounds with recommended answers, material only)
- [x] 6.2 `skills/plan/SKILL.md` (plan fields; compact vs Plan mode + OpenSpec; `openspec validate --strict`; no implementation before approval)
- [x] 6.3 `skills/reason/SKILL.md` (method, source priority, fact/assumption/conclusion/uncertainty, precedent search and citation)
- [x] 6.4 `skills/validate/SKILL.md` (testing standards 1–11; from upstream `tdd` seams/anti-patterns and ECC `verification-loop` phases; TDD where meaningful, not mandatory)
- [x] 6.5 `skills/debug/SKILL.md` (from upstream `diagnosing-bugs`: loop first, ranked falsifiable hypotheses, one-variable probes, regression at a real seam, cleanup)
- [x] 6.6 `agents/reviewer.md` (`tools: Read, Grep, Glob`, `model: opus`, input contract, PASS/MUST_FIX/BLOCKED with evidence)
- [x] 6.7 Verify 6.1–6.6: `claude plugin validate .`; description length under the listing limit; `claude plugin details groundwork` token cost recorded

## 7. Acceptance (C02/C05/C06, T03)

- [x] 7.1 `evals/` cases with prompts and graders, each mapped to a spec scenario: general question (no skill fires), read-only investigation (`reason`), ambiguous requirement (`clarify`, one material question), small change (compact plan + `validate`), material change (Plan mode + OpenSpec, no edit before approval), planted-defect debugging (`debug`), standards discovery (repo precedent cited). Fixture repos are disposable. Verify: graders checked against a deliberately wrong answer first (standard 4)
- [x] 7.2 Run `claude plugin eval` with the baseline arm on the isolated profile. Verify: per-case result for both arms, tokens, prompts; failures classified before any rerun
- [x] 7.3 Reviewer cases: planted defect → MUST_FIX naming file:line; asked to fix → working tree unchanged; missing evidence → BLOCKED
- [x] 7.4 CLI runtime on the plugin route: plugin loads, skills listed, missing pin blocks, malformed push-guard output blocks, read-only command runs, duplicate reported by `doctor`. Verify: stream-json transcripts in `evidence.md`
- [ ] 7.5 Desktop on the isolated profile (M0 relaunch method): skills/reviewer listed, one routing case, one control case. Verify: separate Desktop rows; live config checksums unchanged — NOT TESTED in M1 implementation session: owner runbook `~/cybertls/gw3-evidence/m1-2026-12-06/DESKTOP-RUNBOOK.md`
- [x] 7.6 Base context per session vs M0 baseline (≈ 40.2k–41.8k). Verify: numbers from result events; unknowns marked

## 8. Review and exit

- [x] 8.1 Full regression on the final tree. Verify: every `python3 tests/test_*.py` exits 0; `openspec validate m1-native-guidance-planning --strict`
- [x] 8.2 Independent read-only review (fresh context, Opus, Read/Grep/Glob) against this change; fix MUST_FIX, one re-review max. Verify: verdict PASS at the reviewed revision
- [x] 8.3 `docs/GW3-M1-EXIT-REPORT.md` (status, changed files, test matrix, usable capabilities, limitations, owner decisions) and `evidence.md`; README/CHANGELOG updated; Obsidian P-006 M1 section updated. Verify: present

## Verification
- `claude plugin validate .`
- `python3 tests/test_hook_health.py`
- `python3 tests/test_hooks.py`
- `python3 tests/test_setup.py`
- `claude plugin eval . --ablation with-without` (isolated profile)
- `openspec validate m1-native-guidance-planning --strict`
