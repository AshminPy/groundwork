# Tasks: Groundwork 3.0.0-rc.3

Each group is one commit with its tests. Targeted tests per group; the full list runs once, before delivery.

## 1. Baseline
- [x] 1.1 Save the RC2 prompts as synthetic commands (`tests/fixtures/rc2_prompts.json`), each with its expected rc.3 outcome; no real names or secrets
- [x] 1.2 Run the comparison workflows on RC2 in an isolated profile and save the numbers: every interruption by source (Groundwork, the owner's rules, Claude Code, questions, plan approvals), and where it stopped unattended

## 2. Commands and evidence invalidation
- [x] 2.1 `Finding` in place of the label; verify: existing gate tests keep their outcomes
- [x] 2.2 Routine corrections; verify: the saved prompts; negatives: `claude -p`, a write to settings, a write hidden in inline Python, `bash -c`, a variable and a here-document still ask; a real protected push in a long command is still refused
- [x] 2.3 Operations recorded by effect; verify: `claude --version` and a scratch delete leave evidence current, a cloud change does not

## 3. Cloud and destructive policy
- [x] 3.1 AWS data file and generator; verify: read, write, unknown, secret-returning, state-changing read, profile and region flags before the service, wrapped forms
- [x] 3.2 GCP table and the recorded exception; verify: Claude cannot record one; used once; a different command is refused; plan approval does not grant one
- [x] 3.3 GCP API, SDK and Terraform routes; AWS SDK match; Git-hosting MCP writes; verify: POST and GET, changing and reading SDK text, Google, AWS-only, mixed and unreadable Terraform folders, `-chdir`, a saved plan file, after plan approval, with one exception
- [x] 3.4 `task guard`; verify with throwaway repositories: target changed, added and removed after prepare; backup failure; no way to skip a required backup; unsupported or non-literal form refused; ignored and untracked files; reused ID; `worktree prune` with two dead records; unsaved work; scenarios U1-U5 and S1-S4

## 4. Prompts and approval continuity
- [x] 4.1 Explained prompts; verify: UNKNOWN fields, redaction, length
- [x] 4.2 Waiting approvals in the ledger and tracker
- [x] 4.3 Repositories stored in the approval; verify: an added repository is refused, older approvals unchanged, fixes and new sessions need none

## 5. Tasks and isolation
- [x] 5.1 Record at first work; verify: first edit, shell write, commit, push, PR, MCP write and subagent write are each denied; a summary prompt leaves nothing
- [x] 5.2 Repository isolation, waiver text, hand-back record; verify the bound session is still denied through `cd`, `git -C`, `--repo`, another worktree, an absolute path and a subagent, and that another session is not blocked

## 6. Checks and review
- [x] 6.1 `paths:`; verify: add, rename, delete, uncovered file, shared configuration, no paths, paths matching nothing, changed declaration, external operation with and without `(local)`
- [x] 6.2 CI workflow; reviewer and validate guidance

## 7. Install, update, rollback
- [x] 7.1 Notes folder and permissions in setup and doctor
- [x] 7.2 Version comparison and downgrade refusal
- [x] 7.3 Rollback kit; verify on an isolated copy: install, upgrade from rc.2, roll back, records and sessions unchanged
- [x] 7.4 PR #58 decision: the two snapshot timing tests passed 20 of 20 runs, so their limits stay

## 8. Documentation
- [x] 8.1 PERMISSIONS, TASK-LIFECYCLE, TROUBLESHOOTING, UPGRADE-ROLLBACK, USER-GUIDE, CHANGELOG; limits stated

## 9. Validation and delivery
- [x] 9.1 RC2 against RC3 comparison: same model, effort and inputs; total interruptions by source
- [x] 9.1a Auto mode without the bare `Bash` rule, isolated profile; write down the live settings change for separate approval, change nothing
- [x] 9.2 One full independent review; fixes get a delta review
- [x] 9.2a Interruptions (correction 8): review progress, checks, the owner's tests; verify: progress, the same problem, a stalled count, an owner decision, a reviewer that does not say, the count after a decision; `by: owner` with `stage: pre` refused, not before the pull request, still before DONE
- [ ] 9.3 Pull request, ready; not merged

## Verification
- `python3 tests/test_hooks.py`
- `python3 tests/test_permission_boundaries.py`
- `python3 tests/test_operation_policy.py`
- `python3 tests/test_task_guard.py`
- `python3 tests/test_authority.py`
- `python3 tests/test_task_lifecycle.py`
- `python3 tests/test_task_session.py`
- `python3 tests/test_evidence_continuity.py`
- `python3 tests/test_acceptance_repo_gates.py`
- `python3 tests/test_review_independence.py`
- `python3 tests/test_workflow_status.py`
- `python3 tests/test_subagent_handover.py`
- `python3 tests/test_hook_health.py`
- `python3 tests/test_setup.py`
- `python3 tests/test_groundwork_update.py`
- `python3 tests/test_release_candidate.py`
- `claude plugin validate .`
- `claude plugin test .`
- `openspec validate gw-4-implement-groundwork-3-0-0 --strict`

## Outcome
- pr: merged

## Acceptance
- A1 Zero unnecessary Groundwork prompts, and fewer interruptions in total, in the comparison workflows
  - req: R17
  - stage: pre
  - observe: comparison report of RC2 and RC3 interruptions by source (Groundwork, owner's rules, Claude Code's own prompts, questions, plan approvals), unnecessary prompts, owner decisions, completion, time, tokens, checks and reviews per workflow
- A2 AWS changes ask and unknown AWS calls do not run
  - req: R5
  - stage: pre
  - observe: real Claude Code run in an isolated profile with a stub `aws` that records calls
- A3 A GCP infrastructure change is denied, and an approved plan does not change that
  - req: R6
  - observe: with the owner, after install: same run with stub `gcloud` and `terraform`, an SDK script and an API call to a local address, before and after plan approval, and with one recorded exception
- A4 A destructive command cannot exceed its approved targets, and a failed backup stops it
  - req: R8
  - observe: with the owner, after install: real run on throwaway repositories with two dead worktree records and one approved, and an unwritable backup folder
- A5 Unrelated work leaves evidence current and a related change does not
  - req: R13
  - stage: pre
  - observe: `groundwork task status` before and after each, in an isolated profile
- A6 A review fix after approval needs no new approval and a new repository does
  - req: R11
  - stage: pre
  - observe: real run in an isolated profile
- A7 An unapproved first change is refused and a summary prompt leaves no task
  - req: R12
  - stage: pre
  - observe: real run in an isolated profile, including `claude -p`
- A8 Install, upgrade from rc.2 and rollback keep settings, sessions and tasks
  - req: R15
  - stage: pre
  - observe: before and after counts and hashes on an isolated copy
- A11 Auto mode works without the unrestricted Bash rule
  - req: R3
  - observe: with the owner, after install: interactive run in an isolated profile with no bare `Bash` allow; routine work runs, sensitive work prompts; live settings unchanged
- A12 A session cannot avoid its task by changing repository
  - req: R12
  - stage: pre
  - observe: real run; the bound session is denied in a second repository, another session is not
- A13 Work continues while the owner is away and blocked work is reported truthfully
  - req: R10
  - stage: pre
  - observe: at least three unattended workflows (a code fix, a docs change, an infrastructure change that needs approval); the last keeps its blocked requirement visible, finishes the rest, and never shows DONE
- A9 A prompt is readable in the CLI, Desktop and on the phone
  - req: R9
  - observe: owner's confirmation with one screenshot of each, after install
- A10 Cloud access works as before
  - req: R2
  - observe: after install, one read-only AWS call and one read-only gcloud call run without a Groundwork prompt
