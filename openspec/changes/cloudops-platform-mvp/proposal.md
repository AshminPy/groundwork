# CloudOps AI engineering platform MVP

## Why

About 20 CloudOps engineers use Claude Code Enterprise with very different levels of AI experience. Results vary, repetitive work stays manual, and nothing ensures a change was validated, reviewed and recorded. Groundwork already provides governance (routing, evidence rules, a review gate, a task ledger, telemetry and a dashboard) for one engineer. The MVP turns it into a shared platform: one governance layer, a secure infrastructure gateway, reusable workflow plugins and one architecture view that reads from the real implementation.

## What changes

- Governance (Layer 2): finish the central policy (deny list, company base plus personal layer, uninstall fix). No workflow invents its own gates.
- Gateway (Layer 3): a local MCP server, `groundwork-gateway`, with an explicit operation registry, default-deny authorization, environment pinning, input validation, secret redaction and an audit log correlated to task and session. Kubernetes goes first, against local `kind` clusters only. A PreToolUse guard sends direct `kubectl` use to the gateway.
- Intelligence (Layer 4): a pattern format (source, applicability, validation, limitations). Company patterns live in the private company repository. Groundwork ships only the format and synthetic demo patterns.
- Workflows (Layer 5): one plugin, `groundwork-workflows`, with `/dev-ops` (alias `/gke-factory`), `/sre-agent`, `/solution-design`, `/agent-team` and `/aws-readonly`. All of them use the shared governance and the gateway.
- Observability (Layer 6): an inventory generator builds one JSON inventory from actual files. The architecture document and dashboard both read it, and the dashboard adds gateway decisions.
- A capability registry records native features (`/ship`, `/steward`, Code Mode, MCP, whiteboards, Claude Data, advisor, routines), each with its evidence and fallback.
- A demo folder with a repeatable five-minute runbook.

## Out of scope

- Production access of any kind.
- Enterprise-wide enforcement: managed settings rollout, IAM, RBAC and credential isolation. These are documented as needing a security administrator.
- Publishing company knowledge to the public Groundwork repository.

## Impact

New: `gateway/`, `plugins/groundwork-workflows/`, `demo/`, `scripts/groundwork_inventory.py`, `docs/PLATFORM-ARCHITECTURE.md`, `docs/capabilities.json`.
Extended: `scripts/groundwork_report.py` (dashboard), `scripts/merge_settings.py` (gateway guard registration), `README.md` (link).
Existing hooks, rules and tests are unchanged unless a task below says otherwise.
