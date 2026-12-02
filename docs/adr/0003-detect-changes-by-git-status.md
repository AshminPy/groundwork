# Detect out-of-contract changes by comparing git status

Shell commands and reviewers are not judged by their text (see 0002). Instead, Groundwork records the repository's `git status` before and after each Bash call and each review: a change made while a Task's Contract is incomplete must be reported and explained or undone, and a review during which the repository changed does not count. This catches any route (interpreters, scripts, wrappers) that changes the Task repository's tracked or untracked files, without parsing commands, at the cost of acting after the change rather than preventing it. It does not see changes to ignored files, writes outside the Task repository, or later effects of background commands.

## Considered Options

- Block further edits after such a change: stricter, but stalls work for changes that are easy to explain or undo.
- Run reviewers in a separate worktree: needs a commit before every review.
