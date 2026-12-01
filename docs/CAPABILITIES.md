# Capability registry

Read-only evaluation of native Claude Code and Claude features for the CloudOps platform, dated 2026-11-29. Machine-readable twin: `docs/capabilities.json`. Nothing here was enabled or run.

Machine: Claude Code CLI on PATH 2.1.316; Desktop-bundled runtime 2.1.330 (the runtime of the session that produced this); Desktop app 6.28899.6; macOS.

## Summary

| Capability | Status | Confidence | Here (short) |
|---|---|---|---|
| /ship | optional | HIGH CONFIDENCE | user-only skill; PATH CLI below min |
| /steward | optional | HIGH CONFIDENCE | user-only skill |
| PR Steward / Claude Ship (org agents) | unavailable-unverified | UNKNOWN for this org | plan unknown |
| Code Mode | fallback-only | HIGH CONFIDENCE | off; CLI below min; no Desktop |
| MCP spec and SDK versions | use | HIGH CONFIDENCE | gateway stays legacy handshake |
| Claude Whiteboards | optional | HIGH CONFIDENCE | claude.ai only; plan unknown |
| Claude Data | optional | HIGH CONFIDENCE | claude.ai only; no Claude Code |
| Advisor tool (owner term: 'Fable Advisor') | optional | HIGH CONFIDENCE | not set; Fable access unknown |
| Monthly recap (Reflect) and reporting | optional | LIKELY | consumer recap; use local report |
| Routines / scheduled tasks (cloud, Desktop local, /loop) | optional | HIGH CONFIDENCE | local task exists; launchd path |
| Background agents (agent view, claude --bg) | optional | HIGH CONFIDENCE | in claude --help |
| Dynamic workflows (/workflows, ultracode) | optional | HIGH CONFIDENCE | not disabled |
| /batch (parallel large-scale changes) | fallback-only | LIKELY | not listed here |
| /code-review (local) and ultrareview | use | HIGH CONFIDENCE | skill listed |
| /security-review and Claude Security plugin | use | HIGH CONFIDENCE | skill listed; plugin not installed |
| Agent Teams (CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS) | optional | HIGH CONFIDENCE | enabled |
| Plugins and marketplaces | use | HIGH CONFIDENCE | 3 marketplaces |
| Managed settings (endpoint and server-managed) | optional | HIGH CONFIDENCE | no endpoint file |
| Bash sandboxing | optional | HIGH CONFIDENCE | not enabled |

Status meanings: `use` = relied on by the platform; `optional` = works, not on the demo path; `fallback-only` = do not depend on it, the fallback is the plan; `unavailable-unverified` = cannot be confirmed here.

## Demo guidance

- The demo path needs only: the gateway MCP stdio server, Agent-tool subagent reviewers, `/code-review` as an extra signal, and local scripts. All were verified present.
- Do not claim to management that `/ship`, `/steward`, Code Mode, the advisor, Whiteboards, Claude Data or PR Steward work here. None were run or confirmed live.
- `/ship` and `/steward` exist as user-only skills; the owner types them. They were not run.
- `Fable Advisor` is the owner's term; the official feature is the advisor tool with `fable` as the advisor model.

## Entries

