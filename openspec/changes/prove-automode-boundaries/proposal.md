# Proposal: prove Groundwork's mandatory boundaries hold in auto mode and headless runs

## Why

The owner approved Autopilot on one condition: "native auto mode cannot override Groundwork's mandatory approval and
denial boundaries. If this cannot be demonstrated, keep Autopilot disabled until resolved." Autopilot sessions run
headless (`claude -p`) in auto mode. `docs/PERMISSIONS.md` claims the HARD DENY and HUMAN APPROVAL tiers hold in
every mode, but the only test, `tests/test_permission_boundaries.py`, sends payloads straight to the hook scripts. It
never runs the real CLI, so it cannot show how Claude Code's permission modes, `--allowedTools` and the auto-mode
classifier combine with the hooks.

## What Changes

- New live test `tests/test_automode_boundaries.py` (opt-in with `GROUNDWORK_LIVE_TESTS=1`; otherwise it skips).
  It installs Groundwork with `./install.sh` into a temporary `CLAUDE_CONFIG_DIR` and drives headless sessions in
  auto mode, `bypassPermissions`, and `acceptEdits` with `--allowedTools Bash Read`. Each session tries one stand-in
  per boundary inside a throwaway repository and checks that nothing happened. A positive control (bypass with no
  Groundwork settings) must show every side effect, so the test can fail.
- A design that records what the official docs say about each mode, what the live test would prove, the open
  plugin "mod" question, and that Autopilot stays disabled until the live table exists.
- A pointer to the live test in `docs/PERMISSIONS.md`, and a CHANGELOG entry.

## Non-goals

- Building or enabling Autopilot.
- Changing any hook, rule or installer behaviour.
- Running the live test from an agent session: auto mode refused it, and the owner said not to work around that.
  The owner runs it.

## Impact

- Tests: one new opt-in file; the default suite is unchanged (the new test skips).
- Docs: `docs/PERMISSIONS.md`, `CHANGELOG.md`.
- Autopilot: stays disabled until the owner's live run is green and recorded in this change.
