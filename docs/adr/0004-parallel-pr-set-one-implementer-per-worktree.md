# Build a Task's PR set in parallel, one implementer per worktree

A Task that needs several pull requests builds them all at once, each by its own implementer in its own isolated worktree (same repository or not), each branched off main unless the Contract's plan declares a dependency. The owner approves the whole PR set together; Claude then rebases each remaining PR onto the new main, resolves conflicts, re-runs its plan checks and asks the owner to merge it, flagging any conflict fix that changes code for re-approval. This replaces "at most one implementation agent at a time" with "at most one implementer per worktree", because finishing a Task in one approval round outweighs the extra rebase and conflict work.

## Considered Options

- One implementer at a time, PRs built in sequence: no merge conflicts between PRs, but a multi-PR Task spans days of approve-wait-build cycles.
- Parallel only across repositories: still serialises PRs within one repository, the common case.
- Always stacked PRs: keeps order obvious, but every rebase cascades through the chain.
