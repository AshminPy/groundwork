# Proposal: M1 — Native-first guidance and planning

C IDs: C01 (plugin packaging, settings merge), C02 (routing, clarification, planning, OpenSpec selection, external skills), C05 (engineering reasoning, standards discovery), C06 (validation, debugging, reviewer definition only). C03/C07 controls preserved unchanged in behaviour; C04/C08/C09 untouched except where noted.
Blueprint: `docs/GW-3.0.md` v0.1, §4 C01/C02/C05/C06, §6 M1, §7 T03, §9. Baseline: M0 accepted at `616b4f6` (`docs/GW3-M0-EXIT-REPORT.md`).

## Why

M0 proved the controls are healthy, but Groundwork still guides Claude through 2.x material that GW-3.0 replaces: five always-loaded rule files (307 lines), a router that sends every substantive request to one of ten playbooks, a reply-format reminder injected on every prompt, and ECC (286 skills, 68 agents, 24 hooks) installed as a mandatory dependency. Nothing is packaged as a native plugin, so skills and agents cannot be discovered natively, and hooks can only be registered by merging `settings.json`. M1 replaces this with one concise core instruction plus a small set of on-demand native skills and a read-only reviewer, delivered as a native plugin, with the M0 installer and health check reused.

## What Changes

- **Native plugin.** Add `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` at the repo root (precedent: ECC 2.2.1 uses the same root layout with `"source": "./"`). Skills under `skills/`, the reviewer under `agents/`, hook registrations in `hooks/hooks.json` next to the existing hook scripts.
- **One hook registrar.** The plugin's `hooks/hooks.json` becomes the only place Groundwork hooks are registered. `merge_settings.py` stops writing Groundwork hook entries and removes earlier ones on upgrade; the health check and `doctor` read the plugin registration and report any duplicate. Hook commands keep the M0 guard, `onFailure: "block"` and the Stop fallback, and reach the pinned interpreter through a small launcher that reads the path the installer pinned.
- **Installer.** `install.sh`/`setup.sh` register a local marketplace and install the plugin (also into an isolated profile, which still skips ECC, the OpenSpec CLI, shell rc and launchd). ECC is no longer installed or verified as a requirement. An existing ECC install is left alone and reported as advisory (competing hooks, blueprint §9). The status line names the active config directory (M0 L7).
- **One core instruction.** `rules/core.md` replaces the five `rules/*.md` files. It routes: general question → direct answer; read-only investigation → `reason`; small change → compact plan + `validate`; material change → native Plan mode + `plan` + OpenSpec; material ambiguity → `clarify`; defect → `debug`; material change or significant conclusion → `reviewer`. The ten playbooks and the router are retired. Their useful content moves into the skills. The reply-format reminder hook (and its Stop check, which enforces the retired output contract) is no longer registered.
- **Skills (native discovery, descriptions only until invoked).** `clarify`, `plan`, `reason`, `validate`, `debug`, each adapted from inspected and pinned upstream content where it helps (Matt Pocock skills `f72828b`, MIT; ECC `5064474` v2.2.1, MIT), with provenance in `CREDITS.md` and the intake record in `docs/research/`.
- **Reviewer agent.** `agents/reviewer.md`: fresh context, `tools: Read, Grep, Glob`, input = requirements + source references + exact diff or evidence + recorded validation; output PASS / MUST_FIX / BLOCKED with evidence.
- **Acceptance.** A small task set run with `claude plugin eval` (native, with a no-plugin baseline arm) plus real CLI and Desktop sessions on the isolated profile.
- **BREAKING (isolated profile only until owner approves live install):** the 2.x rule files, playbooks, reply-format hooks and the ECC dependency are no longer installed. An upgrade removes Groundwork's own earlier copies. It does not remove ECC.

## Non-goals

- M2/M3: authoritative state, approval capture, transition validator, PR/completion gates, reviewer wiring to evidence state, Obsidian read-back, brief/snapshot changes, new telemetry.
- Changing any M0 control decision (push guard, task gate, review gate, guard, health semantics) other than extending the task gate's protected paths to the installed plugin (design decision 10), removing a deny/ask rule, or retesting unchanged M0 controls.
- Bulk-installing external skills, a knowledge-sync system, a new framework, orchestration engine or service.
- Uninstalling ECC or other plugins; installing into the live `~/.claude`; commit, push or release without owner go-ahead.
- M0 limitation L6 (review NITs) and L8 (routine schedules outside setup).

## Capabilities

### New Capabilities
- `plugin-packaging`: native plugin manifest, local marketplace, single hook registrar, pinned interpreter through the plugin route.
- `core-guidance`: one concise core instruction that routes by task and risk, with native skill discovery.
- `engineering-skills`: `clarify`, `plan`, `reason`, `validate`, `debug` behaviour.
- `independent-review`: read-only reviewer agent definition and verdict contract.
- `external-skill-intake`: per-candidate inspection, pin, license and adopt/reject record.
- `guidance-evidence`: M1 acceptance task set, plain Claude Code comparison and per-client results.

### Modified Capabilities
- `harness-installation`: hooks registered by the plugin, not the settings merge; ECC not installed; plugin installed into the isolated profile too; one rule file replaces the earlier rule copy.
- `task-routing`: playbook routing removed; clarification threshold kept and routed to `clarify`; non-regression restated for the M0 controls.

## Impact

- Code: new `.claude-plugin/`, `skills/*/SKILL.md` (5), `agents/reviewer.md`, `hooks/hooks.json`, `hooks/groundwork_run.sh` launcher, `rules/core.md`, `evals/` cases; changed `install.sh`, `setup.sh`, `uninstall.sh`, `scripts/merge_settings.py`, `scripts/unmerge_settings.py`, `hooks/groundwork_health.py`, `CREDITS.md`, tests. Retired: `rules/{architecture-quality,engineering-workflow,evidence-policy,output-contract,task-routing}.md`, `playbooks/*.md`.
- Runtime: isolated profile `~/.claude-gw30-m0` only; live `~/.claude` unchanged.
- Context: lower always-loaded overhead expected (one rule file + 5 skill descriptions instead of 5 rule files and ECC's catalog); measured, not assumed.
- Dependencies: removes ECC. Keeps Claude Code ≥ 2.1.295 (`onFailure`), Python 3.10+ for helpers, OpenSpec CLI.
