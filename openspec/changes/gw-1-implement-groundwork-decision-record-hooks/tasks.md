## 1. Record and CLI
- [x] 1.1 Drop the Owner messages section and the capture code; keep create, add, state, waiting, close, show, path, list
- [x] 1.2 Neutral default folders (`~/.claude/groundwork/decisions`, no work roots)

## 2. Hooks
- [x] 2.1 Remove the PreCompact registration and handler
- [x] 2.2 Stop: keep the missing-record block; remove the waiting-phrase check
- [x] 2.3 Outward gate: `git push` and `gh pr` only; remove Jira, email, chat and browser detection
- [x] 2.4 PostToolUse: keep the `last_updated` stamp; remove the "Good for review" close

## 3. Docs and tests
- [x] 3.1 Update `docs/DECISION-RECORDS.md`, `commands/decision.md`, README and CHANGELOG to the cut scope
- [x] 3.2 Update `tests/test_decision_records.py`, hook-count assertions and installer/uninstaller to match
- [x] 3.3 Full test suite passes
- [x] 3.4 Independent review with `Must-fix: 0` on the PR head
