# Changelog

## 3.0.0-rc.3 — 2026-12-10

Release candidate. Fewer permission prompts, safer cloud and destructive work, and evidence that stays valid until something it covers changes (OpenSpec change `gw-4-implement-groundwork-3-0-0`). Task records stay at schema 5. Rollback: `scripts/rollback_kit.sh` (`docs/UPGRADE-ROLLBACK.md`).

- Permission decisions: one decision per command says whether it needs approval and what evidence it can affect. Routine commands that rc.2 asked about no longer ask (`claude --version`, reading Claude's own files, `gcloud … list`, `gh auth status`, long commands that only mention a push). Hooks return nothing, `ask` or `deny`.
- Claude Code settings, Groundwork's hooks and task records: a short list of plain readers runs, one written-out command that changes them asks, and any less plain command that involves them is refused with the plain form to use. Groundwork does not try to work out what a complex command does to them.
- AWS: read-only operations run without a prompt, from a committed list generated from AWS's Service Reference (`scripts/refresh_aws_operations.py`). Everything else, and anything that returns a secret, asks.
- Google Cloud: infrastructure changes are refused through the CLI, the API, the SDK and direct Terraform, whatever plan was approved. The owner can record one command as a one-use exception (`groundwork task approve KEY --exception`).
- Destructive commands: `groundwork task guard prepare` and `guard run` fix the targets, back up what would be lost, ask, check again and run once. While a task is bound to the session the direct forms are refused, and forms the guard does not support ask. A required backup cannot be skipped.
- Prompts say what, where, what changes, whether it can be undone and why. A waiting prompt shows in the tracker under Needs you.
- Tasks: keyless material work is recorded at its first change, not at the prompt. The approval stores the repositories the plan lists; a new one needs a new approval. A task blocks other sessions only in those repositories, and its own session cannot leave it by changing repository. `task waive` refuses the placeholder text. A helper's hand-back message is read when its report has no handover block.
- Evidence: `(paths: …)` and `(local)` on a `## Verification` line limit what makes that check stale. Reading the cloud or deleting scratch files makes nothing stale.
- Review rounds: Claude keeps fixing review findings while each round makes progress. The owner is needed when the same problem remains after two fix attempts, two more reviews do not lower the Must-fix count, or the reviewer names an owner decision. Before, a third review with findings always stopped the task.
- Acceptance: `by: owner` marks an item only the owner can do. Such items never hold up a pull request and are listed as one test session after the merge.
- Testing: plans say what each check covers, affected checks run during development, and every declared check runs on the final change.
- Review: after one full review a small fix gets a review of the fix, unless it touches hooks, permissions, gates or installation. Cosmetic findings are never must-fix.
- CI: `tests.yml` runs the test suites on each pull request.
- Install: setup asks once for the notes folder; doctor reports the notes folder, the permission mode, Auto mode being switched off and a bare `Bash` rule, and changes none of them. `groundwork update` understands release candidates and refuses an older target or an unreadable installed version. `scripts/rollback_kit.sh` goes back to rc.2 or rc.1 without touching sessions, records or settings.
- Limits: Groundwork matches command text. It does not make cloud credentials read-only, and does not see compiled programs, other terminals, the Console or an MCP server's own actions (`docs/PERMISSIONS.md`).

## 3.0.0-rc.2 — 2026-12-09

Release candidate for the controlled pilot; not a stable release. Fixes the PR-gate refusals found on a cross-repository pilot task and adds acceptance tests, one task per session, a workflow tracker, subagent handover, an opt-in model routing profile and usage telemetry (OpenSpec change `gw-2-groundwork-3-0-0-rc`). Rollback: the configuration-only procedure restores rc.1's Groundwork files and keeps task records, telemetry and session history (`docs/UPGRADE-ROLLBACK.md`); rc.1 then cannot enforce the rc.2 acceptance controls. The `v3.0.0-rc.1` tag is unchanged.

- Acceptance tests: a `## Acceptance` section in `tasks.md` or `design.md` lists items `A<n>` with `req:` (`run:` with `expect:`, or `observe:`; optional `needs:`, `stage: pre|post`, `repo:`, `env:`, `resource:`, `each:`, `paths:`, `after:`), or `- none: <reason>`. Items are not tasks.
  - `run:` items are recorded only through `groundwork task check KEY -- CMD`; the output passes through, PASS needs exit 0 and the `expect:` match, and only the matched line is stored, redacted.
  - `observe:` items: `groundwork task check KEY --observe A<n> --evidence "<source + what was seen>"` (runs nothing; a source is required).
  - Results are stale when the item text changes, the plan is re-approved, or a newer merged change of the item's repository touches its `paths:`. Post items wait for the merge read-back; `after:` items wait for their time.
- Completion gate: a MATERIAL task approved under schema 5 needs `## Acceptance` (or `- none: <reason>`) and every item passed, observed or waived. `groundwork task waive KEY A<n> "<reason>"` is owner-only: refused inside Claude Code and denied by the gate. Tasks approved earlier show a warning in `status`.
- PR, push and state gates are scoped to the checkout's repository. `## Verification` lines may end with `(repo: owner/name)`; the repository must be the home repository or a declared `pr:`. A declared repository with no checks of its own is refused. A record of the same key in a declared repository uses the home plan and approval; a key match alone is not enough. A check declared for another repository is refused from the wrong checkout.
- `<id>` placeholders under `## Verification` are still refused, now pointing to `## Acceptance` with `each:`. Runtime prerequisites declared as `stage: pre` acceptance items are not bound to the code fingerprint, so a commit does not make them stale.
- When the working tree differs from the PR commit only by untracked paths, the PR refusal names them and both remedies: commit them when they belong to the change (evidence stays current), or exclude them in `.git/info/exclude` and re-run the checks and one review.
- Reporting: `accept n/m (…)` in `status`, an acceptance table in `show`, `status KEY --json` with an `acceptance` block, and `groundwork task acceptance-report KEY` (redacted Markdown under `~/.claude/groundwork/reports/`).
- One task per session: a session owns the task it records or resumes. In that session, new work on another ticket, or new work after its task closed, is blocked before it reaches Claude, with the command that starts a new session. Questions, corrections and continuations pass; another key that is only referenced creates no task. `continue KEY` resumes a task in a fresh session; naming a key in a question binds nothing. A session whose task closed resolves no other task, so it never uses another session's approval; its housekeeping passes unless another MATERIAL task is open in the same worktree. Sessions bound to several tasks before rc.2 keep rc.1 resolution.
- Workflow tracker:
  - `groundwork task status KEY --json` is a versioned read-only projection: phases and steps from `tasks.md`, derived step states (PENDING, RUNNING, REPORTED COMPLETE, VERIFIED, FAILED, STALE, BLOCKED, WAITING), ready and active steps, blockers, owner action and evidence.
  - `groundwork task step KEY N.M start|done|block` records a step checkpoint.
  - `status KEY` prints the step tree.
  - A read-only Mod pane (`/gw-status`) shows the same projection, refreshing after each turn and every 15 seconds while open. It keeps the last good projection and marks it stale on failure. It shows only the task linked to the session, from the folder the session is in now (a desktop session starts in a temporary folder); a session linked to no task shows none, and `continue KEY` or `/gw-status KEY` shows one. A done step shows ✓; a step a passing check proves shows ✓ and `verified`. Steps that need attention are listed first (Needs you: waiting and owner-blocked steps; Claude to fix: failed, stale and other blocked steps), then running steps; each step shows its first clause without Markdown; each phase shows its done count, and only the current phase starts open.
- Subagent handover:
  - Bound helper agents get an assignment frame.
  - Their `HANDOVER RESULT` (status, step, deliverables, files, verification, risks, next) is recorded and moves its step to REPORTED COMPLETE or BLOCKED; without it the outcome is unknown.
  - An Agent prompt naming `Step: N.M` starts that step, with a warning on duplicate assignment.
  - A finished agent is messaged again only with `Follow-up: <reason>`.
- Model routing: `GROUNDWORK_ROUTING_PROFILE` or `groundwork/routing.json`. `baseline` is the default and changes nothing. With `hybrid` (opt-in), the Mod runs routine agents on `sonnet`. Reviewers, forks, critical agents (review, security, architecture, planning, audit, debugging, incident) and permissions, approvals and reviews are never changed. Requested, decided and actual models are recorded.
- Usage telemetry:
  - Telemetry records name the session's task, plus model and effort when the hook payload carries them.
  - PreCompact counts compactions per task.
  - The Mod hands each turn's token totals to `turn_usage.jsonl`, once per turn id. Task metrics and `status --json` report them; missing data stays unknown.
  - `groundwork telemetry inventory` reports instruction and memory files, enabled plugins with skill and agent counts, MCP server names and the compaction window source, and writes a Markdown report (`--json` writes nothing).
- Task records move to schema 5, which only adds fields. The first save keeps a `.schema4.bak`. Rolling back to rc.1 marks schema-5 records as schema 4 and keeps every field (docs/UPGRADE-ROLLBACK.md); an older `.schema4.bak` would lose newer work.
- DONE records how the task completed: `VERIFIED`, `EXCEPTIONS` (owner-waived acceptance, listed with reasons) or `UNGATED` (plan approved before schema 5). `complete`, `status`, `--json`, the pane and the usage report show it.
- Blockers record who they wait on: `block KEY "<reason>" --on owner|external|claude` (default claude). The owner action and the pane's Needs you list only owner work; failed and stale checks and Claude's own blockers appear under Claude to fix, external ones under Waiting on others.

## 3.0.0-rc.1 — 2026-12-08

Release candidate for the controlled pilot; not a stable release. Desktop acceptance rows are open and are verified during the pilot. Report: [docs/GW3-M4A-EXIT-REPORT.md](docs/GW3-M4A-EXIT-REPORT.md).

GW-3.0 M4A release candidate readiness (OpenSpec change `m4-release-quality-planning`).

- A push that adds commits to an open recorded pull request needs the task's checks and a fresh review at the pushed commit. Every push in a command is checked; the recorded head moves only after origin holds the commit.
- A PR read-back is accepted only from the trusted `gh` (the hook-side `which gh` path, or a standard location when `gh` is not on the hook PATH). The printed read-back command uses that path.
- A failing `&&` chain records its declared commands as unknown.
- Open-ended change requests ("Make …", "Improve …", "Bump …") are recorded as tasks, so a material one needs an approved plan.
- Printed task CLI commands use the literal installed path.
- `validate`, `plan`, `debug`, `reason`, the reviewer and the core rule carry the test-engineering, review and Strategic Engineering Standard guidance.

GW-3.0 M3 evidence, review quality and continuity. Report: [docs/GW3-M3-EXIT-REPORT.md](docs/GW3-M3-EXIT-REPORT.md).

- Check runner with its own exit status, unknown compound runs, first-pass record, fresh reviewer per round, review packet, external outcomes (`pr: merged`, `check:`), task note read-back, continuity on resume, and task metrics.

GW-3.0 M2 authority and state, revision 3 Core (OpenSpec change `m2-authority-state-enforcement-planning`). Report: [docs/GW3-M2-EXIT-REPORT.md](docs/GW3-M2-EXIT-REPORT.md).

- Plan approval comes from native Plan mode: the owner approves Claude's `ExitPlanMode` plan. Until then a MATERIAL task's implementation edits, commits, pushes and pull requests are denied. Claude cannot approve. The owner's terminal fallback is `groundwork task approve <KEY>`.
- The task ledger has one status per task, changed by one transition validator. DONE needs the declared verifications, a valid `groundwork:reviewer` result with `Must-fix: 0` at the current fingerprint, and a recorded task note.
- Review results are captured from the reviewer agent at SubagentStop, foreground or background.
- Pull requests, draft or ready, are gated on validated, reviewed commits. The gate checks the commit the PR carries (its `--repo`, `--head` and pushed branch) and never falls back to HEAD. `gh api` and MCP PR creation are refused in favour of `gh pr create`. A chained commit + PR is refused with a "commit first" message. An error in the check refuses the PR.
- The Stop gate reads the ledger.
- A DONE task is never reopened by a reminder or duplicate. New work on its ticket gets a new key.
- Prompts route to the right skill without slash commands.
- Deferred to after Core: scope binding, the scope gate and plan-revision invalidation (archived, recoverable).

GW-3.0 M1 native guidance (OpenSpec change `m1-native-guidance-planning`). Report: [docs/GW3-M1-EXIT-REPORT.md](docs/GW3-M1-EXIT-REPORT.md).

- Groundwork is a Claude Code plugin (`.claude-plugin/`). Five skills load on demand: `/groundwork:clarify`, `plan`, `reason`, `validate`, `debug`. A read-only `groundwork:reviewer` agent ends with the REVIEW RESULT block that the Stop review gate reads.
- One always-loaded rule, `rules/core.md`, replaces the five 2.x rule files. The ten playbooks are retired. The installer moves earlier copies to `<config dir>/backups/groundwork-2x-<timestamp>/`.
- Hooks are registered by the plugin (`hooks/hooks.json`), not `settings.json`. Each command runs through `hooks/groundwork_run.sh` with the interpreter pinned in `<config dir>/groundwork/PYTHON`. Upgrade removes the earlier settings entries, and `doctor` reports a hook registered twice.
- The task gate also protects the installed plugin, launcher and pin. A pinned executable that is not Python blocks the mandatory controls (the launcher requires a token from the guard), and `doctor` names it.
- Retired: the reply-format check hook, `scripts/check_routing.py`, and the playbook, routing and evidence-format tests. The Harness metadata line is no longer requested.
- ECC is no longer installed or required. `--verify` shows it as ADVISORY only when it is enabled.
- Guidance is not enforcement: skills and the core rule guide behaviour, and the hooks remain the deterministic controls.

Groundwork 2.6 reliability baseline (OpenSpec change `fix-2-6-hook-health`). The version number and release form are not decided yet.

- Fix: hooks and the `groundwork` CLI crashed at import under Python 3.9, the `python3` the desktop app finds first on macOS. The task gate then exited 0, so it applied no gate. Every hook and script now loads under 3.9.
- Setup, install and `groundwork update` find a Python 3.10+ automatically (`scripts/lib/python.sh`) and write its absolute path into every hook command and the CLI. Hook commands also name a non-default `CLAUDE_CONFIG_DIR`.
- Mandatory controls fail closed: the PreToolUse push guard and task gate carry `onFailure: "block"` (Claude Code ≥ 2.1.295), and the Stop review gate has a shell fallback that blocks. In-hook paths that used to exit 0 now block (task-gate import failure; unreadable transcript, fingerprint or commit in the review checks).
- The mandatory controls run through `hooks/groundwork_guard.py`: a control that prints output that is not a JSON object now blocks the tool call (PreToolUse push guard and task gate) or finishing (Stop review gate). `onFailure` does not cover that case.
- An install into a config directory other than `~/.claude` changes nothing outside it: no shell rc, plugin, global npm or launchd change; scheduled job files stay in the profile; backups go to `<config dir>-backups`.
- Advisory hooks (snapshot, brief, telemetry, reply check) report a failure with a non-blocking exit 1 instead of hiding it.
- New hook health check (`hooks/groundwork_health.py`): runs every registered Groundwork hook as Claude Code does, warns at session start only when something is wrong, and adds a "Hook health" row to `groundwork doctor`.
- Upgrade replaces Groundwork hook entries from earlier releases; uninstall removes them in every form.
- Known limit: Claude Code honours at most 8 consecutive Stop blocks, and a Stop hook that times out makes no decision.

## 2.6.0 — 2026-11-19

Groundwork 2.6.0 binds independent review to the exact code it covered, checks it again in CI, checks cited files
and lines in replies, and adds scope warnings and one definition of the permission tiers. Notes and evidence:
[docs/RELEASE-REPORT-2.6.md](docs/RELEASE-REPORT-2.6.md).

**Upgrade**: `groundwork update`, or `git pull` and `./setup.sh` (or `./install.sh`) from a clone. Then start a new
Claude Code session.

**Not yet verified**: the end-to-end coordination demo (`docs/COORDINATION.md`) and the comparative benchmark
(`openspec/changes/harden-autonomy-evidence-review/benchmark.md`) have not run. Both are remaining work.

- **Test isolation.** The CLI test suite no longer rewrites the real `~/Library/LaunchAgents` report job: it runs
  with `GROUNDWORK_NO_LAUNCHCTL=1` and a temporary `GROUNDWORK_LAUNCH_AGENTS_DIR`.

- **Reliability, evidence and review hardening** (`openspec/changes/harden-autonomy-evidence-review/`):
  - A review counts only from a reviewer subagent whose REVIEW RESULT block reports `Must-fix: 0` and names the
    content fingerprint it reviewed (`groundwork task fingerprint`). A code change afterwards makes it stale. Inline
    Skill reviews and the author's own text do not count. Background reviewers are read from their own transcript.
  - A non-draft `gh pr create`, and a `gh pr edit` of the description, are denied until such a review covers the
    commit being published. A new `review-check` workflow fails a PR whose description does not record a review of
    the current head. `docs/PERMISSIONS.md` states what the check proves and how to make it required on `main`.
  - The reply check asks once when a cited repository file is missing or a cited line is out of range.
  - `groundwork task note` records unrelated findings; `show` and `complete` warn about changed files the plan never
    names and TODOs added during the task.
  - One definition of the permission tiers (`docs/PERMISSIONS.md`) with probes through the real hooks, a coordination
    runbook (`docs/COORDINATION.md`), and a prepared benchmark procedure.
  - Six finished OpenSpec changes are archived, and every spec now passes strict validation.

- **Outcome by context fill.** The health dashboard and the Markdown snapshot now show completion, verified outcome
  and gap rate in five context-fill bands (0–30, 30–50, 50–70, 70–85, 85–100%). The telemetry hook records the
  context-window % at task end (`observed.ctx_pct`, from the session's latest statusLine reading, if under 15 minutes
  old). Older tasks are matched to the statusLine log, which is kept about 8 days. The section states its limits:
  association, not cause; outcome is self-declared; low-data bands are marked. No session ids reach the page.
  (`openspec/changes/add-context-band-view/`)

- **OpenSpec store for task files** (opt-in). Set `openspec_store` (a store id from `openspec store setup`) in
  `~/.claude/groundwork/config.json` and a repository without its own `openspec/` keeps Groundwork's OpenSpec changes
  in that store, named `<repo>-<hash>-<change>`. The repository is never written: no `openspec init`, no
  `openspec/changes/`. The task snapshot, the review gate and task status read the store and show only that
  repository's changes. Repositories that already have `openspec/` and setups without the key behave as before. The
  intake message names the store so the `/opsx:*` skills pass `--store`. See `docs/TASK-LIFECYCLE.md`.

- **Compact reply format** (`openspec/changes/compact-reply-format/`). Replies are easier to scan in the Claude app:
  - Harness metadata is one line at the end instead of a four-line fenced block. Telemetry reads it into the same
    fields; the old block is still accepted.
  - The reply-check hook asks for `Evidence & references` only when the turn changed files (Edit, Write, MultiEdit,
    NotebookEdit). Other turns follow the contract's existing "only when the conclusion depends on sources" rule,
    which the hook used to override. This reverses the earlier "links in every reply" check, at the owner's request.
  - The contract says to state each fact once: `Technical details` holds evidence only, and the message does not
    repeat a recap the host app already shows.

## 2.5.0 — 2026-10-26

- **Security fixes from the 2026-10-12 Claude Security scan** (roadmap M1, `openspec/changes/groundwork-vision-roadmap/`
  design D2). Release blockers, each with a regression test from the scan's proof of concept:
  - Push guard (F4, F5, F6): pushes hidden by newlines, separators touching a word, subshells, `{ }`, `if … then`,
    substitutions, wrapper options, `bash -lc`, line continuations, `$'…'` quoting, or a force flag inside `-uf` are
    now denied. Also F10: the branch of a bare push is checked where the push runs (`cd`, also through `builtin`,
    `command` or `eval`, and `git -C`), and a bare push that picks its repository or destination another way
    (`--git-dir`, `GIT_DIR`, `GIT_CONFIG*`, `-c push.default`, `-c remote.<name>.push`) is denied. A push whose
    destination the shell or git computes (`origin $B`, `HEAD:$(…)`, a glob or brace expansion, xargs, a computed
    `git` or subcommand, a `-c alias.*`) is denied, and so is a `+refspec` force, the refspec `:`, and a bare push
    where the current branch cannot be read. `$(git branch --show-current)` is read as the current branch.
    Substitutions inside double quotes or an unquoted here-document are checked (`out="$(git push … 2>&1)"`), a
    push after a branch switch in the same command (`git switch main && … && git push origin HEAD`) is denied, and
    one after `git checkout -b <name> && …` is checked against `<name>`. A here-document is read as data unless it
    feeds a shell or has no terminator line, so an apostrophe in a commit message no longer blocks the push after
    it. A command taken from a variable that holds git or push (`C='git push origin main'; $C`), a shell alias that
    pushes, `find -execdir git push`, and a `cd` while CDPATH is set are denied; `git send-pack` and the
    `git-push` program count as pushes. A command over 10 KB that mentions push, or one whose check would take
    longer than 20 seconds, is denied instead of timing out.
  - Task gate (F7, F8, F12, and F6): `echo [[ ; cmd ; echo ]]`, a carriage return before `#`, bare credential
    directories (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/gcloud`) and `git push -uf` now ask. Also F11: a `cd` into
    the Claude config directory through earlier `cd`s or assignments, also after a `cd` the gate cannot compute
    (`cd "$X" && cd .claude`, a glob, CDPATH), now asks before settings or hooks change. Relative paths are
    resolved against every directory the command may be in (`cd ~ && rm .claude/hooks/x`, a session started in
    the config directory, `env -C`, `of=PATH`, `-t.claude/hooks`), `sh -c` / `eval` strings are checked the same
    way, and removing or
    moving the config directory itself asks.
  - Settings (F13): merging or unmerging `settings.json` keeps its file mode, so an owner-only file stays 0600.
  - Routines (F1, F2, and F3): read-only git subcommands instead of `Bash(git *)`, `git … --output` denied, `news`
    gets web tools only, and every routine prompt marks what it reads as untrusted data.
  - F9: the checkbox pattern used on `tasks.md` is linear, so a repository's `tasks.md` cannot stall session start.
  - Accepted limits of the local push guard (deliberately obfuscated or run-time-assembled pushes) are documented
    in docs/ARCHITECTURE.md; GitHub's `protect-main` ruleset is the authoritative boundary.
  - Deferred with a justification: F14 (`jira_eod` read/write boundary; see docs/ROUTINES.md).
- **Fix: `groundwork routines schedule … --hour H --minute M` now records the time**, so `groundwork routines list`
  shows the time the job runs. An hour or minute out of range is refused, and so is a `config.json` that cannot be
  read (nothing is scheduled or overwritten).

- **Reply format is now checked by a hook, not only asked for by rules** (feature 6 of
  `openspec/changes/core-evidence-continuity/`, `hooks/groundwork_reply_check.py`). Measured gap: in this repo's own
  sessions, 31 of 51 tool-using turns ended without the `HARNESS METADATA` block.
  - At prompt time it adds a short format reminder. When a conservative keyword route picks exactly one task type it
    also adds that playbook's Output Format, so playbook formats finally reach the session. Ambiguous prompts get the
    reminder only.
  - At Stop, for turns that used a real tool, it checks the final reply for a plain-language opening, `Technical
    details` when commands ran, at least one reference (link, file:line or path), and the metadata block. If a part is
    missing it asks Claude once to add only that part. It never asks twice (`stop_hook_active`), never touches chat
    turns, and fails open. Claude Code labels this one-time request "Stop hook error" in the app; that is its label for
    any Stop-hook request, not a failure. `GROUNDWORK_REPLY_CHECK=off` disables it.
  - Every tool-using reply must have an `Evidence & references` section with at least one link or file:line in it,
    so each answer carries sources a reader can check and reuse when explaining a decision. Cost, measured: 34 of 40
    saved benchmark answers cited only inline and would get one follow-up; in a live run the reminder alone did not
    produce the section and one follow-up did.

- **Usage visibility: which sessions used the plan** (feature 2 of `openspec/changes/core-evidence-continuity/`).
  The statusLine now appends at most one record per session per minute to
  `~/.claude/groundwork/telemetry/usage.jsonl` (owner-only): session id, project folder name, model id,
  Claude Code's cumulative cost estimate, context %, and the account-wide 5-hour/7-day plan usage % (Pro/Max only),
  or the spend-limit % behind a Claude apps gateway (typical for a work account; shown as `spend 62%`).
  No prompt, reply, path or command text, and no session name (it can come from the first prompt); records older
  than 8 days are trimmed once the file passes 1 MB. `groundwork usage [--window 5h|7d]` ranks sessions by how much their cost
  estimate grew in the window (a lower bound: a counter reset such as `/clear` is skipped, never guessed). Plan
  limits are shared by every session and claude.ai, so the report never says one session exceeded a limit. A new
  `show_plan_usage` statusLine setting (default on) adds `5h 82%` when Claude Code sends plan usage. A failed write
  never affects the statusLine.

- **Per-task brief that survives compaction and new sessions** (feature 3 of
  `openspec/changes/core-evidence-continuity/`, `hooks/groundwork_brief.py`). Continuity no longer depends on Claude
  remembering to write a state file or to read a "READ FIRST" pointer.
  - One brief per repository branch at `~/.claude/groundwork/briefs/<repo>/<branch>-<hash>.md` (owner-only).
    Claude writes Goal, Decisions, Verified facts, Rejected and Next step; the hook rewrites only its own
    `## Snapshot (hook-written …)` section (branch, last commit, uncommitted files, tools used), byte for byte
    preserving everything else, and never overwrites an edit made while it was saving.
  - The snapshot is saved before every compaction (manual `/compact` or automatic) and after every tool-using turn.
    At session start (new, resumed, cleared or compacted) the current branch's brief is loaded as context, Next step
    first, capped at 2,400 characters, labelled as data, with invisible Unicode format characters removed.
  - After three tool-using turns with an empty brief, Claude is asked once per session to write Goal and Next step.
  - **Append-only decision log** beside each brief (`<brief>.decisions.md`): every new or changed Decisions/Rejected
    line is appended as ADDED with the links or file:line it cites (or `no evidence cited`), and every removed line as
    REMOVED, with date and session. Existing entries are never rewritten, so the full history of why each choice was
    made can be shown to others. A decision without evidence gets one request per session to add it. The latest five
    entries load with the brief at session start.
  - Proven live: a brand-new `claude -p` session answered with the brief's next step without reading any file, and a
    real `/compact` triggered the save. `GROUNDWORK_BRIEF=off` disables it; briefs are kept on uninstall.
- **Task tracking around native OpenSpec (M1)**: engineering tasks are recorded, kept across sessions and completed
  on evidence, while native OpenSpec stays the workflow (`hooks/groundwork_task_gate.py`, `hooks/groundwork_tasks.py`,
  [docs/TASK-LIFECYCLE.md](docs/TASK-LIFECYCLE.md), `openspec/changes/add-task-lifecycle-gate/`).
  - A prompt with a ticket key, or MATERIAL engineering work, is recorded as a task without a model call. MATERIAL
    tasks (cloud, infrastructure, data, security, production or deployment signals) get a native OpenSpec change and
    an intake checklist, and Claude is pointed to `/opsx:propose` and `/opsx:apply`.
  - The OpenSpec artifacts are the plan and can be revised at any time. Groundwork reads progress from `tasks.md`
    and verification commands from a `## Verification` section; phase (planning, implementing, verifying, archived)
    comes from them.
  - No approval codes and no scope gate. Sensitive actions — cloud, cluster, Terraform and Helm changes, database
    clients, remote execution, recursive deletes of or outside the working directory, destructive Git, credential
    access, `sudo`, commands that cannot be checked, settings and hook edits — show Claude Code's permission prompt,
    in every repository. Shell commands are parsed the way bash does (quoting, here-documents, substitutions,
    nested shells, scripts, `cd`).
  - Verification runs, foreground review results and sensitive operations are recorded against a fingerprint of the
    code (excluding `openspec/`). `groundwork task complete`, or a native archive, completes a MATERIAL task only
    when every task is checked, every declared verification passed on the current code and the latest review
    reports zero MUST FIX.
  - Open tasks appear in the session snapshot as task, phase, progress, evidence and next action. The ledger lives
    under `~/.claude/groundwork/tasks/`, per repository.
  - New hook registrations: UserPromptSubmit, PreToolUse, PostToolUse, PostToolUseFailure. Off switch:
    `GROUNDWORK_TASK_GATE=off`.

## 2.4.0 — 2026-10-13

- **Fix: scheduled routines and the scheduled health report ran on the wrong Python on macOS.** The launchd jobs
  started `/usr/bin/env python3` with `/usr/bin` first on PATH, which on macOS is Apple's Python 3.9 (below the 3.10
  minimum); scheduled routines crashed at startup. The jobs now run the interpreter that scheduled them.
  Upgrading (`groundwork update`, `./setup.sh` or `./install.sh`) reschedules the report job automatically.
  It does not reschedule routines: for each enabled routine, run
  `groundwork routines schedule <routine> <frequency> --hour H --minute M` with the frequency and time that
  `groundwork routines list` shows (without `--hour`/`--minute` the time resets to 08:00); every routine job is a
  `~/Library/LaunchAgents/com.groundwork.routine.*.plist` file. Jobs now point at the
  exact Python that scheduled them: if that Python is later removed (a virtualenv, a pyenv version), reschedule.
- **Tests pass on macOS** (run on PR #57's branch). Five test-only issues that never showed in Linux containers are fixed: tests that resolved
  `python3` through a restricted PATH, a certificate fixture copied from the interpreter's trust store (empty on
  python.org macOS Python), a test that assumed it runs as root, and two clock-dependent flakes.
- **Per-tool-call Usage Telemetry**: `hooks/groundwork_telemetry.py` is now also registered on
  Claude Code's `PostToolUse`/`PostToolUseFailure` hook events (confirmed current against
  code.claude.com/docs/en/hooks-guide, 2026-10-01), closing the gap recorded in CHANGELOG 2.2.0
  ("no `PostToolUse` hook exists anywhere in Groundwork, so success/failure is never captured").
  It appends one minimal record per tool call — timestamp, session id, tool name, category
  (`builtin`/`mcp`, with the MCP server slug), success/failure (plus `interrupted` for a call that ended as
  an abort, which the report keeps out of the failure rate) — to a new sibling file,
  `~/.claude/groundwork/telemetry/tool_events.jsonl`, with the existing per-turn record's exact
  permission model (0600 file / 0700 dir), fail-open behaviour and `GROUNDWORK_TELEMETRY=off`
  switch. It never reads `tool_input`, `tool_response` or `error` — command text, prompts,
  responses, secrets, file contents, URLs or credentials cannot reach it. This is a local-only
  addition to the existing JSONL telemetry mechanism — no HTTP endpoint, no network dependency,
  no new server. Calls denied by permissions or rejected before execution fire neither hook, and a
  cancelled running tool fires no failure event (code.claude.com/docs/en/hooks), so none leaves a row, so the file counts calls that
  finished or failed, not everything attempted (an earlier draft proposing an HTTP endpoint was considered and rejected; see
  `scripts/groundwork_report.py`'s own "no server, no LLM, no network" constraint, unchanged).
  `scripts/groundwork_report.py`'s dated Markdown snapshot (`--snapshot`) gained a small "Tool
  call reliability (per call)" section (executed calls observed, overall success rate, per-tool table);
  deliberately not wired into the interactive `dashboard.html`/its JS-filterable charts, since a
  single tool call has no profile/playbook/version/environment dimension to filter by — adding
  one would be a new UI for data that does not fit that shape, which was out of scope for this
  change. Known limitation, unchanged from the 2.2.0 investigation: a Bash-invoked CLI integration
  (`gh`, `kubectl`, `terraform`, …) is still not attributable by name, since that would require
  reading `tool_input.command`, which this hook must never do.
  `scripts/merge_settings.py`/`unmerge_settings.py` register/remove the same
  `groundwork_telemetry.py` command on the two new events (matcher `""` — every tool call — with
  a 5-second timeout) additively and symmetrically, alongside its existing `Stop` registration;
  `openspec/specs/usage-telemetry/spec.md` gained a new requirement documenting the per-tool-call
  record. Tests: `tests/test_telemetry.py` (new: `classify_tool()` cases, a full per-tool-call
  hook test covering record shape, builtin vs. MCP categorization, success and failure records,
  permissions, the shared off-switch, path override, and that no secret/command/response text
  from `tool_input`/`tool_response`/`error` ever reaches the file — verified directly against
  a real run of the hook script with realistic JSON on stdin), `tests/test_report.py` (new:
  `normalise_tool()`/`load_tool_events()`/`aggregate_tool_calls()`, the Markdown section's
  presence/absence, CLI wiring via `--tool-events`), `tests/test_hooks.py`/`tests/test_setup.py`
  updated for the new hook-entry count (six entries now register the four hook scripts;
  `groundwork_telemetry.py` is registered three times — once per event it handles).
- **statusLine symbol presets**: two opt-in `statusline-config.json` keys, `symbol_set` (`default` | `ascii` | `emoji`) and
  `separator` (`unicode` | `ascii`), choose the glyphs of the integrations row and the field separator. Without them the
  output is unchanged (the default script output equals main's on the same input); an unrecognised value falls back to the default,
  and `plain_text` still takes precedence. `ascii` does not make the whole line ASCII (the git marker and the `·` joiners are
  unchanged); only `plain_text` does. Rendering of the emoji preset in a real terminal has not been observed.
- **Session snapshot lists unpushed work in other worktrees**: a new session started in one checkout now sees other worktrees of the same repository with uncommitted changes, commits no upstream has, or no upstream, with branch, short HEAD and state. Reproduced gap: eight worktrees existed, two held unpushed work, and the snapshot mentioned none. Clean, level-with-upstream worktrees are only counted; a worktree git could not read is counted as such, never as clean; nothing is printed when there is nothing to report; a session never lists its own checkout, including a submodule or a `--separate-git-dir` checkout. Bounded (12 examined, 3 listed, 700 characters, one deadline of 3 s from the section start or 8 s from the hook start, each git call clamped to the time left), fail-open, no new files or state, siblings read with `GIT_OPTIONAL_LOCKS=0`, a directory with an empty `.git` counted as unreadable (git would answer for the repository around it), non-UTF-8 paths examined rather than called missing, long paths cut from the left, the section built last with only the room the other facts leave under the 2,500-character cap, an ambiguous listing (a git without `-z` and a newline in a path) reported as such. An independent review and three confirmation reviews found a budget that was not a real bound, failures reported as clean, a submodule listing itself, a `--separate-git-dir` session counting its own checkout as unreadable, the section displacing the verification commands out of the size cap, and (third round) the summary, `… N more` and `ambiguous` lines not being checked against the room left, so a snapshot within about 177 characters of the cap lost its closing instruction; all fixed (every line of the section now has to fit, otherwise whole lines are dropped, and the section is left out if even the summary does not fit). Rows are ordered by the work at risk (uncommitted changes, then unpushed commits, then clean without an upstream), and the last row is shown without room reserved for a `… N more` line. One behaviour change outside the new section: `git()` now decodes git's output with replacement characters instead of failing, so a non-UTF-8 branch name in a single checkout shows a replacement character rather than `?`. The latest fresh confirmation review approved the hook code with zero MUST FIX. Known limits: a session in a linked worktree of a `--separate-git-dir` repository sees its main checkout as unreadable; a session directory whose name ends in whitespace lists its own checkout; a hand-built `.git` directory holding only `HEAD` is read through the repository around it; a git without `-z` does not flag a newline followed by text with no space and no repeated key; on a case-insensitive file system the own-checkout test does not fold case (not verified); an inherited `GIT_DIR` skews sibling states. Not covered: a hung network mount inside the in-process `isdir`/`realpath` calls, and the snapshot hook's other git calls (outside this section) are not bounded by the new deadline. See `openspec/changes/add-snapshot-worktrees/`.
- **Groundwork Copilot — `groundwork copilot explain`** (read-only terminal help): reads a bounded slice (default 120 lines, cap 400 lines / 16,000 characters) of the recent output of the tmux pane it is typed in, adds project facts from git, removes control/bidi/zero-width characters, redacts secret-shaped text in all of it before cutting to the window, and asks Claude once with `claude -p --safe-mode --tools "" --no-session-persistence --max-budget-usd 0.25`, prompt on stdin, in an empty scratch directory. **What "no tools" means, verified rather than assumed (Claude Code 2.1.296):** `--tools ""` alone only removes built-in tools — plugin MCP tools stayed in the model's tool list (30 on this host) and a project's hooks and `.mcp.json` server ran; `--safe-mode` emptied the tool and MCP lists and ran neither (admin policy settings still apply; an older claude falls back to `--strict-mcp-config --setting-sources user`, where the user's own settings still apply). The answer ends with "No command was run" and a warning that a suggested command comes from untrusted output. Session isolation: the pane comes from the process's own `$TMUX_PANE` and must belong to its controlling tty and have a process that is an ancestor of the command (a spoofed, unknown or inherited pane id is refused; no option reads another pane). Terminal output and git facts are fenced under a random boundary as untrusted data; the answer must quote the line it relies on and say UNKNOWN when the output does not show the cause. The tool's own git calls are only `rev-parse`, `branch --show-current` and `log -1`, with `core.fsmonitor=false`, no optional locks and no signature checks (`git status` was dropped: it starts filter programs configured in the repository). `--stdin` serves terminals that are not tmux (only the last 2 MB is kept, bad bytes are replaced), `--dry-run` shows the exact prompt and sends nothing, `--question` and `--json` are available. Installed by `install.sh`; reachable as `groundwork copilot …`. Two review rounds (security and correctness each) found 13 must-fix issues, then 6 more — the containment claim, redaction after cutting, redaction gaps (JSON, escaped JSON, unquoted values containing `;` or `,`, URL credentials, PGP, fine-grained tokens) and a cubic-time regex, unredacted git facts outside the fence, `git status` running a repository-configured filter program, the pane check skipped when the directory name contains a tab, the prompt visible in argv, non-UTF-8 stdin, multi-line errors, `--json` without the notice, unproven safety clauses — each fixed and pinned by a test. A third review round found and reproduced that Claude Code expands `@path` mentions in the prompt text into attached file contents even with no tools (a file named only in terminal output or a commit subject reached the real model after redaction and was not shown by `--dry-run`); the prompt now has every `@` that is not between two word characters replaced by a look-alike, checked by unit tests and an opt-in live canary test with a positive control. It also found URL passwords left readable when the host or port was followed by `.` `,` `?` `)` `;` `#` (fixed) and safety clauses with no failing-if-removed test (now pinned). Five further review rounds found cookies leaking in real-tool shapes (a quoted `curl -b '…; …'` jar, `-b` far from `curl` or glued, multi-line `set-cookie` arrays, YAML lists and folded headers, backslash-escaped quotes in escaped JSON); the patterns are now anchored on the option and the key instead of on a `curl` word, with no length cap on a bracketed list (it is redacted through its closing bracket whatever its length; an unclosed one to the end of the text; empty brackets such as Go's `[]string{…}` do not end it), a folded Cookie value (first line ending in `;`, or empty) or a YAML list found by a one-pass line function wherever its key sits on the line, one whitespace quantifier per gap in every header pattern (the earlier blank chains took 6 to 46 seconds on 60 KB), exempt values decided from a 64-character probe (a value that fills the probe, or opens with a quote whose closer lies past it, is read in full before anything is decided) so a run of `pwd:/` or `tokenizer:` is read once (my own earlier change had made it quadratic: 3 s on 60 KB, 33 s through a 200,000-character commit subject), a JWT pattern that does not restart at every `-eyJ`, and git facts cut to 20,000 characters before they are redacted, pinned by a test over 37 shapes (long jars, `$'…'`, raw request dumps, `curl -v`, Node and Python header pairs, Kubernetes / Postman / HAR pairs, nginx / Apache directives) and by mutants, and the question is bounded before it is redacted. Known gaps: a folded or YAML-list `Authorization:` value (only Cookie has those paths); an escaped-JSON value (`\"password\": \"…\"`) that contains an embedded escape such as `\\\"`, `\\\\` or `\\t` is not redacted and is counted as one redaction of a lone backslash (the footer's count is then misleading); a prompt such as `read -sp "Password: "` followed later by a line with another double quote redacts everything between the quotes (safe, loses the output between them); a mis-nested value with a second keyword inside the same quotes can leave the text after the closing quote;  a folded Cookie whose first line does not end in `;` (`Cookie: a=1` then an indented `b=…`), a YAML list with a blank or comment line between items, `Cookie: {` followed by a map; a JWT directly after a hyphen; `password:` followed by more than 40 blanks; an unclosed `Cookie: [` (or one closed by a much later `]`) redacts everything after it, and an error message ending in `cookie:` followed by an indented stack trace is redacted with it (both safe, both lose context); `Cookie=` and `headers['Cookie'] = …` assignments, cookie containers (`RequestsCookieJar`, `SimpleCookie`, Go `http.Cookie{…}`, Netscape jar lines, HAR/Playwright `cookies` arrays), `-b` in argv-array form (`['curl', '-b', …]`, `"args": [...]`), `curl --trace` output (headers split into 64-byte rows), a long Python `pprint` of a Cookie, an unquoted `-b a=1; sid=…` jar with spaces, a `]` inside a bracketed list value, and escaped-quote Digest values in JSON; a nested `cookie:` YAML config block is redacted with its indented siblings; an alias run after an earlier invocation makes the cut drop the real output; some secret shapes are not recognised (`DB_PASS=`, `APP_KEY=base64:`, `.netrc` password lines, Vault `hvs.` tokens, `COOKIE=`, `cookies={…}`, `COOKIE=` / `HTTP_COOKIE=` assignments, PHP `print_r` / Java Map / Ruby / PowerShell forms, `cookie: |` block scalars, a glued unquoted `-bname=value`, cmd-flavour `-b ^"…^"`, httpie `-a`, curlrc and wget `-d` output); a URL password that contains `/`, a word character directly before the URL scheme and `httpie --auth user:pw` are not redacted; `tokenizer_*` names outside a short allow-list are now redacted (noisy, not unsafe); Ctrl-C through the `groundwork` wrapper prints a traceback after the module's own message; a literal `[redacted]` in the pane is counted. A fresh confirmation review of the latest fixes has not yet been run. Validated: unit tests, a real two-pane tmux test (isolation both ways, spoofed and unknown panes refused, wrapped lines), an opt-in live test against the real claude (`GROUNDWORK_LIVE_TESTS=1`), 115 mutants of the safety clauses, all caught by the tests (`tests/mutation/mutate_copilot.py` mutates a copy of the tree); one further mutant, removing `core.fsmonitor=false`, is classed equivalent because the tool no longer runs `git status`, the only one of its git calls that reads the index, so the flag is defence in depth and the fsmonitor canary test passes without it Limits: retroactive reading only in tmux; iTerm2 / Terminal.app readers not built (RUNTIME VALIDATION REQUIRED on macOS); other Claude Code versions are RUNTIME VALIDATION REQUIRED for the containment flags; the model cannot open files, so it often answers UNKNOWN; redaction is best effort; authorized command execution is deliberately not built. Tests: `tests/test_groundwork_copilot.py`, dispatch in `tests/test_groundwork_cli.py`.

## 2.3.0 — 2026-09-30

Next Release Program — a single, discoverable `groundwork` command that reaches Groundwork's
existing functionality without needing to know which of several separate scripts owns a given task.
All four phases are additive: every previously documented direct-script/`setup.sh` interface keeps
working unchanged. Tracked as four phases: `openspec/changes/archive/2026-09-30-groundwork-cli-foundation/`,
`2026-09-30-groundwork-integrations-cli/`, `2026-09-30-groundwork-update-lifecycle/`,
`2026-09-30-groundwork-routine-cli-ux/`.

- **`groundwork` CLI foundation**: one command in place of remembering which script or `setup.sh`
  flag does what — `groundwork --help` lists what's available, `groundwork version` reports the
  installed version, `groundwork doctor` runs the same read-only health check as
  `./setup.sh --doctor`. Installed to PATH by `install.sh`/`setup.sh` via a small idempotent env
  script (the same pattern `uv`/`rustup` use); dispatches to existing, already-tested code — no
  logic is reimplemented.
- **Integration Catalog via the CLI**: `groundwork integrations list/show NAME/doctor NAME/refresh`
  — see which external systems (GitHub, Jira, AWS, Kubernetes, and more) are available, configured,
  and actually connected, from one command instead of the installed script's own path. `doctor NAME`
  additionally explains *why* each observation is what it is, from the same probes `show` already
  uses — never a second, independently-run check that could disagree.
- **Self-update and rollback**: `groundwork update --check` reports whether a newer published
  Groundwork release exists, without changing anything. `groundwork update` (or
  `update --version X`) installs a real, published, non-draft, non-prerelease release — never
  `origin/main`, a branch, or an arbitrary commit — preserving the installation's current profile,
  report schedule, and Agent-Teams setting across the update. `groundwork rollback` (or
  `rollback --version X`) restores a prior installation from the backup `setup.sh` already takes
  before every change. No credential of any kind is stored; no OS package or `sudo` is ever
  invoked by this path.
- **Routines via the CLI**: `groundwork routines list/run NAME/doctor [NAME]/schedule NAME FREQ`
  — run, check the readiness of, and schedule Groundwork's unattended automation (Jira end-of-day
  summaries, PR follow-ups, a news digest, and more) from the same `groundwork` command, without
  needing to know the routine script's installed path. `doctor NAME` narrows the existing
  all-routines health check to one routine on request.
- **Quiet interaction**: normal engineering questions no longer show step-by-step mid-turn narration ("I'll read...", "Now I'll check...") for routine read-only investigation — permission requests, blockers, failures, conflicting evidence, security concerns, destructive/mutating actions, and genuinely long-running progress remain fully visible. `rules/output-contract.md` gained a new "Quiet execution (mid-turn)" section extending its existing final-response "no narration" rule to the turn itself. `merge_settings.py`/`unmerge_settings.py` additively set/remove `outputStyle: "Concise"` (Claude Code's own built-in output style, requires ≥v2.1.237) — only when the key is entirely absent; an existing user `outputStyle` preference, of any value, is never touched. A second independent review caught a follow-on gap in the uninstall side: because "Concise" is a plain built-in style name a user could plausibly have already chosen before ever installing Groundwork, `unmerge_settings.py`'s original value-equality check could not tell that apart from a value Groundwork itself set, and would delete a pre-existing user preference on uninstall. Fixed with a small sidecar file next to settings.json (`<settings.json>.groundwork-owned.json`) that `merge_settings.py` writes only when it actually sets `outputStyle`, so `unmerge_settings.py` now removes it only when that record confirms Groundwork's own ownership and the current value still matches — a pre-existing `outputStyle: "Concise"` now survives install → uninstall unchanged.
- **Routine readiness**: `scripts/groundwork_routines.py` gained `readiness_state()`, synthesizing each routine's `READY` / `READY (connectivity not verifiable)` / `BLOCKED` / `NOT ENABLED` verdict from data already collected by `_doctor_rows()`/`check_access()`/`_capabilities_for()` — no new probe, no new capability model. `_doctor_rows()` now calls `_capabilities_for()` (the exact function `build_command()` itself calls) for every enabled routine, not only `jira_eod`/`pr_followup`, so a routine whose readiness would otherwise be wrongly derived — including `weekly_status`/`work_digest`, which don't configure GitHub access directly but borrow `pr_followup`'s — is never shown `READY` when `build_command()` would actually refuse to run it (an independent review caught this gap before merge; closed by making `_capabilities_for()`'s own blocked-reason the single authoritative source both paths agree with). Surfaced in both `setup.sh --routines` and `--doctor` output, with an actionable reason when BLOCKED. `jira_eod`'s live-posting mode is now explicitly flagged: no Jira access mechanism has a real connectivity check today, so its write step is not independently verified as reachable before it runs — documented as a known limitation rather than papered over with tool-grant scoping Claude Code cannot actually express for an arbitrary user-configured Jira MCP server. A new structural regression test confirms every one of the six shipped routines' real invocation always includes `--permission-mode dontAsk --permission-prompts none` and never a blanket permission-bypass flag — a scheduled routine cannot depend on interactive approval being available.
- A path-traversal/"zip-slip" archive-extraction escape was found and fixed during this cycle's own independent review of the update lifecycle: a symlink archive member could make `groundwork update` write a file outside its extraction directory (and, more seriously, substitute an attacker-controlled `setup.sh` for the real one) if the release source were ever compromised. Fixed by rejecting any non-regular-file archive member outright before extraction; re-verified against the exact reproduction by a second, adversarial confirmation review.
- `groundwork update`/`rollback`'s GitHub API/tarball requests now fall back to `certifi`'s CA bundle on an actual certificate-verification failure (never preferred up front, so a legitimate system/enterprise/proxy CA keeps being used whenever it already works) — fixes a real `SSL: CERTIFICATE_VERIFY_FAILED` failure confirmed on python.org's macOS Python 3.14, whose default trust store is empty until its own one-time "Install Certificates.command" is run.
- Tests: `tests/test_groundwork_routines.py` extended (+3 test functions, later strengthened after independent review: readiness classification across every `(enabled, access, available, connected, mutates, capability_blocked_reason)` combination that occurs across the 6 routines — including the borrowed-GitHub-dependency case — the fail-closed structural regression using a real subprocess + an argv-capturing `claude` stub, and end-to-end `list`/`doctor` output wiring with explicit per-routine BLOCKED assertions, not just "BLOCKED" appearing anywhere in the text; later `test_doctor_name_filter` for the single-routine `doctor` filter); `tests/test_hooks.py`'s `test_settings_merge()` extended with fresh/existing-preference/upgrade/uninstall coverage for `outputStyle`, then further extended after the second review with the exact pre-existing-Concise collision (install → uninstall unchanged), the ownership-sidecar's own lifecycle (written only when Groundwork actually sets the value, cleaned up on removal, forgotten when stale), and a real-file-I/O runtime reproduction of both the bug scenario and the legitimate-cleanup scenario outside pytest; `tests/test_playbooks.py` extended with content checks for the new quiet-execution principle and its carve-outs; `tests/test_groundwork_cli.py`/`tests/test_groundwork_integrations.py`/`tests/test_groundwork_update.py` new/extended for each CLI phase's dispatch fidelity.
- The real v2.2.0 → v2.3.0 upgrade path was validated end to end once both releases existed: a genuine v2.2.0 install → `groundwork update --version 2.2.0` (real downgrade) → `groundwork update` (real upgrade to the real, published v2.3.0) → `groundwork rollback`, all succeeding with configuration preserved throughout.

## 2.2.0 — 2026-09-30

- **statusLine** (`scripts/groundwork_statusline.py`, new): a Claude Code `statusLine` command rendering Groundwork-specific state, with an explicit, enforced data-source contract — every field is LIVE (Claude Code's own stdin JSON, or one short-timeout `git` call), LAST-COMPLETED-TURN (telemetry, filtered to the current session's own `session_id` — never another session's most recent record), CACHED (capability profile, Groundwork version, Integration Catalog readiness — read from a cache file, never a live probe), or UNAVAILABLE and simply never shown (review/MUST-FIX state, role/persona, evidence-label counts — none has a durable source anywhere in Groundwork today). The statusLine process itself never runs `claude mcp list`, `gh auth status`, or any other integration/network probe; measured end-to-end execution (real subprocess-timed runs of the installed script) averaged in the ~45–58ms range across this session's own validation — a measurement from this environment, not a universal guarantee.
- `groundwork_integrations.py refresh` (new subcommand): persists the same live observations `list` already computes to `~/.claude/groundwork/integrations/cache.json`, one entry per integration with its own `checked_at`. Refreshed only at existing lifecycle points — `install.sh`, `setup.sh` after capability configuration, and `setup.sh --doctor`'s existing Integrations section (now `refresh` instead of `list`, identical visible output) — deliberately **no** cron/launchd/daemon for this first implementation.
- Personalization lives in a new standalone file, `~/.claude/groundwork/statusline-config.json` (compact/detailed, per-section show/hide, plain-text-vs-Unicode-symbol) — kept out of `config.json` because `groundwork_config.py init --force` (run on every `--configure`) unconditionally rewrites that file from a fixed template and would silently discard personalization stored there.
- `scripts/merge_settings.py` / `unmerge_settings.py`: additive `statusLine` registration (set only if the key is absent — an existing user `statusLine` is never touched) and its symmetric removal.
- Investigated Integration Usage Telemetry (per-invocation domain/mechanism/capability/read-write/success-failure/timestamp) for a possible future dashboard and found it **not reliably supported** by current telemetry: no `PostToolUse` hook exists anywhere in Groundwork, so success/failure is never captured; read/write classification doesn't exist; domain attribution works only for MCP-named tools and collapses for Bash-invoked CLIs. No counters, fake zeros, or inferred metrics were added — this is recorded as a finding, not implemented; a future change needs its own `PostToolUse`-capture investigation first.
- Tests: `tests/test_groundwork_statusline.py` (new, 57 checks) — rendering (compact/detailed/plain-text/integrations-hidden), missing/stale/malformed cache and config and telemetry all failing safe, deterministic proof that two concurrent `session_id`s never leak last-turn state into each other, live git branch/dirty plus a timed-out-git-call test, confirmation that review/role/evidence-count fields never appear in output even when planted in the source data, and measured execution time.
- OpenSpec: `openspec/changes/add-statusline/` (tracked separately from the Integration Catalog and from any future usage-telemetry dashboard change).

Also in this cycle (Integration Catalog, PR #23–#25, archived as `openspec/changes/archive/2026-09-30-add-integration-catalog/`):

- **Integration Catalog** (`scripts/groundwork_integrations.py`): a structured, code-defined catalog of the external-system integrations documented in `docs/INTEGRATIONS.md` (GitHub, Jira, Confluence, AWS, GCP, Kubernetes, Terraform, Spacelift, and five observability tools), each with its capability ids, approved access mechanism(s) (`mcp`/`cli`/`api`), and three **independent** truthful readiness observations — `available` (mechanism present), `configured` (non-secret Groundwork config references it), `connected` (a real reachability/auth check actually ran and succeeded; today only the GitHub `gh` CLI mechanism has one, and requires the command's own explicit success confirmation, not exit code alone — a real environment was observed where `gh auth status` exits 0 on a failed login) — plus a separate task/session observation `used` (read from existing telemetry, never new tracking). A single display-only summary label (`CONNECTED` > `CONFIGURED` > `AVAILABLE` > `NOT CONFIGURED`) is derived for `list`/`show`'s concise output; it is never itself the stored truth, and any combination of the three booleans is preserved rather than forced into a lifecycle.
- `groundwork_integrations.py list` / `show NAME` — read-only CLI, installed alongside the other three scripts; folded into `./setup.sh --doctor` (rendered whether or not `config.json` exists yet).
- Evaluated and **rejected** `anaisbetts/mcp-installer` as an MCP installation backend (Claude-Desktop-only, no Claude Code integration, no uninstall/update, plaintext secrets on disk, unsandboxed arbitrary code execution via `npx`/`uvx`/`npm install`) — Groundwork continues to install nothing and store no credentials for any integration.
- Documented explicitly (`docs/ARCHITECTURE.md`): Groundwork builds no custom MCP tool-loading/activation engine — Claude Code's native Tool Search already provides context-efficient, lazy MCP tool-schema loading; the catalog gives capability/access-mechanism *guidance* only and never claims to enforce per-task MCP activation.
- `docs/INTEGRATIONS.md` extended with capability ids per domain and the new command; a deterministic test keeps the two from silently drifting apart, without any runtime Markdown parser in production code.
- Tests: `tests/test_groundwork_integrations.py` (135 checks) — catalog structural validity, all required available/configured/connected combinations, presence-never-implies-connected, a real successful/failed/timed-out check (including the real `gh auth status` exit-0-on-failure case above), malformed/missing config failing safe, the `used` observation's true/false/unknown cases, CLI output, no secret-shaped values ever emitted, and the doc-consistency check.

## 2.1.0 — 2026-09-28

Context engineering, capability resolution, Routines, and a setup-time capability configurator. Tracked in `openspec/changes/groundwork-2.1-context-routines-ux/`; see that change's `tasks.md` for exact phase-by-phase status and `docs/VALIDATION.md` for evidence. Merged to `main` via PR [#22](https://github.com/AshminPy/groundwork/pull/22) (merge commit `e3d4b4f`), after 4 rounds of independent review, Must-fix: 0. Not tagged, not published as a GitHub release.

- **Capability resolution** (`rules/engineering-workflow.md` §6a, new): judgment guidance for which tool serves a task — existing repo tooling → Claude Code native → a trusted already-installed skill → a trusted already-configured MCP/CLI → browser/Chrome → the user for a genuine decision — never overriding tier, evidence, or authorization, which stay governed by the existing rules unchanged. Browser-driven mutations now follow the same authorization rule as MCP/CLI, and require reading the result back before reporting VERIFIED.
- **Five distinct concepts** (`rules/task-routing.md` §4, new): Playbook, Routine, Role, Skill, Tool, kept structurally distinct; the old `## 4. Universal output contract` renumbered to `## 5.`.
- **Routines** (`scripts/groundwork_routines.py`, new): recurring/scheduled automation that runs without an active session, via safe unattended `claude -p` (`--permission-mode dontAsk --permission-prompts none --allowedTools <scoped>`, never `--dangerously-skip-permissions`/`--bare`). Six ship: `jira_eod` (mutating, dry-run-capable), `news`, `weekly_status`, `pr_followup`, `work_digest`, `doc_drift`. Scheduling reuses `groundwork_report.py`'s existing launchd/cron pattern; telemetry follows `groundwork_telemetry.py`'s exact 0600 owner-only, structured-fields-only, no-raw-output discipline. Off-switches: `GROUNDWORK_ROUTINES=off`, `GROUNDWORK_ROUTINES_<NAME>=off`. Full detail: `docs/ROUTINES.md`.
- **Capability configuration** (`scripts/groundwork_config.py`, new): one profile-driven, human-readable, no-secrets `config.json` (8 profiles: SRE/CloudOps, Platform Engineering, DevOps, Software Engineering, Cloud Architecture, Security Engineering, Minimal, Custom); `validate_config()` actively flags anything that looks like a stored credential.
- **`setup.sh`**: optional fourth setup question (capability/Routines selection, defaults to skip; `--capability-profile NAME` non-interactively); three new modes, `--doctor` (extends `--verify` with capability/Routine status, still read-only), `--configure` (revisit selection, no reinstall), `--routines` (list configured Routines and last-run status). `uninstall.sh` removes `config.json` and unschedules every Routine.
- **ECC pinning** (`install.sh`): ECC now installs pinned to a tested ref (`v2.2.1` via `#ref`, not floating `main`), overridable via `GROUNDWORK_ECC_REF`; `setup.sh`'s verification names the pin and whether the installed version matches it.
- **Documentation**: `docs/CONTEXT-ENGINEERING.md` (new — context-source inventory, always/selective/lazy/isolated/persisted/reconstructed), `docs/INTEGRATIONS.md` (new — MCP/CLI capability matrix per external system, documentation only, nothing installed or wired), `docs/ROUTINES.md` (new), `docs/FUTURE-SCOPE.md` extended (curated-skills evaluation, deferred routine candidates), `docs/ARCHITECTURE.md`'s capability-ownership table and `README.md` extended for all of the above.
- **Two real bugs found and fixed during live end-to-end testing** (both invisible to any test written before the live run — see `docs/VALIDATION.md`'s 2.1.0 entry for full reproduction detail): `groundwork_config.py`'s `DEFAULT_PATH` ignored `CLAUDE_CONFIG_DIR` entirely, silently writing `config.json` outside the target config directory; `setup.sh --doctor` silently dropped its own Capabilities/Routines section whenever any core check failed, because an unguarded `verify_install()` call tripped `set -e` before the rest of the function ran. Both fixed at the root and regression-tested.
- Tests: `tests/test_groundwork_config.py` (new, 112 checks), `tests/test_groundwork_routines.py` (new, 114 checks), `tests/test_setup.py` extended (capability/doctor/configure/routines coverage, updated ECC-pin messaging assertions), `tests/test_playbooks.py` extended (Routine/Role/Skill/Tool distinction check). Full suite: `python3 -m pytest tests -q` → 28 test functions, 0 failed.
- **Deliberately not built this pass** (reasoning in `openspec/changes/groundwork-2.1-context-routines-ux/design.md`): Task Observer (privacy-requirement conflict), six further routine candidates (scored, recorded as future candidates), a new terminal-UI dependency (Groundwork stays stdlib-only; the existing HTML dashboard is unchanged), a live activity view (no reliable Claude Code lifecycle-event source found), live MCP/CLI wiring (documentation only — no credentials in scope to wire or verify against).

## 2.0.0 — 2026-09-28

Enterprise SRE/CloudOps upgrade. Tracked in `openspec/changes/groundwork-2-enterprise-sre/`; see that change's `tasks.md` for exact phase-by-phase status and `docs/VALIDATION.md` for evidence. This entry is updated as phases land, not written once at the end.

**Phase 1 — Node/OpenSpec version correctness (Decision D1) + hook dedup:**
- `install.sh` now checks Node's actual version (previously presence-only); both `install.sh` and `setup.sh` correct the documented floor from ≥18 to ≥20.19.0 — OpenSpec's real `engines.node` requirement, not ECC's lower one.
- `setup.sh` distinguishes a Node still too old after an OS package manager "install" (common — distro packages lag upstream) from one still genuinely absent, with accurate guidance either way; `--verify` now reports the actually-installed ECC plugin version (`claude plugin list`), not only the version last checked against.
- `dirty_change_names()` (previously duplicated in two hooks) and the `TEST_CMD` regex (previously duplicated in a third) consolidated into new `hooks/groundwork_shared.py`, imported defensively by each caller so a broken/partial shared module degrades one capability at a time, never crashes a hook.
- **Corrected finding**: ECC installs unpinned from its GitHub `main` branch via `claude plugin marketplace add`/`claude plugin install` — not from npm, as an earlier design draft assumed. No upstream-supported mechanism exists to install a curated ECC skill/agent subset on this path (verified directly, including that Claude Code's `skillOverrides` is never consulted for plugin-sourced skills). `docs/ARCHITECTURE.md` and the `ecc-capability-policy` OpenSpec capability corrected accordingly; see that spec's Purpose section for the full evidence trail.
- Tests: `tests/test_playbooks.py`, `tests/test_setup.py` extended (Node-floor checks at both installer layers, the still-too-old-after-install message, ECC version reporting and its drift-tolerant comparison); a test-suite PATH-isolation gap that let a real host's `node`/`apt-get`/`claude`/`openspec` leak into "should be absent" test fixtures closed (`filtered_sysbin`, both here and in `test_setup.py`).

**Phase 2 — Evidence taxonomy (extends `evidence-policy.md`):**
- `CONFLICTING EVIDENCE` and `UNKNOWN` added as first-class labels alongside VERIFIED/UNVERIFIED/ASSUMPTION/INFERENCE; the root-cause-analysis rule and the troubleshoot/research playbooks now require one of these labels rather than a softened guess when the evidence chain does not support a conclusion.

**Phase 3 — Capability ownership documentation:**
- `design.md` §J's capability-ownership matrix folded into a new `docs/ARCHITECTURE.md` "Capability ownership (2.0)" section — a pointer table, not a duplicate (full detail stays in `design.md` §J to avoid drift), cross-referenced against `architecture-quality.md` §4's existing "no abstraction without a concrete reason" rule as the anti-fragmentation principle. Documentation-only; no rule mechanism or code changed.

**Phase 4 — Review-evidence strengthening (Decision D3):**
- `hooks/require_material_review.py` rewritten: the gate previously only detected that *some* reviewer-shaped tool call happened after a MUST-FIX finding; an edit and a re-run of validation counted as resolution with no check that a fresh review actually confirmed it. Now parses a structured `REVIEW RESULT` block (documented in `output-contract.md`) and evaluates the *most recent* review's own verdict — MUST FIX → fix → revalidate → fresh independent re-review is enforced, not just any tool call. Falls back to the old presence-only check when a reviewer omits the block (never stricter without the reviewer's cooperation).
- 9 new test cases, including the key strengthening case: edit + test alone, with no fresh review, still blocks.
- A second independent review of the combined Phase 1/2/4 diff found and fixed 5 further issues: two real hook fail-open gaps (a crash on non-dict JSON hook input; a later malformed transcript line silently discarding an already-parsed, unresolved MUST-FIX finding and defaulting to allow — both now covered by regression tests confirmed to fail pre-fix and pass post-fix), an OpenSpec spec/implementation drift (the review-evidence-strengthening spec still described the first-pass contract, not the further-strengthened one actually shipped), an evidence citation pointing at a record that didn't yet exist (the figure itself was real, now recorded), and stale ECC catalog figures left in two files the ECC-install-source correction didn't touch. See `docs/VALIDATION.md` for the full evidence.
- A third independent review found the identical non-dict-JSON crash-bug class in `hooks/block_protected_push.py` (checked specifically because the same bug had just been fixed elsewhere) — fixed with the same `isinstance(data, dict)` guard.

**Phase 5 — Investigation continuity (Decision D2, Option B):**
- `hooks/groundwork_session_snapshot.py` extended with `investigation_path()`/`investigation_facts()`: a small, capped, per-repository investigation-state file at a deterministic path (`~/.claude/groundwork/investigations/<slug>-<sha256[:10]>.md`), surfaced at every SessionStart. `engineering-workflow.md` §7 documents the exact field list the owner specified (objective, proven facts, evidence references, decisions, rejected hypotheses with reason, active hypotheses, files changed, validation results, blockers, uncertainty, remaining tasks, next action) — chain-of-thought is never persisted. No new install-managed file; the directory is created lazily by the model's own write, exactly like `telemetry/`/`reports/`, and is preserved on uninstall.
- Critical acceptance test, live-validated: a rejected hypothesis stays rejected after session recovery, and the saved "active" hypothesis is independently re-verified against current repository code before being reported confirmed — current evidence outranks saved state.
- Two independent review rounds found and fixed 2 MUST FIX defects (truncation could silently drop the "Rejected hypotheses" section; a busy repository's git/OpenSpec activity could crowd the whole investigation section out of the snapshot's character cap) plus 5 of 6 NICE TO HAVE, including a `\r` off-by-one in the control-character-stripping regex. One narrow fenced-code-block false-match side channel is documented as a known limitation, not fixed. See `docs/VALIDATION.md`.

**Phase 6 — Deterministic safety expansion (Decision D5) — Tier-2 guards explicitly deferred:**
- The three Tier-2 candidates designed this pass (Terraform-prod-guard, kubectl-prod-guard, IAM-mutation-guard) were explicitly declined by the owner at implementation authorization: production-vs-nonprod detection by heuristic naming risks false confidence. None implemented. This deferral does not block the 2.0 release — Tier 0 (read-only discovery) and Tier 1 (nonprod mutation, task-authorized) needed no new hook and ship unaffected, backed by the existing push guard, the existing risk/autonomy rule, and native Claude Code permissions. Full tiered design preserved as a future option in `design.md` §M/D5 and `docs/FUTURE-SCOPE.md` §10.

**Phase 7 — ECC capability policy (Decision D4) — corrected scope:**
- The original design assumed install-time ECC skill/agent selection was possible. Investigated directly: `claude plugin install` (what `install.sh` actually runs) has no such flag — `--profile`/`--with capability:*` exist only on ECC's separate standalone installer, which must never be combined with the plugin path Groundwork uses. `skillOverrides` confirmed, by source-level inspection of the installed Claude Code CLI, to never apply to plugin-sourced skills. Ships ECC's full, unpinned install unchanged in kind from 1.5.1, governed only by the existing `hook_profile` config and the existing whole-plugin `claude plugin disable ecc@ecc` opt-out — the limitation (no curation mechanism exists on this path) is documented plainly rather than a nonexistent mechanism being built. Context cost measured live: `claude plugin details ecc@ecc` reports ~43,577 tokens always-on.

**Phase 8 — Repository understanding (new capability):**
- `playbooks/implement.md`, `deploy.md`, `design.md` each extended with the same 8-item domain-scoped discovery checklist (module/pipeline structure, naming/variable/label conventions, environment/workspace organization, IAM/networking patterns, state/backend patterns, CI/CD and delivery conventions, testing and validation conventions, closest analogous implementation) under their existing "inspect before writing" step, referencing `architecture-quality.md` §5 rather than restating it. No new rule file. Live-validated: a fixture repo's non-generic Terraform convention correctly reproduced for an analogous resource; a fixture repo's hardcoded-secret pattern correctly flagged and deviated from, with the reason stated, without being told the words "convention" or "unsafe."

**Phase 9 — Builder execution roles (new capability):**
- Four role personas (Infrastructure/Platform/Delivery/Application Engineer) added to `engineering-workflow.md` §6 as dynamic `Agent`-call personas selected per task — explicitly never permanent `.claude/agents/*.md` files; an MCP/tool-access policy subsection folded into the same section. `deploy.md` gained a closed-loop line: a failed runtime validation routes to `troubleshoot.md`'s RCA, fixes, and re-validates before any completion claim. Live-validated: a repository-aware Terraform/GKE build; a destructive production-database request correctly stopped before any mutation, with "edit the file" and "apply to production" separated as two distinct authorization decisions; a cross-domain app+infra build correctly staying in the main session with a stated reason rather than reflexively spawning subagents.

**Phase 10 — Output-style and presentation architecture (new capability):**
- `rules/output-contract.md` gained one invariant: a native Claude Code output style may change tone, format, or audience framing, never the evidence, validation, or completion-status rules this file owns. `playbooks/document.md` gained a presentation branch: Markdown/Mermaid is the default; an installed `document-skills` plugin is used for `.pptx`/`.docx` only when the user wants a bundled file and the plugin is actually present — if not, Groundwork says so and produces Markdown instead of assuming the plugin or silently degrading quality. No rendering engine was built. Live-tested: selecting a non-Default output style does not affect `~/.claude/rules/**/*.md` loading; the same underlying facts rendered under two different output styles produced the same factual content, only tone/detail differing.

**Phase 11 — Teach/learn capability (new capability):**
- `playbooks/explain.md` gained a teach-from-verified-work branch: teaching draws only on evidence this session (or a recoverable investigation-continuity file) established, never invents or embellishes; when the evidence trail is unavailable, states plainly what is reconstructed from artifacts versus recalled with confidence. No new storage — reuses session evidence, git history, and investigation-continuity's existing state.

**Phase 12 — End-to-end acceptance scenarios:**
- All 15 named scenarios from `design.md` §L.2 run as live model-behavior evidence, not simulated: 13 VERIFIED, 2 honestly marked RUNTIME VALIDATION REQUIRED (an actually-applied nonprod deployment; a genuinely parallel Agent Team run) because this environment cannot safely provide the infrastructure either needs. Deduplication check: across all 13 phases, exactly one new production code file exists (`hooks/groundwork_shared.py`), and it is itself a deduplication of two pre-existing duplicated helpers.

**Phase 13 — Cross-phase regression gate + clean-install/upgrade/rollback/uninstall:**
- Full test suite green in one run: `pytest -q` 16 passed; 485 standalone checks across 5 files, 0 failed. `openspec validate groundwork-2-enterprise-sre --strict` passes.
- Clean install, upgrade from a real 1.5.1 baseline (a `git worktree` at the true pre-2.0 commit), rollback, and uninstall each tested live in an isolated throwaway `$HOME` — never this session's own active Claude configuration. Found and fixed a real bug during upgrade testing: `VERSION` stayed `1.5.1` after a genuine 2.0.0 upgrade because `install.sh` derives it from `CHANGELOG.md`'s first real numeric heading, and this file's newest heading read "Unreleased" — fixed by giving this release its actual `## 2.0.0` heading.

**Release status**: merged to `main` via PR #20 on 2026-09-28, after owner review and a fresh-context independent review of every MATERIAL-tier phase. Full detail, exact test/task/acceptance-criteria status, and install/verify commands: `docs/RELEASE-REPORT-2.0.md`.

## 1.5.1 — 2026-09-21

- `setup.sh` detects the OS and offers to install the missing prerequisites other than Claude Code — git, Node 18+ with npm, Python 3.10+ — with the official packages: Homebrew on macOS, apt / dnf / apk on Linux. Opt-in (`y` at the prompt or `--install-prereqs`; `--no-install-prereqs` never installs; `--non-interactive` never installs without the flag). Claude Code must already be installed (official link printed otherwise); Homebrew itself is never installed (official command printed); an existing Node older than 18 is left to the user's version manager. Ten new tests with stub package managers.

## 1.5.0 — 2026-09-21

One-click onboarding. `install.sh`, `uninstall.sh`, hooks, rules, playbooks, telemetry and reporting unchanged.

- **`setup.sh`** (new, thin wrapper): prerequisites (claude, node, npm, git, python3 ≥ 3.10) → complete backup of the Claude config dir to `~/.claude-backups/groundwork-YYYYMMDD-HHMMSS/` (owner-only, never overwritten, `BACKUP-INFO.txt` marker) → profile / Agent Teams / dashboard-schedule questions (or `--non-interactive --profile … --agent-teams|--no-agent-teams --schedule …`) → `install.sh` → `merge_settings.py --profile` → `groundwork_report.py schedule` → first dashboard → read-only verification (+ `tests/test_hooks.py` and `tests/test_telemetry.py` unless `GROUNDWORK_SETUP_SKIP_TESTS=1`) → summary. Modes: `--verify` (read-only PASS / FAIL / NOT CONFIGURED), `--rollback [DIR]` (moves the current config dir to `<dir>-groundwork-disabled-<ts>` first, restores only an unambiguous latest setup.sh backup from the same source dir, removes the launchd job, verifies readability), `--uninstall` (delegates). Failure after the backup prints the backup path and the rollback command.
- `scripts/merge_settings.py --profile NAME` sets `env.GROUNDWORK_PROFILE` additively; `unmerge_settings.py` removes it.
- README Quick start is now `git clone … && ./setup.sh`; `install.sh` documented under manual/advanced.
- Tests: `tests/test_setup.py` (45 checks).

## 1.4.1 — 2026-09-21

- `schedule` on a non-macOS host records the config and says to run `generate --snapshot` manually or from cron instead of pretending a launchd job exists; installer message matches.

## 1.4.0 — 2026-09-21

Local health dashboard from telemetry — no server, no LLM, no network.

- `scripts/groundwork_report.py` → `~/.claude/groundwork/bin/`: `generate` (dashboard.html, `--snapshot` for dated HTML + Markdown), `schedule disabled|daily|weekly|monthly|yearly` (macOS launchd, one job, replaced in place), `status`.
- Dashboard: summary cards with numerator/denominator, trends vs the previous equivalent period (only with ≥5 known outcomes in both), weekly health trend, playbook usage, gap by playbook, execution mode, validation state, tool/MCP usage, harness versions, deterministic gaps list; client-side filters (period, profile, playbook, version, environment) over aggregated buckets; inline SVG, self-contained, owner-only files.
- Honest metrics: unknown outcomes excluded from denominators; rework rate and verified accuracy shown as N/A (no ground truth collected).
- Config `report.json`: schedule (default weekly) and health window (default 30 days) are separate.
- Installer applies the configured schedule; uninstall removes the job and script, keeps telemetry and reports.
- Tests: `tests/test_report.py` (64 checks incl. Python↔JS parity under node).

## 1.3.3 — 2026-09-21

Two consistency fixes; schema 2, observed/declared split, profile, outcome parsing, privacy and fail-open unchanged.

- **No completion checklist in normal responses**: engineering-workflow §3, output-contract, implement/deploy playbook lines and the private behaviour rules now say the six completion facts are reported in prose under Validation / Technical details; the aligned STATUS layout only on an explicit request for a release/deployment checklist.
- **Harness metadata consistency**: Execution, agent count and roles must agree and come from the Agent calls actually made; the hook reconciles the declared values against observed Agent calls (authoritative), keeping declared roles only when their number matches. Regression tests added.

## 1.3.2 — 2026-09-21

Telemetry refinement (no change to routing, playbooks, evidence rules, hooks other than telemetry, privacy or fail-open behaviour).

- **Profile is observed, not declared**: taken from `GROUNDWORK_PROFILE` (user's `settings.json` `env`), never from the model's block.
- **Outcome from status language**: the Status / Result sentence (contract + playbook vocabularies), `Overall:` when present, bold verdict openers, and the result heading of non-status playbooks; precedence failed > blocked > partial > complete; negations ("not verified") count as partial; nothing recognisable stays `unknown`.
- **Record schema 2**: `observed` (hook-determined facts) vs `declared` (model-stated fields) — the distinction future reports must keep.
- **Deterministic capture**: a turn that ran any tool is recorded even when the model omitted the block (`declared.block_present: false`, declared fields `unknown`); conversational replies still produce nothing.
- **One status per response**: engineering-workflow §3 becomes "Completion facts" reported inside Validation / Technical details; the aligned STATUS block only on request. Metadata block reduced to four lines (`Groundwork <version> · <PLAYBOOK>`, execution, evidence, validation).

## 1.3.1 — 2026-09-21

Presentation only: the `Harness metadata` block is rendered as a fenced code block with aligned
`Key: value` lines (same shape as the STATUS block), not bullets. The telemetry parser accepts the
code-block layout (bullets/bold still tolerated).

## 1.3.0 — 2026-09-21

Usage metadata and telemetry. Routing, playbooks, evidence, validation and safety unchanged.

- **`Harness metadata` block** (output-contract.md): substantive task responses end with harness,
  profile, playbook, execution mode, agents, evidence types, validation state — only known
  values, never invented; omitted for trivial replies.
- **New Stop hook `hooks/groundwork_telemetry.py`** — one append-only JSONL record per task at
  `~/.claude/groundwork/telemetry/events.jsonl`: ids, version, profile, playbook, execution mode,
  agent count/roles, tools, MCP servers, evidence types, clarification flag, environment,
  outcome, validation, tests run, implementation/deployment flags, files-changed count, cwd hash.
  No prompts, commands, paths, secrets or reasoning: free text from the block is kept only as short
  labels, records are owner-only (0600), the transcript is read from its tail. Fail-open;
  `GROUNDWORK_TELEMETRY=off`.
- Session snapshot gains one `harness: Groundwork <version>; profile: <GROUNDWORK_PROFILE>` line;
  installer writes `~/.claude/groundwork/VERSION`; uninstall keeps telemetry records.
- Tests: `test_telemetry.py` (new), installer/merge checks updated for the fourth hook.

## 1.2.4 — 2026-09-21

Presentation only: the 1.2.3 symbol vocabulary is replaced by a clean checklist style in
`rules/output-contract.md` — plain Markdown headings; `[x]` verified/completed, `[ ]` pending
or not yet verified (never failure), `[!]` important risk or issue, `[-]` not applicable;
used lightly, never on every sentence; no emojis or decorative symbols; layer headings back to
`Technical details` / `Evidence & references`. Tests pin the checklist rules and assert no
legacy symbols remain. Routing, playbooks, evidence and safety rules unchanged.

## 1.2.3 — 2026-09-21

Presentation only: Groundwork's visual status language, defined once in
`rules/output-contract.md` and inherited by every playbook — `◆ VERIFIED`, `◐ PARTIAL`,
`◇ UNVERIFIED`, `▲ RISK`, `■ BLOCKED`, `→ NEXT`, `↳ EVIDENCE`, `⌁ TECHNICAL`; symbol always
with its text label; semantic, never decorative; used for the overall result, validation
states, risks, blockers, uncertainty and next action only; `⌁ Technical details` and
`↳ Evidence & references` become the layer headings. Tests pin the vocabulary and rules.

## 1.2.2 — 2026-09-21

Wording only, in `rules/output-contract.md` Layer 1: the main response is written in user
language and answers only what happened / did it work / what matters / what is still risky
or unverified / what next. File names, paths, rule and test names, commits, PR numbers,
checksums, harness internals, implementation history, reviewer and tool names, backup paths
and low-level validation mechanics move to Technical details or Evidence & references — kept
exact there, never dropped. One new test check pins the rule.

## 1.2.1 — 2026-09-21

Presentation only. No routing, rule, hook, settings or safety change.

- **New rule `rules/output-contract.md`** (25 lines) — the global three-layer answer shape every
  playbook inherits: plain-language main response (result first, what matters, change/fix/
  recommendation, honest validation, one next action when needed) → `Technical details`
  (errors, log paths, copyable commands, key files, tests, PR/commit/version, technical risk)
  → `Evidence & references` (strongest sources in evidence-priority order). Omit-empty-sections,
  translate-evidence-to-meaning, never-imply-verification, and no routing debug lines unless asked.
- `rules/task-routing.md` §4 now points at the contract; each playbook's Output Format lists only
  its category's main headings plus an inheritance line — the global rules are not duplicated.
- Tests: `test_playbooks.py` 76 → 98 checks (contract presence/size/key rules, router pointer,
  playbooks inherit rather than restate, contract installed).

## 1.2.0 — 2026-09-21

Additive task-routing layer. No existing rule, hook, settings key or safety control changed
(verified by SHA-256 comparison of every pre-existing critical file before and after).

- **New rule `rules/task-routing.md`** — one primary category per request (RESEARCH, EXPLAIN,
  DESIGN, PLAN, IMPLEMENT, TROUBLESHOOT, VALIDATE, AUDIT, DEPLOY, DOCUMENT), read only that
  playbook, the material-ambiguity clarification rule, and the universal output contract
  (report only material information; conciseness never hides risk, uncertainty or evidence).
  States that an existing Groundwork rule wins over a playbook on conflict.
- **New `playbooks/`** — ten concise playbooks, each with Goal / Workflow / Evidence / Ask
  Before Acting When / Completion Criteria / Output Format. Installed to
  `~/.claude/groundwork/playbooks/`, outside `rules/`, so they load on demand only.
  IMPLEMENT and DEPLOY outputs embed the existing completion block.
- **Installer** — `install.sh` copies the playbooks; `uninstall.sh` removes them.
- **Tests** — `tests/test_playbooks.py` (artefacts, sections, size caps, install/uninstall on a
  temp `CLAUDE_CONFIG_DIR`); `scripts/check_routing.py` + `tests/routing_scenarios.json` for a
  live twelve-scenario routing and ambiguity check (skips when the CLI is logged out).

## 1.1.0 — 2026-09-20

Evolves the 1.0.0 governance layer into an engineering harness that guides architecture
quality, chooses its own execution model, validates against the real runtime, and
reconstructs an existing project from the repository in a fresh session. Verified
against Claude Code 2.1.258 and the official docs on 2026-09-20; ECC 2.2.1 and OpenSpec
1.12.0 unchanged. Nothing SRE-Agent-specific; no new agents, skills, daemons or stores.

- **New `rules/architecture-quality.md`** — governing principle ("smallest design that
  satisfies today's requirement while preserving low-cost paths for foreseeable change"),
  the quality dimensions as *decision criteria*, the pre-MATERIAL questions, the
  variation-point rule (configuration/interface boundary for environments, providers,
  clusters, models, regions, tenants), and "no abstraction without a concrete reason".
- **`rules/engineering-workflow.md`** — UNDERSTAND step producing a DONE / PARTIAL /
  MISSING / BLOCKED / UNVERIFIED state table for existing projects; §6 execution model
  (main session vs subagents vs native Agent Teams, with size/justification rules and the
  "teams disabled or `-p` → subagents" fallback); §7 continuation procedure for
  "continue this project"; `Reviewed:` row in the completion block; never default to
  `--dangerously-skip-permissions`.
- **`rules/evidence-policy.md`** — §5 validation ladder derived from project evidence
  (static → unit → integration → build → infra → controlled runtime → real environment),
  "mocks never prove runtime", the six-field DECISION record for MATERIAL decisions only,
  `Independent review` row in the completion-evidence table.
- **`hooks/require_material_review.py`** — also recognises reviewer-shaped `Agent`/`Task`
  calls by `name`, so Agent Team reviewer teammates and named reviewer subagents (current
  Claude Code spawns both through the `Agent` tool) satisfy the gate. The free-text
  `description` is deliberately not matched (independent review showed it could be
  satisfied by an unrelated "Review existing tests" exploration). Documents the platform's
  8-consecutive-block cap. Behaviour otherwise unchanged.
- **New `hooks/groundwork_session_snapshot.py`** (SessionStart) — deterministic project
  snapshot from repository state only: branch, HEAD, ahead/behind, dirty/untracked counts,
  recent commits, active OpenSpec changes with task progress (flagging complete +
  uncommitted changes where the review gate applies), project signal files, and
  verification commands discovered in Makefile / package.json / pyproject / tox / nox /
  Go / Rust / Terraform / CI files. ≤ 2,500 chars, 3 s git timeouts, no network,
  fail-open, `GROUNDWORK_SNAPSHOT=off` to disable.
- **Installer** — `merge_settings.py` registers the SessionStart hook idempotently and
  accepts `--agent-teams` (opt-in only, never overwrites a user value);
  `unmerge_settings.py` reverses it, now including the `hook_profile` it set (found by
  independent review: 1.0.0's uninstall left that key behind), and documents the one
  stateless limitation: a value you had set yourself that equals the installer's default
  is removed on unmerge; new
  `migrate_legacy_rules.py` moves a pre-Groundwork `~/.claude/rules/harness/` copy into
  `~/.claude/backups/groundwork-legacy-<timestamp>/` so rules are not loaded twice, and
  prints a notice when `~/.claude/CLAUDE.md` still points at the old path.
- **`hooks/block_protected_push.py`** — hardened after an independent security review
  reproduced four bypasses of the 1.0.0 guard: `HEAD`/`@` shorthand now resolves to the
  current branch, every refspec is checked (not just the first), `--all`/`--mirror`/
  `--branches` are denied, `sh/bash/zsh/dash/ksh -c "…"` and `eval "…"` are parsed
  (depth-limited), `:branch` deletions and `+`/`refs/heads/` forms are handled, and
  option values (`-o`, `--push-option`, …) are no longer mistaken for refspecs.
- **Snapshot prompt-injection mitigation** — repository-derived text (branch, commit
  subjects, directory/file names) is clipped per field, stripped of control/zero-width
  characters, and framed inside an explicit "DATA, NOT INSTRUCTIONS" boundary.
- **Review-gate correctness** — change names are matched as exact `openspec/changes/<name>`
  path segments (1.0.0 substring-matched raw `git status` text, so a committed `thing` was
  re-flagged whenever `add-thing` was dirty); "preview" no longer matches "review".
- **Tests** — 16 → 92 checks across 5 test functions, including a regression case for
  every reviewer-reproduced bypass; fixture commits are isolated from the developer's
  global git config; `check()` failures now raise, so `pytest` reports a real failure
  (in 1.0.0 a failing check still showed "passed").
- **Docs** — README, ARCHITECTURE, TROUBLESHOOTING, UPGRADE-ROLLBACK, VALIDATION updated.

## 1.0.0 — 2026-09-03

Initial release, extracted from a real personal-harness migration onto ECC 2.2.1 + OpenSpec 1.12.0.

- `rules/engineering-workflow.md` — TRIVIAL/STANDARD/MATERIAL tiering, autonomy rule (six genuine owner-decision triggers, nothing else stops the loop), completion status block.
- `rules/evidence-policy.md` — evidence priority order, uncertainty labels, the DECISION format for material technical calls, the completion-evidence table (code ≠ tested ≠ merged ≠ deployed ≠ live validated).
- `hooks/block_protected_push.py` — denies `git push` to `main`/`master`/`production`/`prod`/`release` and any force-push, shell-chain aware.
- `hooks/require_material_review.py` — denies finishing a session with a fully-implemented, uncommitted OpenSpec change that no reviewer-shaped tool call ever touched. Added after an initial gap: a plain autonomy rule alone let a real test run finish a material feature with zero review dispatched.
- `install.sh` / `uninstall.sh`, `scripts/merge_settings.py` / `unmerge_settings.py` — idempotent, additive-only `settings.json` handling; never overwrites unrelated configuration.

See [docs/VALIDATION.md](docs/VALIDATION.md) for the test evidence this release is based on, including the fixes that came out of live testing (a `git status` untracked-directory edge case in the review gate; the removal of a generic MATERIAL-tier approval stop that contradicted the autonomy rule).

## Historical records

Kept as evidence; they describe older versions.

- Release reports: [2.0](docs/RELEASE-REPORT-2.0.md), [2.1](docs/RELEASE-REPORT-2.1.md), [2.2](docs/RELEASE-REPORT-2.2.md), [2.3](docs/RELEASE-REPORT-2.3.md), [2.4](docs/RELEASE-REPORT-2.4.md), [2.5](docs/RELEASE-REPORT-2.5.md), [2.6](docs/RELEASE-REPORT-2.6.md)
- 3.0 exit reports: [M0](docs/GW3-M0-EXIT-REPORT.md), [M1](docs/GW3-M1-EXIT-REPORT.md), [M2](docs/GW3-M2-EXIT-REPORT.md), [M3](docs/GW3-M3-EXIT-REPORT.md), [M4A](docs/GW3-M4A-EXIT-REPORT.md)
- [3.0 blueprint](docs/GW-3.0.md)
- [Validation log](docs/VALIDATION.md)
- [Future scope](docs/FUTURE-SCOPE.md)
- [Context engineering](docs/CONTEXT-ENGINEERING.md)
- [macOS smoke test](docs/MACOS-SMOKE-TEST.md)
