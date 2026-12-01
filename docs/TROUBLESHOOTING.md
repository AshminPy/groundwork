# Troubleshooting

**`./setup.sh` says prerequisites are missing.**
It lists each one with the exact official command for your OS and installs them after you answer `y` (Homebrew on macOS; apt, dnf or apk on Linux with `sudo`). Two things it will not do: install Claude Code (install it from https://code.claude.com/docs/en/setup and sign in once with `claude`), and install Homebrew (run the printed one-liner yourself, it needs your password). A Node.js that exists but is older than 20.19.0 is left to your version manager — upgrade with nvm/asdf/volta or from nodejs.org. In `--non-interactive` mode nothing is installed unless you pass `--install-prereqs`, and Linux needs passwordless `sudo` for that. After installing, open a new terminal if the tools are still not found.

**`./setup.sh --verify` shows FAIL or NOT CONFIGURED.**
Each row names the missing piece and its path. `NOT CONFIGURED` for the dashboard or schedule just means nothing has been generated or scheduled yet (`python3 ~/.claude/groundwork/bin/groundwork_report.py generate`, `… schedule weekly`). A FAIL on rules, playbooks, hooks or the generator means files were removed or the install is partial: run `./setup.sh` (or `./install.sh`) again — both are idempotent. `--verify` never changes anything.

**`./setup.sh --rollback` refuses to run.**
It refuses on purpose when: there is no backup under `~/.claude-backups/`, the newest one has no `BACKUP-INFO.txt` (not made by setup.sh), two backups share the same timestamp (pass the one you mean: `./setup.sh --rollback <dir>`), or the backup was taken from a different config directory. Nothing is moved until those checks pass; when they do, the current `~/.claude` is moved aside, never deleted.

**The dashboard is empty, says "insufficient data", or the schedule does not run.**
The dashboard only counts tool-using tasks; a fresh install has none. `N/A` and "insufficient data" are deliberate — no metric is ever shown as 0% without data, and trends need at least five known outcomes in both the current and the previous period. Regenerate any time with `python3 ~/.claude/groundwork/bin/groundwork_report.py generate --snapshot`; check the schedule with `… status` and `launchctl print gui/$(id -u)/com.groundwork.report`. The launchd job exists only on macOS; on Linux run the generate command from cron. The generator never runs inside a hook, so a reporting failure cannot affect Claude Code.

**Telemetry records show `profile: unknown`.**
`GROUNDWORK_PROFILE` is not set in your `settings.json` `env`. `./setup.sh` sets it from the profile question; by hand: `python3 scripts/merge_settings.py --profile work ~/.claude/settings.json`. Profile is observed from that variable, never taken from the model's text.


**A Node-based CLI (`openspec`, `npx ...`) prints its output and then never returns control — Claude Code eventually reports it "moved to the background."**
Node 22.x on macOS can block at process exit while loading CA certificates from the system keychain (`SecTrustSettingsCopyTrustSettings`). `install.sh` sets `NODE_USE_SYSTEM_CA=0` in `settings.json`'s `env` block to work around this — it's harmless on Linux/Windows and only affects processes Claude Code itself launches. If you still see this outside Claude Code (e.g. running `openspec` directly in your own shell), add `export NODE_USE_SYSTEM_CA=0` to your shell profile, or set `NODE_EXTRA_CA_CERTS=<path>` if you need a corporate CA specifically.

**GateGuard blocks the first edit of a file, or the first Bash command of a session, asking for facts.**
This is ECC's own hook, not Groundwork's — it's asking you (or the agent) to state what's being changed and why before the first touch of something new. State the requested facts and retry the identical operation; it won't ask again for that file this session. For scratch/generated trees where this is pure friction, add a glob to `GATEGUARD_EXEMPT_GLOBS` (Groundwork's installer already exempts `*.md`/`*.txt`/`*.rst`). For setup or repair sessions where you want it off entirely, run with `ECC_GATEGUARD=off`.

