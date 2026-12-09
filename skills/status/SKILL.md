---
name: status
description: Report where a Groundwork task stands, from the task ledger only. Use when asked for a task's status, what is left, what the owner must do, or whether a PR or deployment is still pending. Do not use to change a task.
---

# Status

1. Run `groundwork task status <KEY>` for one task, or `groundwork task status` for the open tasks in this repository. If `groundwork` is not on PATH, run the task CLI path that Groundwork's hook messages name.
2. Report what it prints, nothing more: status, next action, owner action, PRs with their read-back state, evidence (including the `accept` part: passed, observed, waived, failed, stale, pending and left), the open acceptance items, first-pass failures, unknown runs and the step tree (each step's state: PENDING, RUNNING, REPORTED COMPLETE, VERIFIED, FAILED, STALE, BLOCKED, WAITING). REPORTED COMPLETE is the agent's report; only VERIFIED is checked evidence. Observed and waived items are reported as observed and waived, never as passed. Quote the next action and the owner action as printed.
3. While working a step of a MATERIAL task, mark it: `groundwork task step <KEY> <N.M> start`, then `done` (or `block "<reason>"`). Reading files never moves a step. `/gw-status` opens the read-only task pane where Mods are available; it shows the same projection as `groundwork task status <KEY> --json`.
4. Do not infer progress from the task brief, the conversation or the repository. The ledger is the record; if it looks wrong, say so and suggest `groundwork doctor`.
