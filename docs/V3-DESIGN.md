# Groundwork 3.0 design

Status: implemented on `release/v3`. Owner brief (2026-11-05): remove daily friction, make ownership and flow
obvious, load only what is needed, keep the safety boundary, prove it against 2.5.0 and plain Claude Code.

Keep the tested deterministic core; cut what loads and interrupts. A rewrite would throw away roughly 2,300 passing
checks for the shell parser, push guard, task ledger and review gate, none of which caused the complaints.

## Owner problems and their fixes

| # | Problem | Cause (evidence) | 3.0 change |
|---|---|---|---|
| 1 | Bash prompts delay work | No allow rule shipped; ECC GateGuard demands facts per session and file | Ship `Bash` allow + `acceptEdits`; ECC off by default; boundary stays in the gate, ask and deny rules |
| 2 | Git guard too strong | Owner-side `git-guard.sh`, plus ECC | Branch, commit, push to a branch and PR are free; merge, force-push and protected pushes denied |
| 3 | Unclear what Groundwork owns | Nothing reports it | `groundwork inventory`: everything loaded, its owner, its size, overlaps |
| 4 | Workflow and context unclear | 7,380 words of rules, no single flow | One rule file, `docs/FLOW.md`, `groundwork flow`; a test pins the doc to the hook table |
| 5 | Skills all loaded | ECC adds 386 skill descriptions. Claude Code loads bodies on demand, but plugin skills cannot be trimmed with `skillOverrides` | ECC optional (`--with-ecc`); Groundwork ships reviewer agents and user-only skills with no listing cost |
| 6 | Decisions disorganised | Tier, playbook and gate logic spread over 5 rule files | One decision tree; `/gw-decide` records decisions |
| 7 | Deterministic flow, productivity | Only MATERIAL work has a checked path | Verify gate for all code changes; `/gw-ship` for branch to PR |

## Decisions

### D1. One always-on rule file

DECISION: `rules/groundwork.md` (at most 1,200 words) replaces the five rule files; their full text moves to
`~/.claude/groundwork/reference/`, read on demand.
EVIDENCE: `wc -w rules/*.md` = 7,380 words, about 50 KB every session (HARNESS-METHODS-2026-10-28 finding 8). Claude
Code docs (memory.md): rules without `paths` load at launch; imports do not reduce cost.
TRADEOFFS: some rule text is no longer in context, so its guidance applies only when read.
VALIDATION: size test; benchmark compares correctness and tokens with 2.5.0.

### D2. ECC becomes optional

DECISION: not installed by default; `--with-ecc` restores it. Upgrades set `enabledPlugins["ecc@ecc"]=false` unless
`--with-ecc` is passed.
EVIDENCE: GateGuard fires on Bash and Write (live, 2026-11-05); hooks.md has no per-plugin hook toggle; skills.md
says plugin skills are unaffected by `skillOverrides`.
TRADEOFFS: `/ecc:*` commands disappear until re-enabled. Reviewer agents move in-house.
VALIDATION: isolated install has no ECC hooks or skills; review gate accepts the new agents.

### D3. Permission defaults with the boundary kept

DECISION: ship `permissions.allow: ["Bash"]` and `defaultMode: acceptEdits` (only if absent), plus core ask rules as a
second layer. The task gate remains the parser-based boundary. Add deny rules for `git merge` and `gh pr merge`.
EVIDENCE: permissions.md: deny, then ask, then allow; ask and deny rules apply to any subcommand of a compound
command; hook `ask` still prompts. `auto` mode drops broad allow rules, so inventory warns on it.
TRADEOFFS: a broad allow leans on the gate parser. With the gate off, only the ask and deny rules remain, and the docs
say Bash rules alone are not a hard boundary.
VALIDATION: gate tests (unchanged asks), settings merge tests, live probes in an isolated config.

### D4. No format nagging

DECISION: reply check off by default (`GROUNDWORK_REPLY_CHECK=on` to opt in): no per-prompt reminder, no Stop block.
Brief keeps SessionStart and PreCompact recovery; its Stop block becomes opt-in (`GROUNDWORK_BRIEF_NAG=on`).
EVIDENCE: research finding 8 (the reply check would have asked for follow-up on 34 of 40 saved answers); about 650
characters on every prompt.
TRADEOFFS: reply format relies on the rule alone.
VALIDATION: benchmark; updated hook tests.

### D5. Verify gate (experiment measured by the benchmark)

DECISION: new Stop hook. If code files were edited after the last verification command in this session, block once
and ask the agent to run the project's checks or say why it cannot. Off with `GROUNDWORK_VERIFY=off`.
EVIDENCE: research finding 7 names a claim-to-evidence gate as an experiment; Stop `block` and `stop_hook_active` are
documented in hooks.md.
TRADEOFFS: one extra turn on some tasks. It never blocks twice in a row.
VALIDATION: unit tests; benchmark correctness and incorrect-claim counts.

### D6. Kept as is

Push guard, task gate, task ledger, review gate, telemetry, session snapshot, playbooks, CLI, routines and copilot.
Routines and copilot add no always-on context; removing them needs usage data, which does not exist yet.
OpenSpec pins to 1.13.2 (research: 1.15.0 fails strict validation on 6 of 7 changes).

## Architecture quality answers

- Likely to change: which reviewers and gates are on. Switches are env values; ECC is a flag.
- New provider or environment: unchanged; the gate's sensitive-command table is the extension point.
- Dependency down: every hook fails open, except the gate's PreToolUse, which asks.
- Observe: `groundwork inventory`, `groundwork flow`, telemetry, `groundwork report`.
- Test: 17 check scripts, isolated install, benchmark arm T.
- Deploy and rollback: `setup.sh` backs up `~/.claude`; `setup.sh --rollback` restores it.
- Security boundary: merge, force-push, protected push, cloud and IAM writes, credentials, destructive commands.
- Cost: less context per session; the reviewer agent uses Opus only when a review runs.