**`require_material_review.py` is blocking and I don't understand why.**
It only fires when: an `openspec/changes/*/tasks.md` under the current directory has every box checked, AND `git status` shows that change directory as uncommitted/untracked. If both are true, run `groundwork task fingerprint`, then dispatch a reviewer subagent on the diff: an `Agent`/`Task` call whose `subagent_type` or `name` contains "review" (an ECC reviewer, a project/user reviewer subagent, or an Agent Team reviewer teammate). An inline `Skill` review does not count, because it runs in the author's own conversation, and a free-text `description` does not count either. Ask the reviewer to end with a `REVIEW RESULT` block: `Verdict:`, `Must-fix: N` and `Reviewed: <fingerprint>` (see `output-contract.md`). The gate evaluates the *most recent* reviewer's block. It clears only when it reports `Must-fix: 0` and `Reviewed:` equals the current fingerprint. A missing block, a missing `Reviewed:`, or a fingerprint from before a later code change keeps it blocked, and the message shows both fingerprints. `Must-fix: N > 0` keeps it blocked until a fresh reviewer reports `Must-fix: 0` on the current code; an edit plus a re-run of validation are shown as diagnostics but are not enough by themselves. If you believe a MUST FIX finding is wrong, get a reviewer to say so explicitly in its own `REVIEW RESULT` block. Claude Code itself stops re-running any Stop hook after 8 consecutive blocks, so a session can never be trapped.

**The session snapshot is missing, wrong, or too noisy.**
`groundwork_session_snapshot.py` runs at every SessionStart (startup, resume, clear, compact, fork) and only reports what it can read from the repository: git facts (including other worktrees with uncommitted or unpushed work), `openspec/changes/*/tasks.md` checkbox counts, signal files, and verification commands declared in Makefile / package.json / pyproject / tox / nox / Go / Rust / Terraform / CI files. It emits nothing outside a git repo without `openspec/`, is capped at 2,500 characters, and fails open. Run it by hand to see exactly what it would inject:
```bash
echo '{"cwd":"'"$PWD"'"}' | python3 ~/.claude/hooks/groundwork_session_snapshot.py
```
Set `GROUNDWORK_SNAPSHOT=off` (shell or `settings.json` `env`) to disable it. A discovered command is a hint, not an instruction — the rules tell Claude to confirm it against the README before use.

**Claude formed an Agent Team for something small — or never forms one.**
Agent Teams are Claude Code's experimental feature and are off unless `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` is set (`./install.sh --agent-teams` sets it; the default install never does). With it on, any subagent Claude *names* launches as a teammate, so teams can form during ordinary delegation; set the variable to `0` to stop that. Teams never spawn in `-p` (non-interactive) sessions. Groundwork's rule (engineering-workflow.md §6) tells Claude when a team is justified and to fall back to subagents otherwise — that part is guidance, not a hook.

**`/opsx:*` commands aren't available in a project.**
Run `openspec init --tools claude` in that project's root once. `openspec update` refreshes the generated `.claude/commands/opsx/` and `.claude/skills/openspec-*/` files after an OpenSpec CLI upgrade.

**Hooks seem to fire twice, or rules seem to be applied twice.**
Never copy ECC's `hooks/hooks.json` content into your own `settings.json` — the plugin already registers it. Check with `claude --debug` and look for `Registered N hooks from M plugins`; Groundwork's own four hooks live only in `settings.json`, ECC's live only in its plugin manifest. For rules: if you upgraded from the pre-Groundwork harness, make sure `~/.claude/rules/harness/` no longer contains `engineering-workflow.md` / `evidence-policy.md` (the installer moves them to `~/.claude/backups/`) — Claude Code loads every `*.md` under `~/.claude/rules/` recursively.

