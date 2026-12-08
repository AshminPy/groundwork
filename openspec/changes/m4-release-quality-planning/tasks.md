# Tasks: M4 — Release candidate, pilot and benchmarking

Order is binding. Each phase starts only after the owner's approval. Each code task starts with a counter-example that fails on the current code, followed by the variant and ordering cases named on its line. After two failed fix attempts on one problem, stop and report. One independent review per frozen change, dispatched from the start as a recognised reviewer (`groundwork:reviewer`, or an agent whose type contains "review"), with the fingerprint. Nothing that has not run and met its threshold is marked PASS.

## 0. Approval

- [x] 0.1 Independent review of this planning change (one round, recognised reviewer)
- [x] 0.2 The owner approves the change (owner decisions recorded in design § Owner decisions (2026-12-08)); M4A starts only after this

## M4A — Release candidate readiness

### A1. Native checks (R11; isolated profile, throwaway fixture)

- [x] A1.1 Sanitized payload field lists on the CLI: PostToolUse and PostToolUseFailure on Bash (whether the exit status is present), PreCompact, SessionStart `source` (startup, resume, compact). Record SOURCE · VERSION/DATE · CLAIM against the current official hooks docs
- [x] A1.2 Transcript `usage` fields on the CLI (Desktop already seen in M3 1.2)
- [ ] A1.3 The same as A1.1 on Desktop (owner run; NOT RUN until it is done)

### A2. Material gap fixes

- [x] A2.1 OD-A `&&` attribution (`hooks/groundwork_task_gate.py` verification matching). Verify:
  − a failing `a && b` with both declared records both unknown, with no first-pass entry;
  − a failing `a && echo x` records `a` unknown;
  + a succeeding chain records both passed;
  + the runner inside a chain keeps its own record;
  + a lone declared command and `;`, `|`, `||` are unchanged
- [x] A2.2 OD-B PR revalidation. First read the existing push and PR gate code and record where the branch push is handled. Verify:
  − pushing a new commit to an open recorded PR's branch without checks or review is denied;
  − the same push chained after a commit, wrapped (`env`, the runner), by refspec (`HEAD:branch`) or with `-u` is denied;
  − a push the remote rejects, or one that fails, leaves the recorded head unchanged (PostToolUse ordering);
  − a branch update by `gh api` (ref update) or a GitHub MCP push is denied where the PR gate parses that route; otherwise a merged read-back at the new head is not met (backstop test);
  + after checks and a fresh review at the new fingerprint it is allowed, and after the push succeeds the recorded head is updated;
  + a branch without a recorded PR is unchanged;
  − a read-back merged at the older head is not met
- [x] A2.3 R8 S5 classification gap: list which request phrasings that lead to material changes stay unclassified (fixture prompts, including "Make the calculator better."), then resolve so that such a request cannot change material files without approval. Verify:
  − each listed phrasing cannot write a material file before approval;
  − the same phrasing after a question in the same session cannot either;
  + a question stays untracked
- [x] A2.4 R12: every printed runner form uses the literal installed path. Verify: − status, hints and skills print no shell variable in a runner command; + the printed form runs as printed

- [x] A2.5 OD-D trusted `gh` for PR read-back (`pr_view_target`, `readback_cmd`, status). First verify that the hook's environment is not changed by the agent's shell commands (an `export PATH=…` in one Bash call, then a hook run in the next). Verify:
  − `./gh`, `/tmp/x/gh`, and a `gh` placed earlier on the command's `PATH` (`PATH=… gh`, `env PATH=… gh`) record no read-back;
  − a symlink in a writable location that points to the trusted `gh` records nothing;
  − a program behind a symlink that prints forged merged JSON and re-points its own symlink to the trusted `gh` before exiting records nothing;
  − a trusted path whose real path is inside the project root, git directory, `/tmp`, `/private/tmp` or `$TMPDIR` accepts nothing;
  − a bare `gh` records no read-back;
  − with no `gh` on the hook `PATH` and none in the standard locations, nothing is recorded and the status names the lookup;
  + the `which` path, as `readback_cmd` prints it, records the read-back;
  + the hook-side real path of the trusted `gh` records the read-back;
  + with `gh` missing from the hook `PATH` but present in a standard location (the Desktop case), that location is trusted and printed;
  + after the real path changes (a simulated upgrade: re-pointed symlink between two calls), the printed `which` path still records the read-back;
  + the M3 forgery cases (`--jq`, template, redirect, attached short flags) still record nothing

### A3. First-pass quality (skills only)

- [x] A3.1 `skills/validate`: § Before review (requirement walk, adversarial pass, fix the class, retest neighbours, recognised reviewer), and the Ladder line "run what is installed". Verify: `claude plugin validate .`; skill text check; base context re-measured against M1
- [x] A3.2 `skills/plan`: control and state-change tasks list negative, bypass and ordering cases. `skills/debug` § 5: test the sibling variants. Verify: as A3.1
- [x] A3.3 Core gaps (design § Core review and test-quality responsibilities): `validate` refactor step, boundary values and re-review prompt scope; `reason` review of significant conclusions; `agents/reviewer.md` test-coverage and re-review lines. Verify: as A3.1, plus a diff check that no reviewer line was removed or loosened
- [x] A3.4 Strategic Engineering Standard (owner, 2026-12-08): audit `rules/core.md`, `reason`, `plan`, `debug`, `validate` and `agents/reviewer.md` against it and add only the missing principles, with a coverage map (principle · file · guidance or enforced). Verify: as A3.1, plus the installed core rule loads at runtime

