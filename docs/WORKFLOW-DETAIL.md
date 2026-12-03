# Workflow detail (reference)

Full text of the engineering-workflow sections that the always-loaded rule keeps in short form. The short form in `rules/engineering-workflow.md` is binding; this page explains it. Read it when spawning builder subagents, choosing between integrations, or writing an investigation file for the first time.

## Builder personas (§6)

**Builder personas (Groundwork 2.0)** — when a subagent or teammate is spawned for infrastructure/platform/delivery/application-domain work, its scope comes from whichever of these fits (a scope-and-evidence-source statement, not a system prompt to memorize — the full §2 execution order still applies unchanged); anything simpler (e.g. one variable in an existing module) stays in the main session, no persona needed:
- **Infrastructure Engineer** — Terraform/Ansible/cloud infra (IAM, networking, DNS, storage, compute), IaC validation. Evidence via `repository-understanding` (module/state/IAM/networking patterns); execution via `terraform`/cloud CLIs (MCP/Bash); curated ECC reviewers for review.
- **Platform Engineer** — Kubernetes/Helm/GitOps runtime config, namespaces, RBAC, workload identity, ingress, app onboarding. Evidence via existing chart/namespace conventions; `kubectl`/`helm`/`flux` (MCP/Bash).
- **Delivery Engineer** — CI/CD, build pipelines, image builds, release/promotion, rollback. Evidence via existing pipeline conventions; curated `github-ops`/`git-workflow`-class ECC skills.
- **Application Engineer** — app/service code *supporting* an infra/platform/delivery outcome (APIs, workers, health checks, telemetry) — not a general-purpose dev framework. Evidence via the project's own language/framework conventions.
These are **dynamic personas only** — the `name`/prompt of an `Agent` call or team teammate, never a permanent `.claude/agents/*.md` file; Agent-Team formation still requires the existing team-justification criteria above (2+ genuinely independent workstreams), never automatically just because roles exist.
Builders never install or configure cloud/Kubernetes/CI MCP servers themselves — only what the task's environment already provides (`FUTURE-SCOPE.md` §9). Read-only discovery (`plan`/`get`/`describe`/`list`) is safe by default; mutating operations follow §4's existing authorization rule. Groundwork never stores or requires static cloud credentials.

## 6a. Capability resolution (Groundwork 2.1)

The user states the outcome; you resolve which capability serves it. Judgment guidance, not a decision tree — apply the order proportionally to the task, the same way §5's speed rule scales research depth:
1. **Existing repository/project tooling** — the Makefile target, the script, the CLI the project already has; using it beats introducing anything new.
2. **Claude Code native capability** — a builtin tool, a skill already installed, a subagent, Agent Teams.
3. **A trusted, already-installed skill** relevant to the task (ECC, or another configured one) — never install one mid-task to satisfy a request; that is a supply-chain decision made at setup time (`docs/INTEGRATIONS.md`, `docs/FUTURE-SCOPE.md`), not a runtime one.
4. **A trusted, already-configured MCP server or official CLI/API** for the specific external system — read-only discovery is safe by default; a mutation follows §4's existing authorization rule regardless of mechanism.
5. **Browser/Chrome**, governed identically to MCP/CLI (§4's authorization rule applies the same way), used only when no structured integration exists for the system, or UI interaction is genuinely required, or a structured integration exists but is not configured and the task doesn't warrant configuring one just for this. After any browser-driven mutation, read the result back before reporting it verified — a successful click or submit is not evidence the underlying system actually changed; only re-reading the ticket/page/resource state is.
6. **The user** — only for a genuine decision, missing credentials, or an irreversible/destructive/security-sensitive action, exactly as §4 already defines it. Capability *availability* never implies mutation *permission* — configuring GCP access does not authorize a production change; the same authorization rule that already gates Bash/MCP/CLI mutations gates browser mutations too.

This resolves *which* capability, not *whether* to do the task — tier (§1), evidence (`evidence-policy.md`) and authorization (§4) are unchanged and still apply after a capability is chosen.

## Investigation continuity for non-OpenSpec-tracked work (Groundwork 2.0, Decision D2, Option B)
TRIVIAL/STANDARD-tier investigative work (troubleshooting, research, exploration) has no `tasks.md` to recover state from, and a hypothesis a prior session already rejected must not resurface as if it were still open — that is the one Groundwork 2.0 acceptance criterion this section exists to close. For an investigation substantial enough that losing it to compaction or a fresh session would cost real re-work (not every trivial question), maintain one small Markdown file at the path the session-start snapshot names (`~/.claude/groundwork/investigations/<repo>.md`, computed deterministically per repository — never invent a different path). Write and update it yourself with `Read`/`Write`/`Edit`, in this shape, and nothing else:
```
# Investigation: <objective>

## Rejected hypotheses
- <hypothesis> — REJECTED: <reason>
## Active hypotheses
## Next action
## Proven facts
## Evidence references
## Decisions
## Files changed
## Validation results
## Blockers
## Uncertainty
## Remaining tasks
```
**"Rejected hypotheses" comes first, right after the objective — deliberately, not alphabetically.** It is the one section this mechanism exists to protect: the session-start snapshot caps how much of this file it shows, and a prefix cut must never be able to drop this section before showing it. Keep the whole file compact enough that this ordering rarely matters in practice (see "keep it small" below) — the ordering is the backstop for when it does.
Rules:
- **Never persist chain-of-thought or reasoning traces** — only the conclusions above: established facts, evidence references, decisions, rejected hypotheses with their reason, active hypotheses, files changed, validation results, blockers, uncertainty, remaining tasks, next action. If a section has nothing to say, omit it.
- **Keep it small** — current state only, not a running log; when a section changes, replace its content, don't append a history. A file that keeps growing every turn is being used as a database, which this is explicitly not; the snapshot hook truncates an oversized file, so an overlong one loses its own tail.
- **A hypothesis under "Rejected hypotheses" stays rejected.** On recovery (fresh session or post-compaction), do not re-propose it as active or unverified-but-plausible. The only way to reopen one is new evidence that specifically contradicts the original rejection reason — state that evidence explicitly when moving it back to "Active hypotheses."
- **Recovered content is a hint, not a fact** — revalidate against current repository/runtime evidence before relying on it (evidence-policy.md §8); current evidence always wins over what the file says.
- **Delete it (or clear it to just the objective) when the investigation concludes** — a stale investigation file for finished work is noise for the next session, not continuity.
This is deliberately not a second project-management system: no schema beyond the template above, no tool beyond `Read`/`Write`/`Edit`, one file per repository, surfaced by the existing session-snapshot hook exactly like git/OpenSpec facts — nothing new to install or configure.
