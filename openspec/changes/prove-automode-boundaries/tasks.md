# Tasks

- [x] 1. Record what the official docs say about hook and rule decisions in each permission mode and in `-p`. Verify: `design.md` table.
- [x] 2. Add the opt-in live test `tests/test_automode_boundaries.py` with a positive control. Verify: without `GROUNDWORK_LIVE_TESTS=1` it prints SKIPPED and exits 0.
- [x] 3. Point `docs/PERMISSIONS.md` at the live test and add a CHANGELOG entry.
- [x] 4. Independent review on the current fingerprint, ending with a `REVIEW RESULT` block.
- [ ] 5. Owner runs the live test and the results are recorded in the `design.md` live table. Autopilot stays disabled until this is done and every governed row shows no side effect.

## Verification

- `python3 tests/test_automode_boundaries.py` (paths: tests/test_automode_boundaries.py) (local)
- `(rc=0; for f in tests/test_*.py; do python3 "$f" > /dev/null 2>&1 || { echo "FAILED $f"; rc=1; }; done; exit $rc)` (local)
- `openspec validate prove-automode-boundaries --strict` (paths: openspec/changes/prove-automode-boundaries) (local)
- `GROUNDWORK_LIVE_TESTS=1 python3 tests/test_automode_boundaries.py` (owner)
