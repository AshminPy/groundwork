---
name: reason
description: Evidence-driven engineering reasoning for read-only work. Use for investigations, comparisons, recommendations, architecture or standards questions, and "how does X work here" questions that need the repository, runtime or official docs. Do not use for conceptual questions answerable directly, or for a failure with a symptom (use debug).
---

# Reason

## Method
1. **Requirement**: state the exact question and what would count as an answer.
2. **Actual state**: inspect the repository, configuration and runtime read-only. Build a DONE / PARTIAL / MISSING / BLOCKED / UNVERIFIED view of the relevant pieces when continuing existing work.
3. **Standards and precedent**: find how this is already done: approved company standards, the repository's conventions, sibling repos. Cite the precedent (repo and path) and follow it; never invent a name, format or workflow that already exists.
4. **Hypotheses**: when the answer is not directly visible, write testable hypotheses with the observation that would confirm or reject each.
5. **Evidence**: check each against the strongest available source, read-only. Read what you cite.
6. **Smallest safe answer**: choose the simplest option that meets the requirement and the evidence.
7. **Validation**: say how the conclusion can be checked, and check it when that is cheap and safe.

## Source priority
Approved company standards and existing patterns, then official vendor documentation for the exact version in use, then standards and upstream source, then other credible sources (labelled as community). Repository and runtime evidence decide what is factually true here; documentation says what is recommended; tests and runtime say whether it works. When an observed convention conflicts with official documentation or verified safety, state both sources and the conflict; do not resolve it silently.

## Output
Separate **facts** (with source), **assumptions**, **conclusions** and **uncertainty**. For a material decision record: decision, evidence, why and rejected alternatives, trade-offs, how it will be validated, what remains uncertain. A symptom is not a root cause; an unsupported conclusion stays a hypothesis.

## Long investigations
When losing the state would cost real re-work, keep it in the investigation file the session snapshot names: objective, rejected hypotheses first with the reason, then active hypotheses, next action, proven facts, evidence, decisions, blockers. Current state only, no reasoning traces. A rejected hypothesis reopens only on new evidence against its rejection reason. Clear the file when the investigation ends.