### /ship
- Status: **optional** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/ship-command.md, https://code.claude.com/docs/en/ship-command-troubleshooting.md
- Minimum version: Claude Code v2.1.330 (docs, Prerequisites); gh 2.63+, git 2.38+
- CLI: yes, terminal in a local clone
- Desktop: UNKNOWN - docs say run from the CLI in a terminal; cloud sessions do not have it
- Plan and admin: No plan restriction stated; usage counts against the user's own session. Org can disable via managed skillOverrides {ship-local: off, steward: off} or CLAUDE_CODE_DISABLE_SHIP=1.
- Available here: Skill 'ship-local (ship)' is listed in this Desktop session as user-only ('Never call it yourself'). gh 2.105.0 and git 2.45.2 meet the minimums. PATH CLI 2.1.316 is below the 2.1.330 minimum; the Desktop-bundled runtime 2.1.330 meets it. NOT RUN (user-typed only).
- Groundwork integration: None. Not used by the demo. The Groundwork PR flow (branch, review gate, owner approval, no direct upload to main) stays authoritative.
- Security: Commits, uploads the branch and opens a PR as the user with no confirmation prompt (only an Esc-to-cancel countdown). The watch runs gh/git with user credentials for up to 7 days and can merge if branch rules allow. Its own gh/git calls skip PreToolUse hooks and the auto-mode check. Conflicts with the Groundwork rule 'commit only after owner go-ahead'.
- Fallback: Manual git + gh pr create + /code-review, with the Groundwork review-gate hook. Verified: gh and git present.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/ship-command.md 2026-11-29: 'Claude Code v2.1.330 or later'
  - skill list in this session: ship-local, steward 'Never call it yourself'
  - claude --version -> 2.1.316; $CLAUDE_CODE_EXECPATH --version -> 2.1.330
  - gh --version -> 2.105.0; git --version -> 2.45.2

### /steward
- Status: **optional** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/ship-command.md
- Minimum version: Claude Code v2.1.330 (same page as /ship)
- CLI: yes
- Desktop: UNKNOWN (same note as /ship)
- Plan and admin: Same as /ship. Separate from org-level PR Steward (Team/Enterprise). Where PR Steward already works a PR, no watch starts.
- Available here: Skill 'steward' listed as user-only. NOT RUN.
- Groundwork integration: None. Not part of the demo.
- Security: The watch updates the branch and merges base into it using user gh/git credentials. Claude Code blocks merge, approve, auto-merge and force-update when Claude acts unprompted, but a message typed while idle lifts those limits. No watch in bypassPermissions mode, background sessions or native Windows. A repo file .claude/skills/steward/SKILL.md is followed as instructions.
- Fallback: Manual PR follow-up, or cloud auto-fix (docs: claude-code-on-the-web). Auto-fix not verified here.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/ship-command.md: '/steward skips steps 1 and 2 and starts the watch'
  - skill list: steward 'Never call it yourself'

### PR Steward / Claude Ship (org agents)
- Status: **unavailable-unverified** (UNKNOWN for this org)
- Docs: https://code.claude.com/docs/en/pr-steward.md, https://code.claude.com/docs/en/claude-ship.md, https://code.claude.com/docs/en/code-review.md
- Minimum version: none stated (cloud service); public beta
- CLI: n/a - runs as the Claude GitHub App in cloud sessions
- Desktop: n/a
- Plan and admin: Team or Enterprise plan; Owner role to set up; billed to org usage credits; not available with ZDR, HIPAA configuration or CMEK.
- Available here: UNKNOWN: the plan/org of this account was not checked (needs claude.ai admin). Not needed for the demo.
- Groundwork integration: None. Possible later step for the 20-engineer rollout.
- Security: Acts as the Claude GitHub App and adds commits and replies without asking; designed not to approve or merge, so rely on branch protection.
- Fallback: Groundwork review gate plus local /code-review.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/pr-steward.md: 'public beta on Team and Enterprise plans'

### Code Mode
- Status: **fallback-only** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/code-mode.md
- Minimum version: v2.1.323 (v2.1.326 with agent teams; v2.1.331 with cloud providers)
- CLI: yes, interactive terminal session only, native build
- Desktop: no - docs: does not work with the Desktop app, VS Code panel or cloud sessions
- Plan and admin: Experimental, off by default (CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1). Claude subscription, Console or cloud provider; not via a gateway, ZDR or HIPAA orgs. Admin can block with value 0 in managed settings but cannot force-enable.
- Available here: NOT enabled (env var absent from ~/.claude/settings.json). PATH CLI 2.1.316 is below v2.1.323; the Desktop surface is unsupported. ANTHROPIC_BASE_URL is set in this environment (a gateway would also block it).
- Groundwork integration: None. Must not be required by any Groundwork hook or playbook.
- Security: Its JavaScript runs in the session; file/web/MCP calls run outside the sandbox; the auto-mode classifier reviews the code, not each call. PreToolUse rules on tool names still apply; a REPL hook is needed to inspect the code. Sessions resume only with Code Mode on.
- Fallback: Ordinary tools (Bash/Read/Edit) plus subagents; gateway MCP calls stay ordinary tool calls that the Groundwork guard hook sees. Verified: this session uses ordinary tools.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/code-mode.md: 'experimental and off by default'; 'v2.1.323 or later'; not the Desktop app
  - ~/.claude/settings.json env keys: no CLAUDE_CODE_EXPERIMENTAL_CODE_MODE
  - claude --version -> 2.1.316

