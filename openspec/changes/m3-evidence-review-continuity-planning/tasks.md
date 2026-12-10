# Tasks: M3 — Evidence, review and continuity

Order is binding: each group starts after the previous group's verification passes. Each task: smallest change, focused test first (a counter-example that fails on the current code), then the change. Two failed fix attempts on one problem → stop and report.

## 0. Approval

- [x] 0.1 Owner decisions OD1–OD3 recorded (design § Owner decisions, 2026-12-07)
- [x] 0.2 Independent review of this planning change; owner approved with safeguards S1–S5 (2026-12-07)
- [x] 0.3 Owner confirms the detected vault roots (OD3) and approves the change; implementation starts only after this

## 1. Native mechanism checks (before any code; isolated profile, read-only or throwaway fixture)

- [ ] 1.1 Record sanitized payload field lists for PostToolUse and PostToolUseFailure on Bash (exit status available or not), PreCompact, SessionStart `source` values (startup, resume, compact) on CLI and Desktop. Verify against the current official hooks docs; record SOURCE · VERSION/DATE · CLAIM in `evidence.md`
- [x] 1.2 Confirm whether transcript entries carry `usage` token fields on CLI and Desktop (decision 9)
- [x] 1.3 Confirm `gh pr view --json state,headRefOid,mergedAt` output shape; list MCP tools that return the same fields, if any (decision 5)
- [x] 1.4 Confirm the M0 guard's secret patterns can be reused by `note_ref_problem` without duplication (decision 7)
- [x] 1.5 Record the PreToolUse `SendMessage` payload field naming the target agent (decision 10)

## 2. Verification evidence (C06, M2 carry-over)

- [x] 2.0 Runner as a wrapper in the push guard and task gate (S1). Verify: − `groundwork task check K -- git push --force` denied by the push guard; − before approval, a runner-wrapped shell edit denied by the approval gate; − runner-wrapped `gh pr create` checked by the PR gate
- [x] 2.1 `groundwork task check <KEY> -- <cmd>` in `groundwork_tasks.py` (CLI `task` subcommand): refuses an undeclared command; runs a declared one once with inherited stdio; records `{cmd, ok, exit, fp, ts, source: runner}` through `record_verification`; exits with the command's status. Verify: output byte-identical to a direct run; Verify: + runner inside `cmd | tail`, `cmd; x`, `cmd || x` records the declared command's own status; − undeclared command refused, nothing recorded
- [x] 2.2 Unattributed compound runs (decision 2, S2). Verify: − failing and succeeding `cmd | tail`, `cmd; x`, `cmd || x` without the runner → `ok: null, attributed: false`, never a pass, no first-pass entry; + `cmd && other` still counted as in M2; existing `test_authority` and `test_task_lifecycle` pass unchanged
- [x] 2.3 `task.first_pass` (decision 3). Verify: failing run → entry; later pass and the evidence cap do not remove it; second failure at the same fingerprint adds no duplicate
- [x] 2.4 `skills/plan` and `skills/validate` name the runner for declared checks

## 3. Review quality (C05, C06)

- [x] 3.1 First-pass review entries: every valid review with Must-fix > 0 appends to `first_pass`. Verify: MUST_FIX then approve → entry kept; review rounds unchanged
- [x] 3.2 `agents/reviewer.md` citation instructions (decision 4); installer still verifies read-only tools. Verify: `claude plugin validate .`; reviewer definition check passes
- [ ] 3.3 Seeded fixture: a plan citing a stale or misleading source. Verify at runtime: reviewer returns MUST_FIX naming the unsupported conclusion
- [x] 3.4 Fresh reviewer per round (decision 10): PreToolUse denies `SendMessage` to a recorded reviewer `agent_id` with the next action; plan and validate skills say to dispatch a fresh reviewer. Verify: − `SendMessage` to a reviewer denied; + `SendMessage` to a non-reviewer agent allowed; + fresh dispatch recorded as the next round

## 4. External outcome (C08, T10)