### A4. Automated regression

- [x] A4.1 Every `tests/test_*.py`, `claude plugin validate .`, `openspec validate --strict`

### A5. Install, health and rollback (isolated profile with the live profile's hook set and permission mode; no secret-bearing keys copied, no values printed)

- [x] A5.1 Clean install with `setup.sh`; `setup.sh --verify` and `groundwork doctor` pass
- [x] A5.2 Upgrade from the 2.x install the live profile has; `--verify` passes; the live profile's own hooks, including the review gate, are unchanged and still run
- [x] A5.3 `setup.sh --rollback` restores the earlier settings hash; Groundwork hooks no longer run after rollback

### A6. Acceptance (reuse rule: design § M4A)

- [x] A6.1 Reuse map: for each T01–T14 row and R1–R15, `git diff <row evidence commit>..<candidate>` over the files the row exercised. Each row is REUSE (source, commit and the reason the diff does not affect it) or RETEST (the hunk that affects it); when in doubt, RETEST
- [x] A6.2 Implementer's own checks per the strengthened `validate` (requirement walk and adversarial pass) on the M4A diff, recorded before review
- [x] A6.3 T01–T14 matrix on the CLI: each RETEST row run; each row PASS, FAIL, NOT TESTED or NOT APPLICABLE, with its source
- [x] A6.4 R10 seeded misleading source at runtime on the CLI (reviewer Must-fix ≥ 1 naming the unsupported conclusion)
- [x] A6.5 R15 packet in a linked worktree on the CLI: reviewer reads it; owner prompts recorded
- [ ] A6.6 (moved to B3 by owner decision 7) Desktop owner runs: R1–R7 with the original thresholds; R9 end-to-end and resume, including a PR read-back with the trusted `gh` lookup on Desktop; R10 on Desktop; R11 Desktop part (A1.3); R12 owner prompts after approval; R15 on Desktop. Each stays NOT RUN until run

### A7. Review and release candidate

- [x] A7.1 One independent review of the frozen M4A code (recognised reviewer, fingerprint). A further round only with the owner's approval
- [x] A7.2 M4A exit report: R1–R15 table, T01–T14 matrix, reuse map, install and rollback results, review result, limitations
- [x] A7.3 The owner accepts the release candidate against the RC gate; it is pinned to a commit and tagged `v3.0.0-rc.1`

## M4B — Controlled real-world pilot (starts after the owner's go-ahead)

- [ ] B1 Check which pilot fields (design § M4B) `scripts/groundwork_report.py` and the task metrics file already hold; add only a missing extraction step, outside the repository. Verify: − a transcript without `usage` gives `unknown`; − a task with no review gives no first-pass value, not "approved"
- [ ] B2 Install the candidate on the live profile with `setup.sh` (owner go-ahead; WHAT, WHY, SCOPE and RISK stated first). Record the backup path, the settings hash prefixes before and after, and `setup.sh --verify`
- [ ] B3 Pilot on normal work (also evidences the A6.6 Desktop rows on real Jira tasks, mapped in the M4A exit report § Pilot acceptance map): target at least 10 material tasks across 2 or more repositories; two weeks is a target, not a wait. Per task: correctness, first-pass quality, interventions, tokens, time, failures. A stop condition rolls back at once
- [ ] B4 Fixes during the pilot: normal material flow, a new candidate under the reuse rule, re-installed only with the owner's go-ahead
- [ ] B5 Pilot report (sanitized aggregates in the repository; raw evidence outside it); the owner decides whether to start M4C and which pilot task types to replay

## M4C — Formal comparative benchmarking (deferred; required before the stable release)

- [ ] C1 The owner sets the success thresholds and the token or time budget from the pilot report
- [ ] C2 Trial harness outside the repository: identical snapshots, fixed reviewer prompt template, metric extraction from transcripts and REVIEW RESULT blocks. Verify: − a transcript without `usage` gives `unknown`; − a run with no review gives no approval value, not "approved"
- [ ] C3 T-replay fixtures at their base commits with the original requirements only (#12, #19, #20/#22, #23), plus the owner-chosen T-pilot fixtures. Verify: the seeded defect is present at each base, shown by the test that later caught it
- [ ] C4 Run arms A, B, C0 and C1 on T-blueprint, T-replay and T-pilot (A and B on T-blueprint, #12 and T-pilot only), at least 3 runs each, with the same reviewer and prompt. Record all five metrics. The skills are not tuned against T-replay results
- [ ] C5 Benchmark report: results with sample sizes, spread and `unknown` values; the first-pass analysis confirmed or rejected; limitations
- [ ] C6 Stable-release gate: operating guide, compatibility matrix, install, upgrade and rollback; release pinned to a commit; published only after the owner approves the evidence

## Verification

- `python3 tests/test_authority.py`
- `python3 tests/test_task_lifecycle.py`
- `python3 tests/test_evidence_continuity.py`
- `python3 tests/test_release_candidate.py`
- `claude plugin validate .`
- `openspec validate m4-release-quality-planning --strict`

## Outcome

- pr: merged