**Session context feels heavy.**
Run `/context` to see the breakdown. ECC's agent/skill catalog is the dominant cost — `claude plugin details ecc@ecc` reports it directly ("Always-on" total; ~43.6K tokens measured 2026-09-28, see [VALIDATION.md](VALIDATION.md)) — and is paid whether or not any of it is used this session, because Groundwork's install path has no smaller-profile option for ECC's full catalog (see [ARCHITECTURE.md](ARCHITECTURE.md)). Groundwork 2.1 pins ECC to a tested ref rather than floating `main` (stops silent version drift), but pinning does not shrink the catalog itself — the token cost above is unchanged by it. Groundwork adds five rule files (~255 lines) plus at most 2.5 KB of snapshot. The only lever is disabling the whole plugin for sessions that don't need it (`claude plugin disable ecc@ecc`, `claude plugin enable ecc@ecc` to bring it back) — **confirmed** (not just asserted; verified by inspecting the installed Claude Code CLI's own source, v2.1.283) that `skillOverrides` in settings has no effect on plugin-provided skills, so it is not a usable cost lever here.

**A push was denied unexpectedly.**
`block_protected_push.py` resolves the target branch from an explicit refspec if you gave one, otherwise from the current branch. If you're on `main` locally and run a bare `git push`, it's denied for that reason even without a remote branch named in the command. Push a feature branch explicitly (`git push -u origin your-branch`) and open a PR instead.

**`groundwork workflow status` or `progress show` says there is no run or no open task, but there is one.**
The ledger lives under the config directory. If the session ran with `CLAUDE_CONFIG_DIR` set (for example a second
profile), run the command with the same value: `CLAUDE_CONFIG_DIR=<dir> groundwork workflow status`. The message prints
the ledger it searched and whether `CLAUDE_CONFIG_DIR` is set. Linked worktrees share one ledger, so the worktree is not
the cause. More: [STATE-ENGINE.md](STATE-ENGINE.md#troubleshooting).

<a id="progress-pane-does-not-show"></a>
**The progress pane does not show.**
The pane is a Claude Code mod loaded from `plugins/groundwork-progress-pane`; it is not installed by `install.sh` yet.
Load it with `claude --plugin-dir <groundwork>/plugins/groundwork-progress-pane`, or set
`CLAUDE_CODE_PLUGIN_DIRS=<groundwork>/plugins/groundwork-progress-pane` in the `env` of `settings.json` and start a
**new** session; then type `/progress`. A pane opened without asking waits for a wide enough terminal; `/progress`
opens it at any width. In the desktop app the pane opens in the side panel only for a session started on this computer; a Remote Control view of a terminal session draws no pane and has no browser panel, so start a local session in the repository to watch progress there (pane, or `groundwork progress serve` opened in its browser panel). If the pane says `groundwork_progress.py not found`, install Groundwork or set
`GROUNDWORK_PROGRESS_SCRIPT` to the absolute path of a checkout's `hooks/groundwork_progress.py`. If it says no task was
found, set `GROUNDWORK_PROGRESS_CONFIG_DIR` to the config directory that holds the ledger. 

**A War Room role says `could not reply`.**
The role's `claude -p` session failed. Check that `claude` is on `PATH` and signed in, and read the error text in the
message. `no reply within 600 s` means the role timed out. See [WAR-ROOM.md](WAR-ROOM.md#troubleshooting).

**A task appeared that nobody asked for, titled like a chat message.**
A worker session (War Room role) ran without `GROUNDWORK_WORKER=1`. Cancel it with `groundwork task cancel <KEY>` and
run the War Room from this repository's `warroom/server.py`, which sets the variable.

**`groundwork_knowledge.py validate` says `registry.yaml is stale`.**
An artifact changed after the registry was generated. Run `python3 scripts/groundwork_knowledge.py index <dir>` and
commit the registry with the change.

**`python3 scripts/groundwork_inventory.py --check` fails.**
The generated inventory, or a document it checks, no longer matches the files on disk. The output names each problem.
Regenerate with `python3 scripts/groundwork_inventory.py`; for a documentation problem, add the missing mention to the
named document.
