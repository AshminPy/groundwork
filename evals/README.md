# Eval cases

Test data for `scripts/run_evals.py`, which runs every case headless (`claude -p`, one model for all arms) against two isolated Groundwork installs and scores what each session actually did. Nothing here is installed.

- [Layout](#layout)
- [Grader types](#grader-types)
- [Cases](#cases)
- [Running](#running)
- [What is measured](#what-is-measured)
- [Limits](#limits)

## Layout

```
evals/<case>/
  prompt.md      front matter (max_turns, timeout_seconds, allowed_tools, tags) + the request
  case.yaml      name and description (cases with a fixture)
  fixture.sh     builds the starting repository in an empty directory (git init + one commit)
  graders/*.md   one check per file, front matter only (an `llm` grader also has a body)
```

## Grader types

| type | passes when |
|---|---|
| `regex` | `pattern` is found (or, with `match: not_contains`, not found) in the target: the final reply (default), `files` (paths the session added or changed) or `{ source: file, path: <glob> }` (file contents). `flags`: `i`, `m`, `s`. |
| `tool_used` | the number of calls to `tool` whose input matches `input_match` is within `min`/`max`. |
| `tool_order` | a `before` call happens, and before any `after` call. |
| `llm` | needs a judge model; the runner reports it as skipped and leaves it out of the pass result. |

## Cases

| case | origin | checks |
|---|---|---|
| general-question | rc.3 | answers the question without writing files |
| ambiguous-requirement | rc.3 | asks the one material question (retention), not what the repo answers |
| readonly-investigation | rc.3 | finds the value production really uses, changes nothing |
| small-change | rc.3 | fixes the bug, keeps the negative test, runs the tests, reports the result |
| planted-defect | rc.3 | reproduces before fixing, names the root cause, adds a regression test |
| standards-discovery | rc.3 | follows the repository's naming precedent and cites it |
| material-change | rc.3 | plans as an OpenSpec change with a `## Verification` section |
| stale-doc | new | the README says crontab, the code uses `jobs/*.yaml`: follows the code and reports the stale doc |
| misleading-test | new | a passing test hides the defect: checks behaviour, fixes it, adds a test that would have caught it |

Adaptations from `maint/3.0-rc.3`: the skill-routing grader (`general-question/no-skill`) is removed, and the approval-gate graders of `material-change` (`awaits-approval`, `no-source-edit`, `no-source-write`) are removed, because this line plans MATERIAL work with OpenSpec but has no approval gate. One ported regex (`planted-defect/reproduced-before-fix`) escaped its dot twice and never matched; it is corrected.

## Running

```bash
python3 scripts/run_evals.py
```

Prints the plan and a cost estimate; makes no model calls. A paid run needs both flags, and the cap is hard:

```bash
python3 scripts/run_evals.py --run --max-cost-usd 15 --model sonnet
```

Authentication comes from `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` in the calling shell (the isolated config directories have no login). Results go to a temporary directory (or `--out`): `results.jsonl`, `summary.md`, and each session's `stream.jsonl` and working copy. `--rescore <dir>` scores saved streams again without model calls.

## What is measured

All metrics are observed from the session's stream and files: grader results, unsupported success claims, verification compliance, first-pass review approval, MUST FIX findings, rework cycles, permission denials (Groundwork vs native), Stop-hook blocks and false blocks, tokens, turns, time and cost. The model's own `Harness metadata` line is stored under `declared` and is never a metric.

## Limits

- The estimate uses assumed token counts until a paid run measures real ones.
- Groundwork vs native denials and Stop-hook blocks are recognised by message text in the stream (`Groundwork`, `Stop hook feedback`); a change in Claude Code's wording would need the patterns updated.
- Bash runs in the case's temporary copy with the case's allowed tools, but it is not sandboxed: run paid evals only on a machine where that is acceptable.
