---
description: Alias of /dev-ops for GKE onboarding tickets. Runs the same dev-ops workflow.
argument-hint: "[ticket path] [infra dir]"
disable-model-invocation: true
---

# /gke-factory

This is an alias. Follow `/groundwork-workflows:dev-ops` exactly, with arguments `$ARGUMENTS`, and prefer the `gke-app-onboarding` pattern at the `pattern` step when the ticket is a GKE onboarding.

Read `${CLAUDE_PLUGIN_ROOT}/commands/dev-ops.md` and execute it. Do not define steps or gates here.