### MCP spec and SDK versions
- Status: **use** (HIGH CONFIDENCE (spec, Claude Code behaviour); UNVERIFIED (Python SDK version))
- Docs: https://modelcontextprotocol.io/specification/versioning, https://code.claude.com/docs/en/mcp.md
- Minimum version: Current spec revision 2026-07-28. Claude Code v2 MCP runtime (TypeScript SDK 2.0, adds 2026-07-28): v2.1.232 with feature-flag fetching, default from v2.1.274. SSE fallback for HTTP: v2.1.265.
- CLI: yes
- Desktop: yes; local stdio servers via claude mcp or .mcp.json (MCP tasks in desktop from v2.1.331 per docs)
- Plan and admin: No plan needed for stdio. Admin: managedMcpServers (v2.1.259) and managed-mcp can allowlist servers.
- Available here: claude mcp subcommands present (add, add-json, get ...). The Python 'mcp' SDK is NOT installed (pip show mcp: not found), matching the platform design. Doc: Claude Code asks servers about the newer revision and connects as v1 to servers that do not support it.
- Groundwork integration: Gateway = stdlib-Python stdio MCP server (design.md decision). Recommended: keep the legacy handshake subset (initialize, tools/list, tools/call; handshake-based revisions are 2025-11-25 and earlier) so it works unchanged; add 2026-07-28 stateless support later if needed. Pin the version string in one constant.
- Security: stdio servers run outside the sandbox with user rights; the gateway's own default-deny and audit are the control. Do not rely on MCP spec features for authorization.
- Fallback: Legacy-handshake stdio server (works because Claude Code connects as v1 to servers without the new revision). Verified by doc quote only; confirm live with claude mcp add plus a tools/list call in task 8.2.
- Evidence:
  - WebFetch https://modelcontextprotocol.io/specification/versioning 2026-11-29: 'current protocol version is 2026-07-28'; handshake revisions '2025-11-25 and earlier'
  - WebFetch https://code.claude.com/docs/en/mcp.md: v2 runtime on TS SDK 2.0 adds 2026-07-28; 'connects to every other server as v1 does'
  - python3 -m pip show mcp -> not found
  - no official Python SDK version read: UNVERIFIED

### Claude Whiteboards
- Status: **optional** (HIGH CONFIDENCE)
- Docs: https://support.claude.com/en/articles/18324319-get-started-with-claude-whiteboards, https://claude.com/blog/sheets-whiteboards-data
- Minimum version: n/a (claude.ai feature, no Claude Code version)
- CLI: no usage doc found (the support article only says it is not available in Claude Code for ZDR orgs): UNVERIFIED
- Desktop: yes (web, Claude Desktop, mobile)
- Plan and admin: Beta on Pro, Max, Ultra, Team, Enterprise. Team on by default; Enterprise off by default, enabled in Organization settings > Artifacts. Not for HIPAA configurations; not covered by ZDR.
- Available here: UNKNOWN: account plan and org setting not checked. No whiteboard tool is exposed in this session.
- Groundwork integration: None. Do not depend on it for the demo.
- Security: Boards can be shared by email invite outside the org if the org allows it; Claude uses no connector context. Do not put infra detail in shared boards.
- Fallback: Inline SVG or Mermaid diagrams in docs, or a published HTML Artifact. Verified: the Artifact tool is in this session's tool list.
- Evidence:
  - WebFetch support.claude.com article 18324319 2026-11-29: 'available in beta on Pro, Max, Ultra, Team, and Enterprise plans'
  - WebFetch claude.com/blog/sheets-whiteboards-data: launch Nov 10 2026

