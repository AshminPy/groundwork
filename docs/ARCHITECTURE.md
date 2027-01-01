# Architecture

## Responsibility split

```
OpenSpec   → WHAT / WHY. Delta specs with acceptance criteria as scenarios,
             a design decision record, a task checklist. Per-repo, file-based
             (openspec/ directory + .claude/commands/opsx + .claude/skills/openspec-*).
             No plugin, no hooks — nothing to conflict with ECC by construction.

ECC        → HOW. Dozens of agents (planner, code-explorer, tdd-guide, code-reviewer,
             language-specific reviewers, security-reviewer, …) and hundreds of
             skills and command shims — installed pinned to a tested ref (2.1;
             see "Upstream versions" below), so the exact agent/skill count only
             moves when Groundwork itself re-pins it, not on every fresh install;
             `claude plugin details ecc@ecc` shows the current one. Installed
             once, user-scoped, as a single Claude Code plugin. Its own hooks:
             GateGuard (investigate-before-edit, destructive-Bash fact gate),
             block-no-verify, session persistence, pre-compact save, continuous
             learning.

Claude Code → the runtime. Subagents (Agent tool), experimental Agent Teams
             (named Agent calls when CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1),
             SendMessage, permissions, hooks, CLAUDE.md/rules loading, auto memory.

Groundwork → the governance layer. Rule files loaded into every session's
             context (five — engineering-workflow, architecture-quality,
             evidence-policy, task-routing, output-contract; unchanged count
             since 1.5.1); hooks that enforce or inject what the rules can
             only ask for (four — push guard, review gate, session snapshot,
             telemetry; also unchanged in count since 1.5.1).
```

Groundwork does not replace any upstream project's job. It exists because, tested plainly, neither ECC nor OpenSpec on its own reliably makes an agent plan, design for change, test against the real runtime, review, and honestly report completion for a request that doesn't spell every step out. See [VALIDATION.md](VALIDATION.md) for the actual tests that established this.

**Upstream versions, verified 2026-09-28**: ECC installs via `claude plugin marketplace add affaan-m/ECC#$ECC_REF` + `claude plugin install ecc@ecc` (`install.sh`) — a `git clone` of ECC's GitHub repository through Claude Code's own plugin mechanism, **not npm**. Through Groundwork 2.0, this floated ECC's `main` branch unpinned: each fresh install or `claude plugin update ecc@ecc` resolved to whatever commit was HEAD on `main` at that moment, which at 2.0's verification time resolved to `2.2.2` (68 agents, 386 skills per `claude plugin details ecc@ecc`). **As of Groundwork 2.1, ECC installs pinned to a specific, previously-tested ref** (`v2.2.1` by default; override per-machine with `GROUNDWORK_ECC_REF`) — see the `dependency-pinning` OpenSpec capability and `docs/VALIDATION.md`'s 2.1.0 entry for the live-verification evidence. A published npm package `ecc-universal@2.2.1` (286 skills) also exists, but Groundwork does not install it or depend on it in any way — an earlier draft of this document conflated the two; see `openspec/changes/groundwork-2-enterprise-sre/design.md` §A.6 for that correction and evidence. OpenSpec, by contrast, genuinely installs from npm (`npm install -g @fission-ai/openspec@latest`) and was `1.13.2` as of the same date (Groundwork's own compatibility testing was last done against `1.12.0`); `openspec list --json`/`openspec status --all --json`, which Groundwork's continuation design depends on, are confirmed present and current through `1.13.2`. `setup.sh --verify`/`--doctor` reports the installed OpenSpec version next to the version last verified here, and the installed ECC plugin version against the `#ref` pin (no live network call in either case, so drift is visible without adding a network dependency to every install run).

## The three rules

