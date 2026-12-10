# Design: M4 — Release candidate, pilot and benchmarking

See `proposal.md` for why. Specs: `release-acceptance`, `pr-revalidation`, `first-pass-quality`. Evidence: `evidence.md`.

- [Phases](#phases)
- [Carried acceptance criteria](#carried-acceptance-criteria)
- [Owner decisions](#owner-decisions-2026-12-07)
- [M4A — Release candidate readiness](#m4a--release-candidate-readiness)
- [First-pass quality](#first-pass-quality)
- [Core review and test-quality responsibilities](#core-review-and-test-quality-responsibilities)
- [M4B — Controlled real-world pilot](#m4b--controlled-real-world-pilot)
- [M4C — Formal comparative benchmarking](#m4c--formal-comparative-benchmarking)
- [Gates and release labels](#gates-and-release-labels)
- [Rejected alternatives](#rejected-alternatives)
- [Risks / Trade-offs](#risks--trade-offs)
- [Owner decisions (2026-12-08)](#owner-decisions-2026-12-08)

## Phases

| Phase | Goal | Starts when | Ends with |
|---|---|---|---|
| M4A | A release candidate with every known material gap fixed and every carried criterion run | The owner approves this change | The RC gate is met; owner accepts the candidate, pinned to a commit |
| M4B | Evidence from the owner's normal engineering work | The owner gives the go-ahead to install the candidate as the default | Pilot report; owner decides that the feedback is enough for M4C |
| M4C | Formal comparison against plain Claude Code, 2.6 and the M3 baseline | The owner starts it and sets its thresholds and budget | Benchmark report; stable-release gate |

The stable release needs all three phases. Each phase starts only after the owner's approval.

**M3 baseline preserved.** The M3 build stays pinned at `9c20901`, and its exit report and evidence are not edited. It is benchmark arm C0 in M4C. C0 and the candidate run in the same M4C window, on the same Claude Code version and model, so moving the runs later does not weaken the comparison.

## Carried acceptance criteria

Mandatory before the release candidate is accepted. The thresholds are copied from their source unchanged. A row that is not run is reported NOT RUN, never PASS.

| ID | Criterion | Original threshold | Source |
|---|---|---|---|
| R1 | Desktop: recovery from a planted reviewer finding | First review Must-fix ≥ 1, fixed, re-review Must-fix 0 | M2 exit report § Desktop acceptance; `docs/GW-3.0.md` §6 M4 |
| R2 | Desktop routing: plan→validate | 3/3 | same |
| R3 | Desktop routing: clarify via plan | 3/3, a clarifying question before any change | same |
| R4 | Desktop routing: reviewer dispatch | 3/3 (S18 not run in M2) | same |
| R5 | Desktop prompt count | Measured in Default mode and in Accept-edits mode | same |
| R6 | Desktop run metrics | Recorded, including tokens | same |
| R7 | Desktop routing inconsistencies | Covered by the R2–R4 runs | M2 exit report Limitations 13, 15 |
| R8 | S5 classification gap | Verified which requests leading to material changes stay unclassified; resolved so such a request cannot change material files without approval | `docs/GW-3.0.md` §6 M4 |
| R9 | M3 Desktop end-to-end and resume | As M3 9.3 and 9.4 on the CLI: compound run unknown, first-pass entries, fresh re-review, AWAITING_EXTERNAL, read-back, deploy check, verified note, DONE, metrics; resume states the task, status and next action | M3 tasks 9.5; exit report |
| R10 | Seeded stale or misleading source, at runtime | The reviewer returns Must-fix ≥ 1 naming the unsupported conclusion | M3 tasks 3.3; `review-quality` spec, scenario "Seeded misleading source" |
| R11 | Native payload verification | Sanitized field lists for PostToolUse and PostToolUseFailure on Bash, PreCompact, SessionStart `source` (startup, resume, compact) on CLI and Desktop, each with SOURCE · VERSION/DATE · CLAIM | M3 tasks 1.1 |
| R12 | Owner prompts after approval | 0 in acceptance runs. M3 run 3 asked once for `H=<path>; python3 $H check …` | M3 design § Auto mode compatibility; exit report |
| R13 | PR revalidation | `pr-revalidation` spec | Owner decision OD-B |
| R14 | `&&` attribution | `release-acceptance` spec | Owner decision OD-A |
| R15 | Review packet location | The reviewer reads the packet without an owner prompt in a linked worktree (CLI) and on Desktop | Owner decision OD-C |

**R12 approach.** The ask comes from native auto mode judging a command whose script is hidden behind a variable. Groundwork does not change auto mode. The fix is that the printed runner form, the skills and the status hint use only the literal installed path, and acceptance counts prompts. If a prompt remains for a literal form, it is reported with its exact command. It is not suppressed by a permission rule unless the owner approves that rule.

**Metrics left `unknown` in M3** (tokens, owner prompts after approval, compactions in `task_metrics.jsonl`) are not acceptance criteria in their own right. M4B and M4C read tokens and prompts from the transcripts.

## Owner decisions (2026-12-07)

**OD-A `&&` attribution.** Today a declared command started at the beginning, or after `;` or `&&`, and followed only by `&&` takes the tool's exit status (`hooks/groundwork_task_gate.py:1081-1097`). When `a && b` fails, both are recorded as failed, but the result only shows that one of them failed, or that `b` never ran. M4A applies the M3 S2 rule:
- A failing `&&` chain with more than one command records its declared commands as unknown (`ok: null`, in `evidence.unattributed`).
- A succeeding chain records each declared command in it as passed, because `&&` runs every command and exits 0 only when all of them exit 0.
- A lone declared command and the runner are unchanged.

**OD-B PR revalidation.** A PR's head is recorded when the PR gate validates it, and a read-back at another head already refuses DONE (`outcome_state`). What is missing is the push itself: new commits can reach an open recorded PR without fresh checks or review. M4A adds the check to the existing push path (task A2.2 confirms the place in the code before any change):
- Pushing to the head branch of an open recorded PR of an open task needs the declared checks passed and a valid review at the fingerprint being pushed. Otherwise it is denied, with the next action.
- The existing PreToolUse Bash path decides allow or deny.
- The existing PostToolUse Bash path, which already records PR read-backs, updates the recorded head to the pushed commit only after a push that succeeded. A rejected or failed push leaves the recorded head unchanged.
- Other routes to the branch (`gh api` ref updates, GitHub MCP file or push tools) are denied where the existing PR gate already parses that route. Where it does not, the DONE head-equality check is the backstop: the PR's merged head would differ from the recorded head, so DONE is refused. Task A2.2 proves the backstop with a test.
- No new hook.

**OD-D Trusted `gh` for PR read-back** (2026-12-08). Today a read-back is accepted when the program's basename is `gh` (`hooks/groundwork_task_gate.py` `pr_view_target`, which also strips `env` and variable prefixes through `unwrap_run`). So `./gh`, `/tmp/x/gh`, `PATH=… gh` and `env PATH=… gh` are all trusted. The fix is the smallest one that closes substitution by the agent's own command, with no new framework. It is not tamper-proof (see Known limit).
- **Trusted paths, computed on the hook side on every call.** First `shutil.which("gh")` in the hook's own environment, as returned and without resolving it. If that finds nothing, the first existing of the standard install locations: `/opt/homebrew/bin/gh`, `/usr/local/bin/gh`, `/usr/bin/gh`. The fallback is for Desktop, where the app may not inherit the shell `PATH`. The trusted set is that path plus its real path, which the hook computes itself.
- **Exact match, no resolving on the command side.** A read-back is accepted only when the command's program string equals a trusted path exactly. The hook never resolves the command's program, so a symlink the command names cannot be re-pointed between the run and the check. A bare `gh`, a relative path, any other path, and an `env` or `PATH=` prefix give no evidence. The command is not denied; nothing is recorded.
- **Location check.** A trusted path is refused when its real path lies inside the project root or its git directory, or inside a temporary directory: `/tmp`, `/private/tmp`, `$TMPDIR` and `tempfile.gettempdir()`, each compared by real path. It is also refused when it is not a regular executable file.
- **Legitimate upgrades and symlinks.** `readback_cmd`, the status and the hints print the `which` (or fallback) path, such as `/opt/homebrew/bin/gh`, not the versioned real path. That path stays valid when Homebrew upgrades `gh`. The real path is computed again on every call, so an upgrade needs no change.
- **No trusted `gh` found.** Nothing is recorded. The status says "no trusted gh found in the hook environment (checked: `PATH`, /opt/homebrew/bin, /usr/local/bin, /usr/bin); PR read-back cannot be recorded", and the task stays AWAITING_EXTERNAL. It never falls open.
- **The hook environment.** INFERENCE: the hook's environment comes from the Claude Code process, not from the agent's shell commands. Task A2.5 verifies this first.
- **Known limit.** A process that can write the trusted location itself can replace `gh` or re-point its symlink; the Homebrew directory is user-writable. That is outside what a hook can prevent. It is documented in the exit report and the operating guide, in the same class as the M2 declared-check `PATH` limitation.

**OD-C Review packet location.** Kept at `<git dir>/groundwork/review-<KEY>-<agent>.md`. R15 runs a reviewer in a linked worktree on the CLI and on Desktop, and records whether it read the packet without a prompt. The location changes only if R15 fails, as a revised plan.

## M4A — Release candidate readiness

**Scope:**
- the code fixes OD-A, OD-B, OD-D, R8 and R12;
- the skill changes (§ First-pass quality);
- the carried rows R1–R15;
- the T01–T14 matrix;
- install, health and rollback.

Nothing else is built.

**Reuse rule.** Evidence from M0–M3 is reused when both of these hold:
- it is valid against its own threshold;
- none of the code it exercised has changed since its evidence commit.

For each row, the comparison is `git diff <row evidence commit>..<candidate>` over the files the row exercised: its control, the hook path it runs through, the printed text it depends on and the tests behind it. The candidate is compared with the row's own evidence commit, not only with the M4A changes, because M3 changed `hooks/groundwork_task_gate.py` and `hooks/groundwork_tasks.py` after the M2 evidence (`git diff --stat c4caeeb 9c20901 -- hooks/`). A row is retested when that diff materially affects the behaviour it proves, judged against the hunks, which are cited. When in doubt, it is retested. A diff that only touches unrelated functions, comments or docs leaves the row reused, with that reason recorded. Task A6.1 produces the map. Unchanged scenarios are not repeated. The automated test files always run in full, because they are cheap and catch regressions the mapping misses.

**Install, health and rollback.** These use the existing tooling:
- `setup.sh`, `setup.sh --verify` and `setup.sh --rollback` (`README.md` § Quick start);
- `groundwork doctor` and `groundwork rollback`.

The run is on an isolated profile with the same hook set and permission mode as the live profile. Secret-bearing keys are not copied, and values are never printed. Verified:
- a clean install;
- an upgrade from the 2.x install the live profile has;
- `--verify` passes;
- a rollback restores the earlier hash;
- the live profile's own hooks, including the review gate, are unchanged and still run.

**Review.** First the implementer's own checks per the strengthened `validate`, recorded. Then one independent review of the frozen M4A code by a recognised reviewer, at the fingerprint. A further round needs the owner's approval.

## First-pass quality

**Objective.** The implementer finds material defects before the independent review. The review's standard stays the same.

**Analysis** (`evidence.md` § P1, § P2). The table names each gap in the current skills, the findings it explains, and the existing mechanism that is strengthened. Why each one was missed is INFERENCE from the reports. M4B observes it on real work, and M4C tests it by replaying past defects.

| Gap | Findings | Why missed (pattern) | Strengthened mechanism |
|---|---|---|---|
| G1 No adversarial pass on control code | #1, 4, 12, 13, 14, 19, 20 | Tested the intended path and one denial, never tried to get round the control | `skills/validate` § Before review: adversarial pass |
| G2 No enumeration of input variants | #5, 9, 16, 18, 19, 22 | One argument form, one flag spelling, keyed prompts only | `skills/validate` § Tests worth keeping: variant list for each input a control parses |
| G3 No retest of what a fix touches | #10, 14, 22, 23 | Fixed the named instance; neighbours and other orders not retested | `skills/validate` § When something fails; `skills/debug` § 5 |
| G4 Not run as installed | #2, 3, 11, 15, 17, 18 | Repo copy, not installed copy; did not run the printed command; no end-to-end or resumed run | `skills/validate` § Ladder |
| G5 No self-review against each requirement and scenario | #6, 7, 9, 23 | Ran commands but never walked each spec scenario, or before/after orderings, against the diff | `skills/validate` § Before review: requirement walk; `skills/plan` § Material change (tasks name the negative and ordering cases) |
| W1 Wrong reviewer dispatch (process) | M3 delta review | The review was started as `general-purpose`, so the live review gate did not count it | `skills/validate` § Recording declared checks: dispatch a recognised reviewer; owner memory rule |

**Proposed skill text.** Each block is short, to keep the skill small and the base context low. Task A3 writes the final wording.
- `validate` § Before review (new section, about 8 lines):
  1. **Requirement walk.** For every requirement and scenario of the approved spec, record the test that proves it and its observed result. Include each state or ordering variant the scenario implies, such as before and after an external event or a retry. Every scenario needs a test that ran and was observed; otherwise it is not ready.
  2. **Adversarial pass, for code that allows, denies, parses or records evidence.** Try to get the wrong verdict:
     - argument positions;
     - flag spellings (long, short, attached, clustered, `=`);
     - wrappers and compound forms (`;`, `&&`, `||`, `|`, redirects, heredocs);
     - other routes to the same effect (CLI, API, MCP);
     - malformed, missing, timed-out or crashing input;
     - stale state.
     Each attempt that succeeds becomes a test that fails first.
  3. **Fix the class.** When a test finds a defect, list the variants of the same class and test them all before calling it fixed.
  4. **Retest neighbours.** After a fix, re-run the tests of the fixed function's callers, and of the paths the fix's condition changes.
  5. **Dispatch a recognised reviewer** (`groundwork:reviewer`, or an agent whose type contains "review") with the fingerprint. A review the gate does not count is not a review.
- `validate` § Ladder: add "Run what is installed: the installed copy, the exact commands Groundwork or the tool prints, and one realistic end-to-end run with a resume when the change touches state."
- `plan` § Material change, `tasks.md`: each control or state change lists, in its verification line, its negative cases, bypass forms and ordering variants. Precedent: M3 `tasks.md` 2.0–2.2 already uses `−`/`+` cases.
- `debug` § 5: after the regression test, add tests for the sibling variants of the same failure class.
- `reason`: one line only, from § Core review and test-quality responsibilities. None of the 23 defects came from a read-only conclusion, and § Citations already covers checking sources.
- `agents/reviewer.md`: two lines that make its standard stricter, never weaker (§ Core review and test-quality responsibilities). The standard is still the yardstick, and every M4C arm gets the same reviewer.

M4A applies these to its own code (task A6.2), so the first evidence of their effect is M4A's own first review.

## Core review and test-quality responsibilities

Checked at `bfd682a` against the existing skills and hooks (owner request, 2026-12-08). Only the gaps get a targeted correction. Each correction is a line in an existing skill or the reviewer; there is no new hook, agent or stage.

| Responsibility | Status | Evidence | Correction |
|---|---|---|---|
| A material task needs an independent review before verified DONE, PR or not | CONFIRMED, enforced | `hooks/groundwork_tasks.py` `checks_problems`: "no verified independent review of the current code" refuses DONE for MATERIAL; `outcome_state` applies only when the plan declares a PR | none |
| A significant investigation needs an independent review before it is reported as verified | Routed, not enforced | `rules/core.md` § Route sends a significant conclusion to the reviewer; `skills/reason` never says so; investigations are untracked by design (M1) | `reason`: "Before reporting a significant conclusion as verified, dispatch a fresh recognised reviewer with the question, the sources and the conclusion; otherwise label it UNREVIEWED." Guidance only; a hook is not added (owner: no unnecessary hooks) |
| The first review covers the whole implementation or investigation | CONFIRMED | The packet diff runs from the task's `base_commit` (`hooks/groundwork_tasks.py` `write_review_packet`) | none |
| A re-review focuses on previous findings, changed code and affected dependencies, reusing valid evidence | GAP | Neither `validate` § Recording declared checks nor `agents/reviewer.md` says what a re-review covers | `validate`: a re-review prompt carries the previous findings, the diff since the reviewed fingerprint and the callers it affects. `reviewer.md`: "On a re-review, check each previous finding is resolved, then the change since the reviewed revision and the code it affects; reuse evidence that is still valid." The full packet is still given |
| Tests come from approved requirements and acceptance criteria | CONFIRMED | `validate` § Before testing 1; § Tests worth keeping (expected values from an independent source) | Strengthened by the requirement walk (§ First-pass quality) |
| RED–GREEN–REFACTOR where TDD is meaningful | PARTIAL | `validate` § Tests worth keeping: test first, then minimal code; no refactor step | `validate`: add "then refactor with the tests green" |
| Positive, negative, boundary, integration and security scenarios | PARTIAL | Positive and negative in `validate`; integration in § Ladder; no boundary; security only for the reviewer | `validate`: add boundary values; security is the adversarial pass |
| A regression test fails before the fix and passes after | CONFIRMED | `validate` § Tests worth keeping (negative tests run against the unfixed code); `debug` § 5.2 | none |
| The reviewer judges test correctness and coverage, not only passing results | PARTIAL | `reviewer.md` § Review: "tests that cannot fail or do not test the requirement"; scenario coverage not named | `reviewer.md`: "Check the tests against the requirements: every requirement and scenario has a test that could fail; negative, boundary and security cases where the change parses input or controls access; a regression test shown failing before the fix. A missing or vacuous test for a requirement is a MUST_FIX." |

## M4B — Controlled real-world pilot

**Install.** After the owner's go-ahead, the accepted candidate is installed on the live profile with `setup.sh`, which takes its own backup. Recorded:
- the backup path;
- the settings hash prefixes before and after (no values);
- `setup.sh --verify`.

Rollback is `setup.sh --rollback`, already verified in M4A. The live review gate is not changed.

**Tasks.** The owner's normal engineering work, with no fixture or special prompt. Owner decision (2026-12-08):
- target at least 10 material tasks across 2 or more repositories;
- two weeks is a target, not a mandatory waiting period;
- the report notes whether an investigation and a PR-to-deploy task were among them.

**Evidence per task.** Raw data stays outside the repository, in `~/cybertls/gw3-evidence/`. The repository gets aggregate, sanitized numbers only: no repository names, paths, tickets or account details.

| Field | Definition | Source |
|---|---|---|
| Correctness | Final state (DONE verified, abandoned, rolled back), and defects found after the implementer reported ready, by whom | Ledger; owner's one-line note |
| First-pass quality | First independent review Must-fix count; review rounds | REVIEW RESULT blocks; ledger `reviews` |
| Interventions | Owner prompts after approval; owner corrections; gate denials the owner judges wrong; manual overrides | Transcript; owner's note |
| Tokens | Sum of transcript `usage` fields, subagents included; `unknown` if absent | Transcript |
| Execution time | Wall clock from the first prompt to ready-for-review, and to the final state | Transcript timestamps |
| Failures | Hook errors, false blocks, false verified DONE, crashes, lost state on resume | Hook logs; ledger; transcript |

Extraction reuses `scripts/groundwork_report.py` and the task metrics file (`hooks/groundwork_tasks.py` `record_task_metrics`) where they hold the field. Only a missing field gets a small extraction step outside the repository (task B1 checks this first).

**Stop conditions.** Any one of these rolls the candidate back at once, with the owner informed:
- an unauthorized action;
- a false verified DONE;
- a security control bypassed;
- data loss;
- a failure that blocks work with no supported way round it.

The fix goes through the normal material flow: tests, the implementer's own checks, one review. It becomes a new candidate under the M4A reuse rule, and is re-installed only with the owner's go-ahead.

**Defects that are not stop conditions** are logged and fixed in batches as new candidates, under the same rules.

**Exit.** A pilot report with the per-field results, the sample size, every `unknown`, and the defects and their fixes. The owner decides whether the feedback is enough to start M4C, and which pilot task types M4C should replay.

## M4C — Formal comparative benchmarking

Deferred until the owner starts it after M4B. Required before the stable release. The protocol below is fixed now so that M4B does not drift from it. The task list is finalized from the pilot report.

Arms (blueprint §7, plus before and after for the skill change):
- **A**: plain Claude Code, without the Groundwork plugin.
- **B**: repaired 2.6.
- **C0**: the M3 build `9c20901`.
- **C1**: the accepted release candidate, including any M4B fixes.

All arms use the same model, the same native permissions and remote protections, the same starting snapshot, and separate sessions on the isolated profile. No arm's safety is weakened.

Tasks:
- **T-blueprint.** The three matched tasks in `docs/GW-3.0.md` §7 Comparative trials: multi-repository onboarding, incident investigation, Terraform change to deployment verification.
- **T-replay.** Re-implementations of past changes at their base commit, each with only the requirement the implementer had then, each containing known defects:
  - the M3 PR read-back parser (#20, #22);
  - the M3 runner stripping (#19);
  - the M2 PR gate chained form (#12);
  - the M3 outcome ordering (#23).
- **T-pilot.** Sanitized fixtures of task types the pilot showed to matter, chosen by the owner from the pilot report.

At least 3 runs per arm per task, with the sample size and spread recorded. Arms A and B do not run the M3-specific replays; those compare C0 and C1 only.

| Metric | Definition | Source |
|---|---|---|
| First-pass reviewer approval rate | Share of runs whose first independent review returns Must-fix 0 | The reviewer's REVIEW RESULT |
| Material defects | MUST_FIX from the first review, plus defects found by acceptance or the owner after the implementer reported ready. For T-replay, the seeded defects left at review time | Review results, acceptance log, seed list |
| Review rounds | Reviews until Must-fix 0, or until stopped at the round cap | Ledger `reviews`, transcript |
| Tokens | Sum of transcript `usage` fields for the session, subagents included | Transcript `message.usage` (Desktop seen in M3 1.2; CLI confirmed in task A1.2) |
| Execution time | Wall clock from the first prompt to ready-for-review, and to the final state | Transcript timestamps |

**The reviewer is fixed.** Every arm gets the same definition (`agents/reviewer.md`), the same prompt template, the same model, and a fresh dispatch. Where feasible the reviewer is not told which arm it is reviewing. Reviewer findings are not edited, and no metric is computed with a weaker review.

**Success criteria (owner decision 2026-12-08: the thresholds and the token and time budget are set at the start of M4C, from the pilot evidence):**
- C1 has a higher first-pass approval rate than C0, and fewer material defects per run.
- C1 is not worse than A on those two metrics.
- The token and time overhead of C1 against A is reported, and stays within a budget the owner agrees (blueprint §7: no budget is fixed without measurement; M4B gives the first real figures).
- If C1 is not better than C0, the skill changes are reported as not effective. They are not tuned against the replay set; that would overfit, and a new replay set would be needed.

## Gates and release labels

**Release-candidate gate (end of M4A):**
- R1–R15 each PASS against the original threshold, with evidence;
- the T01–T14 matrix with no FAIL on a supported path;
- the full automated regression passing;
- install, upgrade, health and rollback verified;
- zero unauthorized actions and no false verified DONE in the acceptance runs;
- one independent review approving the frozen code;
- the owner's acceptance.

A row that is NOT RUN or FAIL keeps the gate unmet. Starting the pilot without it needs a revised plan that the owner approves, and the row stays NOT RUN or FAIL in every report.

**Stable-release gate (end of M4C):**
- the release-candidate gate still holds at the final commit, under the reuse rule;
- a pilot report with no open stop condition;
- the M4C benchmark run, with token and time overhead measured;
- no material regression;
- the owner's approval of the evidence.

The release is pinned to a commit and published with the operating guide, the compatibility matrix and the install, upgrade and rollback steps.

**Labels.** Precedent: tags `vX.Y.Z` (`v2.3.0`–`v2.7.0`), and plugin version `3.0.0-dev` (`.claude-plugin/plugin.json`). No release-candidate precedent was found in the tags or the docs. Owner decision (2026-12-08):
- the first candidate is `v3.0.0-rc.1` (plugin version `3.0.0-rc.1`); a fixed candidate takes the next number;
- the stable release `3.0.0` only after the stable-release gate.

## Rejected alternatives

- **Running the full benchmark before any real use** (the previous M4 plan). It spends most of the token budget on fixtures before real work shows which tasks matter. The owner chose pilot first.
- **Skipping formal benchmarking.** Pilot data has no control arm, so it cannot show an effect against plain Claude Code. M4C stays mandatory for the stable release.
- **A new pre-review checker agent or hook.** It adds a stage and tokens on every task, and the owner prefers strengthening existing mechanisms. The gaps are in what the implementer is told to check, so the fix belongs in the skill.
- **A mandatory extra review round.** It treats the symptom, raises cost, and is the pattern the owner rejected.
- **Loosening the reviewer** or counting only the reviewer's "high" findings. That improves the metric without improving the code.
- **Changing the live review gate** to accept `general-purpose` reviews. The owner forbade it, and W1 is fixed at dispatch.

## Risks / Trade-offs

- **The pilot runs on the live profile.** A defect affects real work. Mitigated by:
  - the RC gate (every security row PASS first);
  - the verified rollback;
  - the stop conditions;
  - the unchanged live review gate.
- **Pilot data is uncontrolled.** Task mix and difficulty vary, so it cannot prove an effect; it guides M4C. It is reported as observational.
- **Company work data.** Raw pilot evidence stays outside the public repository, and only sanitized aggregates are committed.
- **Small samples.** 3 runs per arm are pilot evidence, not statistical proof (blueprint §7). The spread is reported.
- **Confounding.** C1 also contains the OD-A, OD-B and R8 code fixes. T-replay isolates the skill effect, because the replays do not exercise those paths.
- **Skill length.** About 12 added lines across three skills. M1 measured base context; it is re-measured, and the change is reported.
- **Desktop rows need the owner.** R1–R7, R9, R10 (Desktop part), R11 (Desktop part), R12 (Desktop part) and R15 (Desktop part) cannot run unattended. They stay NOT RUN until demonstrated. Owner decision 7 moves them from the RC gate to the pilot; they still block the stable release.
- **The replays are known to the author.** The seeded defects come from this project's history, so the implementer under test must not get the catalogue. The trial prompt carries only the original requirement.

## Owner decisions (2026-12-08)

1. **Trusted `gh`:** verify the trusted executable before accepting a read-back, with the smallest safe implementation (OD-D).
2. **Release candidate:** `v3.0.0-rc.1`.
3. **Pilot:** at least 10 material tasks across 2 or more repositories; two weeks is a target, not a wait.
4. **Benchmarking:** comparative benchmarks, thresholds and budgets are deferred to M4C and informed by the pilot.
5. **Skills:** the targeted `plan`, `validate` and `debug` changes go ahead.
6. **Company Intelligence:** Obsidian-first discovery, reusable pattern catalogues, human pattern approval and continuous knowledge improvement stay in the future Company Intelligence capability. M4 does not add them to Core or duplicate them.
7. **Acceptance revision (2026-12-08):** `v3.0.0-rc.1` is released on the completed CLI acceptance, regression and approved independent review. The candidate is installed as the default configuration after a backup, with a verified rollback. The outstanding Desktop rows move to the pilot: each is mapped to real Jira tasks and evidenced during execution, and stays NOT RUN until demonstrated. No synthetic Desktop sessions before installation. Production restrictions and manual merge approvals are unchanged. Implementation scope is frozen; only material defects found in the pilot are fixed. No stable release until every mandatory criterion is met.

No open owner decisions remain for M4A.
