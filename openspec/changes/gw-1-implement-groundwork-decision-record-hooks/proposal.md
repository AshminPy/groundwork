## Why

Decisions, rejected options and waits on a task live only in the conversation. A long wait, a compaction or a new
session loses them, and a rejected option comes back as a fresh proposal. Groundwork will ship to a team of about 20
engineers, so the fix has to work with neutral defaults and no personal workflow built in.

## What Changes

- One Markdown record per task key (`<KEY> - <title> - decisions.md`) in a configurable folder. Sections: Current
  state, Decisions (`D-n`), Rejected (`R-n`), Waiting on, Standing rules (`S-n`). Entries are append-only.
- `groundwork decision` CLI and `/decision` command: create, add, state, waiting, close, show, path, list.
- Hooks: the record loads at SessionStart and on the first prompt that names the key (Rejected first). Stop blocks
  once when the session's task key has no record. PreToolUse asks the owner before Claude writes an entry and denies
  an edit that changes an existing entry. `git push` and pull-request actions through `gh pr` are denied until the
  record was updated after the owner's latest message.
- The branch brief lists the record path.
- `GROUNDWORK_DECISIONS=off` disables everything.

Cut from the first draft (commit 774b785) as heuristic or specific to one person's workflow: copying the owner's
messages into the record (PreCompact and Stop capture), detecting "waiting on someone" from reply phrases, gating
Jira, email, chat and browser actions, closing on "Good for review", and default folders under one person's home.

## Capabilities

### New Capabilities
- `decision-records`: a per-task record of decisions, rejected options, waits and standing rules, loaded into each
  session and required before publishing code.

## Impact

New `hooks/groundwork_decisions.py`, `commands/decision.md`, `docs/DECISION-RECORDS.md`,
`tests/test_decision_records.py`. Changed: `hooks/groundwork_task_gate.py` (calls the per-tool checks),
`hooks/groundwork_brief.py`, `scripts/groundwork_cli.py`, `scripts/groundwork_config.py`, `scripts/merge_settings.py`,
`scripts/unmerge_settings.py`, `install.sh`, `uninstall.sh`, `README.md`, `CHANGELOG.md`, and the hook-count
assertions in `tests/test_hooks.py` and `tests/test_setup.py`.
