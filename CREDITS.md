# Credits and attribution

Groundwork is a thin governance layer, not a fork. This page states plainly what is original to this repository and what is not, so nobody mistakes one for the other.

## What Groundwork installs from elsewhere (not modified, not redistributed here)

| Project | What it is | License | Source |
|---|---|---|---|
| **OpenSpec** | Spec-driven development CLI — proposal/spec/design/tasks lifecycle. Author/org: Fission AI. | MIT | https://github.com/Fission-AI/OpenSpec |

`install.sh` installs OpenSpec from its official npm package. Groundwork does not vendor, copy, or modify its source. Bugs in OpenSpec belong upstream — please report them to that repository. Groundwork 3.0 no longer installs ECC; earlier releases did.

## Skill content adapted from other projects

Three Groundwork skills adapt text from these MIT-licensed sources. Each skill names its source in its own header; the intake record ([docs/research/SKILL-INTAKE-2026-12-06.md](docs/research/SKILL-INTAKE-2026-12-06.md)) lists what was taken, changed and left out.

| Groundwork file | Adapted from | Commit | License | Source |
|---|---|---|---|---|
| `skills/clarify/SKILL.md` | `skills/productivity/grilling/SKILL.md` | mattpocock/skills `f72828b` | MIT | https://github.com/mattpocock/skills |
| `skills/validate/SKILL.md` | `skills/engineering/tdd/SKILL.md`, `tests.md`, `mocking.md` | mattpocock/skills `f72828b` | MIT | https://github.com/mattpocock/skills |
| `skills/validate/SKILL.md` | `skills/verification-loop/SKILL.md` (v2.2.1) | affaan-m/ECC `5064474` | MIT | https://github.com/affaan-m/ECC |
| `skills/debug/SKILL.md` | `skills/engineering/diagnosing-bugs/SKILL.md` | mattpocock/skills `f72828b` | MIT | https://github.com/mattpocock/skills |

## What is original to Groundwork

Everything under `rules/`, `hooks/`, `scripts/`, `tests/`, `agents/`, the skills not listed above, and this documentation was written for this repository:

- `rules/core.md` — task sizing, routing, the ask threshold, the evidence labels
- `skills/plan`, `skills/reason`, `agents/reviewer.md` — planning, reasoning and review procedures
- `hooks/require_material_review.py` — the deterministic independent-review gate
- `hooks/block_protected_push.py` — the protected-branch/force-push guard
- `scripts/merge_settings.py`, `scripts/unmerge_settings.py`, `install.sh`, `uninstall.sh`
- All of `docs/`

© Ashmin ([@AshminPy](https://github.com/AshminPy)), MIT licensed — see [LICENSE](LICENSE).

## Development history

Groundwork's rules and hooks were developed and validated through an actual migration of a personal Claude Code harness from a large custom system (22 hooks, 39 skills, ~200KB of enforcement scripts) onto ECC + OpenSpec. The gaps Groundwork fixes — non-deterministic review, an unnecessary approval stop, unproven completion claims — were found by testing the plain ECC + OpenSpec combination against a battery of controlled scenarios, documented honestly including the first attempts that didn't work. See [docs/VALIDATION.md](docs/VALIDATION.md).

## Naming

"Groundwork" was chosen to name this repository's own contribution specifically — the evidence-grounded rules and gates — not as a name for ECC, OpenSpec, or Claude Code themselves. If you're citing this project, cite it as "Groundwork (built on ECC and OpenSpec)", not as a component of either upstream project.