### Claude Data
- Status: **optional** (HIGH CONFIDENCE (official blog); date conflict noted)
- Docs: https://claude.com/blog/sheets-whiteboards-data
- Minimum version: n/a (claude.ai feature)
- CLI: no - the blog page does not mention Claude Code
- Desktop: yes (web, desktop, mobile)
- Plan and admin: GA (formerly Claude Dashboards); certified queries and live sharing still beta; all paid plans; needs a data connector (warehouse or CRM). Enterprise default-on date: primary blog says November 20, 2026; a secondary search snippet said November 19, so the primary source is used. Admin toggle: Organization settings > Artifacts.
- Available here: UNKNOWN: connectors for this account not checked; several data connectors in the session need OAuth.
- Groundwork integration: None. The platform dashboard is a local inventory (groundwork_inventory.py), not Claude Data.
- Security: Reads warehouse data through connectors; scope connector permissions. Unrelated to the gateway's infrastructure access.
- Fallback: Local inventory JSON plus the static dashboard from the platform workstream.
- Evidence:
  - WebFetch claude.com/blog/sheets-whiteboards-data 2026-11-29: 'generally available as Claude Data'; 'turns on by default on November 20, 2026'
  - WebSearch snippet (secondary) said November 19: CONFLICTING EVIDENCE, primary wins

### Advisor tool (owner term: 'Fable Advisor')
- Status: **optional** (HIGH CONFIDENCE (docs); UNKNOWN (Fable access))
- Docs: https://code.claude.com/docs/en/advisor.md, https://code.claude.com/docs/en/commands.md
- Minimum version: /advisor on Desktop/-p/SDK: v2.1.260. Fable 5.2 advisor: v2.1.321; Fable 5.1: v2.1.257. Haiku 5.5: v2.1.293. Experimental.
- CLI: yes (/advisor, hidden --advisor flag, advisorModel setting)
- Desktop: yes (/advisor works in the desktop app)
- Plan and admin: Requires the Anthropic API (or Claude Platform on AWS / Google Cloud Anthropic-managed), not Bedrock, Agent Platform or Foundry. Needs feature-flag fetching. Fable models need Fable access and, on some plans, consent to bill usage credits. Disable: CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1.
- Available here: advisorModel NOT set in ~/.claude/settings.json; --advisor absent from 'claude --help' (docs say it is hidden). PATH CLI 2.1.316 is below 2.1.321 for Fable 5.2; the Desktop runtime 2.1.330 is not. Fable access for this account UNKNOWN. ANTHROPIC_BASE_URL is set, so availability depends on that endpoint forwarding the advisor tool. 'Fable Advisor' is not an official feature name: it is the advisor tool with fable as the advisor model.
- Groundwork integration: None. Mention only as an optional high-stakes second opinion, never in the critical path. The independent review gate must stay Agent-based.
- Security: The advisor receives the full conversation (all tool calls and results) server-side; treat it like sending the transcript to a second model. Counts toward usage; Fable bills to usage credits on some plans.
- Fallback: Opus subagent reviewer (Groundwork independent-review rule; Agent tool with model set). Verified: Agent tool and reviewer agent types are listed in this session.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/advisor.md: 'experimental'; 'Fable 5.2 requires Claude Code v2.1.321 or later'
  - claude --help: no --advisor listed (docs say hidden)
  - ~/.claude/settings.json: no advisorModel
  - commands.md: '/advisor [model|off] ... Accepts fable, opus, sonnet'

