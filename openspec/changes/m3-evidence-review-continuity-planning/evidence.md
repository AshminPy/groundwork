# Evidence: M3 — Evidence, review and continuity (planning)

Sanitized: results, the commands that produced them, short quoted output. No transcripts, secret values or account identifiers. Home paths shown as `~`. Planning evidence only; implementation evidence is added from task 1 onward.

- [P1 Code read for the plan](#p1-code-read-for-the-plan)
- [P2 Inputs from M2](#p2-inputs-from-m2)
- [P3 Owner decisions and vault discovery](#p3-owner-decisions-and-vault-discovery)
- [N1 Native mechanism checks](#n1-native-mechanism-checks)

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

- Owner approval with safeguards S1–S5 and confirmation of the work and personal vault roots: 2026-12-07 (design § Implementation safeguards). The roots are held in the isolated profile's `settings.json` `env` only.

## N1 Native mechanism checks

Official docs: SOURCE https://code.claude.com/docs/en/hooks · read 2026-12-07 (no page date; features listed up to v2.1.328) · claims below. Local CLI: Claude Code 2.1.316.

| # | Check | Result | Source |
|---|---|---|---|
| 1.1 | PostToolUse Bash input | `tool_name`, `tool_input`, `tool_response`, `tool_use_id`, optional `duration_ms`; no exit status field; fires only on success | docs § PostToolUse input |
| 1.1 | PostToolUseFailure input | `tool_name`, `tool_input`, `tool_use_id`, `error`, optional `is_interrupt`, `duration_ms`; exit status only as the `Exit code N` first line of `error`, which may be absent | docs § PostToolUseFailure input |
| 1.1 | Consequence | a compound command exposes only its overall status; the runner records the declared command's own status (decisions 1, 2) | inference from the two rows above |
| 1.1 | SessionStart `source` | `startup`, `resume`, `clear`, `compact`, `fork` | docs § SessionStart input |
| 1.1 | PreCompact input | `trigger` (`manual`, `auto`), `custom_instructions` | docs § PreCompact input |
| 1.1 | SubagentStart | `agent_id`, `agent_type` (plugin agents scoped, e.g. `groundwork:reviewer`); may return `additionalContext` to the subagent; cannot block | docs § SubagentStart; M2 N1 payloads |
| 1.1 | Desktop `source` values | not observed in M3; M2 Desktop transcripts are the only Desktop payloads (UNCONFIRMED for Desktop, task 9.5) | — |
| 1.2 | Transcript usage fields | assistant entries carry `message.usage` (`input_tokens`, `output_tokens`, `cache_*`): 65 entries in one M2 Desktop transcript | `~/cybertls/gw3-evidence/m2-2026-12-06/desktop2/` (outside repo) |
| 1.3 | PR read-back | `gh pr view --json` accepts `headRefOid`, `mergedAt`, `number`, `state`, `url` | `gh pr view --help` JSON field list |
| 1.3 | MCP route | not used for read-back in M3; `gh` output only | decision 5 |
| 1.4 | Secret patterns | `scripts/groundwork_copilot.py` `_SECRET_PATTERNS` (PRIVATE KEY, AKIA/ASIA, ghp_, sk-, …) reused by import, no copy | `scripts/groundwork_copilot.py:73-97` |
| 1.5 | SendMessage target | PreToolUse `tool_input.to` (also seen: `recipient`) | M2 Desktop transcripts (outside repo) |
| — | PreToolUse deny | `permissionDecision: "deny"` with `permissionDecisionReason` shown to Claude | docs § PreToolUse decision control |

## I1 Implementation and acceptance (2026-12-07)

Results, corrections, review rounds and evidence paths: [`docs/GW3-M3-EXIT-REPORT.md`](../../../docs/GW3-M3-EXIT-REPORT.md). Not run: 9.5 Desktop, 3.3 runtime seeded-source check, 1.1 payload field lists as a separate artifact.
