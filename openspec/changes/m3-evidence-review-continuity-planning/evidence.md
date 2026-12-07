# Evidence: M3 — Evidence, review and continuity (planning)

Sanitized: results, the commands that produced them, short quoted output. No transcripts, secret values or account identifiers. Home paths shown as `~`. Planning evidence only; implementation evidence is added from task 1 onward.

- [P1 Code read for the plan](#p1-code-read-for-the-plan)
- [P2 Inputs from M2](#p2-inputs-from-m2)
- [P3 Owner decisions and vault discovery](#p3-owner-decisions-and-vault-discovery)

## P1 Code read for the plan

Repository at `c4caeeb`, branch `gw3/m3-evidence-continuity`. Read-only inventory (Sonnet subagent), key symbols spot-checked with `grep -n`.

| Claim | Source |
|---|---|
| Masked compound runs are not recorded; only a note is emitted | `hooks/groundwork_task_gate.py:1048` `verification_match` |
| A passing run removes the failure counter | `hooks/groundwork_tasks.py:923` `record_verification` (pop at `:935`) |
| No first-pass field exists | `grep -rn first_pass hooks` → no match |
| Review capture keeps the first report per `agent_id`; round cap 2 | `hooks/groundwork_tasks.py:1357`, `:1324` |
| PR record is the URL only | `hooks/groundwork_task_gate.py:1631` `record_pr` |
| AWAITING_EXTERNAL exists; completion has no PR check | `hooks/groundwork_tasks.py:56`, `:1562` `completion_problems` |
| Note check: set, exists, readable, key present | `hooks/groundwork_tasks.py:1408` `note_ref_problem` |
| No gate or Stop hook reads the brief | `grep -n -i brief hooks/groundwork_task_gate.py hooks/require_material_review.py` → no match |
| Unknown ledger schema is refused as untrusted | `hooks/groundwork_tasks.py:285` |
| Registered events include PreCompact and SessionStart | `hooks/hooks.json` |
| CLI entry point | `scripts/groundwork_cli.py` (`cmd_task` delegates to `groundwork_tasks.py`) |
| Reviewer definition: Read, Grep, Glob; REVIEW RESULT block | `agents/reviewer.md` |

## P2 Inputs from M2

- Carry-over (mandatory): compound-command validation failure capture (`docs/GW-3.0.md` § 6 M3 row; M2 exit report Limitation 3).
- Limitation 14 (resumed reviewer report not recorded): owner decision OD1.
- Desktop fixture lesson: Desktop's Bash PATH resolved the installed `gh` ahead of the fixture stub (`~/cybertls/gw3-evidence/m2-2026-12-06/desktop2/DESKTOP-RESULTS-2.md`).
- Auto mode lesson: a hook that changes tool input leaves the auto mode classifier without a verdict (observed 2026-12-07 on `archive_session`), so decision 1 avoids input rewriting.

## P3 Owner decisions and vault discovery

- OD1–OD3 recorded 2026-12-07 (design § Owner decisions).
- Vault discovery (read-only): Obsidian's registry `~/Library/Application Support/obsidian/obsidian.json` lists 4 registered vaults, all present on disk; one is the work knowledge vault and one contains the personal notes folder. The paths are private and are presented to the owner outside the repository for confirmation (task 0.3).
- Configuration precedent: `GROUNDWORK_REVIEWERS` environment variable (`hooks/groundwork_tasks.py:1327`); no other Groundwork configuration file holds user paths (`~/.claude-gw30-m0/groundwork/env` only registers the CLI on `PATH`).
