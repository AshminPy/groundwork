---
description: Write the closing document of a workflow (PR body, RCA report, design record or summary) in the Groundwork output contract shape, with evidence references and no secrets.
argument-hint: "<kind: pr-body | rca | design | summary> <output path>"
---

# Write workflow documentation

Follow the DOCUMENT playbook: `~/.claude/groundwork/playbooks/document.md`.

Shapes:
- `pr-body`: what changes, why (ticket and pattern), validation results table, what was not verified, rollback, then the reviewer's REVIEW RESULT block copied verbatim as the last lines. No environment names, no AI attribution.
- `rca`: symptom, timeline, evidence table (source, command or tool, observation), hypotheses with ACCEPTED or REJECTED and the evidence for each, root cause or LIKELY ROOT CAUSE with the remaining gap, recommended remediation as text only, and open questions.
- `design`: context, requirements, options, DECISION records (DECISION / EVIDENCE / WHY / TRADEOFFS / VALIDATION METHOD / UNCERTAINTY), risks, next steps.
- `summary`: result line, at most three key points, evidence, next action.

Rules:
- Every claim carries a label (VERIFIED, INFERENCE, ASSUMPTION, UNVERIFIED, UNKNOWN) where it matters, and a source.
- Never include secret values, tokens, kubeconfig contents or company data.
- Write the file to the path given. Its path is the evidence reference for the workflow step.
