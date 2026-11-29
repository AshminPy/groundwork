---
description: Validate infrastructure code in a directory - terraform fmt -check, terraform validate, tflint, and kubeconform for Kubernetes manifests when present. Use before review of any Terraform or manifest change.
argument-hint: "[directory]"
allowed-tools: Bash(terraform fmt -check:*), Bash(terraform fmt -check -recursive:*), Bash(terraform init -backend=false:*), Bash(terraform validate:*), Bash(tflint:*), Bash(kubeconform:*)
---

# Validate infrastructure

Target directory: `$ARGUMENTS` (default: the directory the calling workflow changed).

Run each check that applies, in order, from the target directory. Record the exact command and its result line for each.

| Check | Command | Applies when |
|---|---|---|
| Format | `terraform fmt -check -recursive` | `*.tf` files exist |
| Init (no backend) | `terraform init -backend=false -input=false` | before validate, when `.terraform/` is missing |
| Validate | `terraform validate` | `*.tf` files exist |
| Lint | `tflint --recursive` | `tflint` is on PATH (`command -v tflint`) |
| Manifests | `kubeconform -strict -summary <files>` | `kubeconform` is on PATH and `*.yaml` Kubernetes manifests exist |

Rules:
- Never run `terraform plan` against a real backend, `apply` or `destroy` here.
- A tool that is not installed is reported as `not run: <tool> not installed`, never as passed.
- Do not edit code to silence a check. A failure is reported word for word and the step fails.
- Output: a table of check, command, result (pass / fail / not run) and the first error line. This table is the evidence reference for the workflow `validate` step.
