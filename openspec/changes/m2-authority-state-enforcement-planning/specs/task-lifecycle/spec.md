# Spec Delta: task-lifecycle

## MODIFIED Requirements

### Requirement: Evidence capture
Groundwork SHALL record:
- each foreground run of a declared verification command, with its outcome and a fingerprint of the code. The fingerprint SHALL be a hash of the content of every tracked and untracked, non-ignored file, except `openspec/` and generated caches, so staging and committing do not change it and computing it never writes the repository;
- the result of each allowlisted reviewer subagent, foreground or background, captured from the native lifecycle events defined in `review-evidence`: its `REVIEW RESULT` verdict, MUST FIX count, the fingerprint it names as `Reviewed:`, the fingerprint at capture, its `agent_id` and `agent_type`, and whether it is valid;
- each plan approval defined in `plan-approval`;
- each sensitive operation that ran, except a declared verification command and reading a credential file with a plain reader such as `cat` or `grep`.

Events in one command SHALL be recorded in the order they ran, so a verification run after a sensitive operation in the same command counts, and one run before it does not.

A verification SHALL count only when run exactly as declared: not piped, without extra arguments, followed only by `&&`. The latest run on the current fingerprint after the last sensitive operation SHALL decide whether it passed.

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

#### Scenario: Background review recorded
- **WHEN** an allowlisted reviewer runs in the background and approves the current fingerprint
- **THEN** a valid review is recorded without a foreground re-run

### Requirement: Evidence-based completion
`groundwork task complete <KEY>` SHALL complete a MATERIAL task only through the ledger's `transition(DONE)`, and only when:
- every task in `tasks.md` is checked;
- at least one valid verification is declared;
- every declared verification passed on the current code after the last sensitive operation;
- the latest valid review of the current code reports zero MUST FIX;
- a note reference is recorded, its file exists and it names the task key.

It SHALL list what is missing otherwise and leave the status unchanged. A STANDARD task SHALL complete on request. After a successful native archive of the change (`openspec archive`, or the `/opsx:archive` move), Groundwork SHALL attempt completion and report the result.

#### Scenario: Missing review
- **WHEN** completion is requested with every verification passed but no valid review
- **THEN** it is refused and the missing review is named

#### Scenario: Native archive with evidence in place
- **WHEN** every task is checked, the verification passed, the review approved, the note reference is recorded, and the change is archived with `/opsx:archive`
- **THEN** the task is DONE
