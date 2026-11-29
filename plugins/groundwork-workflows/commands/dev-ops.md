---
description: DevOps factory - turn a ticket into a validated, reviewed Terraform change and a PR body, driven by the Groundwork state engine. No push.
argument-hint: "[ticket path] [infra dir]"
disable-model-invocation: true
---

# /dev-ops

Ticket and target: `$ARGUMENTS`. Defaults for the demo: ticket `demo/devops-factory/tickets/DEMO-101.md`, infra `demo/devops-factory/sample-infra`, patterns `intelligence/patterns/<id>/pattern.yaml`.

Governance: this command adds no gates of its own. Progression, validation, review and approval gates belong to the state engine (`groundwork-workflows:run-workflow` skill), the task ledger and the existing Groundwork hooks. Category: IMPLEMENT - read `~/.claude/groundwork/playbooks/implement.md` once at the start.

Start: run the `groundwork-workflows:run-workflow` skill with workflow `dev-ops`. Then, for each step the engine returns from `next`, claim it, do the work below, and submit it with the evidence named.

| Step | Work | Evidence for `submit` |
|---|---|---|
| `ticket` | Read the ticket. Use the task key from the run start (no second intake). List requirements and acceptance criteria. Read the candidate patterns and pick the one whose applicability matches the ticket; state why, and which inputs and limitations apply. If none fits, fail the step with the reason. Ask one question only if a requirement is missing and the repo cannot answer it. | ticket path, pattern path + version |
| `plan` | Plan with `ecc:planner` (Agent tool, `model: opus`) and write it as the task's OpenSpec change: proposal, design and `tasks.md`, with a `## Verification` section listing the exact checks (for example `terraform fmt -check`, `terraform validate`, `tflint`). Keep to existing module conventions in the infra dir. | OpenSpec change path |
| `implement` | Make the smallest Terraform change in the infra dir that meets the plan, and check off every task in `tasks.md`. No real backends, no credentials, no `apply`. | changed file list |
| `validate` | Run the `groundwork-workflows:validate-infra` skill on the infra dir. The engine completes this step only when every `## Verification` command passed on the current code. | check table |
| `review` | Run the `groundwork-workflows:independent-review` skill. Add `ecc:security-reviewer` when IAM, network or secrets are touched. | REVIEW RESULT `Reviewed:` fingerprint |
| `approval` | Human-only. Stop and show the user the exact `groundwork workflow approve <RUN> approval` command to run in their own terminal. Wait. | (set by the engine) |
| `pr` | Run the `groundwork-workflows:write-docs` skill, kind `pr-body`, output `<infra dir>/PR_BODY.md`, ending with the reviewer's REVIEW RESULT block verbatim. Commit locally only if the user asked. Never push or open a PR. | PR body path |
| `knowledge-note` | Run the `groundwork-workflows:write-docs` skill, kind `knowledge-note`: update the task's existing note or create it, with the full context of this run. | absolute note path |

Finish with `groundwork workflow status` and a compact report: result, the three key facts, evidence, and the one next action (normally: owner reviews the PR body and pushes).
