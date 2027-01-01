# Design: the task ledger is the record of each tracked task

## Context

The ledger (`hooks/groundwork_tasks.py`, records under `$CLAUDE_CONFIG_DIR/groundwork/tasks/<repo>/`) recorded a task only for a ticket key or MATERIAL work (`intake`). Continuity across compaction came from the per-branch brief (`hooks/groundwork_brief.py`), which holds Claude-written sections but not the owner's words, and is keyed by branch. This change makes the ledger the one record of a tracked task and binds it to the session, not the branch.

## Hook documentation

- SOURCE https://code.claude.com/docs/en/hooks · read 2026-12-30 · CLAIM SessionStart `source` (and matcher) is one of `startup`, `resume`, `clear`, `compact`, `fork`; `additionalContext` is added to Claude's context; strings are capped at 10,000 characters.
- SOURCE https://code.claude.com/docs/en/hooks · read 2026-12-30 · CLAIM PreCompact receives `trigger` (`manual`/`auto`) and `custom_instructions`; it can block, and its stdout becomes instructions for the compaction summary. No `additionalContext` is documented for it, so it cannot inject context into the compacted conversation; injection after compaction is SessionStart with source `compact`.
- SOURCE https://code.claude.com/docs/en/hooks · read 2026-12-30 · CLAIM PreToolUse `hookSpecificOutput.additionalContext` is added alongside the tool result; Stop `decision: "block"` with `reason` keeps Claude working, and `stop_hook_active` marks a continuation.

## Decisions

DECISION            Bind in the existing PreToolUse handler of `hooks/groundwork_task_gate.py`, before its permission checks, wrapped so a binding failure never decides a call.
EVIDENCE            PreToolUse is already registered with matcher "" (`scripts/merge_settings.py:97`); `on_pre` is where every Edit/Write/Bash passes.
WHY                 "Before the first material modification" can only be met before the tool runs. Rejected: PostToolUse (after the change); UserPromptSubmit (cannot know whether the turn will change anything, and would track conversations).
TRADEOFFS           A call the owner then declines may still have recorded a task. One extra `git rev-parse` per Edit/Bash.
VALIDATION METHOD   `tests/test_task_continuity.py` (first edit binds, reads record nothing).
UNCERTAINTY         None material.

