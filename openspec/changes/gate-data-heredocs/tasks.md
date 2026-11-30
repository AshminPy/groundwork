## 1. Gate

- [x] 1.1 Treat `cat` / `tee` here-document bodies that are not piped on as data in `_touches_protected`
- [x] 1.2 Tests: data bodies naming settings or hooks do not ask; protected targets, pipes to a shell, shell and
      interpreter bodies still ask (the new data test fails on the previous gate)
- [x] 1.3 Workflow rule: change repository files with the Edit or Write tools
- [x] 1.4 CHANGELOG entry

## Verification

- `python3 tests/test_task_lifecycle.py`
- every `tests/test_*.py` file passes
