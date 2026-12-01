---
description: Write the closing document of a workflow (PR body, RCA report, design record, summary or knowledge note) in the Groundwork output contract shape, with evidence references and no secrets.
argument-hint: "<kind: pr-body | rca | design | summary | knowledge-note> <output path>"
---

# Write workflow documentation

Follow the DOCUMENT playbook: `~/.claude/groundwork/playbooks/document.md`.

Shapes:
- `pr-body`: what changes, why (ticket and pattern), validation results table, what was not verified, rollback, then the reviewer's REVIEW RESULT block copied verbatim as the last lines. No environment names, no AI attribution.
- `rca`: symptom, timeline, evidence table (source, command or tool, observation), hypotheses with ACCEPTED or REJECTED and the evidence for each, root cause or LIKELY ROOT CAUSE with the remaining gap, recommended remediation as text only, and open questions.
- `design`: context, requirements, options, DECISION records (DECISION / EVIDENCE / WHY / TRADEOFFS / VALIDATION METHOD / UNCERTAINTY), risks, next steps.
- `summary`: result line, at most three key points, evidence, next action.
- `knowledge-note`: the task's long-lived note, so a later session can pick the task up months later. See below.

Knowledge note (the last step of every workflow):
1. Folders: the configured note folders are `knowledge_notes.roots` in `~/.claude/groundwork/config.json` (or `$GROUNDWORK_KNOWLEDGE_NOTE_ROOTS`). If none is configured, fail the step with that reason; do not write the note anywhere else.
2. Find the existing note first: search the configured folders for the task key (for example `grep -rl "<KEY>" <folder>`). If the user has an `obsidian-task-doc` skill, follow it for the folder choice, file name and template.
3. Existing note: append a `## Run <run id> (<date>)` section and update its summary and status lines. Never delete earlier runs. No note: create one named after the task key and title.
4. Content, enough to resume without this conversation: goal and ticket, result and status, the steps of the run with their state, the exact commands that ran and their results, evidence references (files, PRs, commits, review fingerprint), decisions and why, what was not verified, open items and the next action. Mention the task key and the run id.
5. Submit the step with the note's absolute path as evidence: `--evidence /absolute/path/to/note.md`. The engine accepts it only inside a configured folder, mentioning the task key and run id, and written during this run.

Rules:
- Every claim carries a label (VERIFIED, INFERENCE, ASSUMPTION, UNVERIFIED, UNKNOWN) where it matters, and a source.
- Never include secret values, tokens or kubeconfig contents. Company data goes only into a knowledge note inside a company note folder, never into a public repository.
- Write the file to the path given. Its path is the evidence reference for the workflow step.
