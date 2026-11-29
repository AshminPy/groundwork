---
description: Read-only Kubernetes incident investigation through the groundwork-gateway MCP tools - evidence table, hypotheses accepted or rejected with evidence, RCA report. Never remediates.
argument-hint: "<symptom> [namespace] [workload]"
disable-model-invocation: true
allowed-tools: mcp__groundwork-gateway__k8s_get, mcp__groundwork-gateway__k8s_describe, mcp__groundwork-gateway__k8s_logs, mcp__groundwork-gateway__k8s_events, mcp__groundwork-gateway__k8s_rollout_status
disallowed-tools: Edit, NotebookEdit
hooks:
  PreToolUse:
    - matcher: "Bash"
      hooks:
        - type: command
          command: 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/workflow_guard.py" sre'
---

# /sre-agent

Incident: `$ARGUMENTS`.

Governance: category TROUBLESHOOT - read `~/.claude/groundwork/playbooks/troubleshoot.md` once at the start. Progression and gates belong to the state engine (`groundwork-workflows:run-workflow` skill, workflow `sre-agent`). This command adds no gates.

Access rules (enforced, not advisory):
- Cluster data comes only from these MCP tools of server `groundwork-gateway`: `k8s_get`, `k8s_describe`, `k8s_logs`, `k8s_events`, `k8s_rollout_status`. The gateway pins the context and audits each call.
- A Bash hook refuses `kubectl`, `helm`, `flux`, `gcloud`, `aws`, `terraform` and similar CLIs for the rest of the session.
- No remediation. A fix is written as a recommendation. The only change path is `k8s_request_change`, which returns an approval request and the exact command for a human; it never executes. Use it only if the user asks for a change request.
- A gateway `deny` or `unavailable` result is evidence: record it and report BLOCKED for that data; never work around it.

Steps, in the order the engine returns them:

| Step | Work | Evidence for `submit` |
|---|---|---|
| `scope` | Use the task key from the run start (no second intake). State the symptom, expected vs actual behaviour, the affected service (namespace, workload) and the time window. | task key |
| `evidence` | Gather with the gateway tools: workload and pod status, events, describe output, current and previous logs, rollout status. One row per observation: source, tool + arguments, observation, timestamp. | evidence table |
| `hypotheses` | First line up timings and dependencies (config, secret references, images, probes, rollouts), marking each link FACT or INFERENCE. Then list plausible causes. For each: the check that could disprove it, the result, and ACCEPTED or REJECTED with the evidence row. A symptom (CrashLoopBackOff, 502, OOMKilled) is never a cause. | correlation notes + hypothesis table |
| `rca` | Run the `groundwork-workflows:write-docs` skill, kind `rca`, output `rca/<task key>.md`. Root cause only with a full evidence chain; otherwise LIKELY ROOT CAUSE and the gap. | report path |
| `review` | Run the `groundwork-workflows:independent-review` skill on the RCA report (evidence chain, not code). | REVIEW RESULT `Reviewed:` fingerprint |
| `knowledge-note` | Run the `groundwork-workflows:write-docs` skill, kind `knowledge-note`: update the incident's existing note or create it, with the evidence table, accepted and rejected hypotheses and the RCA path. | absolute note path |

Finish with `groundwork workflow status` and a compact reply: the cause (with its confidence word), the evidence that proves it, the recommended fix as text, and what is still unverified.
