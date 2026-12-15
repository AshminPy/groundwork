# GW-1 Phase A baseline: owner interruptions, 2026-12-07T22:00Z .. 2026-12-14T22:00Z

Measured with `python3 measure_interruptions.py --since 2026-12-07T22:00:00 --until 2026-12-14T22:00:00`.
Sources: local transcripts (`~/.claude/projects`), the `permissionDecision` recorded on every tool result, and
the Groundwork telemetry log for the installed version. Read-only.

Scope note: the intake checklist attached to GW-1 (machine sizing, networks, state storage, secrets, exposure,
removal) is for infrastructure work and does not apply to this task. The sandbox is out of scope.

## Totals by installed version

| Version | Tool calls | Owner prompts | Blocks |
|---|---|---|---|
| 2.6.0 / M0 | 1,059 | 76 | 104 |
| 3.0.0-rc.1 | 2,133 | 148 | 78 |
| 3.0.0-rc.2 | 5,800 | 363 | 103 |
| 3.0.0-rc.3 | 1,371 | 32 | 67 |
| All | 10,363 | 619 | 352 |

## Where owner prompts come from (all versions)

| Source | Prompts | Share |
|---|---|---|
| Groundwork task gate "ask" | 520 | 84% |
| Native rules or mode | 99 | 16% |

## Top Groundwork prompt reasons whose check is the same in M0

| Reason | Prompts (week) | 2.6 / M0 | What the commands were | Verdict |
|---|---|---|---|---|
| touches Claude Code settings, hooks or ledger | 163 | 31 | read-only `sed -n`, `find`, `cmp`, `cut`, `sort`, `python3` reads of `~/.claude` | mostly unnecessary: read-only |
| nested Claude Code session | 135 | 20 | `claude plugin test` 57, `claude plugin validate` 49, `claude --version` 10, `claude -p` 5 | mostly unnecessary, except `claude -p` and possibly `plugin test` |
| credential access | 108 | 6 | ansible with key files 57, `gh auth status` 15, `gcloud auth print-access-token` 15, `gh auth switch` 5, `gcloud auth list` 2, `aws configure list-profiles` 4 | mixed: status and list commands unnecessary; token printing and key use genuine |
| script written and run / eval inside a script | 57 | 8 | the repository's own `setup.sh`, scratch scripts | mostly genuine (code the gate cannot see) |

Native prompts (99) mostly occurred under rc.1, where native rules and the rc mode were different; under M0 they
were 4 in the window.

## Blocks under 2.6 / M0 (104)

| Mechanism | Count | Cause |
|---|---|---|
| Stop review gate | 84 | one loop on 2026-12-14: background reviewer reports not read (fixed by PR #111, not yet installed) and only the latest reviewer counting across tasks |
| Stop reply-format check | 5 | reply missing a section |
| git-guard.sh | 5 | merge (operator-only), two `rm -rf` of scratch dirs, two long heredocs it could not parse |
| Groundwork gate deny | 3 | PR description gate |
| push guard | 2 | protected-branch push from the wrong folder, long command mentioning push |
| native permission rule | 2 | |
| Stop brief | 2 | |
| ECC gateguard | 1 | |

## Limits

- An owner-approved prompt is counted from `permissionDecision.source` (`user_temporary`, `user_reject`, or
  `user_permanent` without a matching rule). UNVERIFIED that every prompt shown is recorded this way.
- Version attribution uses the nearest earlier telemetry event of the same session.
- Most of the week ran rc.1–rc.3; the M0 sample is 1,059 tool calls.
