## ADDED Requirements

### Requirement: Three outcomes, separate from evidence
For each command Groundwork SHALL return no decision (routine), `ask` or `deny`. It SHALL NOT return `allow` or `defer`. Whether an operation makes evidence stale SHALL be decided separately from whether it needs approval.

#### Scenario: Routine command
- **WHEN** Claude runs `claude --version`, `claude plugin validate .` or reads a file under `~/.claude` with a plain reader
- **THEN** Groundwork returns no decision and no evidence becomes stale

#### Scenario: Hidden write
- **WHEN** a nested shell, variable, here-document or inline program involves Claude Code settings, Groundwork's hooks or task records
- **THEN** Groundwork refuses it and names the plain form to use

#### Scenario: Plain change
- **WHEN** one written-out command changes Claude Code settings, Groundwork's hooks or task records
- **THEN** Groundwork asks

### Requirement: AWS is read-only by default
An AWS CLI operation SHALL be routine only when committed AWS data lists it as read-only and it neither returns secrets nor changes state. Every other operation, including an unknown one, SHALL ask, whatever plan is approved.

#### Scenario: Secret-returning read
- **WHEN** Claude runs `aws secretsmanager get-secret-value`
- **THEN** Groundwork asks

#### Scenario: Unknown operation
- **WHEN** the operation is not in the data
- **THEN** Groundwork asks

### Requirement: GCP changes follow the delivery workflow
A GCP infrastructure change recognized in a gcloud, gsutil or bq command, an API call, an SDK program, an MCP tool or a direct Terraform, OpenTofu or Terragrunt change SHALL be denied, naming the Terraform, Git, pull request and Spacelift route. A plan approval SHALL NOT permit it. Only an exception the owner recorded for that exact command SHALL turn the denial into one prompt.

#### Scenario: Approved plan
- **WHEN** the plan is approved and Claude runs `gcloud compute instances create vm-1`
- **THEN** it is denied

#### Scenario: Direct Terraform apply
- **WHEN** Claude runs `terraform apply` in a folder that uses a Google provider, or whose providers cannot be read
- **THEN** it is denied

#### Scenario: API call
- **WHEN** Claude sends a POST to a `googleapis.com` address
- **THEN** it is denied

#### Scenario: Read with a service named run
- **WHEN** Claude runs `gcloud run jobs list`
- **THEN** Groundwork returns no decision

### Requirement: Prompts explain themselves
Each Groundwork prompt SHALL state the action, target, change, whether it can be undone and the rule that asked, from the command alone. Missing values SHALL read UNKNOWN and secrets SHALL be redacted.

#### Scenario: Region not given
- **WHEN** an AWS change names no region
- **THEN** the prompt shows region UNKNOWN