### Monthly recap (Reflect) and reporting
- Status: **optional** (LIKELY (monthly recap, secondary sources); HIGH CONFIDENCE (/recap, OTel, Analytics API))
- Docs: https://support.claude.com/en/articles/12138966-release-notes, https://code.claude.com/docs/en/commands.md, https://code.claude.com/docs/en/plugins/org.md
- Minimum version: n/a for monthly recap. /recap: session one-liner (version not stated).
- CLI: /recap in-session summary yes; monthly recap no (claude.ai Settings > Reflect)
- Desktop: monthly recap on web and Claude Desktop
- Plan and admin: Monthly recap: beta for Free, Pro, Max, requires memory on (secondary sources: eWeek, Business Today, Gigazine; the official release-notes page appeared in search but was NOT read). Org reporting: Analytics API is Enterprise (GET /v1/organizations/analytics/plugins, official plugins/org page); OpenTelemetry events in Claude Code (claude_code.plugin_loaded).
- Available here: Monthly recap: UNKNOWN (account plan not checked; official page not read). /recap is in the commands reference. Groundwork has its own scripts/groundwork_report.py.
- Groundwork integration: Groundwork reporting stays local (inventory plus audit log). No dependency on Reflect.
- Security: Recap uses chat memory on consumer plans: not for company engineering data. OTEL_LOG_TOOL_DETAILS sends tool inputs to the telemetry backend if set.
- Fallback: scripts/groundwork_report.py and the platform inventory/dashboard; /usage in session. Verified: docs/ROUTINES.md references the report script.
- Evidence:
  - WebSearch 2026-11-29: eWeek, Business Today, Gigazine on Reflect launch July 2026 (secondary)
  - commands.md: '/recap Generate a one-line summary of the current session'
  - docs/ROUTINES.md in repo

### Routines / scheduled tasks (cloud, Desktop local, /loop)
- Status: **optional** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/routines.md, https://code.claude.com/docs/en/desktop-scheduled-tasks.md, https://code.claude.com/docs/en/scheduled-tasks.md
- Minimum version: Cloud GitHub trigger from CLI: v2.1.225. Desktop local tasks: Claude Desktop 1.1.5368+. Research preview.
- CLI: /schedule (cloud) and /loop (session-scoped)
- Desktop: yes (cloud and local; local runs only while the app is open and the computer awake)
- Plan and admin: Cloud: Pro, Max, Ultra, Team, Enterprise with claude.ai sign-in; Team/Enterprise Owner can disable; limits 100 scheduled runs/hour per account and 30/hour per task for run-now/API; minimum interval 1 hour.
- Available here: A Desktop local scheduled task directory exists: ~/.claude/scheduled-tasks/morning-task-check. CLAUDE_CODE_DISABLE_CRON is empty. Cloud tasks not enumerated (would touch the claude.ai account).
- Groundwork integration: docs/ROUTINES.md: Groundwork uses launchd plus headless claude -p by design. Cloud routines are not used.
- Security: Cloud runs commit to claude/-prefixed branches with the user's GitHub identity and all connected connectors by default (trim them). Cloud has no access to local files or the local kind cluster. Local tasks follow a per-task permission mode.
- Fallback: launchd plist plus claude -p (existing Groundwork routine pattern). Verified: docs/ROUTINES.md describes it; launchd is macOS-native.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/routines.md: 'research preview'; limits table
  - WebFetch https://code.claude.com/docs/en/desktop-scheduled-tasks.md: 'Claude Desktop 1.1.5368 or later'
  - ls ~/.claude/scheduled-tasks -> morning-task-check
  - docs/ROUTINES.md in repo

### Background agents (agent view, claude --bg)
- Status: **optional** (HIGH CONFIDENCE (CLI); UNKNOWN (Desktop))
- Docs: https://code.claude.com/docs/en/agent-view.md
- Minimum version: none stated for agent view; research preview
- CLI: yes: claude --bg, claude agents, attach, logs, stop, respawn, rm (all in claude --help here)
- Desktop: UNKNOWN - the page covers the CLI; Desktop has its own sessions and background tasks pane
- Plan and admin: Uses the user's subscription quota per session. Admin disable: disableAgentView setting or CLAUDE_CODE_DISABLE_AGENT_VIEW.
- Available here: CONFIRMED in 'claude --help' (--bg, agents, attach, logs, respawn, rm, stop). Not started (would create a session).
- Groundwork integration: None required. The owner's one-task-per-session rule already isolates work. /ship watch does not start in a background session.
- Security: A background session moves into its own git worktree before editing; it is told never to publish to main/master, force-update or merge; it waits at permission prompts ('Needs input'). bypassPermissions needs the disclaimer accepted.
- Fallback: Foreground sessions, or Agent-tool subagents run in the background. Verified: Agent tool present.
- Evidence:
  - claude --help (2.1.316): '--bg, --background' and commands agents/attach/logs/respawn/rm/stop
  - WebFetch https://code.claude.com/docs/en/agent-view.md (first 100000 chars; limitations section not read)

