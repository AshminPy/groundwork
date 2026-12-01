---
description: Split a task into two to four genuinely independent workstreams and run them as a native Agent Team (or subagents when teams are off), driven by the Groundwork state engine.
argument-hint: "<task description>"
disable-model-invocation: true
---

# /agent-team

Task: `$ARGUMENTS`.

Governance: the execution-model rules in `engineering-workflow.md` §6 decide whether a team is justified; this command adds none of its own. Use the playbook for the task's primary category (`~/.claude/groundwork/playbooks/<category>.md`), as `task-routing.md` selects it.

1. Run the `groundwork-workflows:run-workflow` skill with workflow `agent-team`. Work only on the steps the engine returns, using their step ids.
2. Decomposition step: plan with `ecc:planner` (Agent tool, `model: opus`). State in one line why a team beats subagents. If fewer than two independent workstreams exist, say so and fail the step with that reason; the user can run the work in one session instead.
3. Team step: create the team with native Agent Teams when `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` and the session is interactive; otherwise launch the same workstreams as subagents. Each teammate gets: scope, owned files (never shared), the deliverable, the evidence it must return, and a `model` (Sonnet for routine work, Opus for design and review). At most one implementation teammate edits at a time unless file ownership is disjoint.
4. Integration step: merge the results, run the project's own validation commands, then the `groundwork-workflows:independent-review` skill.
5. Any approval step is human-only: show the exact `groundwork workflow approve <RUN> <step>` command for the user's own terminal and wait. The last step, `knowledge-note`: `groundwork-workflows:write-docs` skill, kind `knowledge-note`; update the task's existing note or create it, with what each workstream delivered.
6. Finish with `groundwork workflow status` and a compact reply naming what each workstream delivered and what is unverified. Never report a team that did not run.
