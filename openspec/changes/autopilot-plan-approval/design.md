# Design: plan approval gate for Autopilot pr-feedback workflows

Binding contract: P6 addendum "Autopilot for PR feedback through Herdr", §3.2 and §5 (owner-approved 2027-01-01).

## Decisions

```
DECISION            The plan lives in the workflow record (workflow.plan), keyed by revision = sha256(text)[:16].
EVIDENCE            Contract §3.2; the workflow record is already the single source of truth for state
                    (hooks/groundwork_workflows.py mutate, projection).
WHY                 One record, one lock: the approval and the state change commit together under the ledger lock,
                    and the decision's revision check runs inside the same locked update (no time-of-check gap).
TRADEOFFS           Only the current plan text is kept; earlier revisions remain in the history by revision id.
VALIDATION METHOD   tests/test_workflow.py test_autopilot_plan_approval.
UNCERTAINTY         none.
```

```
DECISION            plan-decision's "workflow" field is the workflow id (for example GW-12).
EVIDENCE            Contract §3.2 lists {interface, workflow, revision, decision, note?} with no separate id, and
                    §3.1 uses "workflow" for the id in launched and released.
WHY                 Consistent with the other Autopilot requests.
TRADEOFFS           Differs from resume and cancel requests, where "workflow" is the name pr-feedback.
VALIDATION METHOD   Tests: a request naming another id is refused.
UNCERTAINTY         H1 must build the same shape; recorded in the shared notes.
```

```
DECISION            Owner-only enforcement is a PreToolUse hard deny in the existing task gate, checked before every
                    other decision, plus a refusal in plan-decision when CLAUDECODE, GROUNDWORK_AUTOPILOT or
                    GROUNDWORK_WORKFLOW is set. The deny also covers Herdr's collector owner flags and writes to
                    Herdr's cloudops/*-request.json.
EVIDENCE            Contract §5; the gate already denies GitHub writes during a workflow (WorkflowDeny), and a hook
                    deny holds in every permission mode (docs/PERMISSIONS.md, prove-automode-boundaries).
WHY                 A deny that runs first cannot be preceded by a prompt the owner might approve by habit; the
                    environment refusal covers programs the gate cannot read.
TRADEOFFS           Text checks on code the gate cannot parse may deny a harmless command that names the verb and
                    Groundwork together inside python3 -c or a here-document.
VALIDATION METHOD   test_autopilot_plan_gate_owner_only (21 denied forms plus a shell script, 10 counter-examples,
                    5 permission modes).
UNCERTAINTY         A program file that calls the CLI with a cleaned environment is not detected (Known limits).
```

```
DECISION            The plan lock reuses command_changes_state (the gate's read-only classification) for commands
                    and covers the file tools by path; Groundwork's own workflow commands and autopilot pause|stop
                    pass.
EVIDENCE            Contract §5 ("existing read-only classification reused").
WHY                 No second classifier to drift.
TRADEOFFS           Tests cannot run before approval; investigation is read-only.
VALIDATION METHOD   Tests before approval, after approval, after a changed plan, after request_changes.
UNCERTAINTY         none.
```

```
DECISION            Pause: deny workflow push and publish in a GROUNDWORK_AUTOPILOT=1 session unless
                    A/state.json says running; missing or unreadable counts as not running.
EVIDENCE            Contract §3.1 pause; the brief ("missing file = not running").
WHY                 Fail closed: an Autopilot session without a readable owner state may not write to GitHub.
TRADEOFFS           Depends on G1 writing state.json with a "state" field.
VALIDATION METHOD   tests/test_permission_boundaries.py test_autopilot_boundaries.
UNCERTAINTY         The file format is G1's; only "state" is read.
```

## Architecture checks

- Likely to change: the plan size limit and the origin value (constants in the module).
- Another origin would add a value to the origin check; the gate reads `autopilot` and `plan_approved` from
  `active_workflow()`, not the record's shape.
- Failure: an unreadable record in an Autopilot session locks the worktree (fail closed); an unreadable state file
  means not running.
- Observability: every plan submission and decision is in the task history; `plan-show` and the projection's `plan`.
- Security boundary: owner actions only outside Claude sessions; hard denies run before any prompt.
- Rollback: revert the two modules; manual workflows never read the new fields.
- Scale and cost: no new network calls; the gate adds string checks and, only where an active-workflow marker covers
  the path, the existing ledger read.

## Verification

- `/opt/homebrew/bin/python3 tests/test_workflow.py` (paths: hooks/groundwork_workflows.py, tests/test_workflow.py) (local)
- `/opt/homebrew/bin/python3 tests/test_permission_boundaries.py` (paths: hooks/groundwork_task_gate.py, tests/test_permission_boundaries.py) (local)
- `(rc=0; for f in tests/test_*.py; do /opt/homebrew/bin/python3 "$f" > /dev/null 2>&1 || { echo "FAILED $f"; rc=1; }; done; exit $rc)` (local)
- `openspec validate autopilot-plan-approval --strict` (paths: openspec/changes/autopilot-plan-approval) (local)