### Dynamic workflows (/workflows, ultracode)
- Status: **optional** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/workflows.md
- Minimum version: No single minimum stated. /workflow-authoring skill v2.1.248; concurrency env v2.1.269; usage-limit pause v2.1.271.
- CLI: yes
- Desktop: yes (approval card and Background tasks pane)
- Plan and admin: All paid plans, API, Bedrock, Agent Platform, Foundry. Pro: enable in /config. Disable: disableWorkflows, CLAUDE_CODE_DISABLE_WORKFLOWS=1 or the admin toggle. Up to 16 concurrent agents and 1,000 agents per run; far higher token cost.
- Available here: Not disabled (disableWorkflows unset); ~/.claude/settings.json has skipWorkflowUsageWarning. Skills 'workflow-authoring' and 'ecc:orch-review' (a native workflow) are listed. No workflow was run.
- Groundwork integration: None required. Possible later: independent review as a workflow. Keep it out of the demo critical path.
- Security: Subagents get the same permission checks and sandboxing as any session tool call; no approval prompt in bypass mode. The script has no direct filesystem or shell access; its agents do.
- Fallback: Parallel Agent-tool subagent calls in one message (what the platform workstreams already use). Verified: Agent tool available.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/workflows.md: 'available on all paid plans'; limits table
  - ~/.claude/settings.json keys include skipWorkflowUsageWarning; no disableWorkflows

### /batch (parallel large-scale changes)
- Status: **fallback-only** (LIKELY)
- Docs: https://code.claude.com/docs/en/commands.md
- Minimum version: UNKNOWN - not stated in the commands-reference line read
- CLI: yes (bundled skill)
- Desktop: UNKNOWN
- Plan and admin: Bundled skill; the docs line says it decomposes work into 5 to 30 independent units and spawns one background subagent per unit after plan approval. The line was truncated in my read.
- Available here: Not in this session's skill list, so not confirmed available. NOT RUN.
- Groundwork integration: None.
- Security: Spawns many background subagents that edit code; worktree isolation and permission-mode rules apply.
- Fallback: Workflow pipeline() or sequential/parallel subagents. No separate official 'batch execution' page found, so anything beyond the /batch line is UNVERIFIED.
- Evidence:
  - commands.md: '/batch <instruction> ... Orchestrate large-scale changes across a codebase in parallel'
  - skill list in this session: no 'batch' entry

### /code-review (local) and ultrareview
- Status: **use** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/code-review-local.md, https://code.claude.com/docs/en/ultrareview.md
- Minimum version: Local: no minimum stated; --max-findings v2.1.288; --post v2.1.227; GitLab --comment v2.1.257
- CLI: yes (background subagent; findings as text)
- Desktop: yes (host-reported findings list via ReportFindings)
- Plan and admin: Local review works on any plan and counts toward usage. 'ultra' (cloud) needs claude.ai auth; not Bedrock, Agent Platform, Foundry, ZDR, HIPAA or CMEK.
- Available here: Skill 'code-review' is listed in this session. Not run by this task (read-only research).
- Groundwork integration: The Groundwork independent-review gate counts only an Agent/Task call with 'review' in subagent_type or name; an inline Skill review does not count (engineering-workflow.md section 2.6). Use /code-review for extra signal but dispatch a reviewer Agent for the gate.
- Security: Without --fix it reports only; --fix edits the working tree through the permission mode and outside session checkpoints. The review follows CLAUDE.md and ignores REVIEW.md.
- Fallback: ecc:code-reviewer and ecc:security-reviewer subagents (agent types listed here).
- Evidence:
  - WebFetch https://code.claude.com/docs/en/code-review-local.md: 'The command works on any plan'; ultra limits
  - skill list: code-review
  - user rules engineering-workflow.md section 2.6 (session context)

