# Tasks

- [x] 1. `workflow start` accepts `"origin": "autopilot"`; manual workflows unchanged. Verify: `test_autopilot_manual_parity`.
- [x] 2. State `awaiting_plan_approval` and verbs `plan`, `plan-show`, `plan-decision`; a changed text voids approval; stale revisions refused. Verify: `test_autopilot_plan_approval`.
- [x] 3. The Autopilot brief asks for a plan and to wait. Verify: `test_autopilot_plan_approval`.
- [x] 4. Task gate: owner-only hard deny; Autopilot state and ledger write deny; plan lock; Pause blocks push and publish. Verify: `test_autopilot_plan_gate_owner_only`, `test_autopilot_boundaries`.
- [x] 5. `docs/WORKFLOWS.md`: commands, states, Autopilot plan approval, security model, known limits.
- [ ] 6. Independent review (code and security) on the current fingerprint, MUST FIX resolved.

## Verification

- `/opt/homebrew/bin/python3 tests/test_workflow.py` (local)
- `/opt/homebrew/bin/python3 tests/test_permission_boundaries.py` (local)
- `(rc=0; for f in tests/test_*.py; do /opt/homebrew/bin/python3 "$f" > /dev/null 2>&1 || { echo "FAILED $f"; rc=1; }; done; exit $rc)` (local)
- `openspec validate autopilot-plan-approval --strict` (local)
