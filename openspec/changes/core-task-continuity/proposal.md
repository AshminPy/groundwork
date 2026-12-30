# Proposal: the task ledger is the record of each tracked task

## Why

Compaction lost task context. The PreCompact hook saves only git facts, the brief is asked for once per session, briefs are keyed by branch, and nothing checks staleness. Work without a ticket key or MATERIAL signal was never tracked at all, so nothing survived compaction for it.

## What changes

- The first material change of a session (the first Edit/Write, or the first state-changing command, in a repository) binds the session to a task. When no open task is bound, a keyless `GW-n` task is recorded. Reads and pure conversation record nothing. No prompt prefix; manual conversations are unchanged.
- The task keeps the owner's instructions word for word (size-capped with a visible truncation marker and a counter for older ones) and Claude-written fields: goal, constraints, decisions with references, rejected options, progress and next step. `groundwork task update` records them.
- A Stop check asks once per task when a tracked task has no next step. Untracked turns are never asked.
- SessionStart with source `compact` or `resume` injects the bound open task (about 1 KB), plus one line naming the other open tasks. Closed tasks are never injected. The branch is a field of the task, not its key.
- Migration: the branch brief's Goal, Decisions and Next step are imported once into the bound task. `groundwork_brief.py` keeps running alongside; the brief, investigation file and decision log are not retired here.

## Out of scope

Retiring the brief, investigation file or decision log (a later change; see the design's retirement criteria). Evidence receipts (`core-evidence-receipts`).
