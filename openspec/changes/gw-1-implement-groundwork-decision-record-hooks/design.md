## Layout

`hooks/groundwork_decisions.py` is both the hook (UserPromptSubmit, SessionStart, Stop) and the CLI. The per-tool
checks (`pre_tool`, `post_tool`) run inside `groundwork_task_gate.py`, which already runs on every tool call, so the
feature adds no process per tool call.

## Architecture questions (architecture-quality.md §2)

- Likely to change: the record folder and the work/personal split. Both are configuration (`decision_records`:
  `work_dir`, `personal_dir`, `work_roots`; `GROUNDWORK_DECISIONS_DIR` overrides). Defaults are neutral
  (`~/.claude/groundwork/decisions`, no work roots), so a fleet install writes nothing outside `~/.claude`.
- Another instance: a second folder is a config value; a new outward action is one entry in `GH_OUTWARD`.
- Dependency unavailable: everything fails open (unreadable config, transcript or record means no gate), except the
  CLI, which refuses to write text when the secret redactor cannot be loaded.
- Observability: the denial and block messages name the record path and the exact command to run; `list` and `show`
  print every record.
- Testing: `tests/test_decision_records.py` drives the hook and CLI through subprocesses with a temporary config dir.
- Security boundary: records are written 0600; entries Claude writes go through Claude Code's permission prompt;
  Claude-supplied text is redacted before it is written. Not a sandbox: a program writing the file is not inspected.
- Scale and cost: one small file per task; the hook reads at most 1 MB of transcript tail per gated push.

## Decisions

DECISION            Keep only the record, its loading, the missing-record Stop gate, entry protection and the push/PR gate.
EVIDENCE            Owner review of commit 774b785 chose "cut down"; the heuristic parts were listed in the first draft's
                    docs/DECISION-RECORDS.md "Limits" section.
WHY                 Message capture copies raw prompts into a notes folder (privacy and secret risk across a team); phrase and
                    browser-navigation detection are heuristics with known misses; Jira, email and chat gates encode one
                    person's workflow.
TRADEOFFS           No automatic close on a Jira transition (`groundwork decision close KEY` instead); waits are recorded by hand.
VALIDATION METHOD   tests/test_decision_records.py plus the full suite.
UNCERTAINTY         The push/PR freshness rule may prove noisy in daily use; GROUNDWORK_DECISIONS=off turns it off.

## Verification
- `python3 tests/test_decision_records.py`
- `python3 tests/test_hooks.py`
- `python3 tests/test_setup.py`
- `python3 tests/test_groundwork_config.py`
- `python3 tests/test_task_brief.py`
