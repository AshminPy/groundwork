# Skill intake for GW-3.0 M1

> **Historical document.** It describes research at that date, and its commands and features may no longer apply. For the current version, start at the [README](../../README.md).

Intake record, 2026-12-06, for the M1 change `openspec/changes/m1-native-guidance-planning/`. It lists the external skills considered for Groundwork's five skills and reviewer, what was adopted, and where each piece of the retired 2.x rules and playbooks went. Nothing external is installed or loaded at runtime: adopted text is adapted into Groundwork's own files and credited in [CREDITS.md](../../CREDITS.md).

- [Sources](#sources)
- [Decisions per candidate](#decisions-per-candidate)
- [Playbook to skill mapping](#playbook-to-skill-mapping)
- [2.x rule content: kept, moved, dropped](#2x-rule-content-kept-moved-dropped)

## Sources

| Source | Commit / version | License | How it was read |
|---|---|---|---|
| mattpocock/skills | `f72828b1963140a33111a18bb3c4c64ebac305bc` | MIT (`gh api repos/mattpocock/skills/license`) | `gh api .../contents/<path>?ref=f72828b` |
| affaan-m/ECC | `5064474d4d762dc9640234a41617cccb79185cec`, v2.2.1 | MIT (`gh api repos/affaan-m/ECC/license`) | installed plugin cache `~/.claude/plugins/cache/ecc/ecc/2.2.1/skills/` |

## Decisions per candidate

| Candidate (path at the pinned commit) | Useful behaviour | Decision | Reason |
|---|---|---|---|
| mattpocock `skills/productivity/grilling/SKILL.md` | Decision tree, frontier rounds, a recommended answer per question, facts looked up rather than asked, stop when the frontier is empty | **Adopted** → `skills/clarify` | Matches owner direction 3 (clarify from evidence, ask only material decisions). Changed: evidence-resolved answers are listed with sources before the questions; "relentless" interviewing limited to material decisions; emoji format replaced by plain text. |
| mattpocock `skills/engineering/grill-with-docs/SKILL.md` | Wrapper that also writes ADRs and a glossary | Rejected | A two-line wrapper over `grilling` plus a domain-modeling skill Groundwork does not ship; writing docs during clarification is out of M1 scope. |
| mattpocock `skills/engineering/tdd/SKILL.md`, `tests.md`, `mocking.md` | Test through public seams; tautological and implementation-coupled anti-patterns; mock only system boundaries; vertical slices | **Adopted (partly)** → `skills/validate` | Kept the test-quality rules and the boundary-only mocking rule. Dropped the mandatory red-before-green loop and the "confirm seams with the user before any test" step: owner direction makes TDD a tool where meaningful, not a rule, and seams are usually decidable from the code. |
| mattpocock `skills/engineering/diagnosing-bugs/SKILL.md` | Feedback loop first, minimise, 3–5 falsifiable hypotheses, one-variable probes, tagged debug logs, regression test at a correct seam, cleanup checklist | **Adopted** → `skills/debug` | Matches owner direction 4. Changed: added the root-cause evidence chain (symptom → evidence → causal link → alternatives), read-only-first, and stop after two failed fix attempts; dropped the HITL script reference (not shipped). |
| mattpocock `skills/engineering/code-review/SKILL.md` | Two review axes (standards, spec) in separate fresh contexts; scope creep check | Rejected as a skill; one idea kept | Groundwork's review is the read-only `reviewer` agent, recognised by the unchanged Stop review gate. The spec-axis check "nothing unasked was added" is kept in `agents/reviewer.md`. The Fowler smell list is non-blocking style, outside the reviewer's MUST_FIX scope. |
| mattpocock `skills/engineering/implement/SKILL.md` | Implement from a spec, commit, then review | Rejected | It commits automatically, which conflicts with the owner's approval rule for commits; implementation flow is covered by `plan` + `validate`. |
| ECC `skills/verification-loop/SKILL.md` | Ordered phases: build, types, lint, tests, security scan, diff review | **Adopted (partly)** → `skills/validate` ladder | Kept the ordered-phase idea, merged with Groundwork's 2.x validation ladder. Dropped the fixed 80% coverage target and the npm/pytest commands: commands are derived from the project. |
| ECC `skills/tdd-workflow/SKILL.md` | TDD steps, test runner detection, evidence report | Rejected | Mandates tests-first and 80%+ coverage for every change, contrary to owner direction (TDD where meaningful); 583 lines of framework-specific patterns. |

ECC remains installable by a user; Groundwork neither installs nor depends on it. `setup.sh --verify` reports an enabled ECC as an advisory row with its hook count.

## Playbook to skill mapping

| 2.x playbook | Goes to | Notes |
|---|---|---|
| `research.md` | `reason` | Question, source order, read what you cite, labels, stop rule |
| `explain.md` | `core.md` route "answer directly" | Depth modifiers no longer needed |
| `design.md` | `reason` (decision record), `plan` (design.md questions) | |
| `plan.md` | `plan` | Plan fields, phases with verification, out-of-scope |
| `implement.md` | `plan` + `validate` | |
| `troubleshoot.md` | `debug` | Replaced by the adopted diagnosing-bugs loop plus the RCA evidence chain |
| `validate.md` | `validate` | Plus the GW-3.0 testing standards 1–11 |
| `audit.md` | `agents/reviewer.md` | MUST_FIX vs non-blocking, evidence per finding |
| `deploy.md` | `core.md` safety + `validate` ladder (rungs 5–7) | No separate deploy skill in M1 |
| `document.md` | Dropped | Owner's own documentation rules cover it; no skill in M1 |

## 2.x rule content: kept, moved, dropped

| 2.x content (file) | Status | Where |
|---|---|---|
| Tier table TRIVIAL/STANDARD/MATERIAL (`engineering-workflow.md` §1) | Kept, simplified to small/material | `core.md` |
| Ask-only-when-material (`task-routing.md` §2, `engineering-workflow.md` §4) | Kept | `core.md` |
| Evidence labels and source rules (`evidence-policy.md` §2, §4) | Kept | `core.md` (labels), `reason` (source priority) |
| Evidence priority list (`evidence-policy.md` §1) | Kept, owner order | `reason` |
| Decision record (`evidence-policy.md` §3) | Kept | `reason` |
| Validation ladder, completion evidence table (`evidence-policy.md` §5, §6) | Kept | `validate` |
| RCA rule (`evidence-policy.md` §7) | Kept | `debug` |
| Memory vs repository (`evidence-policy.md` §8) | Kept | `core.md` |
| Architecture questions, variation points, abstractions (`architecture-quality.md`) | Kept, condensed | `plan` |
| OpenSpec loop, `## Verification`, fingerprint, `groundwork task complete` (`engineering-workflow.md` §2) | Kept | `core.md` (tracked work), `plan` (artifacts) |
| Independent review rule and REVIEW RESULT block (`engineering-workflow.md` §2.6, `output-contract.md`) | Kept, block unchanged | `agents/reviewer.md`; read by the unchanged `hooks/require_material_review.py` |
| Investigation continuity file (`engineering-workflow.md` §7) | Kept, condensed | `reason` |
| Safety: no protected-branch push, no weakening controls (`engineering-workflow.md` §4) | Kept | `core.md` |
| Output contract layers, quiet execution (`output-contract.md`) | Condensed to one reply rule | `core.md` |
| Harness metadata line (`output-contract.md`) | Dropped | Its reader, telemetry, records the declared fields as unknown until M3 redefines telemetry |
| STATUS checklist layout (`engineering-workflow.md` §3) | Dropped | Plain-prose verification statement in `validate` |
| Ten-category router (`task-routing.md` §1, §3) | Dropped | Replaced by the `core.md` routing table |
| Playbook / Routine / Role / Skill / Tool glossary (`task-routing.md` §4) | Dropped | Not needed by the routing table; routines keep their own doc |
| Execution model, Agent Teams, builder personas (`engineering-workflow.md` §6) | Dropped | Native Claude Code behaviour; reconsidered in a later milestone if evals show a need |
| Capability resolution order (`engineering-workflow.md` §6a) | Dropped | Covered by "prefer native, then configuration, then existing tools" in `plan` |
| ECC agent and command references (`engineering-workflow.md` §2, §6) | Dropped | ECC is no longer a dependency |
| Reply-format reminder and Stop check (`hooks/groundwork_reply_check.py`) | Retired | Enforced the 2.x output contract; owner-approved M1 decision |
