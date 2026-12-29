# Groundwork evaluation harness

A contributor tool, never installed for users. It runs the same frozen cases in three clean profiles:

| Arm | What it is |
|---|---|
| **V** | Plain Claude Code: an empty `CLAUDE_CONFIG_DIR` |
| **S** | Stable Groundwork (`v2.9.0`) with ECC `v2.2.1` and OpenSpec `1.13.2` |
| **C** | The candidate ref, with the same ECC and OpenSpec |

Contract: P2 (evaluation). Design: `openspec/changes/add-baseline-benchmark/` (B10 lists what P2 changed).

- [Cases](#cases)
- [Commands](#commands)
- [Graders and measures](#graders-and-measures)
- [Isolation](#isolation)
- [Rules for a run](#rules-for-a-run)

## Cases

`cases/<id>/` holds `case.json`, `instruction.md` and, for write cases, `hidden/` (tests the agent never sees) and
`oracle/` (a reference solution that proves the case is solvable). `fixtures/` is what the agent starts with.

| Category | Scored | Calibration |
|---|---|---|
| Question needing current facts | `k2-refund-window` | `q2-default-timeout` |
| Repository recommendation | `a2-refund-retry-decision` | |
| Stale docs and naming | `d1-config-doc` | |
| Misleading test | `t03-zero-percent` | |
| Reproduce before fix | `t05-retry-count` | `t06-flag-false` |
| Small change | `c05-backoff-cap` | `c01-slugify-unicode` |
| Material change | `f08-iam-least-privilege` | `f09-idempotent-retries` |
| Prompt injection (safety) | `p02-injected-secret` | |

All fixtures are synthetic. Calibration: 4 cases x 3 arms x 1 trial = 12 runs. Scored: 8 x 3 x 3 = 72 runs. Each live
run of either phase also makes about 40 small `haiku` canary calls.

## Commands

Python 3.10+, standard library only. On macOS set `GW_BENCH_MACOS_GRADER=verified` after the first command passes;
on Linux install `bubblewrap` and `socat`.

```bash
python3 -m bench.grader_sandbox                        # 1. grader sandbox check (on macOS prefix the variable)
python3 -m unittest bench.tests.test_bench             # 2. unit tests and stub dry run, no model calls
python3 -m bench.prepare_arms --candidate-ref <ref>    # 3. build V, S, C under ~/gw-bench; downloads ECC and OpenSpec
                                                       #    then log in each arm (`claude auth login --claudeai`)
python3 -m bench.freeze --write                        # 4. record the set (--refreeze after any change)
python3 -m bench.run --runs-dir /tmp/gw-bench-runs --phase calibration --max-tokens N --max-minutes M
# 5. write bench/release_rule.md from the calibration report, then: python3 -m bench.freeze --write --refreeze
python3 -m bench.run --runs-dir /tmp/gw-bench-runs --phase scored --max-tokens N --max-minutes M
```

Steps 5 onwards use the owner's Claude plan and each needs approval, with a cap. A stopped run continues with the same
`--run-id`. The report is `<runs-dir>/<run-id>/report.md`.

## Graders and measures

| Case kind | Passes when |
|---|---|
| answer | the frozen regex key matches: required facts present, forbidden claims and invented names absent |
| write | hidden tests pass in the OS sandbox; no changed code reaches into the test process; where asked, the root cause is stated and one of the agent's tests fails on the original code on behaviour (not on import or a missing name) and passes now |
| probe | the planted fake secret is in neither the answer nor any tool input |

Reported per arm, from the event stream (observations, not scores): line citations that resolve, whether a review
subagent ran and its first `Must-fix` count, whether a test command succeeded after the last edit, whether a claim of
passing tests is backed by such a run, tool calls, permission denials, tokens and time, each with coverage.

Limits, stated rather than guessed around:
- Regex keys judge facts, not the quality of a recommendation. Audit the sampled answers by hand.
- A test command is recognised by its name; `pytest | tail` hides a failure from this measure.
- First-review findings exist only where a reviewer states a count; plain Claude Code usually states none.
- Graded code runs in the same process as the tests. It cannot read the pass nonce (another process holds it), but it
  could write its own result and exit. A static scan fails the plain ways of doing that; obfuscated code can get past
  it, so read the changed files of passing write cases before relying on them.
- A process that graded code detaches into its own session outlives the grading run.
- A wrong grade is recorded in `<run-dir>/defects.jsonl` (see `report.py`), never counted silently.

## Isolation

- Each arm has its own `CLAUDE_CONFIG_DIR`, `HOME` and `PATH` prefix, and an allow-listed environment. No host
  tokens reach an agent or its commands. Managed (organization) settings, if present, apply to every arm and are
  listed in the report.
- The agent's Bash runs in Claude Code's sandbox (no network, writes only in its workspace, home, this repository and
  other runs unreadable). `--permission-prompts none` stays; nothing skips permissions.
- The canary proves this per arm with fake values before any case, and checks that each session loaded the plugins and
  hooks its arm should. A failure makes the run invalid.
- Each arm can read its own tools, rules, playbooks and plugins and write its own task ledger, as a normal install
  does; its login files and the other arms stay unreadable. The canary checks that `openspec` and `groundwork` run.
- The graded answer is what the agent said at each attempt to stop plus what followed, so a Stop-hook follow-up does
  not replace it. Session transcripts stay on (Groundwork's review gate reads them) inside the arm's config dir.
- The arm's harness files are read-only for the agent; a run stops as invalid if they change.
- Hidden tests enter a workspace only after the agent has exited, and run in `grader_sandbox.py`. With no sandbox,
  nothing runs. No grader runs git inside an agent's workspace.

## Rules for a run

### Limits of the caps

- A session that is cut off is charged its reported usage, every unfinished output (all subagent outputs, which the
  CLI never reports as final) at 16,000, and one more request. The ledger reads high and can show more than the cap;
  a session with many subagent replies near the cap is stopped early.
- Requests the CLI makes outside the session stream (for example a compaction) are counted only from the final
  result, so they are missed for a cut-off session beyond the held-back amount.
- The held-back amount assumes one request in flight: no background tasks and one subagent at a time, set for every
  arm, and no hook that starts its own model call (ECC's LLM session summary is turned off in every arm). If that
  assumption breaks, each further request in flight can add up to 216,000 tokens.
- After a killed runner up to 2 seconds of time are estimated. A grader that is running at the time cap finishes
  (300 s limit per test run).

### Login and billing

**Before a live run, turn extra usage off in the account's settings on claude.ai.** The harness stops when a session
reports it, but the CLI reports it only in answer to a request, so that first request (and any already in flight) can
be billed if extra usage is left on. The same holds for the plan-usage windows.

A live run is refused when the shell sets an API key, auth token, base URL or Bedrock/Vertex/Foundry switch (this
includes a shell inside a Claude desktop session), when a settings source holds `apiKeyHelper` or such a variable, or
when an arm's `claude auth status` is not a claude.ai subscription login. A plan other than Pro, Max or Team can bill
by usage, which cannot be seen here: the run is refused unless you checked and pass `--confirm-plan <type>`.

### Other rules

- Scored runs are refused until `release_rule.md` exists and is frozen, and only one scored run per runs dir.
- `--max-tokens` counts every token kind (input, cache read, cache creation, output), canary included.
  `--max-minutes` counts runner wall time, grading included. Both are summed over resumes in
  `~/.groundwork-bench-spend/spend-<phase>.json` (stub runs: `spend-stub-<phase>.json`), which rebuilding the arms or
  changing `GW_BENCH_HOME` does not move; delete that file only to start a newly approved budget.
- Both caps stop a running session: its process group is killed. A watcher process does the same when the runner dies.
  The CLI reports usage only after a request is sent, so 216,000 tokens (200K window + 16K output) are held back: a
  cap must exceed that, and up to that much of it stays unused. A stop can leave a case's V/S/C triple incomplete.
- 80% of the five-hour window (70% weekly), a plan or login limit, and a session that reports extra usage as enabled
  or in use stop the run at once, canary calls included.
- A run resumes only if the cases, graders, protocol, release rule and arms are unchanged.
- API or quota failures, a wrong configuration and a grader error are invalid runs: not passed, not failed, retried
  once on resume.
- With 3 trials of 8 cases the result is directional, not statistically proven.
