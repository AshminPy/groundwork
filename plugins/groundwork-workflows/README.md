# groundwork-workflows

Claude Code plugin with the CloudOps workflow commands. Each command is a thin entry point: it names its steps, routes into the existing Groundwork playbooks and task ledger, drives progression through the Groundwork workflow state engine (`groundwork workflow ...`), and reuses ECC agents (`ecc:planner`, `ecc:architect`, `ecc:code-reviewer`, `ecc:security-reviewer`). It adds no governance and no agents of its own.

## Commands

| Command | Purpose | Engine workflow |
|---|---|---|
| `/groundwork-workflows:dev-ops` | ticket and pattern → plan → Terraform → validate → review → human approval → PR body | `dev-ops` (ticket, plan, implement, validate, review, approval, pr) |
| `/groundwork-workflows:gke-factory` | alias of `dev-ops` for GKE onboarding | `dev-ops` |
| `/groundwork-workflows:sre-agent` | read-only Kubernetes investigation via `groundwork-gateway` MCP tools → RCA | `sre-agent` (scope, evidence, hypotheses, rca, review) |
| `/groundwork-workflows:solution-design` | DESIGN playbook with `ecc:architect` | `solution-design` |
| `/groundwork-workflows:agent-team` | native Agent Team (subagent fallback) for independent workstreams | `agent-team` |
| `/groundwork-workflows:aws-readonly` | AWS questions with `describe-*` / `list-*` / `get-*` only | `aws-readonly` |

Shared skills: `run-workflow` (state engine protocol), `validate-infra`, `independent-review`, `write-docs`.

## Enforcement

- `sre-agent` and `aws-readonly` register a PreToolUse(Bash) hook from their frontmatter (`scripts/workflow_guard.py`). Skill hooks stay active for the rest of the session after the command runs.
- `sre-agent` pre-approves the gateway read tools `mcp__groundwork-gateway__k8s_{get,describe,logs,events,rollout_status}`. `k8s_request_change` is not pre-approved, so it always prompts. These names assume the gateway is registered as a user MCP server named `groundwork-gateway`; if it is bundled in a plugin instead, the names become `mcp__plugin_<plugin>_groundwork-gateway__<tool>`.
- The Bash guard is a best-effort deny-list for the supported workflow, not a security boundary: indirection such as `k=kubectl; $k ...` or encoded scripts is not caught. Hard enforcement needs `permissions.deny` rules, IAM and RBAC. `aws-readonly` fails closed: a command segment that mentions `aws` anywhere other than as a checked `aws` call is refused.
- Approval steps: the engine refuses `groundwork workflow approve` inside a Claude Code session. This is a local deterrent, not a guarantee.
- Every workflow ends with a `knowledge-note` step. It completes only on a note inside a configured folder that mentions the task key and the run id and was written during the run, so a later session can resume the task from that note.

## Requirements

Groundwork installed (`groundwork` on PATH, playbooks in `~/.claude/groundwork/playbooks/`), the state engine (`groundwork workflow`), the ECC plugin (`ecc@ecc`), and for `sre-agent` the `groundwork-gateway` MCP server.

At least one knowledge-note folder, in `~/.claude/groundwork/config.json` (absolute paths, for example an Obsidian vault folder):

```json
{"knowledge_notes": {"roots": ["/Users/you/Notes/Engineering"]}}
```

`groundwork config validate` checks the setting. `GROUNDWORK_KNOWLEDGE_NOTE_ROOTS` (folders separated by `:`) overrides it.

## Install

`./install.sh` (or `./setup.sh`) installs this plugin and registers the `groundwork-gateway` MCP server; `./uninstall.sh` removes both. `./setup.sh --verify` reports them as the Workflows and Gateway rows. Manual steps:

```sh
claude plugin validate ./plugins/groundwork-workflows
claude plugin validate .
claude plugin marketplace add /path/to/groundwork
claude plugin install groundwork-workflows@groundwork
```
Remove: `claude plugin uninstall groundwork-workflows@groundwork`, then `claude plugin marketplace remove groundwork`. Try without installing: `claude --plugin-dir ./plugins/groundwork-workflows`.

## References (checked 2026-11-29, Claude Code 2.1.316)

- Plugin manifest and standard layout: https://code.claude.com/docs/en/plugins-reference
- Plugin components (commands, skills, MCP tool names `mcp__plugin_<plugin>_<server>__<tool>`): https://code.claude.com/docs/en/plugins/components.md
- Marketplaces (`marketplace.json`, `claude plugin marketplace add`, `claude plugin install`): https://code.claude.com/docs/en/plugin-marketplaces
- Skill and command frontmatter (`allowed-tools` pre-approves, `disallowed-tools` removes, `hooks`, `disable-model-invocation`, `$ARGUMENTS`): https://code.claude.com/docs/en/skills.md
- Hooks in skill frontmatter, PreToolUse exit code 2: https://code.claude.com/docs/en/hooks.md
- MCP tool naming and `claude mcp add --scope user`: https://code.claude.com/docs/en/mcp.md
