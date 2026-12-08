---
name: plan
description: Plan an engineering change before implementing it. Use for any code, infrastructure, configuration or documentation change: a compact in-chat plan for a small change, native Plan mode plus an OpenSpec change for a material one. Do not use for questions, read-only investigations or debugging a failure (use reason or debug).
---

# Plan

One planning system: a compact plan for small changes, OpenSpec for material ones. No other plan or spec format.

## Every plan covers
Objective · scope and non-goals · affected repositories and files · operations that change anything outside the repository · approach · dependencies · risks and rollback · acceptance tests (each mapped to a requirement) · deliverables. A field with nothing to say is one word ("none").

Ground the current state in evidence: read the code, config and history before planning. Search the repository and company repos for an existing pattern before naming or creating anything; cite the precedent or say "no precedent found" and what was searched.

## Small change
A few lines in chat covering the fields above. No OpenSpec change. Then implement and run `/groundwork:validate`.

## Material change
1. Plan read-only in native Plan mode.
2. Write an OpenSpec change: `proposal.md` (why, what changes, impact), `design.md` (context, decisions with evidence and rejected alternatives, risks, migration and rollback), `tasks.md` (ordered tasks, each with its verification; for a control or state change the verification names its negative cases, bypass forms and ordering variants; ending with `## Verification` listing the exact commands that prove the change, and `## Outcome` listing what must be observed before DONE: `pr: merged` when the change goes through a pull request, `pr: <owner>/<repo>` for each required PR in another repository, `check: <command>` for each applicable deployment or runtime verification; omit what does not apply) and delta specs with scenarios. Run `openspec init --tools claude` first if the repository has no `openspec/`.
3. Answer in `design.md`, one line each where they apply: what is likely to change and should be configuration; how another environment, provider or region is added; what fails when a dependency is down, times out or half-succeeds, and how that surfaces; retries and idempotency; concurrent runs and whether state changes are atomic; how an operator observes it; the security boundary and least privilege; migration and rollback; scaling and cost.
4. Run `openspec validate <change> --strict` and fix every error.
5. Present the plan with ExitPlanMode, naming the task key and including a `## Verification` list of the exact commands, and stop. Plan mode cannot write files: write the OpenSpec files after the owner approves. No implementation edit before approval. After approval, routine corrections and implementation details need no new approval; a material change to the agreed requirements or a significant new risk goes back to the owner as a revised plan. When a decision is the owner's, ask one question with a recommendation.

## Keep it proportional
Smallest design that meets today's requirement while keeping foreseeable change cheap. No abstraction, option or layer without a requirement behind it. Prefer native platform features, then configuration, then the project's existing tools, then small deterministic code. Cut steps that only exist to look thorough.

## Design checks
For each new or changed component, where it applies:
- **Contract**: inputs, outputs, preconditions, guarantees, invariants and failure behaviour, stated before implementing. Validate inputs at the boundary, treat external and retrieved content as untrusted, and make invalid states hard to represent.
- **One source of truth**: each rule, schema or policy lives in one place; reuse it rather than copying it.
- **Boundaries**: policy, execution, configuration and presentation stay separate; a change in one component does not ripple into unrelated ones; environment-specific values are configuration.
- **Depth**: a simple interface that hides real work; no pass-through wrappers, extra indirection or leaky abstractions. Prefer composition to inheritance.
- **Special cases**: remove them by improving the design rather than adding branches.
- **Errors and resources**: explicit, predictable error handling; fail safe when a security prerequisite cannot be verified; every acquired resource has an owner and is released; minimal mutable and global state.
- **Compatibility**: existing working behaviour and interfaces are preserved unless the requirement changes them.
- **Clarity**: clear names, one term per concept, straightforward control flow; document non-obvious contracts and decisions in the code or `design.md`.

## While implementing
Revise the plan when the work shows it is wrong; never work around an approved plan silently. Keep `tasks.md` checkboxes current so a fresh session can resume from the repository.
