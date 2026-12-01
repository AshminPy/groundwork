---
description: Read-only AWS investigation. Only aws describe-*, list-* and get-* operations run; every other aws call, and credential or secret reads, are refused by a hook.
argument-hint: "<question about AWS resources>"
disable-model-invocation: true
disallowed-tools: Edit, NotebookEdit
hooks:
  PreToolUse:
    - matcher: "Bash"
      hooks:
        - type: command
          command: 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/workflow_guard.py" aws-readonly'
---

# /aws-readonly

Question: `$ARGUMENTS`.

Governance: category RESEARCH (or TROUBLESHOOT for a failure) - read the matching playbook in `~/.claude/groundwork/playbooks/` once. Progression goes through the `groundwork-workflows:run-workflow` skill with workflow `aws-readonly`; work only on the steps the engine returns. This command adds no gates.

Access rules (enforced by a Bash hook for the rest of the session):
- `aws` runs only as `aws [global options] <service> <describe-*|list-*|get-*> ...`.
- Refused: every other operation, operations that return secrets or credentials (for example `get-secret-value`, `get-password-data`, `--with-decryption`, login and token calls), and `aws` inside `sh -c`, `xargs`, `env` or command substitution.
- Use the profile and region the user names. Confirm the identity first with `aws sts get-caller-identity` and state the account and region in the evidence.
- Never print secret values. If an output contains one, describe it by name only.
- A refused call is reported as refused, with the hook's reason. Do not try another route to the same change. A change is written as a recommendation with the exact command for a human to run.

The last step, `knowledge-note`: `groundwork-workflows:write-docs` skill, kind `knowledge-note`; update the task's existing note or create it, with the question, the commands, account, region and results, and what was not checked. Never put secret values in it.

Finish with `groundwork workflow status` and a compact reply: the answer, the evidence (command, account, region, result), and what was not checked.
