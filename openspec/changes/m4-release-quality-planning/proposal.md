# Proposal: M4 — Release candidate, pilot and benchmarking

C IDs: C01–C09 release acceptance (blueprint §7 T01–T14), C06 (validation before review), C09 (material failures, continuous improvement, measurement). M2 and M3 code is used as delivered; it is changed only where an owner decision or a carried criterion requires it.
Blueprint: `docs/GW-3.0.md` §6 M4, §7 (mandatory tests, comparative trials, release gates). Baseline: M3 at `9c20901` (`docs/GW3-M3-EXIT-REPORT.md`).

## Why

1. **Release criteria are still open.** M2 and M3 left mandatory criteria not run. They are listed in `design.md` § Carried acceptance criteria with their source and original threshold. None of them may be marked PASS until it runs.
2. **The owner decided three open items** (2026-12-07): correct `a && b` attribution, require fresh validation and review when an open PR receives new changes (mandatory before release), keep the review packet location unless worktree or Desktop testing shows a problem.
3. **First-pass quality is low.** The independent reviewer and the owner find what the implementer should have found (`evidence.md` § P1):
   - 23 material findings in M0–M3: 12 found by independent review, 6 by the owner, 5 by acceptance runs, 0 by the implementer before review.
   - 7 were security or bypass findings, the largest category. The current skills do not ask the implementer to hunt for bypasses (`evidence.md` § P2).
   - 4 were incomplete fixes of earlier findings (#5, #10, #14, #22).
   - One review dispatch failed the gate (W1).
4. **Controlled fixtures alone are a weak guide** (owner decision, 2026-12-07). Real engineering work should shape the formal comparison. So M4 runs in three phases: a release candidate, a pilot on normal work, then formal benchmarking.

## What Changes

- **M4A — Release candidate readiness.**
  - Fix the known material gaps: OD-A `&&` attribution, OD-B PR revalidation, OD-D trusted `gh` for PR read-back, R8 classification gap, R12 printed runner forms.
  - Targeted skill changes in `validate`, `plan` and `debug` (`design.md` § First-pass quality). No new agents, hooks or review stages.
  - Complete the outstanding mandatory acceptance rows R1–R15 with their original thresholds. Valid existing evidence is reused. Only controls whose code changed since their evidence are retested.
  - Full automated regression, plus install, health and rollback verification.
  - Ends with one independent review and an owner-accepted release candidate pinned to a commit.
- **M4B — Controlled real-world pilot.**
  - After the owner's go-ahead, the accepted candidate becomes the owner's default Groundwork configuration, with a verified backup and rollback.
  - Evidence from normal engineering tasks: correctness, first-pass quality, interventions, tokens, execution time and failures.
  - Stop conditions roll the candidate back.
- **M4C — Formal comparative benchmarking.**
  - Deferred until the pilot gives enough real-world feedback.
  - Plain Claude Code, repaired 2.6, the M3 baseline and the candidate, with the same reviewer and five metrics.
  - Required before the stable release.

## Non-goals

- New agents, hooks, review stages or frameworks; a claim scanner; a second ledger.
- Weakening or bypassing any review gate, including the live `~/.claude` review hook.
- Changing reviewer standards, test thresholds or acceptance thresholds to improve a metric.
- Marking any criterion PASS that has not run and met its threshold.
- Capabilities deferred after Core (scope gate, stale-plan rows; M2 design § Deferred security capabilities).
- A dashboard or external telemetry export.
- Company Intelligence responsibilities (Obsidian-first discovery, reusable pattern catalogues, human pattern approval, continuous knowledge improvement). They stay in that future capability and are not added to Core.

## Capabilities

### New Capabilities
- `release-acceptance`: carried criteria with original thresholds, `&&` attribution, packet location check, the release-candidate gate, the pilot and the stable-release gate.
- `pr-revalidation`: fresh validation and review before new commits reach an open recorded PR.
- `first-pass-quality`: skill requirements for the implementer's own checks before review, and the benchmark protocol for M4C.

### Modified Capabilities
- None in the accepted specs. The M3 change's `verification-evidence` rule for ambiguous compound results is applied to `&&` through `release-acceptance`.

## Impact

- Code (M4A): `hooks/groundwork_task_gate.py` (`&&` attribution, PR-branch push check, trusted `gh` read-back, S5 classification), `hooks/block_protected_push.py` only if the push check belongs there (task A2.2 decides with evidence), `hooks/groundwork_tasks.py` (PR head update).
- Skills (M4A): `skills/validate/SKILL.md`, `skills/plan/SKILL.md`, `skills/debug/SKILL.md`.
- Tests: `tests/test_authority.py`, `tests/test_task_lifecycle.py`, `tests/test_evidence_continuity.py`; pilot and benchmark material outside the repository.
- Docs: `docs/GW-3.0.md` §6 M4 row, M4 exit reports per phase, operating guide, compatibility matrix.
- Live `~/.claude`: unchanged in M4A (isolated profile only). Changed in M4B only after the owner's go-ahead, through `setup.sh` with its backup. Desktop rows need owner runs.
