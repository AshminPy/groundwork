# Tasks

- [x] 1. Measure the 7-day interruption baseline. Verify: `baseline.md` matches `measure_interruptions.py` output.
- [x] 2. Add `test_native_first_permissions` and see it fail on the unchanged gate. Verify: 5 checks fail before the change.
- [x] 3. Return no decision for read-only commands on Groundwork's files and for read-only claude and credential status forms. Verify: the test's allowed and still-asked checks pass.
- [x] 4. Explain every Groundwork approval prompt (target, expected change, risk, why). Verify: the explanation checks pass.
- [x] 5. Full suite, Python 3.9 load, strict validation, independent review on the current fingerprint.

## Verification

- `python3 tests/test_task_lifecycle.py` (paths: hooks/groundwork_task_gate.py, tests/test_task_lifecycle.py) (local)
- `openspec validate gw-1-before-install-let-s-do --strict` (paths: openspec/changes/gw-1-before-install-let-s-do) (local)

## Outcome

- pr: merged

## Acceptance

- A1 Fewer prompts in real sessions
  - req: Routine reads and status checks are left to native permissions
  - by: owner
  - observe: after installing, a week of `measure_interruptions.py` shows the read-only, `claude` status and credential status prompts gone, with no new unprompted write to Groundwork's files
