# Decision records

A decision record keeps what was decided on a task, what was rejected, what the task is waiting on and the standing
rules. It lives outside the session, so a long wait, a compaction or a new session cannot lose it. Hooks enforce
it; nothing depends on Claude remembering.

Code: `hooks/groundwork_decisions.py` (hook and CLI). Tests: `tests/test_decision_records.py`.

## The record

One Markdown file per task key: `<KEY> - <short title> - decisions.md`.

| Setting (`decision_records` in `~/.claude/groundwork/config.json`) | Default |
|---|---|
| `work_dir` | `~/.claude/groundwork/decisions` |
| `personal_dir` | `~/.claude/groundwork/decisions` |
| `work_roots` | `[]`: a session whose folder is under one of these uses `work_dir`, otherwise `personal_dir` |

`GROUNDWORK_DECISIONS_DIR` replaces both folders with one. `GROUNDWORK_DECISIONS=off` turns every part off.

Frontmatter: `task_id`, `title`, `status` (open, waiting, closed), `waiting_on`, `waiting_since`, `jira`, `repos`,
`task_note`, `last_updated` (UTC, set whenever Claude updates the record).

Sections:

| Section | Written by | Rule |
|---|---|---|
| Current state | `state` | replaced each time |
| Decisions | `add … decision` | `D-n`, append-only; replace one with `--supersedes D-n` |
| Rejected (do not re-propose) | `add … rejected` | `R-n`, append-only |
| Waiting on | `waiting` | replaced; `--clear` empties it |
| Standing rules | `add … rule` | `S-n`, append-only |

## The task key

A key in the branch name wins when it is written in capitals (`feat/COR-12850-fix`). A lower-case one
(`feat/cor-12850-fix`) counts only when the key already has a record or a task in the repository's ledger, so
branches such as `bump-node-18` or `feat/k8s-1` are not tickets. Otherwise the latest key a prompt in this session
named as work (`COR-12850: …`, or an engineering request that names it). A question that only mentions a key does
not count.

## What the hooks enforce

| # | When | What happens |
|---|---|---|
| 1 | Stop | A turn on a task key with no record is blocked once, with the `create` command. |
| 2 | SessionStart (startup, resume, clear, compact), and the first prompt naming a key | The record loads as context: Rejected first, then Standing rules, Waiting on, Current state, latest decisions. |
| 3 | PreToolUse | `groundwork decision add`, and any Claude Edit/Write of a record, ask the owner through Claude Code's permission prompt. An edit that changes or removes an existing `D-`, `R-` or `S-` entry is denied. |
| 4 | PreToolUse | `git push` and `gh pr create/new/edit/merge/comment/review/close/ready` are denied when the record is missing or was last updated before the owner's latest message. The denial lists Rejected, Waiting on and Standing rules. A closed record does not gate. |
| 5 | `/decision` | Create a record, or draft an entry, get the owner's approval, then append it with a timestamp. |
| 6 | PostToolUse | After an approved Claude edit of a record, `last_updated` is stamped. |
| 7 | Brief and task note | The branch brief's snapshot lists `decision record: <path>`. `create --task-note PATH` links the record and the note both ways. |

`create` refuses a record folder or `--task-note` inside Claude Code's configuration (`~/.claude` or
`CLAUDE_CONFIG_DIR`), except `groundwork/decisions`: the CLI runs without a permission prompt, so it never writes
hooks, settings, commands or Groundwork's playbooks.

Text written through the CLI (`add`, `state`, `waiting`, titles) has secret-shaped values redacted; when the redactor
cannot be loaded the CLI refuses to write.

The hook's own write (stamping `last_updated` after an approved edit) needs no approval. `create`, `state`, `waiting`
and `close` are bookkeeping and do not ask. Any update after the owner's latest message unlocks step 4.

## CLI

```bash
groundwork decision create COR-12850 --title "Replication setup" [--jira URL] [--task-note PATH] [--work|--personal]
```

```bash
groundwork decision add COR-12850 rejected "Debezium: no Oracle licence (https://…)"
```

```bash
groundwork decision state COR-12850 "Schema sent to the DBA team; plan unchanged"
```

```bash
groundwork decision waiting COR-12850 "DBA team — schema approval"
```

Also `waiting KEY --clear`, `close KEY`, `show KEY`, `path KEY`, `list`.

## Limits

- Not a sandbox: a program such as Python writing the file is not inspected, as with the task gate.
- Only `git push` and `gh pr` are gated. Jira, chat, email and other outward actions are not.
- Waits are recorded by hand (`waiting`), and records are closed by hand (`close`).
- The per-tool checks run inside the task gate, so `GROUNDWORK_TASK_GATE=off` also turns them off.
- Text is redacted with the copilot redactor; a secret with no recognisable shape can survive.
