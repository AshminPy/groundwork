## Why

The task gate asks for approval whenever a command's text names Claude Code settings, hooks or the task ledger,
including the body of a here-document. Writing documentation about Groundwork with `cat > file <<'EOF'` therefore asks
every time, although nothing in the body runs.

## What Changes

- A here-document body is treated as data (its text no longer counts as naming a protected path) only when the whole
  command is one `cat` (no arguments) or `tee` segment, every delimiter is quoted, the command has no substitution,
  and every write target resolves inside the working directory. Arguments and targets are still checked.
- Everything else is checked as before: other segments in the same command (a body written then run or consumed),
  pipes, unquoted delimiters (bash expands and can run code in the body), targets outside the working directory, and
  bodies fed to an interpreter or shell.
- `rules/engineering-workflow.md` asks for repository file changes through the Edit or Write tools, which the gate
  checks by path.

## Impact

- `hooks/groundwork_task_gate.py`, `tests/test_task_lifecycle.py`, `rules/engineering-workflow.md`, `CHANGELOG.md`.
- No new capability: a file the gate does not protect could already be written with the Write tool regardless of its
  content.
