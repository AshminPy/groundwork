# Tasks

- [x] 1. Controller module with the nine verbs, projection, preflight, dispatch rules and events. Verify: `tests/test_autopilot.py`.
- [x] 2. Autopilot session hook (Notification permission_prompt, PostToolUse, PostToolUseFailure) and its registration in install, merge and uninstall. Verify: `tests/test_autopilot.py`, `tests/test_hooks.py`, `tests/test_setup.py`.
- [x] 3. `groundwork autopilot` CLI pass-through. Verify: `tests/test_autopilot.py` `test_cli`.
- [x] 4. `docs/AUTOPILOT.md` and `docs/ARCHITECTURE.md`.
- [x] 5. Full suite and independent code and security review on the current fingerprint.
- [ ] 6. Runtime validation in the isolated profile with the plan gate and Herdr pieces (contract §8), by the owner.
