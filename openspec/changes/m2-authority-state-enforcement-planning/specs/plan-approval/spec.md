# Spec Delta: plan-approval

Revision 3 (Core simplification): native Plan mode approval and one minimal approval gate. Scope binding, the scope gate and plan-revision invalidation are deferred after Core (design § Deferred security capabilities).

## ADDED Requirements

### Requirement: Approval captured only from a user approval event
Groundwork SHALL record a plan approval only from: the `PostToolUse` event of `ExitPlanMode` in the main session (no `agent_id`, `isAgent` false, no longer in Plan mode), where the plan names the task or the task is the only open MATERIAL task, and only for the same tool call (`tool_use_id`), session and plan text that its `PreToolUse` recorded as presented in Plan mode — calling `ExitPlanMode` alone SHALL NOT count; or `groundwork task approve <KEY>` run by the owner outside Claude. The task gate SHALL deny `groundwork task approve` when Claude runs it. Assistant text, a Skill call, a UserPromptSubmit text match or an event from a subagent SHALL NOT create an approval. The approval SHALL record the task key, source, session, permission mode, plan digest and time.

#### Scenario: Plan approved in Plan mode
- **WHEN** the user approves a plan naming GW-12
- **THEN** GW-12 records an approval with source, session and plan digest, and moves to APPROVED

#### Scenario: Plan rejected
- **WHEN** the user chooses to keep planning or tells Claude what to change
- **THEN** no approval exists and the task stays PLANNING

#### Scenario: Model self-approval
- **WHEN** Claude runs `groundwork task approve GW-12`
- **THEN** the command is denied and no approval is recorded

#### Scenario: ExitPlanMode without the owner's dialog
- **WHEN** an `ExitPlanMode` PostToolUse arrives for a call that was not presented in Plan mode, for different plan text, or from another session
- **THEN** no approval is recorded and the refusal is in the task history

#### Scenario: Subagent approval attempt
- **WHEN** a plan-mode subagent's `ExitPlanMode` succeeds
- **THEN** no approval is recorded

#### Scenario: Owner terminal fallback
- **WHEN** the owner runs `groundwork task approve GW-12` in their own terminal
- **THEN** the approval is recorded with source `owner-cli`

### Requirement: The plan can always bind before the owner is asked
At PreToolUse `ExitPlanMode` in the main session, when two or more MATERIAL tasks are open and the plan names none of them, Groundwork SHALL deny with the open task keys so Claude corrects the plan before the dialog is shown. Groundwork SHALL NOT validate scope or verification content at this point, and passing this check SHALL NOT record an approval.

#### Scenario: Ambiguous task
- **WHEN** GW-12 and GW-13 are open and the plan names neither
- **THEN** ExitPlanMode is denied naming both keys, no dialog appears, and Claude presents the corrected plan once

#### Scenario: Single task
- **WHEN** only GW-12 is open and the plan does not name it
- **THEN** the dialog appears and an approval binds to GW-12

### Requirement: Approval lifetime
An approval SHALL stay valid for its task across sessions and in delegated agents bound to that task. It SHALL end when the task is cancelled, when the owner revokes it in the terminal, or when a newer approval for the task replaces it. Edits to the plan, OpenSpec artifacts, checkbox state and evidence SHALL NOT invalidate it.

#### Scenario: Progress update
- **WHEN** Claude writes or updates the task's OpenSpec files after approval
- **THEN** the approval stays valid and no new dialog appears

#### Scenario: New session
- **WHEN** a new session continues GW-12
- **THEN** covered writes proceed without a new approval

#### Scenario: Cancelled task
- **WHEN** GW-12 is cancelled
- **THEN** its approvals are voided and it authorizes nothing further

### Requirement: No material implementation before approval
For the MATERIAL task bound to the session or agent, PreToolUse SHALL deny, while no current approval exists: Edit, Write and NotebookEdit inside the repository except the task's own `openspec/changes/<change>/`, shell edits recognised by the task gate, `git commit`, `git push` and pull-request creation. Read-only work SHALL be unaffected. After approval Groundwork SHALL add no ask for these operations; the M0 asks, hard denies and the git guard SHALL remain unchanged.

#### Scenario: Investigation before approval
- **WHEN** a MATERIAL task is in PLANNING and Claude reads files, runs `git log` and writes its OpenSpec change
- **THEN** nothing is denied

#### Scenario: Implementation before approval
- **WHEN** the task has no approval and Claude edits `src/app.py`
- **THEN** the edit is denied naming the task and how to approve

#### Scenario: Shell edit before approval
- **WHEN** the task has no approval and Claude runs `sed -i s/a/b/ src/app.py`
- **THEN** the command is denied

#### Scenario: Work after approval
- **WHEN** the task is approved and Claude edits, commits and pushes a feature branch in auto mode
- **THEN** Groundwork adds no prompt

### Requirement: Bounded small tasks cannot bypass approval
A STANDARD task SHALL run on the user's explicit request. At each covered PreToolUse the operation SHALL be classified again; an operation in a MATERIAL category SHALL be denied as needing plan approval and the task escalated to MATERIAL.

#### Scenario: Small change
- **WHEN** the user asks to fix a typo in `README.md` and Claude edits and commits it
- **THEN** no approval prompt or denial occurs

#### Scenario: Small task drifts into production
- **WHEN** the same STANDARD task runs `kubectl apply -f deploy.yaml --context prod`
- **THEN** the command is denied as needing plan approval and the task becomes MATERIAL

### Requirement: Delegated agents inherit and cannot approve
The shared repository identity SHALL only locate the ledger; authority SHALL come from the task bound to the session or agent. A subagent SHALL be bound at SubagentStart to the dispatching session's task and SHALL inherit that task's approval. A session or agent bound to another task SHALL NOT receive this approval or its evidence. A subagent SHALL NOT create or revoke an approval.

#### Scenario: Subagent after approval
- **WHEN** an approved task dispatches a subagent that edits a file in a worktree
- **THEN** the edit is allowed without a prompt

#### Scenario: Other task
- **WHEN** task A is approved and a session bound to unapproved MATERIAL task B edits files in the same repository
- **THEN** task A's approval does not authorize the edit