| File | Owns |
|---|---|
| `rules/engineering-workflow.md` | Tier classification (TRIVIAL / STANDARD / MATERIAL); the execution order UNDERSTAND → DESIGN → IMPLEMENT → TEST → INDEPENDENT REVIEW → FIX MUST FIX → VERIFY → RUNTIME VALIDATE → REPORT; the state table for existing projects; the completion status block; the six owner-decision triggers (autonomy); §6 execution model (main session / subagents / Agent Teams); §7 continuation procedure |
| `rules/architecture-quality.md` | The governing design principle; quality dimensions as decision criteria; the pre-MATERIAL questions; the variation-point rule; no abstraction without a reason |
| `rules/evidence-policy.md` | Evidence priority; VERIFIED / UNVERIFIED / ASSUMPTION / INFERENCE / CONFLICTING EVIDENCE / UNKNOWN / RUNTIME VALIDATION REQUIRED (extended 2.0 — see CHANGELOG); the six-field DECISION record; source rules; the validation ladder; the completion-evidence table; the RCA rule (now requires UNKNOWN/CONFLICTING EVIDENCE rather than a softened guess when the chain doesn't support a cause); repository-wins-over-memory |

Every line in these files is paid in every session (Claude Code loads `~/.claude/rules/**/*.md` at launch), so they are written as short imperative lines, and anything a hook can enforce is a hook instead.

## Task routing (additive layer, 1.2.0)

`rules/task-routing.md` is a fourth always-loaded rule (~45 lines). It classifies each substantive request into one of ten categories, applies the material-ambiguity test, and tells Claude to read exactly one playbook from `~/.claude/groundwork/playbooks/` — a directory deliberately outside `~/.claude/rules/`, so Claude Code never auto-loads playbooks and each task pays for one ~40–60-line file only. The engineering categories still run inside the request lifecycle below (tiers, OpenSpec, review gate, completion block); the router only decides which workflow shape and answer shape apply. `rules/output-contract.md` is the fifth always-loaded rule (~25 lines): the three-layer answer shape every playbook inherits — plain main response, `Technical details`, `Evidence & references` — with the omit-empty, honest-validation and no-debug-lines rules stated once. On any conflict the pre-existing rule wins. Routing and output shape are advisory (rule text); it is validated structurally by `tests/test_playbooks.py` and behaviourally by `scripts/check_routing.py`.

## Harness metadata and telemetry (1.3.x)

`output-contract.md` asks every playbook-driven response to end with a one-line `Harness metadata` line (the older four-line block is still read). `hooks/groundwork_telemetry.py` (Stop) writes one JSON line per such response to `~/.claude/groundwork/telemetry/events.jsonl` (0600). Record schema 2 keeps two objects apart: `observed` — what the hook determined itself from the current turn of the transcript and the environment (profile from `GROUNDWORK_PROFILE`, tool names, MCP servers, Agent calls and their types, count of distinct edited files, test-shaped / deploy-shaped commands, harness version) — and `declared` — what the model stated (playbook, execution mode, agent count/roles, evidence types, validation, environment, and the outcome read from the response's Status/Result sentence with precedence failed > blocked > partial > complete, `unknown` when no status language is present). Reports must not present declared fields as verified. The transcript is read from its tail (cost follows the current turn); free text is kept only as short labels. A turn is recorded when the block is present or at least one tool ran (`declared.block_present` says which); a conversational reply with no tool use produces nothing. The hook never blocks, prints or raises. Uninstall keeps the records.

**Per-tool-call telemetry (Usage Telemetry change).** The same script is also registered on `PostToolUse`/`PostToolUseFailure` (matcher `""`, so it fires on every tool call; `timeout: 5`, a hang guard; the cost is one short Python process per call, about 35 ms measured) and writes a second, independent schema to a sibling file, `~/.claude/groundwork/telemetry/tool_events.jsonl` (same 0600/0700 permission model, same `GROUNDWORK_TELEMETRY=off` switch, its own path override `GROUNDWORK_TOOL_TELEMETRY_PATH`). It was added because the per-turn record only ever saw tool *names used somewhere in the turn* — never whether an individual call succeeded — a gap recorded explicitly in CHANGELOG 2.2.0 ("Investigated Integration Usage Telemetry… not reliably supported… no PostToolUse hook exists anywhere in Groundwork"). The two records are kept in separate files rather than one schema because their shapes and volumes differ fundamentally: one aggregate per turn vs. one row per tool call, and the per-call row has none of the per-turn record's profile/playbook/version/environment dimensions to key by. Each row is exactly: `schema` (`1`), `ts`, `session_id`, `tool` (the tool name, same raw string the per-turn record already stores in `observed.tools` — no new exposure), `category` (`builtin` or `mcp`, from the same `mcp__<server>__…` prefix test that already builds `observed.mcp_servers`, with `mcp_server` carrying that slug), and `success` (`true` for `PostToolUse`, `false` for `PostToolUseFailure`), plus `interrupted: true` when a `PostToolUseFailure` carries `is_interrupt: true` (an abort, not an error the tool reported; the report keeps it out of the success rate). Claude Code fires neither event for a call that is denied by permissions or rejected before execution, and no failure event when a running tool is cancelled, so such calls leave no failure row — the file counts calls that finished or failed, not everything attempted (confirmed against code.claude.com/docs/en/hooks and observed in a real headless run, where a permission-denied `Write` produced no row). `success` means Claude Code reported the call as completed — the hook never reads `tool_response`, so a Bash command that timed out into the background still counts as a completed call; `interrupted` follows the documented `is_interrupt` flag and has only been exercised with documented-shape payloads, not a real abort (RUNTIME VALIDATION REQUIRED). It never reads `tool_input` or `tool_response`/`error` — command text, prompts, responses, secrets and file contents cannot reach it structurally, not just by convention. Known, accepted limitation: a Bash-invoked CLI integration (`gh`, `kubectl`, `terraform`, …) is still not attributable by name — that would mean parsing `tool_input.command`, which this hook must never do — so only MCP-mechanism and built-in-tool usage is classified; CLI-mechanism usage stays invisible to this telemetry, same as before this change. `scripts/groundwork_report.py`'s dated Markdown snapshot gained a small "Tool call reliability (per call)" section computed from this file; it is deliberately not wired into the interactive `dashboard.html`/its JS filters, since this data has no dimension those filters key by.

**Groundwork Copilot (post-2.3).** `scripts/groundwork_copilot.py` (`groundwork copilot explain`) gives read-only help with what happened in the terminal it is typed in. It is deliberately not an agent runtime: one subprocess call to the user's own `claude -p --safe-mode --tools ""` with the prompt on stdin and an empty scratch working directory, no daemon, no stored state. Isolation is structural: the only terminal it can read is the tmux pane named by its own process's `$TMUX_PANE`, and only when that pane's tty equals the process's controlling tty and the pane's process is an ancestor of the command; there is no flag to read another pane, and a spoofed or inherited pane id is refused. The terminal output and the git facts are untrusted data: wide capture, control/bidi/zero-width characters removed, secret shapes redacted (best effort) **before** the window is cut to 120 lines (cap 400) and 16,000 characters, fenced under a random boundary; the answer must quote a line and say UNKNOWN when the output does not show the cause. What "no tools" means was checked rather than assumed (Claude Code 2.1.296): `--tools ""` alone leaves plugin MCP tools in the tool list and lets a project's hooks and MCP servers run; `--safe-mode` empties the tool and MCP lists and runs no project hook or server (admin policy settings still apply; the fallback for an older claude, `--strict-mcp-config --setting-sources user`, keeps the user's own settings). Claude Code also expands `@path` mentions found in the prompt text into attached file contents, after redaction and invisible to `--dry-run`; this was reproduced on 2.1.296 under `--tools "" --safe-mode` with a canary file named only in terminal text or in a commit subject, and `--disallowedTools Read` or `--permission-mode dontAsk` did not stop it. So the final prompt has every `@` that is not between two word characters (`user@host` is left alone) replaced by the full-width at sign, which cleaning does not remove; `--dry-run` shows the neutralised prompt, and an opt-in live test with a positive control checks the real CLI. A hostile output can still make an answer wrong or suggest a harmful command, so each answer says so. The tool's own `git` calls are only `rev-parse --show-toplevel`, `branch --show-current` and `log -1`, run with `core.fsmonitor=false`, `core.pager=cat`, no signature checks and no optional locks; none of them hashes working-tree files, so a clean/smudge filter or textconv program configured in the repository is not started (tested with canaries: filter, fsmonitor, gpg program), and the index is not rewritten. `git status` was removed because it does start a configured filter program (reproduced). The call to `claude` inherits the user's environment (for example `ANTHROPIC_BASE_URL`), so the redacted prompt goes wherever that environment sends it. The cost of the stance is that the model cannot open files. Readers for iTerm2 / Terminal.app would be new branches of `resolve_terminal()`; none is built or validated. Authorized command execution is deferred until its approval flow and session proof are validated.

## Onboarding wrapper (1.5.x)

`setup.sh` adds nothing to the installation logic. It first checks prerequisites per OS — Claude Code must already be present (never installed by the script); missing git, Node 20.19+/npm or Python 3.10+ are installed with the official packages (Homebrew on macOS, apt/dnf/apk on Linux) only after the user agrees or passes `--install-prereqs`, and the check is repeated afterwards. It then backs up the whole config dir (APFS clonefile when available), asks three questions, calls `install.sh`, `scripts/merge_settings.py --profile`, `groundwork_report.py schedule` and `generate`, then verifies read-only. `--rollback` never deletes: the current dir is renamed to `<dir>-groundwork-disabled-<ts>`, then the newest unambiguous backup (same `source=` in `BACKUP-INFO.txt`) is copied back. `--uninstall` runs `uninstall.sh`.

## Health dashboard (1.4.0)

`scripts/groundwork_report.py` (installed to `~/.claude/groundwork/bin/`) reads at most the last 64 MB of `events.jsonl`, normalises schema 1 and 2 records, aggregates them into day-level buckets keyed by profile × playbook × version × environment × execution mode (collapsing to ISO weeks above 4000 buckets), and embeds those buckets in `dashboard.html`. Metrics are computed twice from the same buckets — in Python for the Markdown snapshot and tests, and in the page's JavaScript for client-side filters — and a test runs the JS under node to assert parity. Charts are inline SVG; there is no dependency, CDN or network request. `schedule` writes one launchd agent (`com.groundwork.report`) after booting out any previous one, so replacement never duplicates; `generate --snapshot` also writes dated `.html`/`.md` files. The generator is never called from a hook: reporting failures are isolated from task execution and telemetry.

**Outcome by context fill.** The per-task record carries `observed.ctx_pct` when the session's latest statusLine reading in `usage.jsonl` is at most 15 minutes old. The hook reads only the last 256 KB of that file, fail-open, and leaves the field absent, never 0, otherwise. `context_bands()` groups the selected period's tasks into five bands (0–30, 30–50, 50–70, 70–85, 85–100%, lower edge inclusive). It uses the recorded value, or for older records the statusLine reading at or up to 15 minutes before the task ended. Rates follow `_summarise()`. The result is a static panel and a Markdown section, not part of the JS filters, like the per-call tool section. Session ids are used in memory only and never embedded. The panel shows association, not cause.

## Request lifecycle

```
                 USER GOAL  (a fresh session first receives the Groundwork snapshot:
                     │       branch · HEAD · dirty files · OpenSpec progress · discovered commands)
                     ▼
   rules/engineering-workflow.md classifies the request
                     │
        ┌────────────┼────────────┐
    TRIVIAL       STANDARD      MATERIAL
        │             │             │
    just do it   UNDERSTAND     UNDERSTAND — state table from repo evidence
        │         inline plan   openspec init (if needed)
        │         + dimensions  /opsx:propose — proposal, delta spec,
        │           that apply  design (answers architecture-quality.md §2),
        │         + tests       tasks; openspec validate
        │         + self-       DECISION records (evidence-policy.md §3)
        │           review      choose execution model (§6): main /
        │             │         subagents / Agent Team
        │             │             │
        │             │       /opsx:apply — implement, tests from the
        │             │       project's own commands (validation ladder)
        │             │             │
        │             │       independent fresh-context review —
        │             │       ECC reviewer, subagent, or reviewer
        │             │       teammate; MUST FIX vs NICE TO HAVE;
        │             │       ENFORCED by hooks/require_material_review.py
        │             └────────────┤
        │                          ▼
        │              verify → runtime-validate when runtime matters
        │              → deploy / live-validate if in scope
        └────────────────┬─────────┘
                          ▼
              COMPLETION STATUS block
   Code / Tests / Reviewed / Merged / Deployed / Live validated
      → COMPLETE / PARTIAL / BLOCKED / PLANNED / FAILED
```

## What is actually enforced versus advisory

Being honest about this distinction is the whole point of Groundwork — a rule that only asks is not the same as a rule that blocks.

| Mechanism | Enforced (hook) or advisory (rule text) |
|---|---|
| Tier classification (TRIVIAL/STANDARD/MATERIAL) | **Enforced floor** for prompts the task intake recognises (a ticket key, or MATERIAL engineering work): `hooks/groundwork_task_gate.py` records the task and sets MATERIAL when cloud, infrastructure, data, security, production or deployment signals appear — keyword-based, so it can miss or over-match ([TASK-LIFECYCLE.md](TASK-LIFECYCLE.md)). Otherwise advisory |
| OpenSpec proposal/spec/design/tasks for MATERIAL work | **Automated, not gated**: intake creates the native OpenSpec change for a recorded MATERIAL task and points Claude to `/opsx:propose` and `/opsx:apply`. The artifacts are read as the plan (progress from `tasks.md`, commands from `## Verification`) and can be revised at any time. No approval step |
| Authorization for sensitive actions; evidence-backed completion | **Enforced** by the task hook. Cloud, cluster and production changes, destructive Git, deletes of or outside the working directory, credential access, `sudo`, unparseable commands and settings or hook edits get Claude Code's native `ask` permission prompt in every repository; ordinary work never prompts. `groundwork task complete` (or a native archive) completes a MATERIAL task only with every task checked, each declared verification passed on the current code and a zero-MUST-FIX review. Not a sandbox against a same-user process — see [TASK-LIFECYCLE.md](TASK-LIFECYCLE.md) "Limits" |
| Architecture-quality questions and DECISION records | Advisory |
| Evidence labels, validation ladder, runtime-validation rule | Advisory |
| Execution model choice (main / subagent / team) | Advisory; the platform itself gates team spawning on `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` and interactivity |
| Project snapshot at session start | **Injected** — `hooks/groundwork_session_snapshot.py`, a SessionStart hook. Deterministic facts, framed as data (explicit ▼/▲ boundary, per-field caps, control characters stripped). This *mitigates* prompt injection from hostile branch/commit/file names; it cannot eliminate it, because the text is still shown to the model |
| Independent review before a MATERIAL change is "done" | **Enforced** — `hooks/require_material_review.py`, a Stop hook. Only a reviewer subagent counts; inline Skill reviews do not. The most recent reviewer's own `REVIEW RESULT` block (`output-contract.md`) is required. It must report zero MUST FIX findings and name, as `Reviewed:`, the current content fingerprint (`groundwork task fingerprint`). The fingerprint covers every tracked and untracked file except `openspec/`, so ticking tasks or editing the plan does not make a review stale, but a code change does. After a MUST FIX finding, an edit and a validation re-run are not, by themselves, sufficient; a fresh review is structurally required. Residual gameability: the author could write a fake subagent transcript file, a reviewer subagent could report the fingerprint without reading the diff, or self-report `Must-fix: 0` without a genuine fix — the gate proves a review-shaped delegation happened and what it reported, not that the review was thorough |
| Independent review before a pull request opens, and on every PR update | **Enforced** locally and in CI. The task gate denies a non-draft `gh pr create`, and a `gh pr edit` of the description, until the most recent reviewer subagent reported `Must-fix: 0` on the content fingerprint of the commit it publishes (`require_material_review.py` `pr_review_problem`); a draft may open first. The `review-check` workflow (`.github/workflows/review-check.yml`, `scripts/review_check.py`) fails a PR whose description does not carry a REVIEW RESULT block naming the head's fingerprint, so a push after the review fails until a fresh review is recorded. It becomes a merge block once the owner adds it as a required status check from GitHub Actions to the `protect-main` ruleset (`docs/PERMISSIONS.md`). CI cannot tell who wrote the description, and a `pull_request` workflow runs from the PR's own code, so this is a recomputable record, not a hard guarantee; independence rests on the local check |
| Cited repository evidence exists | **Asked once** — `hooks/groundwork_reply_check.py` resolves `path`, `path:line` and `path:a-b` citations outside code fences and asks once for a correction when a file is missing or a line is out of range. Absolute, `~/`, URL and other-checkout paths are not checked. It checks that a reference exists, not that it supports the claim |
| Scope discipline | **Warned** — `groundwork task show` and `complete` list changed files the plan never names and TODOs added since the task started; `groundwork task note` records unrelated findings. Never blocks |
| Permission tiers (HARD DENY / HUMAN APPROVAL / AUTONOMOUS) | **Enforced** by native deny rules and the PreToolUse hooks above; one definition in [PERMISSIONS.md](PERMISSIONS.md), probed by `tests/test_permission_boundaries.py` |
| No direct push to main/master/production, no force-push | **Enforced** for every `git push` the parser can see — `hooks/block_protected_push.py`, a PreToolUse hook: every shell separator bash uses (also touching a word, newlines, subshells, `{ }`, `if … then`, backticks, `$(…)`), comments only where bash starts one, a `git … push` anywhere in a command (wrappers such as `sudo -u x` or `timeout` cannot hide it), `sh/bash/zsh -c` also as `-lc`/`-ec`, `eval`, force also as a short-flag cluster (`-uf`), `HEAD`/`@`, multi-refspec, `:branch` deletion, `--all`/`--mirror`; the current branch is checked in every directory the push may run in (the session's, each `cd`, also through `builtin`, `command` or `eval`, `git -C`), and a bare push whose repository or destination is picked another way (`--git-dir`, `--work-tree`, `GIT_DIR`, `GIT_WORK_TREE`, `GIT_CONFIG*`, `-c push.default`, `-c remote.<name>.push`, `--config-env`) or a directory whose current branch it cannot read is denied; a push whose arguments, `git` or subcommand the shell or git computes (`$B`, `$(…)` other than `$(git branch --show-current)`, a glob or brace expansion, xargs, `-c alias.*`) is denied, and so are a `+refspec` force and the matching refspec `:`; line continuations and `$'…'` quoting are read as bash reads them; an unparseable command that looks like a push is denied (2026-10-12 security scan, F4-F6, F10). Substitutions inside double quotes and unquoted here-documents are checked; a push after a branch switch in the same command (`git switch main && git push origin HEAD`) is denied. A command taken from a variable that holds git or push, a shell alias that pushes, and a check that would outlast its 20-second budget are denied. Not seen: a push run by another program (`python -c`, a script that pushes, `env -S`) or fed to a shell on stdin (`echo … | bash`, `bash <<< …`), a value read at run time (`read C`, `$(cat file)` run as a command), a destination or git alias set by the repository's own config (`push.default=matching`, `remote.<name>.push`, `alias.*` in `.git/config` or a global config file), pushes whose run order differs from their text order (functions, traps), and non-exact branch names (`Main`, `release/1.2`). Unquoted text that reads like a protected push is denied, and so is any word the shell computes before `push`. Claude Code's own Bash permission prompt is the backstop |
| Investigate before first edit of a file / destructive Bash | **Enforced** — ECC's own GateGuard hook |
| No `--no-verify` git bypass | **Enforced** — ECC's own `block-no-verify` hook |
| `groundwork copilot` never runs anything and reads only the invoking terminal | **Enforced by the tool's own code and flags, verified on one Claude Code version** — the pane is taken from the process's own `$TMUX_PANE` and checked against its controlling tty and process ancestry; the model call uses `--safe-mode --tools ""` (checked against a real project with a hook and an MCP server) and the prompt has its `@` file mentions neutralised (checked with a canary file against the real CLI; both checks are on one Claude Code version, and another version may expand other syntaxes: RUNTIME VALIDATION REQUIRED); the tool never executes a suggestion. **Advisory**: best-effort redaction, and the model's answer itself (it can be wrong or suggest a harmful command) |
| Completion status block format and hard rules | Advisory |

### Push guard: residual limits and the server-side boundary (M1, owner decision)

`block_protected_push.py` is defense-in-depth, not the authoritative branch boundary. It reads command text, so a
push the text does not show is outside what it can stop. These limits are accepted and documented (owner decision
on PR #61, under roadmap design D2), not open defects:

- a push run by another program (`python -c`, a script file, `env -S`) or fed to a shell on stdin (`echo … | bash`,
  `bash <<< …`, `source <(…)`);
- a command assembled at run time and run through a variable (`read C; $C`, `C=(git push); "${C[@]}"`,
  `set -- git push; "$@"`, names built by concatenation or `printf -v`);
- deliberately obfuscated shell syntax: `case` patterns that hide text outside double quotes, and some bracket and
  `((` spellings;
- a destination or alias set in a git config file, pushes whose run order differs from their text order, and
  non-exact branch names.

Where it cannot check a command that mentions push (unparseable, over 10 KB, or over its 20-second budget), it denies.

The authoritative boundary for `main` on GitHub is the repository's `protect-main` ruleset: pull requests required,
deletion and non-fast-forward updates blocked. That ruleset currently requires **zero approving reviews and no status
checks**, so GitHub does not enforce CI or independent review; both stay owner-run gates (the owner approves each
merge). Claude Code's permission prompt remains the backstop on the local machine.

## `require_material_review.py` — how the gate actually works

On every `Stop` event:
1. Look for `openspec/changes/*/tasks.md` under the current working directory where every checkbox is `[x]`.
2. Of those, keep only the ones `git status` shows as dirty (uncommitted/untracked) — i.e. this session's own fresh work, not an old change someone already reviewed and merged.
3. If any remain, scan the session transcript in order for every reviewer-shaped call: an `Agent`/`Task` tool call whose `subagent_type` or `name` contains "review" (an inline `Skill` review runs in the author's own context and does not count as independent). `name` matters because current Claude Code launches Agent Team teammates and named subagents through the same `Agent` tool, often with no reviewer-specific `subagent_type`. The free-text `description` deliberately does not count — an unrelated "Review existing tests" exploration would otherwise satisfy the gate by coincidence.
4. None found → block, naming the change and what's missing (unchanged from 1.x).
5. **(2.0)** One or more found → for each, look for its own `REVIEW RESULT` block (`output-contract.md`) in its tool result. If the *most recent* reviewer subagent's own result reports `Must-fix: 0` and `Reviewed:` equals the current content fingerprint (`groundwork task fingerprint`, the task ledger's fingerprint) → allow. No parseable block, no `Reviewed:`, or a different fingerprint (the code changed after the review) → block with both fingerprints. If it reports `Must-fix: N > 0` → block, naming the count and whether a follow-up edit and a validation re-run (`groundwork_telemetry.py`'s own `TEST_CMD` pattern, reused) have been observed since — an edit and a re-test are not, by themselves, sufficient; only a *further*, fresh review-shaped call whose own result reports zero remaining findings clears the gate, because the check always evaluates the transcript's most recent review verdict.

Claude Code stops re-running any Stop hook after 8 consecutive blocks, so the gate can never trap a session. Fails open only when the guard itself cannot run (no git, no `openspec/` directory, unreadable transcript, or a working tree that cannot be fingerprinted). A missing or unparseable review result blocks with a correctable message. Reviewer *selection* is untouched; the gate proves that a fresh-context reviewer subagent reported a verdict on exactly the current code, not that the review was thorough or that the fix is correct.

## `groundwork_session_snapshot.py` — what continuation is built on

On every `SessionStart` (startup, resume, clear, compact, fork) it injects, as `additionalContext`, only facts it can read from the repository: git branch/HEAD/ahead-behind/dirty counts/recent commits, each active OpenSpec change with `<done>/<total>` tasks (flagging a complete-and-uncommitted change as "review gate applies"), other worktrees of the same repository with uncommitted changes, unpushed commits or no upstream (up to three listed, within 700 characters and only the room the other facts leave under the cap; clean pushed ones, missing ones and ones git could not read are only counted; one 3-second / 8-second-from-hook-start deadline, never reported as clean on a git failure), the signal files and directories present, and the verification commands the repo declares (Makefile targets, package scripts, pytest/ruff/mypy in pyproject, tox/nox, Go/Rust, Terraform directories, CI workflows). Capped at 2,500 characters, 3-second git timeouts, no network, fail-open, `GROUNDWORK_SNAPSHOT=off` to disable. It complements ECC's SessionStart bootstrap (saved session summary + instincts, matched by worktree) rather than duplicating it: ECC remembers what the last session *said*, the snapshot shows what the repository *is*.

Continuation itself is the rule in `engineering-workflow.md` §7: reconstruct from snapshot → git → OpenSpec → docs → tests/CI/IaC → implementation → only then session files and memory; produce the DONE / PARTIAL / MISSING / BLOCKED / UNVERIFIED table; act on code over docs. For OpenSpec-tracked work, OpenSpec tasks and git remain the record — still no state file there.

**Investigation continuity (2.0), for work not tracked by an OpenSpec change**: the same hook's `investigation_path()`/`investigation_facts()` compute a deterministic path (`~/.claude/groundwork/investigations/<repo-slug>-<hash>.md`, from `git rev-parse --show-toplevel`) and surface that file's content — capped, control-character-stripped — as part of the same `additionalContext`, when one exists. This is the one deliberate, small, capped exception to "no Groundwork state file": a single per-repository Markdown file with an exact field list (objective, proven facts, evidence references, decisions, rejected hypotheses with reason, active hypotheses, files changed, validation results, blockers, uncertainty, remaining tasks, next action) — never chain-of-thought — created lazily by the model's own write, exactly like `telemetry/`/`reports/`, not installed or managed by `install.sh`. `engineering-workflow.md` §7 states the writing/reopening rules, most importantly: a hypothesis recorded as rejected stays rejected on recovery unless new evidence specifically contradicting the rejection reason is stated; current repository/runtime evidence always outranks what was saved.

## Execution model — how Claude chooses main / subagent / team

`engineering-workflow.md` §6. Main session for sequential work sharing context; subagents for isolated investigation, verbose reads, and independent judgment (reviews); an Agent Team only for two or more genuinely independent workstreams with separate file ownership, sized 2–4, with a one-line justification, specialists derived from the task (reusing existing subagent definitions), and the lead synthesizing. When teams are disabled or the session is non-interactive, the same decomposition runs on subagents. Groundwork adds no orchestration code: the Agent tool, `SendMessage`, the task list and the platform's own hooks are the runtime.

## Capability ownership (2.0)

Every Groundwork capability has exactly one owner. No two components define the same contract — this is checked explicitly during design and again at each phase's independent review, not just asserted. This is the same discipline `architecture-quality.md` §4 already states generally ("no abstraction, layer, plugin point, framework, or option without a concrete reason tied to a requirement or evidence") applied specifically to capability ownership — no new rule mechanism, just this table making the existing anti-fragmentation principle's outcome explicit and checkable. Summary (full detail and rationale: `openspec/changes/groundwork-2-enterprise-sre/design.md` §J, the authoritative source — this table is a pointer, not a second copy, and is not repeated in full to avoid drift):

| Capability | Owner | Notes |
|---|---|---|
| WHAT/WHY, acceptance criteria for MATERIAL work | OpenSpec | Unchanged |
| Agent/subagent/team execution primitive | Claude Code | Groundwork adds no orchestration code |
| Task routing (10 categories) | Groundwork (`rules/task-routing.md`) | Unchanged in 2.0 |
| Output truth (evidence, validation, completion) | Groundwork (`rules/output-contract.md`) | Never owned by a native output style — see design.md §H |
| Evidence taxonomy | Groundwork (`rules/evidence-policy.md`) | Extended 2.0: `CONFLICTING EVIDENCE`, `UNKNOWN` |
| Independent review (verdict + reviewed fingerprint) | Groundwork (`hooks/require_material_review.py`) | A reviewer subagent's own `REVIEW RESULT` block (`rules/output-contract.md`) must report `Must-fix: 0` on the current content fingerprint. A MUST FIX finding requires a fresh review, not just an edit and a test re-run |
| Protected-branch/push safety | Groundwork (`hooks/block_protected_push.py`) | Unchanged |
| Session continuity snapshot | Groundwork (`hooks/groundwork_session_snapshot.py`) | Extended 2.0: investigation continuity (`investigation_path()`/`investigation_facts()`) for non-OpenSpec-tracked work — see the session-snapshot section above |
| Telemetry | Groundwork (`hooks/groundwork_telemetry.py`) | Unchanged |
| Health dashboard | Groundwork (`scripts/groundwork_report.py`) | Unchanged |
| Installer/upgrade/rollback | Groundwork (`install.sh`/`setup.sh`) | Strengthened 2.0: corrected Node floor, enforced in `install.sh` itself |
| ECC install/curation policy | Groundwork (`install.sh`, documented in `ecc-capability-policy`) | Corrected 2.0: ECC installs unpinned from GitHub `main` (pinned since 2.1, see below); no upstream curation mechanism exists on this install path, so the full catalog ships, governed only by `hook_profile` and whole-plugin disable |
| Repository-understanding discovery | Groundwork (`playbooks/implement.md`/`deploy.md`/`design.md`) | New 2.0: one shared, proportional discovery checklist referenced by all three, not restated |
| Builder execution roles | Groundwork (`rules/engineering-workflow.md` §6) | New 2.0: four dynamic personas (Infrastructure/Platform/Delivery/Application Engineer) — never a permanent `.claude/agents/*.md` file |
| Presentation/output-style truth | Groundwork (`rules/output-contract.md`'s truth/style invariant + `playbooks/document.md`) | New 2.0: a native output style may change tone/format, never Groundwork's evidence or completion rules |
| Teach/learn | Groundwork (`playbooks/explain.md`) | New 2.0: draws only on session/investigation-continuity evidence already established; no new storage |
| ECC's specialist agents/skills | ECC | Installed, not forked or vendored |
| MCP/external tool access | The task's own environment | Groundwork installs nothing by default; `docs/INTEGRATIONS.md` (2.1) documents, never wires |
| Credential handling | The user's own MCP/CLI configuration | Never Groundwork |
| Capability resolution (which tool for a task) | Groundwork (`rules/engineering-workflow.md` §6a, 2.1) | Judgment guidance over repo tooling → native → skill → MCP/CLI → browser → user; never overrides tier/evidence/authorization |
| Scheduled/recurring automation (Routines) | Groundwork (`scripts/groundwork_routines.py`, 2.1) | New in 2.1; reuses `groundwork_report.py`'s launchd/cron scheduling pattern, not a new scheduler |
| Capability/Routines configuration | Groundwork (`scripts/groundwork_config.py`, `setup.sh --configure`, 2.1) | New in 2.1; one human-readable `config.json`; shipped profiles never contain secrets, `validate` checks a hand-edited file on request |
| Dependency version pinning (ECC) | Groundwork (`install.sh`, 2.1) | Pinned via `#ref`; unchanged for OpenSpec (already npm-version-pinned) |
| Integration Catalog (capability → approved mechanism, truthful readiness) | Groundwork (`scripts/groundwork_integrations.py`, 2.2) | New in 2.2; read-only, non-mutating — documents and observes, never installs or wires. See the MCP tool-loading note below for what it deliberately does not do |
| MCP tool-schema loading / lazy discovery | Claude Code (native Tool Search) | Groundwork builds no dynamic loading/activation engine of its own — see below |
| statusLine (Groundwork-specific terminal status) | Groundwork (`scripts/groundwork_statusline.py`, 2.2) | New in 2.2; renders only what has a durable, authoritative source — see the statusLine data-source note below |
| statusLine theming/general Claude Code UI | Claude Code | Groundwork owns only Groundwork-specific information; Claude Code continues to own its own themes, cost/context display conventions, and terminal rendering |

This table is extended, not rewritten, as later phases ship (2.0: review-evidence strengthening, investigation continuity, the ECC install-policy correction, repository understanding, builder execution roles, presentation/output-style, teach/learn; 2.1: capability resolution, Routines, capability configuration, ECC pinning; 2.2: the Integration Catalog, the statusLine) — each documented here only once actually implemented, per the same evidence-first rule this document follows for everything else. SRE-capability consolidation and D5's deferred Tier-2 safety guards added no new owner (composition and an explicit non-build respectively) and so have no row here.

## MCP tool loading — deliberately not Groundwork's job (2.2)

The Integration Catalog (`scripts/groundwork_integrations.py`) tells a session which access mechanism is *approved* for a capability (e.g. `kubernetes.logs.read` → Kubernetes MCP or `kubectl`) and what its currently observed readiness is. It does **not**, and will not, decide which MCP servers or tools are actually loaded into context for a given task, or activate/deactivate one per task. Claude Code's own Tool Search already does exactly this — it defers MCP server connections and full tool-schema loading until a task's tool search actually matches them, which is the documented, supported answer to MCP tool-schema context overhead. Building a parallel dynamic-loading or activation engine inside Groundwork would duplicate a platform capability and, worse, invite a false claim: there is no documented Claude Code mechanism today that lets a plugin force a specific MCP server active or inactive for one task. So the catalog's role stops at *guidance* — recommending an approved mechanism and reporting its observed state — never enforcement of what actually gets exposed at runtime.

## statusLine — a truthful data-source contract, not a live probe (2.2)

`scripts/groundwork_statusline.py` renders Groundwork-specific state as a Claude Code `statusLine`. Every field it displays is classified as exactly one of four kinds, and a field with no durable source is never shown, never guessed:

- **LIVE** — supplied directly in Claude Code's own stdin JSON (model, context %, cost), or computed fresh each render by one short-timeout `git` call scoped to the current working directory.
- **LAST-COMPLETED-TURN** — read from the existing telemetry log (`hooks/groundwork_telemetry.py`'s `events.jsonl`), filtered to the *current* session's own `session_id` only. Rendered with a leading `~` so it is never mistaken for the in-progress turn.
- **CACHED** — the capability profile (`config.json`), the installed version (`VERSION`), and Integration Catalog readiness, read from a cache file (`~/.claude/groundwork/integrations/cache.json`) that only `groundwork_integrations.py refresh` ever writes — refreshed at existing lifecycle points (install, `--configure`, `--doctor`, or an explicit manual `refresh`), never by a cron/launchd/scheduled process. The statusLine process itself never runs `claude mcp list`, `gh auth status`, or any other integration probe — those cost up to ~25s worst case, and Claude Code cancels (never queues) a statusLine script that doesn't finish before the next refresh trigger.
- **UNAVAILABLE, never displayed** — review/MUST-FIX state (recomputed per-Stop-event by `hooks/require_material_review.py`, never persisted anywhere), role/persona (a prompt-level convention only, no data source), and evidence-label counts (VERIFIED/UNVERIFIED/etc. are prose, never parsed or stored). No amount of demand for these fields creates a source for them; adding one is future work, not something this statusLine infers.

Session isolation follows the same rule as everywhere else in this document: `session_id` (stable across resumes, present on every telemetry record already) is the sole authoritative session identifier — never a single shared "current state" file. Integration Catalog readiness is the one exception, and deliberately so: it reflects machine/credential state (is `gh` authenticated right now), not task/session state, so one shared cache file is correct there. Full rationale, the bounded-scan trade-off, and the VERSION/`## Unreleased` versioning note: `openspec/changes/archive/*-add-statusline/design.md` (once archived) or `openspec/changes/add-statusline/design.md` while active.

## Autonomy — when Groundwork asks versus proceeds

The generic "should I apply this?" stop for every MATERIAL-tier change was tried and removed — it fired constantly and added nothing evidence didn't already answer. The current rule: continue whenever repository evidence, runtime evidence, or official documentation gives a clear answer, and stop only for a genuine owner decision — business/product ambiguity, multiple materially different architectures with no evidence to pick between them, an irreversible/destructive operation, missing credentials, a security boundary needing authorization, or information nothing available can determine. See [VALIDATION.md](VALIDATION.md) for what actually triggers each path in practice.

## PR Feedback Assistant living map

One logical map across two repositories: this section covers Groundwork; the Herdr side (collector, buttons,
native tab launch, status view) is in the
[Herdr map](https://github.com/AshminPy/herdr-cloudops/blob/main/docs/ARCHITECTURE.md#pr-feedback-assistant-living-map).
Feature contract: [WORKFLOWS.md](WORKFLOWS.md). Update this section in the same pull request as any change to the
paths it names.

| State | What it is | As of |
|---|---|---|
| Installed | Groundwork 2.8.1: no workflows module, so no PR feedback behaviour at all | 2026-12-19 |
| Merged, unreleased | `main` with the pr-feedback workflow (pull request #122) | `57df5a9` |
| Implemented, unreleased | One-click start or resume, proof before the typed push and the replies, manual parity, high-risk changes stop at `needs_decision` | branch `feat/p1-pr-feedback-assistant` |
| Runtime-verified | A real Herdr click, the native push and reply approvals, a typed push of the exact commit, replies with no duplicates, finish, and a new workflow for later feedback (owner-authorized pilot on a disposable personal PR). Resume, cancel and the re-click with nothing outstanding are covered by tests only | 2026-12-27 |

### 1. System overview

```mermaid
flowchart LR
  H[Herdr PR Tracker] -->|typed request file| C[Herdr collector]
  C -->|groundwork workflow start or resume or cancel| W[groundwork_workflows.py]
  W -->|gh api GET allowlist| GH[(GitHub)]
  W --> L[(Task ledger and marker)]
  C -->|launch object, argv claude| S[Native Claude session in the PR worktree]
  S -->|context, record| W
  S -->|Bash commands| G[groundwork_task_gate.py PreToolUse]
  G -->|reads marker, then record| L
  G -.->|raw git push denied while active| GH
  S -->|push, after owner approval| W
  W -->|one non-force push of the approved commit, read back| GH
  S -->|publish, after owner approval| W
  W -->|2 POST shapes, marker per reply| GH
  P[groundwork_task_gate.py PostToolUse] -->|test runs and reviews| L
  L -->|workflow list projection| C
```

### 2. Components and files

| Component | File and functions | Owns |
|---|---|---|
| Workflow module | [`hooks/groundwork_workflows.py`](../hooks/groundwork_workflows.py): `start`, `resume`, `cancel`, `context`, `record`, `push`, `publish`, `finish`, `discover` | Canonical PR identity, fresh feedback read, all-eligible selection, reservation, readiness, the typed push and its read-back, dedupe, typed errors |
| Readiness predicate | `groundwork_workflows.py`: `code_changed`, `readiness_problems`, `push_problem`, `push_target` | One rule for push, publish and finish: no open owner decision, passing declared tests and a clean review on the current content |
| Active-workflow marker | `groundwork_workflows.py`: `_sync_marker`, `read_marker`; file `groundwork/tasks/<repo>/.workflow-active` | Names each active workflow's worktree and PR, so the gate decides without git |
| Task gate, PreToolUse | [`hooks/groundwork_task_gate.py`](../hooks/groundwork_task_gate.py): `_workflow_applies`, `_active_workflow`, `check_command`, `segment_sensitive` (git push subcommand), `_workflow_write` | Manual parity fast path; deny GitHub writes and raw pushes while active; ask before the typed push and publish |
| Task gate, PostToolUse | `groundwork_task_gate.py`: `on_post` | Records declared test runs and reviewer verdicts as evidence (unchanged) |
| Task ledger | [`hooks/groundwork_tasks.py`](../hooks/groundwork_tasks.py): `intake`, `evidence_state`, `fingerprint` | Task record, no second task in a workflow worktree, content-fingerprinted evidence |
| CLI | [`scripts/groundwork_cli.py`](../scripts/groundwork_cli.py) | `groundwork workflow …` passes through to the installed module (help text names `push`) |
| Configuration | `$CLAUDE_CONFIG_DIR/groundwork/config.json`, section `workflows.pr-feedback` | Absent: feature off, gate identical to 2.8.1 |
| Tests | [`tests/test_workflow.py`](../tests/test_workflow.py) (`test_p1_*`), [`tests/test_permission_boundaries.py`](../tests/test_permission_boundaries.py) | Fixture `gh`, a real local bare remote for pushes, real hooks, isolated config directory |

### 3. Execution flow (one click to verified completion)

```mermaid
sequenceDiagram
  participant O as Owner
  participant H as Herdr
  participant W as Workflow module
  participant S as Claude session
  participant G as Task gate
  participant GH as GitHub
  O->>H: Address Feedback (one click)
  H->>W: start all-eligible, or resume GW-n
  W->>GH: read PR and all feedback (GET only)
  W-->>H: projection and launch (argv claude, cwd worktree)
  H->>S: open native tab, first message is the brief
  S->>W: context, then record each item
  S-->>O: stop at needs_decision when a fix is high risk (push refused until decided)
  S->>S: fix, run declared tests, independent review
  S->>G: groundwork workflow push GW-n --commit SHA
  G->>W: push_target (worktree, branch, clean, HEAD = SHA, tests, review)
  G-->>O: ask, naming task, commit, branch, PR (or deny with the reason)
  W->>W: same checks again under the lock, PR head on GitHub
  W->>GH: git push SHA:refs/heads/branch (no force), then ls-remote read-back
  S->>G: groundwork workflow publish
  G-->>O: ask, showing replies, commit, tests and review
  W->>W: readiness again, comment revisions, reply markers
  W->>GH: POST replies, read back ids
  S->>W: finish (completes only on recorded proof)
  W-->>H: projection: completed, partial or blocked
```

### 4. Change impact of the P1 successor to #122

| Area | Before (`57df5a9`) | After (this branch) | Proven by |
|---|---|---|---|
| Replies about a fix | Posted before tests or review | Refused until readiness holds | `test_p1_publish_requires_proof` |
| Agent push of a fix | Raw `git push`, asked whatever the proof | Raw push denied while active; one typed push of the approved, verified commit, asked, then read back | `test_p1_publish_requires_proof`, `test_workflow_enforcement` |
| Feature off or inactive | 2–3 git calls, 52–130 ms per command, one false prompt | No git call, no prompt (same as 2.8.1) | `test_p1_manual_parity_and_scope` |
| Blocking scope | Whole repository; an unreadable ledger blocked every start | The active workflow's worktree; an unreadable ledger blocks only its own worktree or PR | `test_p1_manual_parity_and_scope`, `test_p1_unreadable_scoped_start` |
| Selection | Client picks items (two clicks in Herdr) | `all-eligible` from a fresh read, overflow shown | `test_p1_all_eligible_start` |
| Resume and cancel | Launch object only; cancel at any time | Identity, branch and head re-checked; cancel refused while a write may be in flight | `test_p1_resume_and_cancel` |
| Risk | Escalation excluded for workflow tasks; a prompt without the key could still record a second task | No escalation and no second task; a high-risk item stops the push at `needs_decision` | `test_p1_dedicated_mode` |
| Session brief | Required stage commands | Records drive the visible state; `stage` optional | `test_fix_publish_and_resume` |

Excluded from this map: ECC internals, routines, the statusLine and Herdr's upstream runtime. The Stop review gate
(`require_material_review.py`) stops a session from finishing; it is not a pre-action control. The pre-action
controls for this feature are the PreToolUse gate (raw push denial, GitHub writes, push and publish prompts) and
the module's own checks before every write. Pushes the gate cannot see (a program, another session, a non-Bash
tool) are not blocked; see the [coverage matrix](WORKFLOWS.md#coverage-matrix).

### 5. Change record (P1)

| Date | Status | Decisions and evidence |
|---|---|---|
| 2026-12-19 | Design approved | P1-D01 to P1-D07, consolidated one-click journey |
| 2026-12-19 | D08 approved and implemented locally (uncommitted, base `57df5a9`) | One typed `groundwork workflow push`; raw push denied by the existing subcommand check; the earlier refspec, `-C`, `cd` and environment parsing removed. Fixture evidence: `tests/test_workflow.py`, `tests/test_permission_boundaries.py` (local bare remote, fixture `gh`, real hooks) |
| 2026-12-20 | D08 destination fix implemented locally | The typed push refuses unless its effective push URL (after `pushurl`/`pushInsteadOf`) is the PR's own host and repository, read again just before pushing, and refuses a push URL that a `url.*.insteadOf`/`pushInsteadOf` setting would rewrite again at push time. Demonstrated defect before the fix: a `pushurl` change in the same command as the approved push sent the commit to another repository. Fixture evidence: `tests/test_workflow.py` `test_p1_push_destination_is_the_pr_repo` (zero refs reach the other repository). Git alias pushes and `git send-pack` added to the coverage matrix as not covered (manual probe only) |
| 2026-12-20 | Transport limitation documented | Connection routing (ssh command, ssh `Host` alias or `ProxyCommand`, HTTP proxy, remote or credential helper) is not checked by the typed push; its read-back follows the same route. Documented in the coverage matrix and known limits; no new enforcement |
| 2026-12-27 | Runtime-verified in an owner-authorized pilot | Real Herdr click, native push and reply approvals, typed push of the exact commit with read-back, three replies and none duplicated on a re-run, finish, and a later comment handled by a new workflow. Resume, cancel and the nothing-outstanding re-click remain test-only. The new-feedback count now uses the start's selection rule (`counts_as_feedback`). Release and install not authorized |

### 6. Autopilot controller

Autopilot ([AUTOPILOT.md](AUTOPILOT.md)) runs the pr-feedback workflow for enrolled pull requests in native auto-mode sessions in an isolated profile. Groundwork decides; the client only asks `next` and opens the tab it describes.

```mermaid
flowchart LR
  H[Herdr collector] -->|autopilot start, pause, stop, enroll, unenroll| A[groundwork_autopilot.py]
  H -->|autopilot next| A
  A -->|workflow start, list, status, resume, plan-show| W[groundwork_workflows.py]
  A -->|launch: cwd, argv, 3 env keys, task| H
  H -->|opens tab, then autopilot launched or released| A
  S[Autopilot session] -->|Notification permission_prompt, PostToolUse| K[groundwork_autopilot.py hook]
  K --> L[(autopilot/leases.json)]
  A --> T[(autopilot/state.json, events.jsonl)]
```

| Piece | File | Role |
|---|---|---|
| Controller | [`hooks/groundwork_autopilot.py`](../hooks/groundwork_autopilot.py): `set_state`, `enroll`, `next_action`, `launched`, `released`, `preflight`, `projection` | Owner state, one-writer dispatch with offers and leases, bounded resume, the six-check preflight, the projection |
| Session hook | `groundwork_autopilot.py hook` on `Notification` (`permission_prompt`), `PostToolUse`, `PostToolUseFailure` | Pending permission prompt and the session id of an Autopilot session; no-op elsewhere |
| CLI | [`scripts/groundwork_cli.py`](../scripts/groundwork_cli.py) | `groundwork autopilot …` passes through to the installed module |
| Tests | [`tests/test_autopilot.py`](../tests/test_autopilot.py) | Stand-in workflow CLI, stubbed `gh`, temporary profiles and git worktrees |
