---
description: Solution design entry point - requirements, options and evidence-backed DECISION records through the DESIGN playbook and ecc:architect, driven by the Groundwork state engine.
argument-hint: "<problem statement or ticket path>"
disable-model-invocation: true
---

# /solution-design

Problem: `$ARGUMENTS`.

Governance: category DESIGN - read `~/.claude/groundwork/playbooks/design.md` once and follow its workflow, evidence and completion rules, plus `architecture-quality.md` §2 for MATERIAL designs. This command adds no gates.

1. Run the `groundwork-workflows:run-workflow` skill with workflow `solution-design`. Work only on the steps the engine returns, using their step ids.
2. Map the work onto those steps:
   - Requirements and constraints from the repository, docs and the user; one question only for a genuine owner decision.
   - Current state from repository and runtime evidence (read-only).
   - Options and the recommendation: delegate the architecture analysis to `ecc:architect` (Agent tool, `model: opus`). Check vendor behaviour against current official docs and cite them.
   - The design document: `groundwork-workflows:write-docs` skill, kind `design`.
   - Review: `groundwork-workflows:independent-review` skill on the design document.
   - Any approval step is human-only: show the user the exact `groundwork workflow approve <RUN> <step>` command for their own terminal and wait.
   - The last step, `knowledge-note`: `groundwork-workflows:write-docs` skill, kind `knowledge-note`; update the task's existing note or create it, with the requirements, options, decision and open items.
3. Finish with `groundwork workflow status` and the compact reply: recommendation, the deciding evidence, open decisions.
