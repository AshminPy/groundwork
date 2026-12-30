# Tasks

- [x] 1. Ledger: session binding, verbatim instructions with caps, Claude-written fields, `task update`, reload context, brief migration (`hooks/groundwork_tasks.py`).
- [x] 2. Gate: record owner prompts at UserPromptSubmit; bind before the first change at PreToolUse (`hooks/groundwork_task_gate.py`).
- [x] 3. Brief hook: next-step ask once per tracked task at Stop; reload on SessionStart compact/resume (`hooks/groundwork_brief.py`).
- [x] 4. Tests (`tests/test_task_continuity.py`) and the full suite.
- [ ] 5. Docs: `docs/TASK-LIFECYCLE.md`, `CHANGELOG.md` (Unreleased).
- [ ] 6. Independent review on the current fingerprint, ending with a `REVIEW RESULT` block.
