# Spec Delta: review-evidence

## ADDED Requirements

### Requirement: Reviewer results captured from native lifecycle events
Groundwork SHALL capture an allowlisted reviewer's result from `SubagentStart` (dispatch record; context injected naming task keys, current fingerprint and REVIEW RESULT format), `PreToolUse` and `PostToolUse` on `SubagentHandback` (`tool_input.message`) and `SubagentStop` (`last_assistant_message`, then the event's `agent_transcript_path`). The first report with a REVIEW RESULT block for an `agent_id` SHALL be recorded and later deliveries of that `agent_id` ignored. Scanning the main session transcript and parsing assistant text in the main session SHALL NOT be used to recognise reviews.

#### Scenario: Background reviewer
- **WHEN** `groundwork:reviewer` runs in the background and approves the current fingerprint
- **THEN** one valid review record exists for its `agent_id`

#### Scenario: Hand-back delivery
- **WHEN** the reviewer delivers its report through `SubagentHandback` and its last assistant text is a closing note
- **THEN** the review is recorded from the hand-back message

#### Scenario: Same report on two channels
- **WHEN** the same report reaches the hand-back and SubagentStop handlers
- **THEN** exactly one review record exists

#### Scenario: Assistant-written verdict
- **WHEN** the main session writes a REVIEW RESULT block in its own reply
- **THEN** no review is recorded

### Requirement: Reviewer identity, independence, read-only restriction and provenance
A review SHALL count only when its `agent_type` is allowlisted (default `groundwork:reviewer`, extended only through the Groundwork configuration), the agent definition restricts tools to read-only tools (verified by the installer from its `tools:` frontmatter), it ran as a subagent with a native dispatch and delivery event for its `agent_id`, the reviewer made no write tool call (observed by PreToolUse inside the subagent), its `Reviewed:` fingerprint equals the fingerprint at capture, and it reports Must-fix 0 or approve. A record failing a condition SHALL be stored as invalid with the reason.

#### Scenario: Non-allowlisted agent
- **WHEN** a `general-purpose` agent returns an approving REVIEW RESULT for the current fingerprint
- **THEN** it is invalid ("agent type not an allowlisted reviewer")

#### Scenario: Allowlisted type with write tools
- **WHEN** the configuration allowlists a type whose definition includes `Edit`
- **THEN** the installer rejects the entry and its reviews are invalid

#### Scenario: Reviewer saw an older tree
- **WHEN** the reviewer reports `Reviewed: aaaa…` and the tree at capture is `bbbb…`
- **THEN** the record is invalid and names both fingerprints

### Requirement: Valid evidence is reused while inputs are unchanged
A valid review and passing verifications SHALL satisfy every gate, in any session, while the relevant fingerprint (working tree for Stop and completion, head commit for PR operations) is unchanged. Edits under `openspec/`, commits of reviewed content and pull-request metadata operations SHALL NOT invalidate them. A change to reviewed content SHALL invalidate only that repository's review and verifications.

#### Scenario: PR description update
- **WHEN** a PR exists for a reviewed commit and Claude runs `gh pr edit 12 --body-file desc.md`
- **THEN** the command is not gated and no new review is requested

#### Scenario: Code edit after review
- **WHEN** a source file changes after an approving review
- **THEN** the review is stale for completion and for a PR of the new commit

### Requirement: Bounded review rounds
Each task revision SHALL allow one review and one re-review. A MUST_FIX finding SHALL return the task to EXECUTING for an in-scope fix without owner approval; a third MUST_FIX result SHALL move the task to BLOCKED with the finding. Cosmetic findings SHALL NOT start a new round.

#### Scenario: Finding fixed autonomously
- **WHEN** the first review reports one MUST_FIX and Claude fixes it in scope
- **THEN** the affected checks rerun and one re-review is dispatched without an owner prompt

#### Scenario: Persistent finding
- **WHEN** the re-review and a further review still report MUST_FIX
- **THEN** the task is BLOCKED with the finding and is not approved by exhaustion
