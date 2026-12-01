## ADDED Requirements

### Requirement: One ledger per repository across worktrees
Tasks and runs SHALL resolve to the ledger of the repository's main worktree (the parent of the git common directory) from any linked worktree. The main worktree's ledger location SHALL be unchanged, so existing ledgers keep working.

#### Scenario: Task visible from every worktree
- **WHEN** a task is recorded in the main worktree and another in a linked worktree
- **THEN** both are listed from either worktree

### Requirement: Pre-existing per-worktree tasks stay readable
A task recorded under a linked worktree's earlier per-worktree ledger SHALL still be found from that worktree, and on a key collision with the project ledger the worktree's own task SHALL win there.

#### Scenario: Key collision
- **WHEN** the project ledger and a linked worktree's legacy ledger both hold `GW-1`
- **THEN** the linked worktree resolves its own `GW-1` and the main worktree resolves the project `GW-1`
