## ADDED Requirements

### Requirement: Session-bound task before the first change
The PreToolUse hook SHALL bind the session to an open task before the session's first material modification in a repository: a file tool (Edit, Write, MultiEdit, NotebookEdit) on a path in the repository, or a command run there that is not known to only read. When no open task is bound to the session, it SHALL record a keyless `GW-n` STANDARD task bound to the session id. Reads, writes outside any repository, and conversation SHALL record nothing. A workflow worktree SHALL record nothing (the workflow is its task).

#### Scenario: First edit
- **WHEN** a session with no bound task edits a file in the repository
- **THEN** a `GW-n` task bound to the session is recorded before the edit runs, and Claude is told its key

#### Scenario: Read-only session
- **WHEN** a session only reads files and runs read-only commands
- **THEN** no task is recorded

#### Scenario: Keyless MATERIAL prompt in a bound session
- **WHEN** the session is bound to its keyless STANDARD task, no MATERIAL task is open, and the owner asks for MATERIAL work without a key
- **THEN** the same task is escalated to MATERIAL instead of a second task being recorded

#### Scenario: Keyless MATERIAL prompt while a MATERIAL task is open
- **WHEN** a MATERIAL task is open (for example recorded with `groundwork task intake`) and the owner asks for MATERIAL work without a key
- **THEN** the prompt is treated as more of the open MATERIAL task and no task is escalated or recorded

### Requirement: The task record holds instructions and Claude's working state
The task SHALL keep each owner prompt of the session word for word, each cut at a fixed size with a visible truncation marker; when the total exceeds its cap, the oldest are removed and counted, and the count is shown. The task SHALL hold Claude-written goal, constraints, decisions, rejected options, progress and next step, recorded with `groundwork task update`. A decision without a reference (a link, file:line or path) SHALL be refused.

#### Scenario: Long instruction
- **WHEN** an owner prompt exceeds the per-instruction cap
- **THEN** the kept text ends with a marker stating how many characters were not kept

#### Scenario: Decision without evidence
- **WHEN** `groundwork task update KEY --decision "<text without a reference>"` runs
- **THEN** it fails and names the decision

### Requirement: Next-step ask on tracked tasks
At Stop, after a turn that used a real tool, the hook SHALL ask once per task when the open task bound to the session has no next step. It SHALL NOT ask on a turn with no bound task, nor when `stop_hook_active` is true.

#### Scenario: Untracked turn
- **WHEN** a turn uses tools and the session has no bound task
- **THEN** no next-step question is asked

### Requirement: Reload after compaction and on resume
On SessionStart with source `compact` or `resume`, the hook SHALL inject the session's active task (the one it selected last, never the last-updated one), at most 1024 characters: next step first, then at least an excerpt of the latest owner instruction with a pointer to the full record, then optional fields, then one line naming the other open tasks. It SHALL NOT inject a closed task, nor anything for other sources.

#### Scenario: Compaction
- **WHEN** a session bound to an open task is compacted
- **THEN** the next context holds the task's key, next step and latest instructions within 1024 characters

#### Scenario: Two tickets, the first updated later
- **WHEN** a session starts ticket A, then ticket B, and A is updated afterwards
- **THEN** the next prompt is added to B and compaction reloads B

#### Scenario: A mention of another ticket
- **WHEN** a bound session's prompt mentions another open ticket without naming it as the work
- **THEN** the session stays on its own task, is not bound to the other ticket, and the other ticket is not escalated

#### Scenario: Explicit switch
- **WHEN** a session working on COR-2 says "continue COR-1", or runs `groundwork task select COR-1`
- **THEN** COR-1 becomes its active task: new instructions and the reload follow it

#### Scenario: New session continuing an open ticket
- **WHEN** a new session's prompt names an open ticket and then changes a file
- **THEN** the session is bound to that ticket and no GW task is recorded

### Requirement: Brief migration with the brief kept
On compact or resume, the current branch brief's Goal, Decisions and Next step SHALL be imported once into the session's task when the brief names this task's key and no other, without overwriting fields the task already has, and without changing the brief. A finished workflow's brief SHALL never be imported. The brief hook SHALL keep maintaining and loading the brief.

#### Scenario: Existing brief
- **WHEN** a session whose branch brief names its task's key is compacted
- **THEN** its task holds the brief's goal, decisions (marked as from the brief) and next step

#### Scenario: Finished workflow's brief on a reused branch
- **WHEN** a new task's session is compacted or resumed on a branch whose brief belongs to a finished workflow
- **THEN** nothing from that brief enters the new task or its reload
