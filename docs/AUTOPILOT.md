# Autopilot for the PR Feedback Assistant

Autopilot runs the [pr-feedback workflow](WORKFLOWS.md) for enrolled pull requests without a click per PR. Groundwork owns the state, eligibility, dispatch decisions, leases and the launch preflight. A client (the Herdr CloudOps app) sends typed requests and opens the session tab that Groundwork describes.

- [Safety model](#safety-model)
- [Setup](#setup)
- [Commands](#commands)
- [Dispatch rules](#dispatch-rules)
- [Launch preflight](#launch-preflight)
- [Projection](#projection)
- [Files](#files)
- [Limits](#limits)

## Safety model

- Sessions are native interactive Claude Code sessions in `auto` permission mode, in a dedicated profile (`CLAUDE_CONFIG_DIR`, an absolute path), never `~/.claude`: compared by file identity and case-folded real path, including paths inside it. Every state-changing verb is refused without such a profile.
- There is no headless engine and no second approval channel. Push and reply approvals stay the native permission prompts of the existing guard. Merge stays manual and denied.
- Real-work Autopilot is not available in this release: `start` and `enroll` are refused for any repository not listed in `disposable_repos`.
- `start`, `enroll` and `unenroll` are the owner's: besides the task gate's denial, they refuse (`owner_only`) when run with `CLAUDECODE`, `GROUNDWORK_AUTOPILOT` or `GROUNDWORK_WORKFLOW` in the environment, as inside a Claude Code session. A Herdr collector that calls them must not inherit those variables. `pause` and `stop` stay available everywhere.
- A launch carries exactly three environment variables (`CLAUDE_CONFIG_DIR`, `GROUNDWORK_AUTOPILOT=1`, `GROUNDWORK_WORKFLOW`) and one of two argv shapes. It never carries tokens or API keys.
- Plan approval and the Autopilot write denials for Claude's own tool calls are enforced by the task gate (see [WORKFLOWS.md](WORKFLOWS.md)).

## Setup

1. Install Groundwork into a dedicated profile: `CLAUDE_CONFIG_DIR=<profile> ./install.sh`, then `/login` in that profile.
2. Add the allowlist to `<profile>/groundwork/config.json`:

```json
{"workflows": {"pr-feedback": {"hosts": ["github.com"], "owners": ["<org>"], "login": "<github login>",
  "autopilot": {"disposable_repos": ["<org>/<disposable repo>"]}}}}
```

3. Run every command below with `CLAUDE_CONFIG_DIR=<profile>`.

## Commands

Every command prints one JSON object. Exit 0 is success, 2 a typed rejection (`{"ok": false, "code", "message"}`). Requests are files or `-` (stdin) with `"interface": 1`.

| Command | Request | Effect |
|---|---|---|
| `groundwork autopilot status --json` | — | The [projection](#projection). Writes nothing. |
| `start --request F` | `{interface, action:"start"}` | stopped or paused → running, after the [preflight](#launch-preflight). Idempotent. |
| `pause --request F` | `{interface, action:"pause"}` | → paused: no new launches. Open sessions are untouched. |
| `stop --request F` | `{interface, action:"stop"}` | → stopped: no launches. Leases kept as history. |
| `enroll --request F` | `{interface, host, repo, number, account, worktree}` | Adds one PR after the same identity checks as `workflow start`, and only for a disposable repository. |
| `unenroll --request F` | `{interface, host, repo, number}` | Removes it. An active workflow is left as is. |
| `next --json` | — | The single next dispatch decision: `{"action":"none","reason"}` or `{"action":"launch","workflow","pr","launch":{cwd,argv,env,name,task}}`. |
| `launched --request F` | `{interface, workflow, tab, session_id?}` | Records the lease of the tab opened for the current offer. |
| `released --request F` | `{interface, workflow, tab}` | Marks the lease ended. |

## Dispatch rules

- One writer: no launch while any Autopilot workflow has a live lease, an unconfirmed launch offer, or a session the hook saw working in the last 20 minutes.
- An unconfirmed offer never expires by time. After 10 minutes it shows as the blocker "Launch not confirmed" and keeps holding the slot until `launched` or `released` reports the tab, the owner re-enrolls the PR, or the workflow is cancelled.
- A lease is live while its tab is not released, or while its session transcript changed in the last 20 minutes.
- New workflow: `next` runs `groundwork workflow start` with `selection: "all-eligible"` and `origin: "autopilot"`, then returns `argv = ["claude", "--permission-mode", "auto"]` with the workflow brief as `task`. A PR with no eligible feedback is skipped; a PR is checked at most every 5 minutes.
- Recovery: an active workflow with no live lease that is not waiting on the owner is first re-verified with `workflow resume <id> --worktree <enrolled worktree>` (worktree, branch, head and pull request); a refusal, or a launch directory other than the enrolled worktree, blocks it with "Needs owner". Otherwise it gets `argv = ["claude", "--resume", <session id>, "--permission-mode", "auto"]` and an empty task, or, when no session id is known, a new session with the workflow's `resume` brief. At most once per 10 minutes and 3 times; then it is blocked with "Needs owner".
- Workflow ids (`GW-n`) are unique only within one repository's ledger, so Autopilot tracks every workflow by its id and the real path of its worktree. `launched` and `released` take the bare id: at most one workflow has an unconfirmed offer at a time. The hook matches its session to the tracked workflow whose worktree contains the session's working directory; a session outside every enrolled worktree records nothing.
- `launched` is refused unless Groundwork has an unconfirmed offer for that workflow and it has no live lease. `released` for a tab with no lease closes an unconfirmed offer (the tab closed before `launched` was sent).
- Re-enrolling a PR keeps its workflow and clears its block or unconfirmed launch.
- A recovery launch is refused (blocked) unless the workflow's worktree is the enrolled one.
- Never relaunched: workflows waiting on the owner (`awaiting_plan_approval`, `needs_decision`), blocked workflows, and cancelled or failed ones. A cancelled or failed Autopilot workflow stops discovery for its PR until it is re-enrolled. After a completed workflow, later feedback gets a new workflow.

## Launch preflight

All must pass, or `start` is refused and `next` returns `none`. A problem starting with `warning:` does not block.

| # | Check |
|---|---|
| 1 | `CLAUDE_CONFIG_DIR` is set and is not `~/.claude`; Groundwork is installed there with both mandatory PreToolUse hooks failing closed. |
| 2 | No loaded settings file sets `disableAllHooks` (profile `settings.json`, each enrolled worktree's `.claude/settings.json` and `settings.local.json`). |
| 3 | No `PermissionRequest` hook in any of those files (Groundwork registers none). An enrolled worktree's settings add no `hooks`, `permissions.allow`, `permissions.defaultMode`, `permissions.additionalDirectories`, `enabledPlugins`, `extraKnownMarketplaces`, `env` or `apiKeyHelper`, because a session can write them for its next launch. The launch argv never has `--permission-prompt-tool`, `--dangerously-skip-permissions`, `--allowedTools` or `--settings`. |
| 4 | No `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`; `claude auth status` in the profile reports `authMethod: "claude.ai"`. |
| 5 | Every enrolled repository is in `workflows.pr-feedback.autopilot.disposable_repos`. |
| 6 | Plugins installed in the profile: a warning (would block real work). |

## Projection

`status` returns the contract shape: `state`, `real_work_enabled` (always false), `preflight`, `max_writers` (1), `enrolled`, `active`, `results`, `metrics`, `updated`.

- `active[].steps` counts verified stages only: investigating, plan approved, fixing, verifying, published, completed. 6 of 6 only at `completed`.
- `active[].pending.kind`: `permission` (a native permission prompt is open in the session), `plan` (with the current revision), `decision`, or `none`.
- `metrics`: `started`, `launches`, `owner_actions` (Autopilot verbs), `elapsed_s`.

## Files

Under `$CLAUDE_CONFIG_DIR/groundwork/autopilot/` (directory 0700, files 0600): `state.json` (written only by the CLI), `leases.json` (leases, the session seen per workflow, pending permission), `events.jsonl` (append-only log). Writes run under the global workflow lock.

The hook `groundwork_autopilot.py hook` is registered on `Notification` (`permission_prompt`), `PostToolUse` and `PostToolUseFailure`. It exits at once unless `GROUNDWORK_AUTOPILOT=1` and `CLAUDE_CONFIG_DIR` is an isolated profile.

## Limits

- A denied permission prompt fires no tool-result hook; the pending flag clears on the session's next tool result or when the tab is released.
- Permission notifications arrive about 6 seconds after the prompt opens.
- Recording the plan decision, the `origin` field and the `awaiting_plan_approval` state belong to the workflow module; without them the start request is refused and nothing is launched.
- Runtime behaviour with a real Herdr and a real auto-mode session is not yet validated.
