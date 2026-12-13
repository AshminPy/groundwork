## MODIFIED Requirements

### Requirement: Automatic task intake
Groundwork SHALL classify every submitted prompt in a git repository without a model call. It SHALL skip questions, slash commands and system envelopes. It SHALL record a task in the repository's task ledger when the prompt names a Jira-style key and asks for work. MATERIAL engineering work without a key SHALL be recorded at the session's first covered operation or plan presentation, and that first unapproved operation SHALL be denied. The ledger SHALL record:
- the key, or a generated `GW-<n>` key;
- the mission text;
- the tier: MATERIAL when cloud, infrastructure, data, security, production or deployment signals are present, otherwise STANDARD;
- the risk categories and a per-category intake checklist;
- the base commit.

For a MATERIAL task, Groundwork SHALL create the native OpenSpec change and tell Claude to plan and implement it the native way.

The ticket a prompt is for SHALL be:
- the first key not yet in the ledger that starts the prompt or heads a clause;
- otherwise the first open key. An open STANDARD task SHALL become MATERIAL, with its own OpenSpec change, when the prompt carries MATERIAL signals and an action verb;
- otherwise a closed key that starts the prompt or heads a clause, which starts a fresh task only when the prompt asks for work that is not native OpenSpec housekeeping (archiving or syncing the change). The old record is kept, and the follow-up keeps the ticket's title;
- otherwise the first new key anywhere;
- otherwise the first key.

A keyless prompt while a MATERIAL task is open SHALL be treated as more of that task. STANDARD work without a key SHALL NOT be recorded.

#### Scenario: Jira-style infrastructure request
- **WHEN** the prompt `COR-123: Deploy a GoldenGate VM in GCP.` is submitted in a repository
- **THEN** task `COR-123` is recorded as MATERIAL with cloud, infrastructure, data, cost and deployment risk, the OpenSpec change `cor-123-deploy-goldengate-vm-gcp` exists, and Claude is told to plan it with `/opsx:propose` and implement it with `/opsx:apply`

#### Scenario: A question is not a task
- **WHEN** the prompt `how does terraform state locking work?` is submitted
- **THEN** no task is created and no context is added

#### Scenario: A known task is resumed
- **WHEN** a prompt mentions `COR-123` while it is open
- **THEN** no second task is created and Claude receives COR-123's phase, progress, evidence and next action

#### Scenario: Housekeeping on a finished task
- **WHEN** COR-123 is complete and the prompt `Archive the COR-123 OpenSpec change` arrives
- **THEN** COR-123 stays complete and no new task is created

#### Scenario: The owner revises a task without a key
- **WHEN** COR-123 is open and the owner sends a keyless message changing the machine type
- **THEN** no new task is created and Claude receives COR-123's state

#### Scenario: An automated prompt
- **WHEN** a program submits a MATERIAL-looking prompt and changes nothing
- **THEN** no task and no OpenSpec change exist

#### Scenario: First change without a key
- **WHEN** a MATERIAL request without a key leads to a first edit, shell write, push, pull request or subagent write
- **THEN** the task is recorded and the operation is denied until the plan is approved

### Requirement: Ordinary work flows; sensitive actions need authorization
Groundwork SHALL NOT prompt for or block ordinary development. That covers edits, builds, tests, commits, ordinary pushes, deletes inside the working directory, read-only cloud and cluster commands, and OpenSpec commands.

Groundwork SHALL return Claude Code's `ask` permission decision, in every repository and directory, for (local destructive commands run through `groundwork task guard`, which asks: see destructive-operations):
- AWS and Azure operations not known to be read-only, and cluster, Terraform and Helm mutations (GCP infrastructure changes are denied: see operation-authorization);
- database clients and remote execution;
- data-sending HTTP requests;
- recursive deletes of, or outside, the session's working directory, judged against that directory even after a `cd` in the same command;
- forced or deleting pushes, `git reset --hard`, `git clean -f`, branch force-delete, stash drop, forced checkout or switch, history rewrites, and discarding uncommitted changes, also behind git's global options such as `-C dir`;
- credential access, by command or by file;
- elevated privileges;
- commands it cannot check, including PowerShell;
- edits to Claude Code settings or Groundwork's hooks.

It SHALL check commands inside wrappers, nested shells, scripts, command substitutions and here-documents. A file tool writing the task ledger SHALL be denied. `GROUNDWORK_TASK_GATE=off` in the hook environment SHALL turn the hook off.

#### Scenario: Ordinary implementation
- **WHEN** a MATERIAL task is open and Claude edits code, runs the tests and commits
- **THEN** no prompt is shown

#### Scenario: Cloud mutation
- **WHEN** Claude runs `aws ec2 terminate-instances --instance-ids i-1`
- **THEN** the user's permission prompt is shown, naming the operation and target

#### Scenario: Destructive Git
- **WHEN** Claude runs `git push --force origin feature`
- **THEN** the user's permission prompt is shown

### Requirement: Evidence capture
Groundwork SHALL record:
- each foreground run of a declared verification command, with its outcome and a fingerprint of the code. The fingerprint SHALL be a hash of the content of every tracked and untracked, non-ignored file, except `openspec/` and generated caches, so staging and committing do not change it and computing it never writes the repository;
- the result of each foreground review subagent: its `REVIEW RESULT` verdict and MUST FIX count;
- each operation that can change the repository or an external system, except a declared verification command. Read-only commands and scratch work are not operations.

Events in one command SHALL be recorded in the order they ran, so a verification run after a sensitive operation in the same command counts, and one run before it does not.

A verification SHALL count only when run exactly as declared: not piped, without extra arguments, followed only by `&&`. The latest run on the current fingerprint of what the check covers, after the last operation that can affect it, SHALL decide whether it passed.

#### Scenario: Piped verification
- **WHEN** Claude runs the declared verification piped into `tail`
- **THEN** it is not recorded and Claude is told to run it as declared

#### Scenario: A sensitive verification command
- **WHEN** the declared verification is `psql -h db -c 'select 1'`, the owner authorizes it and it passes
- **THEN** it counts as a passed verification and is not recorded as an operation

#### Scenario: Committing verified code
- **WHEN** the verified code is staged and committed without changes
- **THEN** the verification and the review still count

#### Scenario: Code change after verification
- **WHEN** code changes after a passing verification
- **THEN** the verification is stale until it runs again
