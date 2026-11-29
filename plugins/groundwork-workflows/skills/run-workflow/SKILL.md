---
description: Drive a Groundwork workflow run through the deterministic state engine (start, next, claim, submit, fail, status). Used by every groundwork-workflows command; progression comes from the engine, never from prose gates.
user-invocable: false
---

# Run a workflow through the Groundwork state engine

Inputs: workflow name `<wf>` and task key `<KEY>`.

1. Record the task in the ledger if it is not there yet: `groundwork task intake "<description>"`. Note the key it prints. `groundwork task list` shows existing keys.
2. Start the run: `groundwork workflow start <wf> --task <KEY>`. Note the run id `<RUN>` it prints; every later command takes it.
3. Loop until the engine reports the run COMPLETED, FAILED or BLOCKED:
   - `groundwork workflow next <RUN>` lists the steps that can start. Work only on steps it returns.
   - `groundwork workflow claim <RUN> <step>` before working on a step.
   - Do the step as the calling command describes it.
   - On success: `groundwork workflow submit <RUN> <step> --summary "<one line>" --evidence <ref>` (repeat `--evidence` for several). `<ref>` is a concrete artefact: a file path, a command plus its result line, or a REVIEW RESULT fingerprint. A refused submit prints the unmet criterion; fix that, do not argue with it.
   - On failure: `groundwork workflow fail <RUN> <step> --reason "<exact error>"`. Report the failure word for word. Do not retry by changing the check.
4. `groundwork workflow status <RUN>` shows the run state at any time, and `groundwork workflow diagram <RUN>` the coloured state diagram. Report the status at the end.

Rules:
- The engine decides what runs next and whether a step is complete. Do not skip, reorder or self-approve steps.
- An approval step is human-only. `groundwork workflow approve` is denied from Claude's Bash. Stop, show the user the exact command to run in their own terminal (`groundwork workflow approve <RUN> <step>`), and wait. After the user confirms, check `groundwork workflow status <RUN>` before continuing.
- A code change after validation or review makes those steps stale. Run them again when `next` returns them.
- If `groundwork workflow` is not available (`groundwork workflow --help` fails), stop and report BLOCKED: the state engine is not installed. Do not substitute an ad-hoc gate.
