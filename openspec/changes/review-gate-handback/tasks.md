# Tasks

- [x] 1. Add background-reviewer cases to `tests/test_hooks.py` (hand-back approve, must-fix 2, stale fingerprint, later report wins, resumed reviewer, malformed transcript, empty hand-back) and see them fail on the unchanged hook. Verify: `python3 tests/test_hooks.py` shows the new approve case failing.
- [x] 2. Update `subagent_final_text` in `hooks/require_material_review.py` to take the latest of plain text and `SubagentHandback` `message`. Verify: the new cases pass.
- [x] 3. Run the full suite and validate this change. Verify: commands below.
- [x] 4. Independent review on the current fingerprint, ending with a `REVIEW RESULT` block.
- [x] 5. An invalid latest hand-back (missing, empty, whitespace or non-string message) clears any earlier approval. Verify: `python3 tests/test_hooks.py` cases "approve then … hand-back -> block" fail on the previous code and pass now.

## Verification

- `python3 tests/test_hooks.py` (paths: hooks/require_material_review.py, tests/test_hooks.py) (local)
- `(rc=0; for f in tests/test_*.py; do python3 "$f" > /dev/null 2>&1 || { echo "FAILED $f"; rc=1; }; done; exit $rc)` (local)
- `openspec validate review-gate-handback --strict` (paths: openspec/changes/review-gate-handback) (local)

## Outcome

- pr: merged

## Acceptance

- A1 A background reviewer's approval clears the gate in a real session
  - req: Background reviewer reports are read wherever they are delivered
  - by: owner
  - observe: after installing this branch, a session with a complete OpenSpec change and a named background reviewer that approves on the current fingerprint finishes without the review gate blocking