### /security-review and Claude Security plugin
- Status: **use** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/commands.md, https://code.claude.com/docs/en/claude-security.md, https://code.claude.com/docs/en/security-guidance.md
- Minimum version: /security-review: not stated. claude-security plugin >= 0.13.1; live scan view v2.1.292; needs python3 3.9+ and dynamic workflows.
- CLI: yes (/security-review built in; plugin via /plugin install claude-security@claude-plugins-official)
- Desktop: plugin installable in the desktop app; /security-review in Desktop UNKNOWN
- Plan and admin: Plugin: paid plan, API or third-party provider; the managed 'Claude Security' product is Enterprise. /security-review needs an 'origin' remote.
- Available here: Skills 'security-review' and 'ecc:security-review' are listed. The claude-security plugin is NOT installed (claude plugin list shows no match). Marketplace claude-plugins-official is configured. Not run.
- Groundwork integration: Use the ecc:security-reviewer subagent for MATERIAL reviews. /security-review is an extra signal for gateway code.
- Security: The plugin scan writes CLAUDE-SECURITY-<timestamp>/ into the checkout and never auto-applies patches; the GitHub Actions variant runs code from PR branches with a model credential (trusted repos only).
- Fallback: ecc:security-reviewer subagent. Verified: agent type listed in this session.
- Evidence:
  - commands.md: '/security-review Analyze the changes on your current branch ... Needs an origin remote'
  - WebFetch https://code.claude.com/docs/en/claude-security.md: 'version 0.13.1 or later'
  - claude plugin list | grep -i security -> no match

### Agent Teams (CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS)
- Status: **optional** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/agent-teams.md
- Minimum version: No overall minimum stated; split-pane teammate permission fixes v2.1.317; Code Mode combination v2.1.326. Experimental.
- CLI: yes, interactive only (in-process or tmux/iTerm2 panes); -p never spawns teammates
- Desktop: UNKNOWN - docs describe terminal display modes
- Plan and admin: Disabled by default. Enable with the env var set to 1. Managed settings can force a value over user settings.
- Available here: ENABLED: ~/.claude/settings.json env has CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS and the value in this session's environment is 1.
- Groundwork integration: Referenced in docs/ARCHITECTURE.md and engineering-workflow.md section 6 as advisory, with a subagent fallback. Not required.
- Security: While enabled, a named subagent launches as a teammate without confirmation; teammates start with the lead's permission mode including bypassPermissions; no per-teammate mode at spawn. Teammates cannot approve prompts for each other.
- Fallback: Subagents (Agent tool). Verified: this CAP run is itself a subagent in a session with the flag on.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/agent-teams.md: 'experimental and disabled by default'
  - echo $CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS -> 1
  - docs/ARCHITECTURE.md lines 22-23

### Plugins and marketplaces
- Status: **use** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/plugins/overview.md, https://code.claude.com/docs/en/plugins/install.md, https://code.claude.com/docs/en/plugins/org.md, https://code.claude.com/docs/en/plugins/security.md
- Minimum version: Org aliases v2.1.232; github owner-wildcard allowlist v2.1.223; syncClaudeAiPlugins v2.1.273
- CLI: yes: claude plugin install/list/enable/disable/marketplace/validate/details/eval
- Desktop: yes (install through the plugin UI per docs)
- Plan and admin: No plan needed. Org control via managed settings: extraKnownMarketplaces, enabledPlugins, strictKnownMarketplaces, disableSideloadFlags; server-managed delivery needs an Owner on Team/Enterprise.
- Available here: 'claude plugin --help' lists configure, details, disable, enable, eval, init, install, list, marketplace, validate. Marketplaces: anthropic-plugin-directory, claude-plugins-official, ecc (v2.2.1). Installed include ecc@ecc 2.2.1 (enabled) and filetree (enabled); several disabled.
- Groundwork integration: Groundwork installs through setup.sh into ~/.claude, not as a plugin. A packaged plugin plus a managed marketplace is the clean route for 20 engineers; not built in this MVP.
- Security: Plugins run hooks, MCP servers and scripts with user rights. Pin versions; use strictKnownMarketplaces and disableSideloadFlags for a fleet; command-source plugins re-run each session.
- Fallback: setup.sh and install.sh into ~/.claude (existing). Verified: both scripts exist in the repo root.
- Evidence:
  - claude plugin --help
  - claude plugin marketplace list; claude plugin list
  - WebFetch https://code.claude.com/docs/en/plugins/org.md control matrix