DECISION            "State-changing command" is decided structurally: every parsed segment (and substitution) must be a known reader (`ALWAYS_RO`, `PROTECTED_READERS`, `_reads_only` for git/sed/find/sort, `gh … view|list|status|diff|checks`, `openspec list|show|status|validate`, and Groundwork's own task CLI, which records work through its own checks) with no file redirect. Anything else, including an unparsable command, changes state.
EVIDENCE            Reuses the gate's parser `split_segments` and its reader sets (`hooks/groundwork_task_gate.py`).
WHY                 Fails toward tracking: an unknown command records a small task rather than leaving work untracked. Rejected: a keyword list of writers (misses unknown programs).
TRADEOFFS           A test run (`python3 -m pytest`) counts as a change and binds a task.
VALIDATION METHOD   Unit cases in `tests/test_task_continuity.py`.
UNCERTAINTY         None.

DECISION            Owner prompts are kept from UserPromptSubmit: added to the bound task, or held as up to 5 pending prompts per session (`$CLAUDE_CONFIG_DIR/groundwork/state/prompts/<session>.json`, owner-only) until the first change binds a task.
EVIDENCE            The turn-marker precedent `_turn_marker` in `hooks/groundwork_shared.py` keeps per-session state under `groundwork/state/`.
WHY                 The prompt that asks for the work arrives before the first change. Rejected: reading the transcript at PreToolUse (its format is not a stable interface).
TRADEOFFS           Pending prompts of a read-only session stay on disk up to 8 days (the turn markers' retention).
VALIDATION METHOD   Verbatim, truncation-marker and drop-counter cases in `tests/test_task_continuity.py`.
UNCERTAINTY         None.

DECISION            The next-step ask and the reload live in the existing Stop and SessionStart handlers of `hooks/groundwork_brief.py`, calling ledger functions.
EVIDENCE            The brief hook is already registered for SessionStart, PreCompact and Stop (`scripts/merge_settings.py:110-114`) and has the ask-once markers (`asked_marker`, `mark_asked`).
WHY                 Reuses the registered events and the ask-once logic; no new hook registration. When a task is bound, the brief no longer asks for Goal/Next step (the task holds them), so there is one ask.
TRADEOFFS           The brief hook now imports the ledger (lazily, fail-open).
VALIDATION METHOD   Stop and SessionStart cases in `tests/test_task_continuity.py`; `tests/test_task_brief.py` unchanged and passing.
UNCERTAINTY         The hook docs do not say whether `resume` keeps the session id: RUNTIME VALIDATION REQUIRED (retirement criterion 3).

DECISION            Binding never waits long and never mis-binds: the already-bound check runs without the lock; a new binding waits at most 2 s for the ledger lock, then skips (stderr note). Commands within 30 minutes after a session's task closed (archive, commit, push) do not record a new task; a file change does. The task CLI's intake id `cli` is never a bindable session, and only a keyless `first-change` task is escalated by a keyless MATERIAL prompt.
EVIDENCE            Independent review of 0fa827d (3 MUST FIX): `tests/test_task_lifecycle.py` "the archive command itself does not prompt" failed; `locked()` used a blocking `flock` while PreToolUse has a 10 s budget with failure handling "block" (`scripts/merge_settings.py` TASK_GATE_EVENTS); `groundwork task intake` passes `session_id="cli"` for every call.
WHY                 A binding is bookkeeping and must never decide or delay a tool call beyond its budget.
TRADEOFFS           A Bash-only follow-up task started within 30 minutes of closing one is recorded at its first file change, not its first command.
VALIDATION METHOD   `test_review_regressions` in `tests/test_task_continuity.py`.
UNCERTAINTY         None.

DECISION            The brief import after a new binding (and on reload) also waits at most 2 s for the ledger lock and is retried at the next reload when busy. A keyless MATERIAL prompt escalates the session's first-change task only when no MATERIAL task is open; with one open, the prompt is more of that task, as before. Running the task CLI never binds.
EVIDENCE            Second independent review of 85e6bf5 (2 MUST FIX), reproduced: a lock taken right after the task was recorded held one PreToolUse for 15.5 s through `migrate_brief`; `groundwork task intake` of MATERIAL work in a bound session, then a keyless MATERIAL prompt, left two MATERIAL tasks.
WHY                 Every lock PreToolUse takes must be bounded; one piece of work must stay one task with one OpenSpec change.
TRADEOFFS           A busy ledger at binding leaves the brief unimported until the next reload.
VALIDATION METHOD   `test_second_review_regressions` in `tests/test_task_continuity.py` (its duplicate-task checks fail on 85e6bf5).
UNCERTAINTY         None.

DECISION            Each session records one active task per repository (`active/<session>.json` inside the protected ledger directory). It changes only on explicit work intent (the key starts the prompt or a clause, or follows continue, resume, back to, switch to or work on) or through `groundwork task select KEY`, which the PreToolUse hook records for the session; a key that is only mentioned neither selects nor escalates a ticket, and the prompt is routed as keyless work (owner decision, Option A) and when the first change records a GW task; the reload and new instructions use it, never the last-written task. Prompts staged before binding carry the session id, are taken by whichever task the session selects, live in a directory file tools may not write, and are shown on reload as context, never as approval. Binding has a 3 s total budget inside PreToolUse (SIGALRM where available), the brief import moved out of PreToolUse to the compact/resume reload, and the prompt hook's instruction write waits at most 2 s, keeping the prompt pending when busy. After a task closes, only commit, push, tag, archive or pull-request commands skip recording a new task. A brief is imported only when it names this task's key and no other (the snapshot's session line is rewritten at every Stop, so it is no identity); a finished workflow's brief is never imported. The reload keeps the next step and an excerpt of the latest instruction, with a pointer to the full record, before any optional field.
EVIDENCE            ChatGPT independent review of c401ac4 (5 MUST FIX), each reproduced against the code, then Opus reviews of 7c096de (2 MUST FIX: a mention rebound the session; Stop rewrote the brief's session stamp) and bd8f229 (2 MUST FIX: a mention still escalated another ticket; "continue KEY" did not switch), all reproduced: `bound_task` chose by `updated_at`; `migrate_brief` read the brief by path only; first-change binding ran git and two lock waits before the permission decision; `reload_context` placed 600-character goal and next step before the instructions; `state/prompts/` was outside the file-tool deny.
WHY                 The task the owner selected must stay selected; a hook that can block every call must leave time for the decision; owner words must come only from the owner's prompt hook.
TRADEOFFS           A brief that names no key is no longer imported (it still loads as the brief, unchanged). Binding that runs over its budget leaves the call unbound until the next change. Without SIGALRM (Windows) the budget is the per-step bounds only.
VALIDATION METHOD   `test_chatgpt_review_regressions` in `tests/test_task_continuity.py`, including a fake git that sleeps 6 s on every call with the ledger lock held.
UNCERTAINTY         Live compact/resume in a real Claude Code session is still RUNTIME VALIDATION REQUIRED.

DECISION            Third independent review of 94ea466 (3 MUST FIX): a selected task that closed leaves the session with no task, never on an older one (the newest-created fallback applies only when no selection was ever recorded); `select_task` reports success, the gate says when a selection was not recorded, and the switching prompt then waits for the selected task instead of landing on the previous one; a prompt deferred while the ledger was busy carries its task key and creation time and is drained only into that task instance (at its next prompt, change, selection or reload, which shows it when still busy); a brief is never imported when the key had an earlier, closed task.
EVIDENCE            ChatGPT review on #141 (comment 8234858884); each finding reproduced by `test_third_review_regressions` failing 12 checks on 94ea466 and passing after the fix.
WHY                 An explicit selection is the owner's choice; falling back or reassigning work silently breaks it. A reused key cannot prove which task a legacy brief belongs to.
TRADEOFFS           After the selected task closes, the next change records a new GW task even when an older task is still open; `continue KEY` or `groundwork task select KEY` returns to it. A legacy brief on a reused key stays unimported.
VALIDATION METHOD   `test_third_review_regressions` in `tests/test_task_continuity.py`.
UNCERTAINTY         Live compaction and resume in Claude Code remain runtime validation.

DECISION            Fourth independent review of 126f5ea (2 MUST FIX): on compact and resume, a branch brief that is not the one imported into the bound task (compared by path, so another branch's brief counts too) is named as history only, never rendered (its goal, next step and decision log stay out of the context; the file is kept); a failed prompt switch leads every message of that prompt with a NOT selected notice naming the selection that stays and the retry command; `select_task` checks under one ledger lock that the task is still open, then binds and records the selection, and reports failure otherwise.
EVIDENCE            ChatGPT review on #141 (comments 8238596271 and 8239884853); each finding reproduced by `test_fourth_review_regressions` failing 7 checks on 0265723 and passing after the fix.
WHY                 For a bound session the ledger is the task's record; a brief that is not part of it would bring back another task's next step. A switch that silently failed would record the owner's next work on the previous task.
TRADEOFFS           A bound session no longer sees a keyless or unrelated branch brief on reload; it is named and can be read on request. An unbound session still loads the brief as before.
VALIDATION METHOD   `test_fourth_review_regressions` in `tests/test_task_continuity.py`.
UNCERTAINTY         Live compaction and resume in Claude Code remain runtime validation.

DECISION            Fifth independent review of 738cb39 (2 MUST FIX): on compact and resume the imported brief is rendered only while its written sections still name the bound task and no other, so a brief another task rewrote at the same path is named as history only; a task reload never injects the branch decision log, whose entries carry no task; a failed selection keeps the requested task's key and instance on the held instruction even when that task closed during the selection, so no other task drains it, and Claude is told the task closed and needs an explicit reopen.
EVIDENCE            ChatGPT review on #141 (comment 8243962504); each finding reproduced by `test_fifth_review_regressions` failing 9 checks on 738cb39 and passing after the fix.
WHY                 A path names a branch's brief, not a task: another task on the same branch can rewrite the file. An unbound held entry is drained by whichever task records next, which would move the owner's words to the wrong task.
TRADEOFFS           A reload no longer shows the branch decision log (its decisions were imported into the task, and the log is named by path at a fresh start). An instruction held for a closed task stays with that instance; after a reopen the owner repeats it if it still applies.
VALIDATION METHOD   `test_fifth_review_regressions` in `tests/test_task_continuity.py`.
UNCERTAINTY         Live compaction and resume in Claude Code remain runtime validation.

## Architecture checks

- Likely to change: caps (module constants in `groundwork_tasks.py`) and the read-only command sets.
- Another repository or session: the ledger is per repository; binding is per session id, and a task can hold several sessions.
- Dependency failure: ledger or brief unreadable → binding, ask and reload are skipped (fail-open); the gate's permission checks are unaffected.
- Operator view: `groundwork task show KEY` lists instructions, fields, dropped counts and sessions.
- Security boundary: the ledger stays writable only by Groundwork (file tools denied, the task CLI exempt); prompt text is stripped of control and bidi characters before it is stored or injected.
- Rollback: revert the commit; existing task records stay readable (new fields are optional).
- Scale and cost: one ledger directory scan per first change; reload is bounded at 1024 characters.

## Retirement criteria

The brief, investigation file and decision log are retired in a later change only after all of these pass:
1. Migration tests: every brief section the brief hook loads today (Goal, Decisions, Verified facts, Rejected, Next step) has a ledger field and is imported, with tests.
2. Compatibility tests: `tests/test_task_brief.py`, `tests/test_task_lifecycle.py` and `tests/test_task_continuity.py` pass with the brief hook reading only from the ledger.
3. A real recovery check: in a live session, a bound task survives a real `/compact` and a real `claude --resume`, and the reloaded context names its next step and the owner's latest instruction.

## Verification

- `python3 tests/test_task_continuity.py`
- `python3 tests/test_task_brief.py`
- `python3 tests/test_task_lifecycle.py`
- `openspec validate core-task-continuity --strict`
