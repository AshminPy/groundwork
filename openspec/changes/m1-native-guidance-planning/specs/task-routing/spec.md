# Spec Delta: task-routing

## REMOVED Requirements

### Requirement: One primary category per task
**Reason**: The ten-category playbook router is replaced by the core instruction's routing by task and risk (`core-guidance`).
**Migration**: Category content worth keeping moves into the `clarify`, `plan`, `reason`, `validate` and `debug` skills and the reviewer agent; the mapping is recorded in the skill intake record.

### Requirement: Only the selected playbook is loaded
**Reason**: Playbooks are retired; native skill discovery loads only skill descriptions until a skill is invoked.
**Migration**: The installer moves installed playbooks to the backup directory (`harness-installation`).

### Requirement: Playbook structure and output contract
**Reason**: Playbooks and `rules/output-contract.md` are retired; the reply-format hooks that enforced the contract are no longer registered.
**Migration**: The core instruction carries a short reply rule; telemetry fields read from the metadata line become unknown until M3.

## MODIFIED Requirements

### Requirement: Material-ambiguity clarification only
The harness SHALL ask before acting only when missing information could materially change correctness, architecture, implementation, safety, permissions, the target environment, a destructive action, or the requested outcome and cannot be determined from available evidence; it SHALL then use the `clarify` skill. Otherwise it SHALL proceed on the safest reasonable assumption.

#### Scenario: Destructive action with ambiguous target
- **WHEN** the request is "Delete the environment" and more than one environment exists
- **THEN** the harness asks which environment before any destructive step

#### Scenario: Non-material request
- **WHEN** the request is "Explain Terraform state"
- **THEN** the harness answers without asking a clarifying question

### Requirement: Non-regression of existing Groundwork controls
The guidance change SHALL NOT change the logic of the M0 mandatory controls: the push guard, the task gate, the review gate, the output guard and the health check semantics SHALL behave as accepted in M0, and the existing regression suite SHALL pass. The single permitted control change is that the task gate's protected Groundwork paths SHALL also cover the installed Groundwork plugin directory, so moving hook scripts into the plugin does not weaken the M0 protection of Groundwork's own hooks.

#### Scenario: Critical files unchanged
- **WHEN** the change is complete
- **THEN** `block_protected_push.py`, `require_material_review.py` and `groundwork_guard.py` are byte-identical to `616b4f6`, `groundwork_task_gate.py` differs only in its protected-path list, and every `tests/test_*.py` passes

#### Scenario: Installed plugin hooks protected
- **WHEN** a session tries to edit or overwrite a script in the installed Groundwork plugin directory with a file tool or a shell command
- **THEN** the task gate denies it as it denies edits to `<config dir>/hooks` in M0, and edits to another plugin's files are not affected