### Managed settings (endpoint and server-managed)
- Status: **optional** (HIGH CONFIDENCE (docs); local absence CONFIRMED)
- Docs: https://code.claude.com/docs/en/managed-settings.md, https://code.claude.com/docs/en/server-managed-settings.md, https://code.claude.com/docs/en/admin-setup.md
- Minimum version: none stated overall
- CLI: yes
- Desktop: yes for Code sessions; exact Desktop delivery path not read
- Plan and admin: Server-managed: Claude for Teams/Enterprise with an Owner role (claude.ai admin console). Endpoint: managed-settings.json via MDM or a system-path file (no plan restriction stated).
- Available here: /Library/Application Support/ClaudeCode/ does NOT exist, so there is no endpoint managed file. Server-managed state UNKNOWN (not checked). Hooks currently come from user settings.
- Groundwork integration: Groundwork hooks and guard are user-level and removable by the user. For the rollout, deliver the guard hook and deny rules via managed settings (allowManagedHooksOnly): documented option, not implemented.
- Security: Managed settings override every other level; one source wins unless managedSourcesBehavior is merge. Without it, Groundwork guardrails are advisory.
- Fallback: User-level settings plus Groundwork install scripts, accepting that users can edit them. Verified: ~/.claude/settings.json holds hooks today.
- Evidence:
  - ls '/Library/Application Support/ClaudeCode/' -> No such file or directory
  - WebFetch https://code.claude.com/docs/en/plugins/org.md: server-managed 'Requires an Owner role'
  - WebFetch https://code.claude.com/docs/en/managed-settings.md (head only)

### Bash sandboxing
- Status: **optional** (HIGH CONFIDENCE)
- Docs: https://code.claude.com/docs/en/sandboxing.md, https://code.claude.com/docs/en/sandbox-environments.md
- Minimum version: none stated for the sandbox; feature-specific versions only
- CLI: yes (macOS Seatbelt built in; Linux/WSL2 need bubblewrap and socat; native Windows unsupported)
- Desktop: UNKNOWN - the page does not mention Desktop
- Plan and admin: Off by default. Enable with /sandbox or sandbox.enabled. Admin: sandbox.failIfUnavailable and sandbox.allowUnsandboxedCommands=false in managed settings.
- Available here: NOT enabled: ~/.claude/settings.json has no 'sandbox' key. macOS host, so Seatbelt applies if enabled.
- Groundwork integration: None. Hooks and local MCP servers (the gateway) run outside the sandbox, so the gateway's own default-deny and audit are the control.
- Security: Covers Bash/PowerShell/Monitor only; Read/Edit/Write/WebFetch, hooks, local MCP servers, mods and dangerouslyDisableSandbox retries run outside it.
- Fallback: Permission rules, the Groundwork guard hook and gateway default-deny; a container or VM for stronger isolation (docs: sandbox-environments). Verified: no sandbox config present today.
- Evidence:
  - WebFetch https://code.claude.com/docs/en/sandboxing.md: 'off by default'; 'What runs outside the sandbox' list
  - ~/.claude/settings.json keys: no sandbox

## Method and limits

Official docs fetched with WebFetch/WebSearch on 2026-11-29 plus read-only local checks; nothing was enabled or run. Status vocabulary: use | optional | fallback-only | unavailable-unverified.

Docs pages were read through a summarising fetcher; long pages were read in part (agent-view and mcp.md first 100000 chars; sandboxing and managed-settings partly). Version minimums are as stated on those pages and were not independently tested.

Not read or not checked: the official support release-notes page for the monthly recap (listed in search only); a Python MCP SDK version (no official source read: UNVERIFIED); this account's claude.ai plan, Fable access and cloud routines (would touch the account).
