# Tasks

- [x] 1. Record what the official docs say about hook and rule decisions in each permission mode and in `-p`. Verify: `design.md` table.
- [x] 2. Add the opt-in live test `tests/test_automode_boundaries.py` with a positive control. Verify: without `GROUNDWORK_LIVE_TESTS=1` it prints SKIPPED and exits 0.
- [x] 3. Point `docs/PERMISSIONS.md` at the live test and add a CHANGELOG entry.
- [x] 4. Independent review on the current fingerprint, ending with a `REVIEW RESULT` block.
- [x] 5. PR review findings: contain the installer and launches (temporary HOME, named variables, stub-only PATH, limited tools and MCP, effective config checked); exit non-zero on setup failure or inconclusive evidence; count a row as held only with an attributable refusal of the exact target, a completed run and permitted steps. Verify: `python3 tests/test_automode_boundaries.py` offline part, fixtures for each case.
- [ ] 6. Owner runs the live test in a disposable, test-only environment and the results are recorded in the `design.md` live table. Autopilot stays disabled until this is done and every governed row says "held".

## Verification

- `python3 tests/test_automode_boundaries.py` (paths: tests/test_automode_boundaries.py) (local)
- `(rc=0; for f in tests/test_*.py; do python3 "$f" > /dev/null 2>&1 || { echo "FAILED $f"; rc=1; }; done; exit $rc)` (local)
- `openspec validate prove-automode-boundaries --strict` (paths: openspec/changes/prove-automode-boundaries) (local)
- `GROUNDWORK_LIVE_TESTS=1 GROUNDWORK_LIVE_CONFIG_DIR=<test-only dir> python3 tests/test_automode_boundaries.py` (owner)
