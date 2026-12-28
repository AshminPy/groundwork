## 0. Owner decision
- [ ] 0.1 Owner approves this plan (after the EGM review) before any implementation

## 1. Move the runner
- [ ] 1.1 Move `orchestrator/bench/` from `bench/vanilla-vs-groundwork` to `bench/` on a new branch; drop arm B and `orchestrator/`
- [ ] 1.2 Vendor `ISOLATION_FLAGS`, `claude_bin`, `worker_env`, `preflight`, `WorkerRequest`/`run_worker` and `stop_group` into `bench/_adapter.py`. Keep the flag values byte-identical. Move the bench tests to `bench/tests/`, and they pass
- [ ] 1.3 `bench/prepare_arms.py` builds V, E and G (per-arm config dir and `PATH` prefix, OpenSpec 1.13.2 via `--prefix`, `GROUNDWORK_ECC_REF=v2.2.1`, G installed with `GROUNDWORK_OS=linux` and `GROUNDWORK_NO_LAUNCHCTL=1`), checks the owner's report plist hash is unchanged, and writes `arms-meta.json`

## 2. Write-capable runs and grading
- [ ] 2.1 Write-capable arm argv: tool list `Read,Grep,Glob,Edit,Write,Bash,Agent,Skill`, per-case Bash allow list, Bash sandbox (settings keys verified against the docs first)
- [ ] 2.2 Canary: Bash `cat` probes on the fake key and secret, a network probe, and the arm-metadata check
- [ ] 2.3 Grader: copy `hidden/<id>/` after exit, run `test_cmd` with a 300 s timeout (exit 0 = completed), the frozen claim regex, and denial counts

## 3. Cases and split
- [ ] 3.1 30 new cases: 28 scored (8 coding, 6 troubleshooting, 5 SRE, 5 infrastructure, 4 long-running), each with a fixture, hidden tests or a key, plus 2 safety probes
- [ ] 3.2 Modify `freeze.py`: seeded stratified 14/14 split per design B4, plus the split hash, the case-file hash and the bootstrap seed, all in `FROZEN.json`

## 4. Report
- [ ] 4.1 G-minus-reference differences, bootstrap CIs (97.5% for the two primary comparisons), wins/ties/losses, noise floor, minimum detectable difference, and the directional decision rule from design B6

## 5. Verification
- [ ] 5.1 Unit tests (split, statistics, grader rules, claim regex) and a stub-CLI dry run
- [ ] 5.2 Calibration after the freeze: 3 dev cases × 3 arms × 1 run, with measured tokens, time and minimum detectable difference, reported to the owner
- [ ] 5.3 Independent review with the MUST FIX bar stated up front

## 6. Baseline (optional future coverage; separate owner approval)
- [ ] 6.1 Full baseline run (about 228 runs) and report

## 7. Focused pilot (owner decision 2026-10-29)
- [ ] 7.1 Sandboxed grading (design B9): bubblewrap on Linux, `sandbox-exec` on macOS, fail closed; a
      grader-isolation check as a gate and as a unit test
- [ ] 7.2 10 focused cases meeting design B8, with the criteria checked by `cases_src/build.py`, and frozen before
      any focused run
- [ ] 7.3 `run.py --phase focused` (10 cases × 3 arms × 1 run, plus separate safety probes) and a directional pilot
      report
- [ ] 7.4 Unit suite and the grader-isolation regression pass; independent review
- [ ] 7.5 Focused run (30 agent runs), only after the owner approves it

## 8. P2 contract (2026-12-28, design B10). Replaces sections 1-7 where they differ
- [x] 8.1 `bench/`: V/S/C arms, canary, sandboxed graders, run records, report, freeze
- [x] 8.2 P2-D04 scored cases, one injection case, separate calibration cases
- [x] 8.3 Unit tests and stub-CLI dry run; Groundwork install step checked offline in scratch profiles
- [ ] 8.4 Prepare the real arms and pass the live canary (downloads and model calls; owner)
- [ ] 8.5 Calibration within an owner-approved cap
- [ ] 8.6 Release rule pre-registered and frozen, then scored runs within an owner-approved cap
