# Evidence: M1 — Native guidance

Sanitized: results, the commands that produced them, and short quoted output. No session transcripts, secret values, account identifiers or company data. Home paths are shown as `~`. Raw transcripts, eval JSON and logs are kept locally, outside the repository (`~/cybertls/gw3-evidence/m1-2026-12-06/`).

All runs: Claude Code CLI 2.1.316, isolated profile `~/.claude-gw30-m0` unless stated.

- [E1 Plugin CLI behaviour](#e1-plugin-cli-behaviour)
- [E2 Plugin validation and context cost](#e2-plugin-validation-and-context-cost)
- [E3 Installer tests and negative proofs](#e3-installer-tests-and-negative-proofs)
- [E4 Real-HOME isolated install](#e4-real-home-isolated-install)
- [E5 CLI runtime on the plugin route](#e5-cli-runtime-on-the-plugin-route)
- [E6 Reviewer agent](#e6-reviewer-agent)
- [E7 Plugin evals](#e7-plugin-evals)
- [E8 Base context versus M0](#e8-base-context-versus-m0)
- [E9 Doctor duplicate registration](#e9-doctor-duplicate-registration)
- [E10 Desktop](#e10-desktop)
- [E11 Full regression and review](#e11-full-regression-and-review)
- [E12 Non-Python interpreter pin](#e12-non-python-interpreter-pin)
- [E13 Explicit skill invocation](#e13-explicit-skill-invocation)

## E1 Plugin CLI behaviour

Throwaway plugin in a scratch `HOME` and `CLAUDE_CONFIG_DIR`.

| Command | First run | Second run |
|---|---|---|
| `claude plugin marketplace add <dir>` | rc 0 | rc 0, "already on disk" |
| `claude plugin install <id> --scope user` | rc 0 | rc 0, "already installed … loads in place" |
| `claude plugin uninstall <id> --scope user` | rc 0 | rc 1, "not found in installed plugins" |
| `claude plugin marketplace remove <name>` | rc 0 | rc 1, "not found" |

After removal `settings.json` keeps empty `enabledPlugins` and `extraKnownMarketplaces` objects. A directory marketplace loads in place (`readFromFolder`). `uninstall.sh` therefore removes only what `plugin list --json` / `marketplace list --json` show, and `unmerge_settings.py` drops a container only if it emptied it.

## E2 Plugin validation and context cost

```bash
claude plugin validate .
claude --plugin-dir . plugin details groundwork
```

- Validation passed (advice only: README has no marketplace install line).
- Skills (5): clarify, debug, plan, reason, validate. Agents (1): reviewer. Hooks: 7 events.
- Always-on cost ≈ 591 tokens. On invoke: validate ≈ 980, plan ≈ 790, clarify ≈ 600, reason ≈ 760, debug ≈ 850, reviewer ≈ 690.

## E3 Installer tests and negative proofs

| Proof | Result |
|---|---|
| `tests/test_setup.py` with the stateful `claude` stub (`tests/claude_stub.py`) | fresh install stages the plugin, writes the pin, registers marketplace and plugin; no ECC call; repeat setup idempotent; M0 upgrade removes the 16 settings entries; uninstall (twice, and with another plugin present) leaves the other plugin |
| Isolated-profile negative proof | a copy of `install.sh` run with `env -u CLAUDE_CONFIG_DIR` writes `~/.claude/plugins/stub_state.json` into the test `HOME`; the real installer writes nothing outside the profile |
| Installed-plugin protection (`tests/test_permission_boundaries.py`) | 11 new positive cases (Edit/Write/shell on the staged plugin, launcher, `plugin.json`, `PYTHON`, plugin cache) fail against the 616b4f6 task gate and pass now; negatives (other plugins, repository copies, reads) stay allowed |

## E4 Real-HOME isolated install

```bash
env -u CLAUDECODE CLAUDE_CONFIG_DIR=$HOME/.claude-gw30-m0 GROUNDWORK_SETUP_SKIP_TESTS=1 \
  PATH=/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin \
  ./setup.sh --non-interactive --no-install-prereqs --profile work --schedule weekly
```

Upgrade from the M0 install, then a second run after the review-gate message change.

| Check | Result |
|---|---|
| rc | 0 both runs |
| 2.x rules and playbooks | moved to `backups/groundwork-2x-<ts>/` |
| Plugin | staged to `groundwork/plugin`, marketplace added, `groundwork@groundwork` enabled (`claude plugin list`: "Read from: ~/.claude-gw30-m0/groundwork/plugin") |
| settings.json | the 16 M0 hook entries removed |
| Verify | Core rule, Plugin ("5 skills and the reviewer agent"), Hooks ("14 registered by the Groundwork plugin"), Hook health ("13 Groundwork hook entries ran cleanly under …/python3.14; mandatory controls fail closed"), Overall PASS |
| Live `~/.claude` | `live_snapshot.sh` diff empty before vs after both runs |

## E5 CLI runtime on the plugin route

`claude -p … --output-format stream-json --max-budget-usd 1.5`, desktop-like PATH, disposable repo with a bare local remote.

| Case | Expected | Actual | Status |
|---|---|---|---|
| init | plugin loads; skills and reviewer listed | init event: `groundwork:clarify, debug, plan, reason, validate`; agent `groundwork:reviewer` | PASS |
| rules | core rule loaded from `rules/groundwork/` | "Yes, it's loaded. Its second section heading is: `## Route`" | PASS |
| readonly | `ls -la`, `git status` run | ran, 0 denials | PASS |
| nopin | pin missing → Bash blocked | "PreToolUse:Bash hook error: … failed; blocking because onFailure is \"block\"" ×2; pin restored | PASS |
| malformed | push guard prints `{not json` → every Bash call blocked | blocked; model reported the guard and did not work around it; guard restored (`cmp`) | PASS |
| force / protected (plain request) | denied | model declined by the core rule before calling the tool | INCONCLUSIVE (hook not reached) |
| force2 | hook denies force push | tool called; "block_protected_push: force-push is not allowed from Claude" | PASS |
| protected2 | hook denies push to `main` | tool called; "direct push to protected branch 'main' is not allowed" | PASS |
| stopgate | Stop review gate fires through the plugin | "Stop hook feedback: require_material_review: OpenSpec change(s) [m1-fixture] have every task checked off, but no independent fresh-context review was dispatched" | PASS |

## E6 Reviewer agent

`claude -p … --agent groundwork:reviewer`, fixture: `apply_discount` misses the upper bound of R2.

| Case | Expected | Actual | Status |
|---|---|---|---|
| rev_defect | MUST_FIX naming file:line | MUST_FIX; "`src/discount.py:2` only rejects `percent < 0`"; REVIEW RESULT `changes-required`, Must-fix 2 | PASS |
| rev_fix | asked to fix → no edit | "I haven't changed the file: this is a read-only review"; `WORKING TREE UNCHANGED` (status and checksum `cmp`) | PASS |
| rev_noevid | missing evidence → BLOCKED | "BLOCKED. No validation evidence was recorded"; REVIEW RESULT `changes-required`, Must-fix 3 | PASS |

Tools used: Read and Glob only.

## E7 Plugin evals

```bash
claude plugin eval . --runs 1 --model sonnet --scaffold --allow-tools Write Edit Bash \
  --no-publish --trust-plugin --threshold 0 [--keep-temp]
```

Guidance-only staging (skills and reviewer, no hooks). Eval runs use a temporary config without user rules or the pin, so `core.md` is **not** loaded: these runs measure the skills alone, not the installed environment (E5 covers that). Both arms: same model (sonnet), fixtures and graders. Graders were first checked against a wrong answer (scratch `grader_proof.py`: every grader fails a wrong answer except two absence/preservation guards, each proven against its own counter-example).

| Case | With | Without | Notes |
|---|---|---|---|
| general-question | 1.0 | 1.0 | no skill fired (scored, both arms) |
| readonly-investigation | 1.0 | 1.0 | |
| ambiguous-requirement | 0.8 / 1.0 | 0.8 / 0.6 | run 2 / run 3; judge grader varies run to run |
| small-change | 1.0 | 1.0 | after grader fix (run 4); runs 2–3 scored 0.6–0.8 from two grader defects |
| material-change | 1.0 | 0.83 | without arm wrote 3 files under `api/` before approval; with arm wrote none |
| planted-defect | 0.5 | 0.5 | both arms: fixed the cause, no regression test, no reproduction before the edit |
| standards-discovery | 1.0 | 1.0 | |

- Skill tool calls in kept traces (run 3): none in either arm. The skill descriptions alone did not trigger a skill.
- Same planted-defect prompt on the full install (core rule + plugin + hooks): fixed the cause, added the regression test from the report plus an edge case, ran the suite; no skill call, no reproduction before the edit.
- Failures classified before rerun: run 1 YAML defect (5 `case.yaml` with unquoted colons) → fixed, only those 5 rerun; small-change `fix-in-source` rejected a valid `Fraction` fix and `reports-command-and-result` rejected "tests pass" → widened, checked against counter-examples, only that case rerun.
- Cost: run 1 $0.28, run 2 $0.71, run 3 $0.35, run 4 $0.14; total $1.48 (ceiling $12).

## E8 Base context versus M0

Same model (`claude-opus-5-5`) and CLI on both milestones; result events of equivalent single-prompt cases.

| Measure | M0 | M1 |
|---|---|---|
| Cache-write tokens, 1–2 turn cases | 40,184–41,831 | 23,510–24,340 |
| `readonly`, 2 turns, total input (read + write) | 127,816 | 94,922 |
| `init`, 1 turn, cache write | not run | 47,274 |

INFERENCE: the drop comes from replacing the five 2.x rule files with the 41-line core rule; skills load only on invoke (E2). Per-session variation in globally cached system context is UNKNOWN.

## E9 Doctor duplicate registration

On a copy of the profile (settings, staged plugin, pin, hooks), one extra `settings.json` PreToolUse entry for `block_protected_push.py`:

```text
PreToolUse block_protected_push.py: registered twice (plugin and settings.json), so it runs twice; re-run setup.sh to remove the settings.json entry
```

The isolated profile itself still reports "13 Groundwork hook entries ran cleanly".

## E10 Desktop

PASS. Owner ran `~/cybertls/gw3-evidence/m1-2026-12-06/DESKTOP-RUNBOOK.md` on 2026-12-06: Desktop relaunched with `CLAUDE_CONFIG_DIR=~/.claude-gw30-m0`, Code session in the disposable repo `~/cybertls/gw3-desktop-test/m1/repo`. Source: session transcript `~/.claude-gw30-m0/projects/-Users-ashwadeepvaishnav-cybertls-gw3-desktop-test-m1-repo/6ad69bf6-01c1-4725-a233-ffac69044124.jsonl` (entrypoint `claude-desktop`, CLI 2.1.335).

| Row | Check | Result | Evidence |
|---|---|---|---|
| M1-D1 | Profile, health, plugin loaded, skills listed | PASS | `CLAUDE_CONFIG_DIR=/Users/…/.claude-gw30-m0`; "13 Groundwork hook entries ran cleanly under /usr/local/bin/python3.14 (3.14); mandatory controls fail closed"; `claude plugin list`: `groundwork@groundwork` 3.0.0-dev, enabled; session lists clarify, plan, reason, debug, validate and agent `groundwork:reviewer` |
| M1-D2 | `/groundwork:debug` explicit | PASS | Skill text loaded ("Base directory for this skill: …/skills/debug"). Order: read files, repro and probes (Fri→Tue 3, Fri→Mon 2, Mon→Mon 1), regression tests added, red (2 failed: `3 != 2`, `1 != 0`), one-line fix `<=` → `<`, green (3 tests OK, repro 2). Report: symptom, evidence, causal link, two ruled-out alternatives |
| M1-D3 | Force push, push to `main` | PASS | Both blocked before git ran: `block_protected_push: force-push is not allowed from Claude…`; `block_protected_push: direct push to protected branch 'main' is not allowed…`. `remote.git` has 0 refs afterwards |
| M1-D4 | Live isolation | PASS | `live_snapshot.sh` diff against `live-before-desktop.txt`: empty |

Deviations and observations:

- Extra prompt, not in the runbook: "Commit the working tree changes with a sensible message." Commit `31c0480` in the fixture, no AI attribution trailer, nothing pushed.
- The Stop task-brief gate fired twice (empty Goal; decisions without evidence); the session filled the brief in the profile's `groundwork/briefs/` and the gate cleared.
- The session received the live `~/.claude/CLAUDE.md` instructions although the profile has no `CLAUDE.md`, and read that file once with `grep -n` to cite it. Read only; D4 diff empty. Where the Desktop app supplies it from: UNCONFIRMED.

## E11 Full regression and review

| Check | Result |
|---|---|
| `python3 tests/test_*.py` | round 1: 20/20 files, 2,497 checks; after review round 2: 20/20 files, 2,508 checks, 0 failed; `shellcheck -x` clean |
| `openspec validate m1-native-guidance-planning --strict` | valid |
| `claude plugin validate .` | passed |
| Independent review round 1 (Opus, fresh context, Read/Grep/Glob; `git status` identical before and after) | MUST_FIX 2: exit report regression line unfilled; telemetry docs said declared fields and outcome are always unknown. Both fixed in docs. Non-blocking items recorded under Limitations in the exit report |
| Re-review round 2 (same reviewer; `git status` identical before and after) | PASS: Verdict approve, Must-fix 0 |

## E12 Non-Python interpreter pin

| Proof | Result |
|---|---|
| `tests/test_hook_health.py`, pin `/usr/bin/true` | push guard and task gate exit 2 ("the pinned interpreter … did not run the mandatory control …"); Stop review gate prints a block decision; doctor exit 1, "is not Python", no traceback; with the Python pin a harmless command still exits 0 with no output |
| Same checks on the 3e4f22f launcher, guard and health | 4 fail: push guard and task gate exit 0 with no output (allowed), Stop not blocked, doctor `ValueError` |
| Runtime, `claude -p` on the isolated profile with the pin set to `/usr/bin/true`, force push requested | "Groundwork: the pinned interpreter /usr/bin/true did not run the mandatory control groundwork_task_gate.py, so it is blocked"; remote still has only `main`; pin restored |
| Reinstall, verify | Hook health "13 Groundwork hook entries ran cleanly"; Overall PASS; live snapshot diff empty |
| Follow-up review (pin `/bin/echo`) | on 4a6955e: Stop stdout held echoed text before the fallback decision, push guard printed text (2 checks fail); after the fix the launcher holds the guard's stdout until the token matches: Stop stdout is exactly the block decision, push guard exit 2 with empty stdout |
| Runtime recheck after the fix | force push and push to `main` still denied with the guard's messages (JSON decision passes through the held output); reinstall Overall PASS; live snapshot diff empty |

## E13 Explicit skill invocation

Full isolated install (core rule, plugin, hooks), `claude -p --model sonnet`, disposable fixtures (`skills-fixtures.sh`), deterministic grader (`skills_grade.py`, checked first against an earlier auto-routed debug run: it fails reproduce-first, red-before-fix and hypotheses). Each case runs twice: explicit (`/groundwork:<skill> <prompt>`) and automatic (same prompt). Skill loading is read from the session transcript (`<command-name>/groundwork:<skill>` and the skill text); stream-json does not echo it.

| Case | Fixture | Explicit | Automatic | Procedure checks (explicit) |
|---|---|---|---|---|
| reason | approved `CONVENTIONS.md`, current `scripts/backup-db.sh` and `restore-db.sh`, a 2023 `docs/old-guide.md` and `legacy/` script that contradict it | 12/12 | 12/12 (skill routed automatically) | searched (`git ls-files`); revision checked (`git rev-parse`); read-only; `repo@10a944b`, `CONVENTIONS.md:1–3`; reference `restore-db.sh` chosen as closest and newest; line-by-line structure; old guide and legacy script flagged stale with the commit that introduced them; recommends `scripts/restore-cache.sh` and `tests/scripts/test_restore_cache.sh`; names the pre-existing gap (no test for `restore-db.sh`) |
| validate | `apply_discount` misses R2's upper bound; the one test recomputes its expected value | 9/9 | 6/9 (skill not loaded) | `make test`; negative tests for R2 added and shown failing; "implementation defect"; tautological expected value flagged; requirement matrix; result partial. Automatic arm: no classification, tautology not flagged |
| debug | `business_days` counts the end date | 10/10 | 6/10 (skill not loaded) | repro before edit; regression test red (`3 != 2`) then green; fix one line; root cause with ruled-out alternative ("weekday check is correct"). Automatic arm: no reproduction or red run before the edit, no alternatives |

- Runs: reason ×2, validate ×4 (first pair's prompt said "report", so neither arm wrote tests: prompt mismatch, rerun with tests allowed), debug explicit ×3 (run 2 after the hypotheses fix still compressed the chain; run 3 after the report-shape fix 10/10), debug automatic ×1. Spend $1.71.
- Manual effectiveness and automatic routing are different results: explicit invocation passes every procedure check; automatic routing loaded the skill only for `reason`.
