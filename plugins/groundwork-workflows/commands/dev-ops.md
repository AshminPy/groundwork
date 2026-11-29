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
| `intake` | Read the ticket. Use the task key from the run start (no second intake). List requirements and acceptance criteria. Ask one question only if a requirement is missing and the repo cannot answer it. | ticket path + task key |
| `pattern` | Read the candidate patterns. Pick the one whose applicability matches the ticket; state why, and which inputs and limitations apply. If none fits, fail the step with the reason. | pattern path + version |
| `plan` | Plan with `ecc:planner` (Agent tool, `model: opus`): files to change, variables, validation commands, rollback. Keep to existing module conventions in the infra dir. | plan text or file path |
| `approve-plan` | Human-only. Stop and show the user the exact `groundwork workflow approve approve-plan` command to run in their own terminal. Wait. | (set by the engine) |
| `implement` | Make the smallest Terraform change in the infra dir that meets the plan. No real backends, no credentials, no `apply`. | changed file list |
| `validate` | Run the `groundwork-workflows:validate-infra` skill on the infra dir. | check table |
| `review` | Run the `groundwork-workflows:independent-review` skill. Add `ecc:security-reviewer` when IAM, network or secrets are touched. | REVIEW RESULT `Reviewed:` fingerprint |
| `pr` | Run the `groundwork-workflows:write-docs` skill, kind `pr-body`, output `<infra dir>/PR_BODY.md`, ending with the reviewer's REVIEW RESULT block verbatim. Commit locally only if the user asked. Never push or open a PR. | PR body path |

Finish with `groundwork workflow status` and a compact report: result, the three key facts, evidence, and the one next action (normally: owner reviews the PR body and pushes).
