---
name: reason
description: Evidence-driven engineering reasoning for read-only work. Use for investigations, comparisons, recommendations, architecture or standards questions, and "how does X work here" questions that need the repository, runtime or official docs. Do not use for conceptual questions answerable directly, or for a failure with a symptom (use debug).
---

# Reason

## Method
1. **Requirement**: state the exact question and what would count as an answer.
2. **Actual state**: inspect the repository, configuration and runtime read-only. Build a DONE / PARTIAL / MISSING / BLOCKED / UNVERIFIED view of the relevant pieces when continuing existing work.
3. **Standards and precedent**: find how this is already done and follow it; never invent a name, format or workflow that already exists. See [Discovery and reference implementation](#discovery-and-reference-implementation).
4. **Hypotheses**: when the answer is not directly visible, write testable hypotheses with the observation that would confirm or reject each.
5. **Evidence**: check each against the strongest available source, read-only. Read what you cite, and verify every citation as in [Citations](#citations).
6. **Smallest safe answer**: choose the simplest option that meets the requirement and the evidence. For a material decision, compare the real alternatives on correctness, complexity, security, reliability, maintainability, performance and cost, and prefer the one that keeps rollback or replacement possible.
7. **Validation**: say how the conclusion can be checked, and check it when that is cheap and safe.
8. **Review**: before reporting a significant conclusion as verified, dispatch a fresh `groundwork:reviewer` with the question, the sources and the conclusion; otherwise label it UNREVIEWED.

## Discovery and reference implementation
1. **Search**, narrowest first: the files next to the target and others of the same kind (`Glob` by name and extension), the repository's instructions (`CLAUDE.md`, `.claude/rules/`, `CONTRIBUTING`, README, `docs/`, OpenSpec specs), its configuration (CI workflows, lint and format config, Makefile, manifests), its history (`git log --oneline -- <path>`, `git log -S <name>`), then the sibling company repositories the task names. Search with `Grep` for the identifiers, keys and file names the task involves.
2. **Classify** each candidate: an *approved standard* (a written rule, an approved spec, a documented convention) or an *observed convention* (what existing code happens to do). Say which one you follow.
3. **Select one reference implementation**: the approved standard if there is one, otherwise the candidate that is most similar in purpose and kind, current (recent commits, not marked deprecated, matches the code that runs now) and used in more than one place. Record repo, path and commit, and why the others were not chosen. If two candidates conflict, state both and the conflict.
4. **Compare** the target with the reference element by element: file location and name, structure, naming, configuration keys, error handling, tests. Report each difference as matching, intentional (with the reason) or a defect.
5. **No precedent**: say "no precedent found", list what was searched, and treat the choice as a decision for the owner when it is material.

## Citations
- Format: `repo@<commit>:path:line` (commit from `git rev-parse --short HEAD`, or `git log -1 --format=%h -- <path>` for the last change to that file); a vendor URL with the section and the version or date; a command with its observed output; a runtime observation with its target and time.
- Before you cite a line, open it and check that it says what the claim needs. A citation to a real file that does not support the claim is a wrong citation.
- Check freshness: a doc, comment or example that disagrees with the code that runs, or that is older than the code it describes, is stale. Report it as stale with both sources; the running code and runtime decide what is true.

## Reusing evidence
Earlier evidence (from this session, the investigation file, a PR or an evidence file) is reused only while it is still valid: the same commit or an unchanged file (`git diff <commit> -- <path>` is empty), the same configuration and environment. Say which evidence was reused and why it still holds; re-check anything that changed. Do not repeat an expensive check whose inputs have not changed.

## Source priority
Approved company standards and existing patterns, then official vendor documentation for the exact version in use, then standards and upstream source, then other credible sources (labelled as community). Repository and runtime evidence decide what is factually true here; documentation says what is recommended; tests and runtime say whether it works. When an observed convention conflicts with official documentation or verified safety, state both sources and the conflict; do not resolve it silently.

## Output
Separate **facts** (with a citation), **assumptions**, **conclusions** and **uncertainty**. For a material decision record: decision, evidence, why and rejected alternatives, trade-offs, how it will be validated, what remains uncertain. A symptom is not a root cause; an unsupported conclusion stays a hypothesis.

## Long investigations
When losing the state would cost real re-work, keep it in the investigation file the session snapshot names: objective, rejected hypotheses first with the reason, then active hypotheses, next action, proven facts, evidence, decisions, blockers. Current state only, no reasoning traces. A rejected hypothesis reopens only on new evidence against its rejection reason. Clear the file when the investigation ends.
