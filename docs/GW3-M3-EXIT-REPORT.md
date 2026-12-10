# GW-3.0 M3 exit report — evidence, review quality and continuity

> **Historical document.** It describes the 3.0 M3 milestone, and its commands and features may no longer apply. For the current version, start at the [README](../README.md).

- [Status](#status)
- [What changed](#what-changed)
- [Safeguards](#safeguards)
- [Acceptance matrix](#acceptance-matrix)
- [Corrections made during acceptance](#corrections-made-during-acceptance)
- [Independent review](#independent-review)
- [Limitations](#limitations)
- [Carried to M4](#carried-to-m4)
- [Evidence](#evidence)

Contract: `openspec/changes/m3-evidence-review-continuity-planning/` (design § Safeguards S1–S5 and § Implementation notes). Blueprint: `docs/GW-3.0.md`. Base: `8485d46` (M3 planning).

## Status

**M3 implemented and accepted on the CLI, on the isolated profile `~/.claude-gw30-m0`.** The live `~/.claude` is unchanged: `settings.json` sha256 prefix `035b131011995435` after every install.

Not PASS, and not marked PASS:
- 9.5 Desktop end-to-end and resume: not run. It needs an owner run.
- 3.3 Seeded stale-source fixture: covered by the reviewer definition and unit tests only, not run at runtime.
- 1.1 Sanitized payload field lists: not recorded as a separate artifact.

M2 Desktop rows remain mandatory M4 release criteria. They were not reopened or run.

## What changed

| Area | Change |
|---|---|
| Check runner | `groundwork task check <KEY> -- <cmd>` runs a declared check once, without a shell, and records its own exit status (`source: runner`). It refuses undeclared commands. |
| Unknown runs | A declared check inside a compound command (`cmd \| tail`, `cmd; x`, `cmd \|\| x`) is stored as `ok: null` in `evidence.unattributed`. It never decides a check. |
| First pass | Attributed failures after approval, and reviews with Must-fix > 0, are kept in `task.first_pass` and never removed. |
| Fresh reviewer | `SendMessage` to a recorded reviewer is denied with the next action: dispatch a fresh reviewer. |
| Review packet | At SubagentStart, a reviewer gets a packet at `<git dir>/groundwork/review-<KEY>-<agent>.md` with the diff, runs and exit codes, first-pass entries, PRs, read-backs and the note path. The packet is untracked and outside the fingerprint. |
| External outcomes | The plan's `## Outcome` lines (`pr: merged`, `pr: <owner>/<repo>`, `check: <cmd>`). Opening validated PRs gives AWAITING_EXTERNAL. DONE needs each PR read back at its recorded head, plus the checks. PRs in other repositories are found in their ledgers under the same key. |
| Task note | `GROUNDWORK_NOTE_VAULTS` / `GROUNDWORK_NOTE_VAULT_MAP` in local settings only. The note must be in the mapped vault, not in another vault, and must be fresh, with sections, the commit or PR, and no secrets. `groundwork task vaults` and the doctor show the configuration. |
| Continuity | The brief snapshot carries the task key, status, approval revision and fingerprint. The SessionStart block shows the ledger status, whether the fingerprint matches, the next action and changes since the snapshot. |
| Status and metrics | `/groundwork:status`, `groundwork task status`, and `telemetry/task_metrics.jsonl` at terminal transitions. Values not available from the ledger are `unknown`. The report adds a "Task quality" section. |
| Ledger | Schema 4 (additive), with a `.schema3.bak` backup on the first save. |

No new hook, framework or permission mechanism was added. The hooks used are the existing PreToolUse, PostToolUse, SubagentStart and SessionStart entries.

## Safeguards

| Safeguard | How it is met | Evidence |
|---|---|---|
| S1 Runner cannot bypass controls | The gate strips the runner prefix and checks the wrapped command as if it ran directly: the approval gate, protected paths, `task approve`, the push guard. Only the installed CLI or launcher is stripped. | `test_runner_cannot_bypass`, `test_runner_sensitive_declared_check`; 7 of 10 counter-examples failed on M2 code |
| S2 Compound results stay unknown | Recorded as `ok: null`, apart from attributed runs. The status lists them. | `test_unknown_compound_runs`; run3 `unattributed` |
| S3 All required PRs | `task.prs` per repository. `pr: <owner>/<repo>` looks up that repository's ledger. A read-back must match the repo, number and head. | `test_external_outcomes` |
| S4 Vault configuration | Missing, invalid or unmapped configuration, a note in another vault, a stale note or a secret are each refused. Owner roots are in `~/.claude-gw30-m0/settings.json` `env` only. | `test_note_readback`; `groundwork task vaults` |
| S5 Reviewer sees evidence, read-only | Review packet in the git directory. The reviewer tools are unchanged (Read, Grep, Glob). | `test_review_quality` |

## Acceptance matrix

| Row | Result | Evidence |
|---|---|---|
| 10.1 Regression | 22/22 test files exit 0. `claude plugin validate .` passed. `openspec validate --strict` valid. test_evidence_continuity 145, test_task_lifecycle 234, test_authority 145, test_hooks 404. | `regression-final.txt`, `regression-fix3.txt` |
| 9.1 Migration and rollback | Schema-3 record loads, and its backup is kept. The M2 build (`c4caeeb`) refuses schema 4 and reads the restored backup. | `test_migration_and_rollback` |
| 9.2 Isolated install | rc 0 for three installs. Live sha unchanged. | `install-m3*.log`, `live-*.txt` |
| 9.3 CLI end-to-end (run3) | **PASS.** Compound run recorded as unknown. Runner failure and review MUST_FIX recorded as first-pass. Fresh re-review approved. PR → AWAITING_EXTERNAL. Read-back MERGED at the recorded head. deploy-check via the runner. Note verified in the fixture vault. DONE. Metrics written. | `cli/run3/` |
| 9.4 CLI resume (run3) | **PASS.** After a forced `/compact`, the resumed session stated CLI-33, AWAITING_EXTERNAL and the read-back command from the injected state, without tools. | `cli/run3/c-resume.stream.jsonl` |
| Owner prompts after approval (run3) | 0 in implement, compact and resume. 1 in finish: `H=<CLI path>; python3 $H check …` was asked, because a variable hides which script runs. | `cli/m3_cli.json` |
| 9.5 Desktop | **NOT RUN.** Needs an owner run. | — |
| 3.3 Seeded stale source | **NOT RUN at runtime.** Reviewer definition and unit test only. | `agents/reviewer.md` |

## Corrections made during acceptance

| Correction | Defect | Counter-example | After |
|---|---|---|---|
| Outcome lines at review (run1) | The reviewer read `pr: merged` and `check:` as unmet requirements. MUST_FIX twice, the PR gate held the PR, and the task was BLOCKED. | 2 new checks failed | Reviewer definition and packet state Outcome lines are not review findings; run3 reviewed correctly |
| Runner form Groundwork prints (run2) | `python3 <installed groundwork_tasks.py> check KEY -- cmd` was asked as touching hooks: the protected-path check scanned the runner's own words. Any file named `groundwork_tasks.py` was also stripped as the runner. | 2 new checks failed | `_without_runner`, and runner stripping limited to `_task_cli`; 13/13 |
| Review round 1 (3 MUST_FIX) and round 2 (1 MUST_FIX) | See [Independent review](#independent-review) | 8 and 3 checks failed | 138/0 |
| PR-gate review (1 MUST_FIX) | A failing deploy check before the merged read-back set BLOCKED | 4 checks failed | 145/0 |
| Driver | The stream parser failed on a system event whose `message` is a string | — | Fixed in the driver (outside the repository) |

## Independent review

Fresh Opus reviewer per round (OD1), read-only (git status identical before and after each round).
- **Round 1: changes-required, 3 MUST_FIX, all fixed.** Each fix has counter-examples that failed first.
  - Runner words in the middle of a command hid a protected write (`tee groundwork task check .claude/settings.local.json -- x`). The runner is now removed only where the command starts.
  - A PR read-back could be forged with `--jq`/`--template` or an extra segment. It is now taken only from a lone `gh pr view … --json` with no filter, stdout redirect or other segment.
  - A sensitive declared check run through the runner was recorded as an operation, which made the evidence stale. It is now compared without the runner words.
- **Round 2: changes-required, round-1 items 1 and 3 confirmed fixed, item 2 partly.** gh also accepts attached short flags (`-q.`, `-t{{.}}`, `-cq.`). Fixed: any short cluster with `q` or `t` disables the read-back. The 3 counter-examples failed before the fix; 138/0 after. **This last fix has test evidence only**: no third review was run (task 10.2 allows one re-review).
- **PR-gate review (fresh reviewer, `6049726`): changes-required, 1 MUST_FIX, fixed.** Earlier MUST_FIX confirmed fixed; S1–S5 hold. A failing `check:` outcome run before the merged read-back set BLOCKED, against the external-outcome spec. A check is now pending until every required PR is read back as merged at its validated head, and the status points to the merge read-back. Four new checks failed on `6049726`; 145/0 after. One delta review of the fix commit follows.
- Non-blocking items from round 1, left for an owner decision:
  - A failing `a && b` with two declared commands records both as failed. The spec keeps M2 counting for `&&`.
  - A PR's head is not revalidated after new pushes to an open PR.
  - An M2-carried AWAITING_EXTERNAL task with no recorded PR is held.
  - In a linked worktree the review packet is outside the worktree (design note corrected; Read prompt effect unconfirmed).

## Limitations

- Tokens, owner prompts after approval and compactions are `unknown` in task metrics. The ledger transition has no transcript.
- A reviewer addressed by a custom name, not its `agent_id`, is not matched by the `SendMessage` denial. Its report is still not counted twice.
- A read-back is captured from a standalone `gh pr view`. In run3 the agent took extra calls before running it alone.
- The task outcome label PARTIAL set by the M2 Stop gate stays visible while a task is awaiting (M2 behaviour), and is cleared at DONE.
- Desktop SessionStart `source` values are UNCONFIRMED.

## Carried to M4

- M2 Desktop rows (unchanged, mandatory).
- M3 9.5 Desktop end-to-end and resume.
- S5 classification gap: an unclassified material request can escape the approval gate. It must be verified and resolved before release.

## Evidence

All in `~/cybertls/gw3-evidence/m3-2026-12-07/`:

| What | Path |
|---|---|
| Installs | `install-m3.log`, `install-m3-fix1.log`, `install-m3-fix2.log` |
| Live snapshots | `live-before.txt`, `live-after-install.txt` |
| CLI acceptance driver and fixture | `cli/m3_cli.py`, `cli/build3.sh` |
| Runs | `cli/run1/` (defect A), `cli/run2/` (defect B), `cli/run3/` (accepted) |
| Regression | `regression-final.txt`, `regression-fix3.txt` |
| Review | `review/` |
