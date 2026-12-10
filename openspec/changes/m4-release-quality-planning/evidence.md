# Evidence: M4 — Release acceptance and first-pass implementation quality (planning)

Sanitized: results, sources and short observations. No transcripts, secret values or account identifiers. Raw evidence stays outside the repository.

- [P1 Material findings M0–M3](#p1-material-findings-m0m3)
- [P2 Coverage of the existing skills](#p2-coverage-of-the-existing-skills)
- [P3 Existing baselines](#p3-existing-baselines)
- [P4 Code read for the owner decisions](#p4-code-read-for-the-owner-decisions)

## P1 Material findings M0–M3

Source: the M0–M3 exit reports and their review files. Catalogue compiled by a read-only Sonnet subagent on 2026-12-07. #23 and W1 were added from the M3 gate review and the M3 delta review dispatch. The "why missed" column is INFERENCE.

| # | M | Defect | Found by | Category | Why missed |
|---|---|---|---|---|---|
| 1 | M0 | Malformed hook output failed open | owner | security/bypass | tested well-formed output and exit codes only |
| 2 | M0 | Isolated install wrote outside the profile | owner | integration/runtime | never diffed `$HOME` before and after an install |
| 3 | M0 | Installed `setup.sh` could not source `profile.sh` | independent review R1 | integration/runtime | tested the repository copy, not the installed copy |
| 4 | M1 | Non-Python pin (`/usr/bin/true`) exits 0, so a mandatory control allows | independent review R2 | security/bypass | tried only the missing-pin case |
| 5 | M1 | Pin that prints (`/bin/echo`) left text before the block decision | independent review R2 follow-up | negative-testing | fixed one variant, not the class |
| 6 | M1 | `reason` skill lacked procedures C05 requires | independent review R2 | requirement-completeness | no per-requirement walk of the diff |
| 7 | M1 | Debug skill skipped hypotheses on an evident bug | acceptance run | self-review | treated the obvious case as exempt |
| 8 | M2 | Stop gate blocked every turn after DONE | independent review R1 | implementation-correctness | no test of the state after completion |
| 9 | M2 | Keyless duplicate or reminder created a new task | independent review R1 | requirement-completeness | tests covered only keyed prompts |
| 10 | M2 | Closed-task check hid an open MATERIAL task | independent review R2 | implementation-correctness | regression from the fix for #9; adjacent paths not retested |
| 11 | M2 | Wakeup reminder archived DONE and created a STANDARD task | acceptance / owner | integration/runtime | no end-to-end resumed-session run |
| 12 | M2 | PR gate: chained `commit && gh pr create` checked against the pre-commit HEAD | owner | security/bypass | did not try the exact chained form agents print |
| 13 | M2 | PR gate: `gh api`, MCP and unresolved `--head` checked against HEAD; check error became a prompt | owner | security/bypass | did not try other PR routes or error paths |
| 14 | M2 | PR gate read the cached upstream, not origin | owner | security/bypass | fixture had no real origin |
| 15 | M2 | Routing misses on phrasing variants | acceptance | integration/runtime | few phrasing variants tried |
| 16 | M2 | `sed -i ''` and `perl -pi -e` read the script as a path (over-deny) | owner | negative-testing | only one argument form tested |
| 17 | M3 | Reviewer treated `## Outcome` lines as unmet requirements | acceptance run 1 | integration/runtime | reviewer never run on a real plan |
| 18 | M3 | Printed runner form was prompted; any `groundwork_tasks.py` was stripped | acceptance run 2 | integration/runtime | did not run the exact printed command |
| 19 | M3 | Runner words mid-command hid a protected write | independent review R1 | security/bypass | no counter-example at other argument positions |
| 20 | M3 | PR read-back forgeable via `--jq`, template or redirect | independent review R1 | security/bypass | no forging attempt against the parser |
| 21 | M3 | Sensitive check via the runner recorded as an operation | independent review R1 | implementation-correctness | compared the raw command with the runner prefix |
| 22 | M3 | Attached short flags bypassed the fix for #20 | independent review R2 | negative-testing | fixed the listed forms only |
| 23 | M3 | A deploy check failing before the merged read-back set BLOCKED | independent review (PR gate) | implementation-correctness | tested only the post-merge order |
| W1 | M3 | Delta review dispatched as `general-purpose`; the live review gate did not count it | review gate | workflow (process) | reviewer type not checked against the gate before dispatch |

Counts for #1–#23:

| Category | Count |
|---|---|
| security/bypass | 7 |
| integration/runtime | 6 |
| implementation-correctness | 4 |
| negative-testing | 3 |
| requirement-completeness | 2 |
| self-review | 1 |

| Finder | Count |
|---|---|
| Independent review | 12 |
| Owner | 6 |
| Acceptance runs | 5 |
| Implementer, before review | 0 |

Incomplete fixes: #5, #10, #14 and #22 were found in round 2 or follow-up, as incomplete fixes of earlier findings.

## P2 Coverage of the existing skills

Read at `9c20901`.

| Category | Status | Evidence |
|---|---|---|
| requirement-completeness | PARTIAL | `skills/validate/SKILL.md` § Before testing step 1 maps tests to requirements; the requirement matrix is only "for a test-heavy change" (§ Done means verified). No walk of each scenario against the diff before review |
| implementation-correctness | PARTIAL | `validate` § Tests worth keeping (behaviour tests, independent expected values). No self-review of state transitions or of what a fix touches |
| negative and failure paths | PARTIAL | `validate` § Tests worth keeping ("meaningful negative tests … fails for the intended reason"). No instruction to enumerate variants or fix the class |
| security and bypass | NOT COVERED for the implementer | Bypass hunting is only in `agents/reviewer.md` § Review ("security problems"); `rules/core.md` § Safety is about the agent's own actions |
| self-review against acceptance criteria | PARTIAL | `rules/core.md` § Route ("after your own checks pass") and § Material work is tracked (run the declared commands). No check of each criterion |
| integration and runtime | PARTIAL | `validate` § Ladder ("Mocks and unit tests never prove runtime behaviour"). Nothing about the installed copy, printed commands or a resumed end-to-end run |
| `skills/reason` | Adequate for its scope | § Method, § Citations; no finding came from read-only reasoning |
| `skills/debug` | PARTIAL for G3 | § 5 adds one regression test; no sibling variants |

## P3 Existing baselines

| Milestone | What exists | Source |
|---|---|---|
| M0 | Base context, runtime sessions, cost | `docs/GW3-M0-EXIT-REPORT.md` |
| M1 | With and without the skill: debug 6/10 and validate 6/9 without it, passing with it; plain Claude Code wrote 3 source files before approval, against 0 with Groundwork | `docs/GW3-M1-EXIT-REPORT.md` |
| M2 | Review rounds; A1 output tokens 23,754 (M1 build), 19,946 and 17,156 (M2); hook latency overhead | `docs/GW3-M2-EXIT-REPORT.md` |
| M3 | `task.first_pass` and `telemetry/task_metrics.jsonl` exist; tokens `unknown` there | `docs/GW3-M3-EXIT-REPORT.md` |

UNKNOWN:
- There is no first-pass reviewer approval rate across tasks.
- There is no plain Claude Code arm for defect rates.

## P4 Code read for the owner decisions

| Claim | Source |
|---|---|
| A declared command started at the beginning or after `;`/`&&`, followed only by `&&`, takes the tool's exit status | `hooks/groundwork_task_gate.py:1081-1097` |
| PR record holds `{repo, number, url, head}`; head set when the PR gate validates | `hooks/groundwork_task_gate.py:1726` `record_pr` |
| A read-back at another head does not meet the outcome | `hooks/groundwork_tasks.py` `outcome_state` |
| The live review gate counts only Agent calls whose `subagent_type` or `name` matches "review" | `~/.claude/hooks/require_material_review.py` `is_review_call` (live profile, outside the repository) |