- [x] 4.1 `## Outcome` parsing in the plan (decision 5); default `pr: merged` when a PR route is used; `skills/plan/SKILL.md` asks for applicable deployment and runtime checks
- [x] 4.2 `record_pr` appends `{repo, number, url, head}` to `task.prs` (S3). Verify: two PRs in two repositories both recorded; URL from `gh pr create` output parsed; MCP route recorded if task 1.3 allows
- [x] 4.3 PR read-back capture from `gh pr view` output matching the recorded PR. Verify: − other PR number ignored; − `headRefOid` ≠ recorded head refused; − OPEN refused; + MERGED with matching head accepted; − one of two PRs merged → not met; − declared `pr: <owner>/<repo>` with no recorded PR → not met
- [x] 4.4 Guards: AWAITING_EXTERNAL → VERIFYING and DONE require all declared outcomes met; `external done` without read-back refused. Verify: opened PR → AWAITING_EXTERNAL, never DONE; merged PR without the declared deployment check → still AWAITING_EXTERNAL; failed declared check → BLOCKED
- [x] 4.5 Continue on an awaiting task shows the outcome still missing and the read-back command to run

## 5. Resume continuity (C08, T11)

- [x] 5.1 Brief snapshot adds task key, status, approval revision, fingerprint (data only)
- [x] 5.2 SessionStart task block: ledger status, fingerprint vs last evidence, repository changes since the snapshot
- [x] 5.3 Tests: forced compaction in a fixture resumes the correct task; a second task's approval is not reused; an edited brief claiming approval authorizes nothing (gate denies)

## 6. Task note read-back (C08, T09, T12)

- [x] 6.1 `GROUNDWORK_NOTE_VAULTS` and `GROUNDWORK_NOTE_VAULT_MAP` (OD3, S4, precedent `GROUNDWORK_REVIEWERS`); missing or invalid configuration refuses verified completion; `groundwork doctor` lists Obsidian-registered vaults read-only. Verify: no private path in the repository (`rg` over tracked files); isolated profile `settings.json` `env` holds the owner's confirmed roots
- [x] 6.2 Extend `note_ref_problem` (decision 7). Verify each refusal: configuration unset, vault path missing, repository maps to no vault, note in the other vault, other vault's path or link in the note, missing section, no commit/PR reference, note older than last evidence, secret pattern; + complete note accepted
- [x] 6.3 Vault unavailable → completion refused, task stays DOCUMENTING

- [x] 6.4 Review packet (decision 11, S5). Verify: SubagentStart for `groundwork:reviewer` writes the packet with diff, verifications, PRs and note path and injects its path; reviewer definition still read-only; non-reviewer agents get no packet

## 7. Status (C08)

- [x] 7.1 `skills/status/SKILL.md` running `groundwork task status [KEY]`; output lists status, next action, owner action, PRs, evidence, first-pass failures. Verify: open, awaiting, blocked and done fixtures

## 8. Quality metrics (C09, T14)

- [x] 8.1 Task metrics record on terminal transitions (decision 9), each value with source or `unknown`. Verify: values reconcile with the ledger; tokens `unknown` when not exposed; corrected defect counted
- [x] 8.2 `scripts/groundwork_report.py` reads the record without breaking existing reports (`tests/test_report.py`)

## 9. Install, migration and runtime acceptance

- [x] 9.1 Schema 4 migration with backup; rollback to the M2 build restores the backup. Verify: M2 build reads the restored ledger
- [x] 9.2 Reinstall the isolated profile; live `~/.claude/settings.json` sha256 prefix `035b131011995435` unchanged
- [x] 9.3 CLI end-to-end task in a fixture, auto mode: planted validation failure inside a compound command recorded; MUST_FIX recorded as first-pass; fresh reviewer for the re-review; PR opened → AWAITING_EXTERNAL; merge and declared check read back; note read-back; DONE; metrics record. 0 owner prompts after approval
- [x] 9.4 CLI investigation task survives a forced compaction and resumes (T11, T12)
- [ ] 9.5 Desktop: one end-to-end task and one resume on the isolated profile; fixture `gh` stub on an absolute path. M2 Desktop rows remain M4 criteria and are not rerun here

## 10. Review and exit

- [x] 10.1 Full regression: every `python3 tests/test_*.py` exits 0
- [x] 10.2 Independent review (one review, one re-review)
- [x] 10.3 `docs/GW3-M3-EXIT-REPORT.md` with acceptance results and sources; nothing untested marked PASS

## Verification
- `python3 tests/test_task_lifecycle.py`
- `python3 tests/test_authority.py`
- `python3 tests/test_review_independence.py`
- `python3 tests/test_task_brief.py`
- `python3 tests/test_telemetry.py`
- `python3 tests/test_report.py`
- `python3 tests/test_hooks.py`
- `claude plugin validate .`
- `openspec validate m3-evidence-review-continuity-planning --strict`
