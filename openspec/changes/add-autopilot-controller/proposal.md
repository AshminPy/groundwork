# Proposal: Autopilot controller for the pr-feedback workflow

## Why

The owner approved a manually activated Autopilot for the PR Feedback Assistant, controlled from the Herdr CloudOps
app (integration contract P6 addendum, decisions P6-D18 to P6-D24). Groundwork must own the Autopilot state, the
eligibility and dispatch decisions, the session leases and the launch preflight, so the client only sends typed
requests and opens the session tab Groundwork describes. Nothing in Groundwork does this today.

## What Changes

- New `hooks/groundwork_autopilot.py`: the `groundwork autopilot` verbs `status start pause stop enroll unenroll next
  launched released`, the projection JSON, the six-check launch preflight, the dispatch rules (one writer, live
  leases, resume at most once per 10 minutes and 3 times, never relaunch a rejected or terminal workflow), and an
  append-only `events.jsonl` with the projection metrics. State lives under `$CLAUDE_CONFIG_DIR/groundwork/autopilot/`.
- The same file is a hook on `Notification` (`permission_prompt`), `PostToolUse` and `PostToolUseFailure`: in an
  Autopilot session (`GROUNDWORK_AUTOPILOT=1`) it records a pending permission prompt and clears it on the next tool
  result. It exits at once in every other session.
- `scripts/groundwork_cli.py`: `groundwork autopilot …` passes through to the installed module, like `workflow`.
- `scripts/merge_settings.py`, `install.sh`, `uninstall.sh`: install and register the new hook (20 hook entries).
- `docs/AUTOPILOT.md` (new) and `docs/ARCHITECTURE.md`.
- `tests/test_autopilot.py` (new); the hook-count checks in `tests/test_hooks.py` and `tests/test_setup.py`.

## Non-goals

- The plan-approval gate, the `origin` request field and the `awaiting_plan_approval` state (a parallel change owns
  `groundwork_workflows.py` and `groundwork_task_gate.py`).
- The Herdr control centre.
- Real-work Autopilot: `start` is refused unless every enrolled repository is listed as disposable. `real_work` and
  `max_writers` other than 1 are ignored with a warning.
- Merge automation, a headless engine, or any second approval channel.

## Impact

- Every session gains three cheap hook entries that return immediately unless `GROUNDWORK_AUTOPILOT=1`.
- No existing verb, gate or control changes behaviour.
