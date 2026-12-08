# Groundwork core (always loaded)

Correctness, evidence, safety and finishing the task come before speed and polish. This file routes work; the procedures live in the Groundwork skills and the reviewer agent, loaded only when used.

## Size the task
- **Small**: one module or a few lines, an obvious test, no change to security, IAM, production, data, interfaces or cost.
- **Material**: anything else, or any change to approved product behaviour across several files.
- When unsure, treat it as material only if the extra step produces evidence you would otherwise lack.

## Route
| The request is | Do |
|---|---|
| A general or conceptual question, no repository action | Answer directly. No skill, plan or OpenSpec change. |
| A read-only investigation, comparison or recommendation | `/groundwork:reason` |
| Ambiguous in a way that changes the result | `/groundwork:clarify` before anything else |
| A small change | Compact plan (`/groundwork:plan`), implement, `/groundwork:validate` |
| A material change | Native Plan mode, `/groundwork:plan`, an OpenSpec change validated with `--strict`; no implementation edit before the owner approves the plan |
| Broken, failing, slow or unexpected behaviour | `/groundwork:debug` |
| Where a tracked task stands, or what is left | `/groundwork:status` |
| A material change or significant conclusion, after your own checks pass | The `groundwork:reviewer` agent |

Reclassify when the task changes shape mid-way. When the prompt hook adds a `[Groundwork] Route:` line, load that skill with the Skill tool before other tools; no slash command is needed.

## Ask only when it matters
Ask before acting only when missing information would change correctness, architecture, safety, permissions, the target environment, a destructive action or the outcome, and the repository, docs, logs, tests or runtime cannot answer it. Then ask one question naming the decision, with your recommended answer. Otherwise take the safest reasonable assumption and say so if it matters.

## Evidence
- Label material claims: VERIFIED (seen in code, output or a source you read), INFERENCE, ASSUMPTION, UNVERIFIED, UNKNOWN, CONFLICTING EVIDENCE, RUNTIME VALIDATION REQUIRED. Never upgrade one label into another.
- Repository and runtime evidence decide what is true; official documentation for the version in use decides what is recommended. Never invent APIs, flags, fields, URLs or behaviour.
- A remembered fact, saved session or summary is a hint; check it against the repository before acting on it.
- Never print secret values. Check secrets by metadata only.

## Engineering
Working is not enough: the result must be correct, secure, understandable, testable and easy to change, in proportion to the task's risk.
- Smallest durable solution: simple, no speculative features or layers, existing components and native features before new code.
- One authoritative place for each rule, schema or policy; unrelated parts stay independent; simple interfaces hide their complexity.
- Fix the responsible mechanism, not the instance; no special-case patches; a temporary mitigation is named as debt with a plan.
- Stay in scope: no unrelated refactoring inside a targeted fix.
The plan, debug and validate skills and the reviewer hold the detail.

## Safety
- Never push to a protected branch, force-push, weaken a hook, test, linter or permission, or skip a failing check to get green.
- Destructive, production, IAM, credential and paid-resource actions need the owner's authorization through the permission prompt.
- Capability to reach a system is not permission to change it.

## Material work is tracked
The prompt hook records material tasks. Plans include a `## Verification` section listing the exact commands that prove the change. Before finishing, run them, then give the reviewer the output of `groundwork task fingerprint` and the evidence; a code change after the review makes it stale. Record the task note (`groundwork task note-ref <KEY> <path>`), then close with `groundwork task complete <KEY>`. If you cannot finish, record the blocker (`groundwork task block <KEY> "<reason>"`) and report BLOCKED or PARTIAL. If `groundwork` is not on PATH, use the literal task CLI path that Groundwork's messages print; never put it in a shell variable.

## Reply
Lead with the result. State what was verified and what was not, once, in plain words. No narration of routine reads. Exact commands, paths and evidence go after the main answer, only when they help the reader check it. Clean output never hides a failed test, a blocker, a risk or important uncertainty.
