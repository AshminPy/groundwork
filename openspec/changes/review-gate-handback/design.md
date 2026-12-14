# Design: review gate reads a background reviewer's hand-back report

## Context

`scan_transcript` pairs each reviewer-shaped `Agent`/`Task` call with its `tool_result`. A background subagent's `tool_result` only says it launched, so the gate falls back to `subagent_final_text(transcript_path, tool_use_id)`, which finds the subagent transcript through `subagents/agent-*.meta.json` (`toolUseId`) and returns its last non-empty plain-text assistant message. Current Claude Code puts the final report in a `SubagentHandback` tool call (`input.message`).

## Decisions

DECISION            Treat a `SubagentHandback` call's `input.message` as a final-report candidate, in transcript order with plain-text messages; the last candidate wins.
EVIDENCE            Reviewer transcript of 2026-12-14 (handback `input` has exactly one field, `message`, holding the report and `REVIEW RESULT` block); precedent `hooks/groundwork_task_gate.py:2626,2751` at `v3.0.0-rc.3` reads `tool_input.message` of `SubagentHandback` for the same purpose.
WHY                 Smallest change at the one place that reads a background reviewer's output. Rejected: requiring reviewers to repeat the block as plain text (a workaround that depends on model behaviour); reading the main transcript's handback relay message (its wrapper text is harness-defined and not stable).
TRADEOFFS           None for foreground reviewers (their `tool_result` is read first, unchanged).
VALIDATION METHOD   New unit cases in `tests/test_hooks.py`, run first against the unchanged code (must fail), then the full suite; runtime check in a real session after install.
UNCERTAINTY         The `SubagentHandback` field name is observed runtime behaviour, not documented; if it changes, the gate falls back to plain text and blocks (fail closed), never passes wrongly.

## Architecture checks

- Likely to change: the hand-back tool's name or field. Both are module constants.
- Dependency failure: unreadable or malformed subagent transcript returns "" as today, so the gate blocks.
- Concurrency and idempotency: read-only over transcripts; no state written.
- Security boundary: the report is the reviewer subagent's own output, the same trust level as its plain text today. A `SubagentHandback` from a non-reviewer subagent is never read, because lookup is keyed by the reviewer call's `tool_use_id`.
- Operator view: the gate's existing block message is unchanged.
- Rollback: reinstall from tag `gw3-m0-accepted`.
- Scaling and cost: one extra field check per transcript line.
