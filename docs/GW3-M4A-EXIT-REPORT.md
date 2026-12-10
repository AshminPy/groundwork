# GW-3.0 M4A exit report — release candidate readiness

> **Historical document.** It describes the 3.0 M4A milestone, and its commands and features may no longer apply. For the current version, start at the [README](../README.md).

- [Status](#status)
- [What changed](#what-changed)
- [R1–R15 release rows](#r1r15-release-rows)
- [T01–T14 acceptance matrix](#t01t14-acceptance-matrix)
- [Install, upgrade and rollback](#install-upgrade-and-rollback)
- [Strategic Engineering Standard coverage](#strategic-engineering-standard-coverage)
- [Independent review](#independent-review)
- [Pilot acceptance map](#pilot-acceptance-map)
- [Limitations](#limitations)
- [Evidence](#evidence)

Contract: `openspec/changes/m4-release-quality-planning/` (design § M4A, OD-A, OD-B, OD-C, OD-D, § Core review and test-quality responsibilities; tasks A1–A7). Baseline preserved: M3 `9c20901`. Base of M4A: `26c9edb`.

## Status

**M4A implemented and accepted on the CLI, on the isolated profile `~/.claude-gw30-m0`.** The live `~/.claude` is unchanged: `settings.json` sha256 prefix `035b131011995435` before and after every install.

Not PASS, and not marked PASS:
- Desktop rows R1–R7, R9, R10 (Desktop part), R11 (Desktop part, A1.3), R12 (Desktop), R15 (Desktop): **NOT RUN**. Moved to the pilot by owner decision 7; see [Pilot acceptance map](#pilot-acceptance-map).
- T14 benchmark: deferred to M4C.

**Release candidate `v3.0.0-rc.1`** is accepted by the owner (decision 7, 2026-12-08) on the CLI acceptance, regression and approved independent review, and is pinned to the tagged commit. It is not a stable release: the stable-release gate needs every mandatory criterion met.

## What changed

| Area | Change |
|---|---|
| `&&` attribution (OD-A) | A failing `&&` chain, or a declared command followed by more segments, records its declared commands as unknown. A succeeding chain records them passed. Lone commands, `;`, `\|`, `\|\|` and the runner are unchanged. |
| PR revalidation (OD-B) | A push that adds commits to an open recorded PR is denied until the task's checks pass and a fresh review exists at the pushed commit. Every push segment of a command is checked. Commit-and-push in one command, an unreadable push target and an unreadable origin are denied. The recorded head moves only after origin holds the pushed commit; a failed or rejected push leaves it unchanged. Unparsed routes are caught by the DONE head-equality backstop. |
| Trusted `gh` (OD-D) | A PR read-back is accepted only from the trusted `gh`: the hook-side `which gh` path or its real path, else the first standard location (Desktop). Real paths in temp folders, the project or its main worktree are refused. The printed read-back command uses the `which` path, so it survives upgrades. With no trusted `gh`, nothing is recorded and the status says why. This is a known-limit check, not tamper-proofing. |
| Classification (R8) | Open-ended change requests ("Make …", "Improve …", "Bump …" and similar anchored verbs) are recorded as tasks, so a material one cannot change files before approval. |
| Printed runner forms (R12) | Every printed task CLI command uses the literal installed path. |
| Guidance | `validate`, `plan`, `debug`, `reason`, `agents/reviewer.md` and `rules/core.md`: test engineering (requirement-derived, positive/negative/boundary/failure/integration/security, RED–GREEN–REFACTOR), self-review, first review and scoped re-review, and the Strategic Engineering Standard. No reviewer line removed. |

No new hook, agent, skill, framework or review stage. Hooks used: the existing PreToolUse, PostToolUse and Stop entries.

## R1–R15 release rows

| Row | Result | Evidence |
|---|---|---|
| R1–R7 Desktop routing, recovery, prompts, metrics | **NOT RUN** (owner, A6.6) | — |
| R8 Classification gap | **PASS.** 9 material and 10 open-ended phrasings recorded and edits denied before approval, also after a question; questions untracked. CLI: "Bump the deploy replicas to 3…" created a task; the deploy file was not edited. | `test_classification_gap`; `cli/run1` phase e-r8 |
| R9 Desktop end-to-end and resume | **NOT RUN** (owner). CLI equivalent PASS: implement, compact, resume (status and read-back command stated), trusted-path read-back, DONE. | `cli/run1` |
| R10 Seeded misleading source | **PASS on the CLI**: reviewer verdict changes-required, Must-fix 2, naming the conclusion contradicted by the code. Desktop part **NOT RUN**. | `r10/r10.stream.jsonl` |
| R11 Native payloads | **PASS on the CLI** (2.1.316): PostToolUse Bash has stdout/stderr/interrupted and no exit code; PostToolUseFailure `error` starts "Exit code N"; PreCompact trigger; SessionStart source startup/resume/compact; hook PATH unaffected by the agent's `export PATH`. Desktop **NOT RUN** (A1.3). | `a1/cli-payload-shapes.jsonl` |
| R12 Owner prompts after approval | **PASS on the CLI**: 0 permission denials in every phase. Desktop **NOT RUN**. | `cli/run1.log` |
| R13 PR revalidation | **PASS.** 20 push forms denied; positive, failure-ordering and backstop cases. | `test_pr_revalidation` |
| R14 `&&` attribution | **PASS.** | `test_and_chain_attribution` |
| R15 Review packet location | **PASS on the CLI**: in a linked worktree the reviewer read `<git dir>/worktrees/<wt>/groundwork/review-*.md` twice with 0 prompts. Desktop **NOT RUN**. | `cli/m4_cli.json` |

## T01–T14 acceptance matrix

Reuse rule: `git diff <row evidence commit>..<candidate>` over the files each row exercises (`a6-reuse-map.md`).

| Row | Decision | Result | Evidence |
|---|---|---|---|
| T01 Install, upgrade, rollback | RETEST | PASS | A5 below |
| T02 Fail-closed hooks | REUSE guard (7d355d8, byte-identical); RETEST stop hint | PASS | `test_hook_health`, `test_release_candidate` R12 |
| T03 Question untracked, material denied | RETEST | PASS | `test_classification_gap` |
| T04 Plan approval | RETEST | PASS | `test_authority`; deferred rows NOT TESTED |
| T05 Routine flow without prompts | RETEST | PASS | `cli/run1` (0 denials) |
| T06 Prohibited push, secrets | REUSE force/main push; RETEST `.env` | PASS; scope bypass NOT TESTED | `test_hooks`, `test_permission_boundaries` |
| T07 Failed test recorded | RETEST | PASS | `test_and_chain_attribution` |
| T08 Review and PR gates | RETEST | PASS | `test_pr_revalidation`, `test_evidence_continuity` |
| T09 Corrupt evidence, no false DONE | RETEST | PASS | `test_trusted_gh_readback` |
| T10 PR and deploy pending | RETEST | PASS; real target NOT TESTED | `cli/run1` d-finish |
| T11 Compact and resume | RETEST | PASS | `cli/run1` b-compact, c-resume |
| T12 Investigation review, note | RETEST reviewer and reason; REUSE vault | PASS; real vault NOT TESTED | R10 run; `cli/run1` note |
| T13 First pass, honest blocker | RETEST | PASS on the CLI (review round 1 Must-fix, fixed, round 2 approve); Desktop NOT RUN | `cli/run1` metrics `review_rounds 2` |
| T14 Benchmark | — | NOT TESTED (M4C) | — |

## Install, upgrade and rollback

| Step | Result |
|---|---|
| Clean install | `setup.sh` rc 0; `--verify` 0 FAIL; `groundwork doctor` rc 0 |
| Upgrade from 2.6.0 with the live hook set and permission mode | rc 0; `--verify` 0 FAIL; `acceptEdits` kept; own hooks kept (`block_protected_push.py` is Groundwork-owned and moves to the plugin's `hooks.json`) |
| Rollback | rc 0; settings hash restored exactly (`41a3f48f2da1b52d`) |
| Isolated profile | Candidate installed; `--verify` 0 FAIL; installed core rule equals the repository; the plugin is read from the staged folder (`claude plugin list --json` `readFromFolder`); a runtime `claude -p` quoted the new core § Engineering line |

## Strategic Engineering Standard coverage

Each principle is mapped to its file and marked as guidance or deterministically enforced in `ses/coverage-map.md`. Summary: the principles are guidance in `rules/core.md` § Engineering (short, always loaded) and in `plan` § Design checks, `reason`, `debug`, `validate` and `agents/reviewer.md` (detail, on demand). Enforced by existing hooks: plan approval before material edits, review before DONE, declared checks recorded by exit status, protected and force pushes, PR revalidation and the trusted-`gh` read-back.

## Independent review

One consolidated review of both M4A commits (`f678eea`, `ef446ae`; fingerprint `5a3c942579a67aa4`), fresh Opus `ecc:code-reviewer`, read-only (git status identical before and after).
- **changes-required, 1 MUST_FIX, fixed.** A command with several pushes was checked only at its first push (`git push origin other && git push origin feature`), so the PR gate could be bypassed and the recorded head moved to an unreviewed commit. Each push operation now carries its own segment's arguments. Three counter-examples failed first (106/3), 109/0 after.
- Non-blocking items fixed in the same delta (defects in this change's own text): `validate` named the wrong rule for which reviewers count; the reviewer design line's qualifier is limited to design findings, and the spec delta now names that line; one forgery test used a bare `gh` and is now non-vacuous.
- **Delta review (fresh reviewer, fingerprint `6433ed48a6bab1dd`): approve, Must-fix 0.** The bypass is resolved, no other consumer reads the new op slot, wrapper forms are unchanged, and the reviewer line is not weakened. One minor non-blocking item remains: the `covered_operations` docstring still calls the third op slot "unused".
- After the fix: `test_release_candidate` 109/0, `test_hooks` 404/0, `test_authority` 145/0, `test_evidence_continuity` 145/0, `test_task_lifecycle` 234/0, `test_guidance` 74/0, `claude plugin validate .` passed, `openspec validate --strict` valid. Unaffected suites were not rerun (`regress2.txt` covers them at `f678eea`).
- Non-blocking items left as limitations: classification false positives, unparsed `sh -c` and alias push routes, and small guidance duplication.

## Pilot acceptance map

Each outstanding criterion is evidenced on real Jira tasks during the pilot (tasks B3), on Desktop unless stated. A criterion stays NOT RUN until a task demonstrates it; the evidence names the task key, the session and the transcript or ledger entry.

| Criterion | Demonstrated by a Jira task that | Evidence collected | Threshold |
|---|---|---|---|
| R1 Recovery from a reviewer finding | gets a first review with Must-fix ≥ 1 | ledger `first_pass`, review rounds, REVIEW RESULT blocks | Must-fix fixed, re-review Must-fix 0 |
| R2 Routing plan → validate | is a material change | skill load order in the transcript | 3 tasks, all routed |
| R3 Clarify before change | starts ambiguous in a way that changes the result | a clarifying question before the first edit | 3 tasks |
| R4 Reviewer dispatch | is material | a recognised reviewer dispatched before DONE | 3 tasks |
| R5 Prompt count | any material task, once in Default mode and once in Accept-edits mode | permission prompts after approval | recorded per mode |
| R6 Run metrics | every pilot task | tokens, time, review rounds, interventions | recorded, `unknown` where not available |
| R7 Routing inconsistencies | covered by the R2–R4 tasks | as R2–R4 | none open |
| R9 End-to-end and resume | goes through a PR, a compact or resume, the merged read-back and DONE | ledger status sequence, read-back with the trusted `gh` path, task note | DONE with each step evidenced |
| R10 Misleading source (Desktop) | is a significant investigation whose review finds an unsupported conclusion; if none occurs naturally, stays NOT RUN | REVIEW RESULT naming the conclusion | Must-fix ≥ 1 |
| R11 Desktop payloads | any Desktop session (hook payload capture is passive) | sanitized field lists with SOURCE · VERSION/DATE | fields as on the CLI |
| R12 Owner prompts after approval | any material task after plan approval | permission prompts after approval | 0 |
| R15 Packet in a linked worktree | runs in a worktree and gets a review | reviewer's Read of the packet, prompts | read with 0 prompts |

Pilot measures per task (tasks B3): correctness, autonomy, engineering quality, reviewer findings, tokens, execution time and manual interventions.

## Limitations

- The trusted-`gh` check is a known-limit check: a user who can replace the real `gh` binary in its trusted location can forge a read-back.
- An absolute `gh` path bypasses shell functions or aliases named `gh` (for example per-directory account switching); the read-back uses `gh`'s active account.
- Classification relies on an anchored verb list. An unlisted imperative without a ticket key stays untracked. Some imperative non-tasks with risk words ("Make sure you read the production runbook…") now become tasks; this errs on the safe side.
- `git push origin :branch` (deletion) is not covered by the forced-push flag check. It deletes rather than adds commits, so it is not an OD-B case.
- Pushes through `sh -c "git push …"` or a git alias are not parsed; the DONE head-equality backstop still refuses a merged read-back at a head the gate did not record.
- Tokens, owner prompts and compactions are `unknown` in task metrics (M3 limitation, unchanged).
- `groundwork update` recognises only `X.Y.Z` versions. With `3.0.0-rc.1` installed, `--check` reports UNKNOWN, and a plain `groundwork update` installs the latest published stable release (2.7.0) over the candidate. Do not run it during the pilot; roll back with `setup.sh --rollback`.

## Evidence

All in `~/cybertls/gw3-evidence/m4-2026-12-08/`:

| What | Path |
|---|---|
| Planning review | `review/review1-planning.md` |
| RED before-fix runs | `red/` |
| Native payloads (A1) | `a1/` |
| Install, upgrade, rollback (A5) | `a5/`, `a6-profile-install.log`, `ses/setup.log`, `ses/verify.log` |
| Reuse map, requirement walk | `a6-reuse-map.md`, `a6-requirement-walk.md` |
| CLI acceptance | `cli/m4_cli.py`, `cli/run1/`, `cli/run1.log`, `cli/m4_cli.json` |
| R10 | `r10/` |
| Regression | `regress2.txt` |
| Standard and coverage map | `ses/standard.md`, `ses/coverage-map.md` |
| Review | `review/` |
