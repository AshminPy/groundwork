# DEMO-101: Onboard app payments-api to GKE with a Cloud SQL Postgres instance

Type: Task (synthetic demo ticket)
Status: To Do

## Request
Onboard the application `payments-api` onto the shared GKE platform.

## Acceptance criteria
- Namespace `payments-api` with a Kubernetes service account of the same name.
- A Google service account bound to that Kubernetes service account through workload identity.
- A Cloud SQL Postgres 15 instance named `payments-api-pg`, private IP only, backups enabled.
- Terraform follows the structure of `demo/devops-factory/sample-infra` and passes `terraform fmt -check`, `terraform validate` and `tflint` with no cloud credentials.

## Out of scope
Applying the change to any real environment.
