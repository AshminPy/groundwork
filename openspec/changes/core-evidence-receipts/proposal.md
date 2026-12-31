# Proposal: evidence receipts back material conclusions

## Why

A reply could declare `validation: verified`, or cite evidence, with nothing in the session that backs it: no command ran, it failed, or the code changed afterwards. Read-only investigations and factual answers about real systems had no evidence check at all. Task completion and pull requests trusted the transcript's review but not the tool results behind it.

## What changes

- PostToolUse saves a compact receipt per tool result: tool, target (the repository path, or the cloud project, cluster or resource in the command), result status and exit code, code revision (HEAD plus the content fingerprint, reusing the existing fingerprint logic) and time. Receipts are stored with the session's turn data and on the bound task.
- Stop (the existing reply check) blocks once when a reply claims evidence that no receipt backs. Detection is structural: the Harness metadata `validation:` and `evidence:` fields, the `Evidence & references` section and the Technical details `Resource / environment` field. Code evidence must match the current fingerprint; live-system evidence must be fresh (`evidence.live_fresh_minutes` in `groundwork/config.json`, default 30) and match each named target. `validation: partial` / `not verified` passes. A conceptual reply with no tools and no verification claim is never touched.
- `groundwork task complete` also requires receipts on the final code. `gh pr create` (after its review gate) and `gh pr ready` require a successful command receipt at the published commit's fingerprint.

## Out of scope

Retiring the brief or investigation files (see `core-task-continuity`). Proving that a test was thorough: a receipt proves that a tool result succeeded on that code, nothing more.
