## Why

Independent testing of the 2.8.0 candidate (PR #116) found that recorded test evidence can belong to the wrong thing:

- A passing test run in another repository is recorded for the current repository's task.
- A passing test followed by a code change in the same command is recorded as evidence for the changed, untested code.

The first eval comparison was not isolated either. Run folders under the owner's home directory loaded the owner's
personal `~/.claude/CLAUDE.md` through Claude Code's parent-directory instruction discovery, and the runner passed the
owner's whole environment to both versions. Two graders failed correct answers because of their wording. Finally, an
upgrade from 2.7.0 removes 2.7.0 safety capabilities without the user explicitly acknowledging it.

## What Changes

- Test and declared-verification evidence is recorded for the repository or worktree the command actually ran in.
  When that cannot be determined, nothing is recorded.
- Evidence is recorded only when it is tied to the code that was tested. If files change after the test inside the
  same command, the run does not count.
- The eval runner runs each version in a fresh system temporary directory, with a minimal environment and a free
  isolation preflight that must pass before any paid run. The two over-strict graders accept the correct answers they
  missed and keep their intent. Two cases gain narrowly scoped local validation permissions.
- Installing over 2.7.x (or over any newer, non-2.8 version) lists the capabilities that will be removed, and proceeds
  only after explicit acknowledgement: typed at a terminal, or by setting `GROUNDWORK_ACCEPT_REMOVALS` when there is no
  terminal. Without acknowledgement, nothing is changed.

## Impact

- `hooks/groundwork_task_gate.py`: evidence attribution and same-command change detection, inside the existing
  PreToolUse/PostToolUse entry points. No new hook.
- `scripts/run_evals.py`, two grader files and two case prompts under `evals/`.
- `install.sh`, `setup.sh`: the migration acknowledgement, before any backup or change.
- Tests: `tests/test_task_lifecycle.py`, `tests/test_run_evals.py`, `tests/test_setup.py`.
- Rules, the Evidence First output style and the task lifecycle are unchanged.
