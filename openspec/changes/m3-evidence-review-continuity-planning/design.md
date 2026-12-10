# Design: M3 — Evidence, review and continuity

See `proposal.md` for why. Specs: `verification-evidence`, `review-quality`, `external-outcome`, `resume-continuity`, `task-note`, `task-status`, `quality-metrics`.

- [Context](#context-verified-2026-12-07)
- [Decisions](#decisions)
- [Component contract](#component-contract)
- [Owner decisions](#owner-decisions-2026-12-07)
- [Auto mode compatibility](#auto-mode-compatibility)
- [Blueprint traceability](#blueprint-traceability)
- [Risks / Trade-offs](#risks--trade-offs)
- [Migration plan](#migration-plan)

## Context (verified 2026-12-07)

Source: repository read at `c4caeeb` (branch `gw3/m3-evidence-continuity`), summarized in `evidence.md` § P1. Everything M3 builds on exists:

| Area | Existing code | Gap |
|---|---|---|
| Declared verification | `groundwork_task_gate.py:1048` `verification_match`; `groundwork_tasks.py:923` `record_verification`, `:954` `evidence_state` | Compound runs "masked" and not recorded; a pass clears `failures`; run history capped |
| Review | `groundwork_tasks.py:1357` `record_subagent_review` (first report per `agent_id`), `:1324` `MAX_REVIEW_ROUNDS = 2`; `agents/reviewer.md` | No first-pass record; no citation check |
| PR / external | `groundwork_task_gate.py:1631` `record_pr` (URL only); `groundwork_tasks.py:56` AWAITING_EXTERNAL; `:1562` `completion_problems` | No PR identity or read-back; DONE does not check outcomes |
| Continuity | `hooks/groundwork_brief.py` (Stop, PreCompact, SessionStart); `groundwork_tasks.py:1774` `open_task_lines` | Brief has no task state; resume is advisory text |
| Note | `groundwork_tasks.py:1408` `note_ref_problem` (exists, readable, key present) | No read-back of content, vault or redaction |
| Telemetry | `hooks/groundwork_telemetry.py` (per turn and per tool call) | No task key, outcome, review, first-pass, elapsed, source/unknown |
| Hook events | `hooks/hooks.json`: PreToolUse, PostToolUse, PostToolUseFailure, PreCompact, SessionStart, Stop, SubagentStart, SubagentStop, TaskCompleted, UserPromptSubmit | No new event type needed (INFERENCE; task 1 verifies payloads) |

## Decisions

1. **Trusted check runner, not command parsing or a new execution framework (safeguard S1).** C06 allows check identity and exit status "via supported tool results or trusted check scripts". `groundwork task check <KEY> -- <cmd>` is a thin pass-through in the existing task CLI: it runs the declared command once as a child process with stdin, stdout and stderr inherited unchanged, takes the command's actual exit status, records it through the existing `record_verification` (`{cmd, ok, exit, fp, ts, source: runner}`) and exits with that same status. No retries, scheduling, timeouts of its own, output capture or configuration. It works in any compound command because the process records its own result. Standalone declared runs keep the M2 PostToolUse capture unchanged. The runner cannot bypass a control: the declared command is parsed into argv and executed without a shell (declared commands are already simple commands, `groundwork_tasks.py` `_simple_command`); the push guard and the task gate treat `groundwork task check <KEY> --` as a command wrapper, like `env` and `sudo` today (`block_protected_push.py` `WRAPPERS`), so every PreToolUse check sees the inner command; an undeclared command is refused. Rejected: rewriting the tool input in PreToolUse (`updatedInput`) — a hook that changes input leaves auto mode without a verdict (observed 2026-12-07 on `archive_session`: "a hook changed this call's input after auto mode reviewed it"); a general Bash parser (non-goal).
2. **Unattributed compound runs are unknown (safeguard S2).** Without the runner, a declared command inside `;`, `|` or `||` is recorded as `{cmd, ok: null, attributed: false}` whatever the compound's exit status, because that status does not belong to the declared command. Groundwork never infers an individual command's success or failure from an ambiguous compound result. An unknown run never counts as a pass or as a first-pass failure; `show` and status list it as unknown with the runner command to get a real result. The M2 carry-over (a failed declared run inside a compound command recorded as a failure) is met through the runner, which records the command's own status.
3. **Durable first-pass record.** `task.first_pass` is append-only and uncapped: `{kind: verification|review, ref, fp, ts}`. A verification entry is added for the first failing attributed declared run (runner or standalone) after approval at each fingerprint; an unknown run adds none (decision 2); a review entry for every valid review with Must-fix > 0. Repair adds evidence but never removes an entry. Exposed in `show`, status and metrics.
4. **Reviewer citation check through the reviewer definition.** `agents/reviewer.md` adds: for each critical external claim in the change or plan, open the cited source and give a short supporting quote or observation; a conclusion not supported by its source is a MUST_FIX; mark observation, inference, assumption and uncertainty. The REVIEW RESULT block is unchanged, so capture is unchanged. Proven by a seeded misleading-source fixture. No hook parses citations (C07: no claim scanner).
5. **Declared outcomes (OD2).** An opened, validated PR moves the task to AWAITING_EXTERNAL; it is not DONE. DONE requires the applicable merge, deployment and runtime verification, and the verified note (blueprint C07 outcome 5, C08, T10). The plan's `## Outcome` section lists what applies: `pr: merged` (the default when a PR route is used), `check: <command>` for each deployment or runtime verification. A plan for a task with no PR and no deployment declares none, and DONE needs the verified note and the M2 evidence only. Each outcome needs observed evidence:
   - PR (safeguard S3, all required PRs across repositories): `record_pr` appends `{repo, number, url, head}` to `task.prs` for every PR the task opens, in any repository; `head` is the commit the PR gate validated. The plan may list required PRs in other repositories as `pr: <owner>/<repo>`. Read-back is the PostToolUse output of `gh pr view <number> --repo <repo> --json number,state,headRefOid,mergedAt,url` matching a recorded PR by repository and number. A PR outcome is met when every recorded PR and every declared repository has a read-back with `mergedAt` set and `headRefOid` equal to the recorded head.
   - Check: the declared command passing at or after the PR read-back, recorded like a verification.
   AWAITING_EXTERNAL → VERIFYING and DONE require every declared outcome met. A PR that is open but not merged, or a deployment check not yet passed, leaves the task AWAITING_EXTERNAL; a failed check sets BLOCKED; neither is DONE (T10). MCP PR read-back is accepted only if task 1 confirms a tool that returns the same fields.
6. **Resume binds to the ledger, not the brief.** The brief snapshot gains `task`, `status`, `approval revision`, `fingerprint` as data. SessionStart (startup, resume, compact) renders, for the bound or single open task: the ledger status, whether the current fingerprint matches the last evidence, and repository changes since the last snapshot (HEAD, branch, dirty files). Gates already read only the ledger (no gate or Stop hook reads the brief: `evidence.md` § P1), so a stale brief cannot authorize writes; tests make this explicit. Approval stays valid until cancel, revoke or replacement (M2 revision 3); M3 does not add expiry on HEAD drift.
7. **Note read-back at completion.** `note_ref_problem` is extended. The note must:
   - be under the vault the task's repository maps to (OD3, safeguards S4 and cross-vault isolation). Configuration follows the `GROUNDWORK_REVIEWERS` precedent (`groundwork_tasks.py:1327`): local environment variables in the owner's own Claude Code settings `env`, never in the repository. `GROUNDWORK_NOTE_VAULTS` = `name=path` entries separated by `;`; `GROUNDWORK_NOTE_VAULT_MAP` = `repo-path-prefix=name` entries separated by `;`, with `*=name` as the default. Verified completion requires both to be set and valid: every vault path exists, the task's repository maps (longest prefix) to exactly one configured vault, and the note is under that vault. Missing or invalid configuration refuses completion with the reason; it is never treated as "any path". `groundwork doctor` lists the vaults registered in Obsidian's registry (`~/Library/Application Support/obsidian/obsidian.json` on macOS) read-only;
   - contain no path of another configured vault and no `obsidian://` link naming another vault (cross-vault leakage);
   - contain the task key and the sections `Outcome`, `Evidence`, `Decisions`, `Limitations` (heading text, case-insensitive);
   - name the final commit (12-character prefix) or the PR URL from the ledger;
   - have an mtime after the last evidence entry;
   - contain no secret pattern from the existing M0 guard patterns.
   Each failure is a named completion problem. If the vault is unavailable, completion is refused and the task stays DOCUMENTING.
8. **Status from the ledger only.** `/groundwork:status` is a skill that runs `groundwork task status [KEY]` and reports its output. No hook, no new state.
9. **Metrics from the ledger and the transcript.** On each terminal transition (DONE, CANCELLED, BLOCKED, PARTIAL at Stop) a record is appended to the existing telemetry directory: `{key, tier, outcome, elapsed_s, verifications {passed, failed, unattributed}, review_rounds, first_pass, owner_prompts_after_approval, compactions, tokens}`. Each value has `source` (ledger, transcript, hook) or is `unknown`. Tokens are summed from transcript `usage` fields only if task 1 confirms they exist; otherwise `unknown`. No cache, quota or accuracy figures.
10. **A fresh reviewer for each round (OD1).** Each review round is a new `groundwork:reviewer` dispatch. Reusing a reviewer through `SendMessage` is not counted (capture keeps the first report per `agent_id`, unchanged) and is denied at PreToolUse when the target is a recorded reviewer `agent_id`, with the message "dispatch a fresh groundwork:reviewer for the next round". A deny, not an input change, so auto mode is unaffected. The plan and validate skills say the same. Task 1.5 confirms the `SendMessage` payload field that names the target.
11. **Review packet for evidence inspection (safeguard S5).** The existing SubagentStart hook for an allowlisted reviewer (`groundwork_task_gate.py` `on_subagent_start`) also writes a review packet in the repository's git directory (see Implementation notes): the diff from the task's base commit to the working tree, the task's verification entries (command, result, exit, fingerprint), recorded PRs and read-backs, first-pass entries and the note path. It injects the packet path next to the fingerprint. The reviewer reads it and the cited files with its read-only tools (Read, Grep, Glob, unchanged). No new hook, no write tool for the reviewer.

## Component contract

| # | Component | Inputs | Outputs | Tests |
|---|---|---|---|---|
| 1 | Check runner | `KEY`, declared command | verification entry through `record_verification`, exit status and output unchanged | runner inside `cmd \| tail`, `cmd; x`, `cmd \|\| x`; undeclared command refused; output byte-identical to a direct run; fingerprint recorded |
| 2 | Unattributed runs | PostToolUse/PostToolUseFailure on a masked declared command | entry with `ok: null, attributed: false` | masked failure recorded and never a pass; masked success `ok: null` |
| 3 | First-pass record | failing run, MUST_FIX review | `task.first_pass` | entry survives later pass, re-review approve and the evidence cap |
| 4 | Reviewer citations | `agents/reviewer.md` | MUST_FIX on unsupported conclusion | seeded stale-source fixture; definition still read-only (installer check) |
| 5 | Outcomes | `## Outcome`, PR record, read-back output | AWAITING_EXTERNAL/VERIFYING/DONE guards | opened PR → AWAITING_EXTERNAL, never DONE; head mismatch refused; merge required by default; failed check BLOCKED |
| 10 | Fresh reviewer | PreToolUse `SendMessage`, recorded reviewer ids | deny with next action | `SendMessage` to a reviewer denied; to another agent allowed; fresh dispatch recorded |
| 6 | Resume | ledger, brief, git state | SessionStart task block | forced compaction resumes the right task; another task's approval not reused; stale brief authorizes nothing |
| 7 | Note read-back | note path, ledger, `GROUNDWORK_NOTE_VAULTS`, `GROUNDWORK_NOTE_VAULT_MAP` | completion problems |
| 11 | Review packet | SubagentStart, ledger, git | packet file, injected path | packet lists diff, verifications, PRs, note; reviewer tools unchanged | missing section, wrong vault, stale note, secret pattern, missing commit/PR each refused; good note accepted |
| 8 | Status | ledger | concise status text | output matches `show` for open, awaiting, blocked, done |
| 9 | Metrics | ledger, transcript | metrics record | values reconcile with ledger; absent data `unknown`; corrected defect still counted |

## Owner decisions (2026-12-07)

- **OD1:** a fresh independent reviewer for each review round; no reviewer reuse through `SendMessage` (decision 10). M2 Limitation 14 is resolved by prevention, not by counting resumed reports.
- **OD2:** an opened validated PR means AWAITING_EXTERNAL. DONE requires the applicable merge, deployment, runtime verification and verified note (decision 5).
- **OD3:** vault roots discovered from the owner's Obsidian configuration and confirmed by the owner (work and personal), kept in local configuration only (decision 7).

### Implementation safeguards (owner, 2026-12-07, on approval)

- **S1** The runner cannot bypass approval or security controls (decision 1).
- **S2** No individual result is inferred from an ambiguous compound result; unknown is recorded as unknown (decision 2).
- **S3** Completion evidence covers all required PRs across repositories (decision 5).
- **S4** Valid vault configuration is required for verified completion; no cross-vault leakage (decision 7).
- **S5** The independent reviewer can inspect the actual supporting evidence while staying read-only (decision 11).
- Additional: preserve native Auto mode compatibility; reuse existing mechanisms; the runner records actual command results and is not an execution framework (decision 1).

## Auto mode compatibility

- No hook rewrites tool input (`updatedInput` is not used); M3 hooks only allow, deny with a reason, or add context.
- No new owner asks after approval. The runner is an ordinary Bash command, judged by native auto mode like any test command.
- New denials (reviewer reuse, unmet outcomes at completion) carry the next action, so the agent recovers without the owner.
- Acceptance runs (tasks 9.3–9.5) run in auto mode and record owner prompts after approval (target 0).

## Blueprint traceability

| Blueprint item | Spec | Tasks |
|---|---|---|
| §6 M3 step 1 (C05/C06 validators, reviewer) | verification-evidence, review-quality | 2, 3 |
| M2 carry-over: compound validation failure | verification-evidence | 2.2 |
| §6 M3 step 2 (PR/awaiting/continue) | external-outcome | 4 |
| §6 M3 step 3 (brief, resume binding) | resume-continuity | 5 |
| §6 M3 step 4 (Obsidian read-back, status) | task-note, task-status | 6, 7 |
| §6 M3 step 5 (telemetry) | quality-metrics | 8 |
| T09 (note absent, unsupported claim, bogus citation) | task-note, review-quality | 3, 6 |
| T10 (PR/deploy pending, runtime failed) | external-outcome | 4 |
| T11 (compact/resume, no cross-task reuse) | resume-continuity | 5 |
| T12 (evidence review, BLOCKED/PARTIAL, note readback, redaction) | task-note, review-quality | 3, 6 |
| T13 (first-pass finding retained, honest blocker) | verification-evidence, review-quality | 2, 3 |
| T14 (metrics, missing values) | quality-metrics | 8 |

## Risks / Trade-offs

- **The agent may not use the runner.** Then compound runs are unattributed: a failure is still recorded, but a pass is not, so the agent must rerun standalone or with the runner. This costs a rerun, not safety. The plan and validate skills name the runner.
- **Read-back depends on `gh` output.** In fixtures `gh` is a stub; the stub must return the JSON fields. Desktop's Bash PATH can shadow a stub (M2 run 2), so fixtures use an absolute stub path or a repository-local wrapper.
- **Note content checks are structural.** They prove required sections and links, not quality. C08 says a heading check alone is not proof of quality, so the reviewer also reads the note when the task declares one (component 4 instructions).
- **Ledger schema 4.** Additive fields only; old records read with defaults. Records written by M3 are refused by M2 code (unknown schema), so rollback restores the migration backup.

## Migration plan

1. Schema 4 migration with backup, as in M2 (additive: `first_pass`, `prs`, `pr_readbacks`; history kept). The first save of a schema-3 record keeps `<KEY>.schema3.bak`.
2. Reinstall the isolated profile; live `~/.claude/settings.json` sha256 prefix `035b131011995435` checked unchanged.
3. Rollback: reinstall the M2 build (`c4caeeb`) and restore the ledger backup taken at migration. M2 code treats a record with an unknown schema as untrusted and refuses it (`groundwork_tasks.py:285`), so schema 4 records must not be left in place for an M2 build. Tested in task 9.

## Implementation notes (2026-12-07)

Choices made while implementing, within the decisions above. Each is covered by `tests/test_evidence_continuity.py`.

- **Runner (decision 1).** `groundwork task check <KEY> -- <cmd>` extends the existing `check` subcommand: with `--` it runs the command, without it `check` is unchanged. It accepts the plan's `## Verification` commands and its `check:` outcomes. The task gate strips the runner prefix in `strip_wrappers` (`_runner_command`), so every PreToolUse check, including the `task approve` denial and the protected-path check, sees the inner command. Before this, a runner-wrapped edit, commit or PR before approval was allowed and a runner-wrapped ledger removal was exempt as a task CLI call (counter-examples failed on the M2 code). The push guard already inspects every `git` word in a segment, so it denied runner-wrapped pushes without a change; the tests pin that.
- **Unknown runs (decision 2).** Stored in `evidence.unattributed`, apart from `evidence.verifications`, so they never decide a check, never evict an attributed run from the capped list and never count as work after approval. `verification_status` (M2 interface) still reports them as `masked`; `verification_match` distinguishes `unknown` (ran as declared, own status not observable) from `masked` (extra arguments).
- **First pass (decision 3).** Only attributed failing runs (runner or standalone) after approval add an entry, consistent with decision 2.
- **Outcomes (decision 5).** `## Outcome` lines: `pr: merged`, `pr: <owner>/<repo>`, `check: <command>`. A PR in another repository is found in that repository's ledger under the same task key (the PR gate there records it); with none, the outcome is not met. Edges VERIFYING → AWAITING_EXTERNAL and DOCUMENTING → AWAITING_EXTERNAL are added so a PR opened after the checks moved on is still recorded as awaiting. DOCUMENTING and DONE both require the outcomes. A failed `check:` outcome sets BLOCKED. `check --external-done` is kept and only advances when the read-backs meet the outcome.
- **Fresh reviewer (decision 10).** `SendMessage` is denied when `to` or `recipient` names a recorded allowlisted reviewer `agent_id` (with or without the `agent-` prefix). A reviewer addressed by a custom name is not matched; its report is still not counted (first report per `agent_id`).
- **Review packet (decision 11).** Written to `<git dir>/groundwork/review-<KEY>-<agent>.md` instead of the Groundwork state directory: never tracked and outside the fingerprint. In a normal clone the git directory is inside the repository; in a linked worktree it is the main repository's `.git/worktrees/<name>`, outside the worktree.
- **Note (decision 7).** `groundwork task vaults` prints the configured vaults, the map and Obsidian's registered vaults; `groundwork doctor` shows it under "Task notes". The secret check reuses `scripts/groundwork_copilot.py` `_SECRET_PATTERNS` and `_KEY_BEGIN`, without the free-text `authorization:` pattern, which matches prose. Freshness compares the note's mtime with the latest verification or review.
- **Metrics (decision 9).** Written to `telemetry/task_metrics.jsonl` at DONE, CANCELLED and BLOCKED (PARTIAL recorded as the outcome). The ledger transition has no transcript, so tokens, owner prompts after approval and compactions are `unknown`. `groundwork_report.py` adds a "Task quality" section to the Markdown snapshot when records exist.
- **Outcome lines at review (found by the CLI acceptance run).** A reviewer read `pr: merged` and `check:` as unmet requirements and returned MUST_FIX before any PR could exist, so the PR gate held the PR. `agents/reviewer.md` and the review packet now state that Outcome lines are checked by Groundwork after the PR is opened and are not review findings.
- **Runner form printed by Groundwork (found by the CLI acceptance run).** `python3 <installed groundwork_tasks.py> check KEY -- <cmd>` was asked as touching Groundwork's hooks, because the protected-path check scanned the runner's own words. The check now ignores the runner's words and still checks the wrapped command. The runner prefix is stripped only for the installed CLI or launcher (`_task_cli`), not for any file named `groundwork_tasks.py`.
- **Independent review round 1.** Three MUST_FIX fixed, each with counter-examples that failed first: the runner prefix is removed only where the command starts (runner words mid-command no longer hide a protected write); a PR read-back is taken only from a lone `gh pr view … --json` with no `--jq`/`--template`, stdout redirect or other segment; a declared check run through the runner is compared with the declared commands without the runner words, so it is not recorded as a sensitive operation.
- **PR-gate review.** A failing `check:` outcome run before the merged read-back set BLOCKED. A `check:` outcome is now pending until every required PR is read back as merged at its validated head: a run before then neither fails nor meets the outcome, and the status points to the merge read-back instead of the check. A failure after the merged read-back still sets BLOCKED.
- **Status (decision 8).** `skills/status/SKILL.md`; `groundwork task status <KEY>` adds owner action, PRs with read-back state, first-pass failures and unknown runs.
