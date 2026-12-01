# sample-infra

Sanitized, disposable Terraform used by the `/dev-ops` demo. All names are made up. It shows the shape of a GKE application onboarding:

| Piece | Where |
|---|---|
| Namespace and Kubernetes service account (workload identity annotation) | `modules/namespace` |
| Google service account and workload identity binding | `main.tf` |
| Cloud SQL Postgres instance (private IP, backups) | `modules/cloudsql` |

State uses a local backend. Nothing here is ever applied.

## Validate offline (no cloud credentials)

`validate` and `tflint` only read the configuration. The providers are downloaded but never configured, so no credentials are needed.

```sh
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
tflint --init
tflint --recursive
```

Do not run `terraform plan` or `apply`: the providers would try to reach a cluster and a cloud project.
