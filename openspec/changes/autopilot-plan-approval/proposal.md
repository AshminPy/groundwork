# Proposal: plan approval gate for Autopilot pr-feedback workflows

## Why

The owner approved a manually activated Autopilot for the PR Feedback Assistant (P6-D18 to D24). Autopilot sessions
run in Claude's native auto mode, where no one answers routine prompts. The owner must still decide on the plan
before code changes, and that decision must come from an owner action: Claude can never approve its own plan, and a
changed plan voids the earlier approval (P6-D21). Pause and Stop must stop pushes and replies (P6-D13), and
Autopilot's own state must never be written by a Claude session. Today nothing records a plan or enforces these.

## What Changes

- `groundwork workflow start` accepts an optional `"origin": "autopilot"`, recorded as `workflow.origin`. Without it
  the workflow is manual and unchanged.
- New state `awaiting_plan_approval` (Autopilot workflows only) and three verbs: `plan` (the session submits its
  plan; revision = sha256(text)[:16]; a new text voids an approval), `plan-show`, and `plan-decision` (the owner's
  approve, request_changes or reject on the current revision only).
- The Autopilot brief tells the session to submit its plan and wait.
- Task gate: hard deny, in every session and permission mode, of `workflow plan-decision` and
  `autopilot start|enroll|unenroll`; of direct writes to `$CLAUDE_CONFIG_DIR/groundwork/autopilot/` and the task
  ledger; of edits and state-changing commands in an Autopilot workflow's worktree until its current plan is
  approved; and of workflow push and publish in an Autopilot session while Autopilot is paused or stopped.

## Non-goals

- The Autopilot controller, its CLI and state file (piece G1) and the Herdr control centre (piece H1).
- Changing any existing control: native prompts for push and publish, raw push and `gh` write denial, merge denial,
  the review gate and deny rules stay as they are.
- Enabling Autopilot for real work.

## Impact

- Code: `hooks/groundwork_workflows.py`, `hooks/groundwork_task_gate.py`.
- Tests: `tests/test_workflow.py`, `tests/test_permission_boundaries.py`.
- Docs: `docs/WORKFLOWS.md`.
