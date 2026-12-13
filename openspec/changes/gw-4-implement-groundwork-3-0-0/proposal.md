# Proposal: Groundwork 3.0.0-rc.3

Status: approved by the owner on 2026-12-10 up to a ready pull request, with six corrections (design.md, Owner corrections). No merge, release or installation. Base: `main` at `39bfc91`. Replaces `rc3-design.md`.

## Why
Expected experience: assign a task, approve one plan, work runs on its own, results come with evidence. RC2 does not deliver it. VERIFIED from local session records, 8-10 December:

| Finding | Evidence |
|---|---|
| Groundwork asked for permission 233 times in three days | PreToolUse hook results in the session transcripts |
| About 70 were `claude plugin test`, `plugin validate`, `plugin list` or `--version` | `segment_sensitive` treats every `claude` command as a nested session (line 686) |
| 69 were "touches Claude Code settings". In a sample of 28, most only read files or called the task CLI | `_touches_protected` in `groundwork_task_gate.py` |
| `gcloud run jobs list` counts as a change | `GCLOUD_WRITE` contains `run` and is matched against every word (lines 59, 720) |
| `claude --version` made 13 of 13 passed checks stale | `on_post` records every label as an operation; `evidence_state` uses one `last_op_ts` |
| An automated summary prompt became a MATERIAL task and blocked unrelated work | `intake` (line 630); `session_task_elsewhere` fallback in `approval_check` |
| The push guard refused a long note-writing command because its text contained the word "push" | `block_protected_push.py`, while writing this proposal |
| `groundwork update` would install 2.7.0 over rc.2 | `_semver_tuple` returns None for a prerelease |

## What changes
1. **Commands:** one decision separates "needs approval" from "makes evidence stale". Routine commands get no Groundwork decision.
2. **Cloud:** AWS is read-only from verified operation data; every other AWS call asks. GCP infrastructure changes are denied through the CLI, recognized SDK and API calls, and direct Terraform applies, unless the owner recorded an exception.
3. **Destructive local work:** a guarded runner, for a short list of operations, fixes the targets, backs up, asks, rechecks, then runs. Nothing skips a required backup.
4. **Prompts** say what, where, what changes, whether it can be undone, and which rule asked.
5. **Tasks** are recorded when work starts. A task blocks only its own repositories. An approval covers the repositories in the approved plan.
6. **Checks and reviews:** only affected checks go stale; one full review, then reviews of the difference; CI runs the full suite.
7. **Install, update, doctor and rollback** fixes.

## Not in scope
New MCP integrations, sandboxing, containers, proxies, IAM changes, a shell or language parser, model calls for permission decisions, model routing. Merge, release and install stay with the owner. The installed RC2 is not changed.

## Impact
- Code: `hooks/groundwork_task_gate.py`, `hooks/groundwork_tasks.py`, `hooks/block_protected_push.py`, `hooks/groundwork_mod.tsx`, `hooks/groundwork_health.py`, `scripts/merge_settings.py`, `scripts/groundwork_update.py`, `setup.sh`, `skills/{plan,validate}/SKILL.md`, `agents/reviewer.md`, `.github/workflows/`.
- New files: `hooks/aws_read_operations.json` (data), `scripts/refresh_aws_operations.py` (maintainer only), `scripts/rollback_kit.sh`, `.github/workflows/tests.yml`, tests.
- Changed requirements: `task-lifecycle` (a GCP change was "ask", becomes "deny"; when a task is recorded; what makes evidence stale) and `groundwork-update-lifecycle`.
