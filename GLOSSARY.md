# Groundwork

The governance layer that makes Claude Code's engineering work accurate, evidence-backed and safe, underneath every task.

## Layers

**Core layer**:
The part of Groundwork that applies under every **Task**: accuracy, evidence and safety checks. This is what Groundwork versions ship.
_Avoid_: harness (too broad), framework

**Assistant layer**:
The daily-work layer built on top of the **Core layer**: intake from ticket and chat sources, the to-do list, parallel task sessions, generated status and notes. Not part of the core.
_Avoid_: Groundwork (when meaning this layer), automation

## Work

**Task**:
A unit of engineering work the owner hands over with a ticket key (a Jira key such as `COR-123`, or `FD-23453` for a Freshdesk ticket) in a prompt that asks for work, or with an explicit "task:". Only a **Task** goes through the **Contract** steps.
_Avoid_: job, ticket (the ticket is the **Task**'s source, not the **Task**)

**Request**:
Anything the owner asks that is not a **Task**: questions, explanations, quick lookups. Never gated.
_Avoid_: small task, ad-hoc task

**Contract**:
The written agreement for one **Task**: quoted requirements, answered questions, prior work, verified inputs and a plan whose every step has a check. It must be complete before the **Task** changes anything.
_Avoid_: brief, spec, plan (the plan is one part of the **Contract**)

**Claim**:
A statement in a reply that something happened or holds (pushed, merged, tests pass, plan ran, done, fixed, verified). A **Claim** needs real tool output behind it in the session.
_Avoid_: status, assertion

**Task ledger**:
The recorded evidence for one **Task**: checks run with their results, reviews, operations and PR links. The only basis for a **Status report**.
_Avoid_: log, history, notes

**Status report**:
A summary of where a **Task** stands, generated from its **Task ledger** and **Contract**. Anything not recorded shows as not recorded.
_Avoid_: update, progress note (when hand-written)

**Out-of-contract change**:
A change to a **Task**'s repository made while its **Contract** is incomplete, or during a review. It must be reported to the owner and explained or undone.
_Avoid_: violation, bypass

## Daily work

**Source**:
A place work arrives from: Jira, Teams chat or Freshdesk.
_Avoid_: inbox, channel, queue

**Intake**:
The owner-started read of every **Source** that produces the **Day list**.
_Avoid_: triage (triage is one step of **Intake**), sync, standup

**Intake item**:
One ticket, chat ask or chat question found by **Intake**. It becomes a **Task** when it carries a ticket key, or when it asks for a change and **Intake** hands it over as an explicit "task:"; otherwise it is a **Request**.
_Avoid_: item, work item, ticket

**Day list**:
The prioritised list of **Intake items** for one day, kept as that day's note in the work vault.
_Avoid_: to-do list, backlog, board

**Draft answer**:
An evidence-backed reply to a **Request** from a **Source**, written for the owner to copy and send. Never sent by Claude.
_Avoid_: response, reply (when meaning one Claude sent)

**Answers session**:
The one session per day that writes every **Draft answer**, kept apart from **Task** sessions.
_Avoid_: Q&A session, chat session

**Task session**:
The one isolated session that carries a single **Task**, started fresh from the **Day list** in its own worktree.
_Avoid_: agent, worker, job session

**PR set**:
All pull requests one **Task** produces, built in parallel and opened together for the owner's approval, then merged one at a time.
_Avoid_: batch, stack (a stack is PRs built on each other)

## Delivery

**Increment**:
One piece added to the **Core layer** or the **Assistant layer** at a time, tried by the owner before the next one starts.
_Avoid_: phase, milestone

**Trial**:
The owner trying an **Increment** in the trial setup on a real or sandbox **Task**, then deciding whether it stays.
_Avoid_: test (tests are automated; a **Trial** is the owner's judgment)

**Acceptance replay**:
Re-running a past **Task** that went wrong, in a sandbox, to decide whether a version is good enough for the owner's default setup.
_Avoid_: benchmark, A/B test
