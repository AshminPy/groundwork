# Proposal: review gate reads a background reviewer's hand-back report

## Why

The Stop review gate (`hooks/require_material_review.py`) reads a background reviewer's verdict from the last plain-text message in the reviewer's own transcript (`subagent_final_text`). Current Claude Code delivers a background subagent's final report through a `SubagentHandback` tool call, whose `message` input holds the report, so the last plain-text message often has no `REVIEW RESULT` block. The gate then blocks finishing even after a reviewer approved with `Must-fix: 0` on the current fingerprint, and keeps blocking every reply in the session.

Observed on 2026-12-14: reviewer transcript `subagents/agent-af0459b0ad5518c86.jsonl` had `Must-fix: 0` in its `SubagentHandback` input and none in its plain text; the gate blocked repeatedly until the reviewer was asked to repeat the block as plain text.

## What Changes

- `subagent_final_text` returns the subagent's latest final report, taking either a plain-text assistant message or the `message` input of a `SubagentHandback` tool call, whichever comes last in the subagent transcript.
- No other change to the gate: which calls count as a reviewer, the `REVIEW RESULT` parsing, the fingerprint check, most-recent-review-wins, and fail-closed behaviour on unreadable input stay as they are.

## Non-goals

- Permission prompts, rule size, task intake, the one-task-per-session block.
- Any change to `main` (3.0.0-rc.3 already reads `SubagentHandback` in `hooks/groundwork_task_gate.py`).
- Installing, committing, pushing or releasing without a separate owner go-ahead.

## Impact

- Code: `hooks/require_material_review.py` (one function).
- Tests: `tests/test_hooks.py` (new background-reviewer cases).
- Users of the 2.6/M0 line: a background reviewer's approval clears the gate without a workaround.
