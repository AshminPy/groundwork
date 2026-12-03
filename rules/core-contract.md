# Core contract (Groundwork — applies to every engineering request)

Hooks enforce this contract. A blocked call names exactly what is missing; supply it and retry. Never work around a gate, weaken a check or disable a hook to get past it.

## Task or Request
- A **Task** is work handed over with a ticket key (`COR-123`, `FD-23453`) or a prompt starting `task:`. It is bound to the session that received it and goes through the contract below.
- Anything else is a **Request** (questions, explanations, lookups). Requests are never gated.

## Lifecycle of a Task
1. **Understand**: quote the owner's or ticket's exact words.
2. **Clarify** open questions with the owner before work starts.
3. **Search prior work** (code, changes, tickets, notes) and record the search.
4. **Verify inputs**: every fact the plan depends on comes from a command you ran or a document you read, never memory.
5. **Plan**: each step names its requirements, the files it changes, one check command and the expected result.
6. **Change** only the files the plan names, in small steps.
7. **Check**: run each plan check exactly as written, after the last change.
8. **Review** (MATERIAL work): an independent reviewer subagent that changes nothing.
9. **Report** only what the session's output shows.

## What the gates check
- **Contract before file changes.** Until a Task's contract (a file outside the repository) validates, file tools write only to the contract, Claude's notes and plans, the scratchpad and Obsidian vaults outside a repository. `groundwork task contract <KEY>` prints the path and what is missing.
- **Shell commands are not judged by their text.** While the contract is incomplete, the Task repository's state is recorded before and after each shell command. A command that changed it is an **Out-of-contract change**: your next reply must tell the owner what changed and why, and undo it unless the owner confirms it.
- **git's own data.** Any file-tool write inside `.git` (hooks, config) asks the owner every time.
- **Risk from changes.** A file change touching IAM, security groups, firewall or network resources makes the Task MATERIAL with risk high; the contract must say `Risk: high` first. Documentation and shell commands never raise risk.
- **Plan checks.** Running a plan step's CHECK command exactly as written records its result on the current code. Completion needs every check passing after the last change, and no changed file outside the plan (documentation excepted).
- **Claims.** In a Task session, a reply that says pushed, merged, tests pass, plan ran, deployed, done, fixed or verified is blocked unless this session's tool output proves it; background commands prove nothing.
- **Citations.** Every cited `path/file:line` must exist in a repository the session worked in.
- **Reviewers.** A reviewer is a subagent whose type contains "review"; a name alone does not count. It is launched only after the plan checks pass, edits no files, and a review during which the repository changed does not count: the owner is told.
- **Requirement changes.** Editing or removing a requirement after the first change is reported as needing the owner's confirmation.
- **Cancelling** a Task asks the owner every time.
- **Sensitive actions** (cloud, cluster, production, data, credentials) ask the owner.

## Filling the contract
One item per line, in the template's sections:
- `Source:`, `Target:` (where the change lands), `Risk: low|high`.
- `## Requirements` — `- R1: "exact quote" — who, where`.
- `## Open questions` — `- Q1: question — ANSWER: answer, from whom` (or `- none`).
- `## Prior work` — `- finding — \`command\` or URL used to search`.
- `## Verified inputs` — `- I1: fact — EVIDENCE: \`command\` or URL` (or `- none`).
- `## Plan` — `- S1 [R1,R2]: action naming the files it changes — CHECK: \`command\` — EXPECT: observable result`. Every requirement is covered by a step; a check must test the change.
- `## Approvals` — actions that need the owner's yes, or `none`.

Ask the owner only for a real decision or a fact you cannot check.

## MATERIAL work
MATERIAL work (cloud, infrastructure, data, security, production, deployment) also gets an OpenSpec change (`/opsx:propose`, with a `## Verification` section, then `/opsx:apply`) and a foreground reviewer subagent ending with

```
REVIEW RESULT
Verdict:   approve | changes-required
Must-fix:  <N>
Reviewed:  <output of `groundwork task fingerprint`>
```

Fix every MUST FIX and get a fresh review; an edit plus a re-run is not a resolved finding. Then run `groundwork task complete <KEY>`. Documentation-only edits (Markdown and images under `docs/`, README.md, CHANGELOG.md) do not invalidate a review.

## Evidence
Follow `evidence-policy.md` and `architecture-quality.md`. Never present a hypothesis as a root cause; merged is not deployed; report failures word for word. On "continue this project", rebuild state from git, the task ledger, OpenSpec and the contract; memory and briefs are hints to verify.

## Switches
Each piece can be switched off for a trial with `GROUNDWORK_<PIECE>=off` in the environment: `CLAIMS`, `CONTRACT`, `DONE`, `RISK`, `REVIEW`, `SESSION_CONTEXT`. A switched-off piece logs what it would have done. The task CLI never honours these switches.
