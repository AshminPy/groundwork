# War Room

A local group chat between you and several real Claude Code sessions, one per engineering role, for brainstorming
and validating a design before it is decided. Source: [`warroom/server.py`](../warroom/server.py),
[`warroom/index.html`](../warroom/index.html), [`warroom/roles.json`](../warroom/roles.json). Tests:
`tests/test_warroom.py`. Decision record: design.md D9 in
[`openspec/changes/gw-1-groundwork-unified-cloudops-platform-engineering/`](../openspec/changes/gw-1-groundwork-unified-cloudops-platform-engineering/).

Contents: [Status](#status) · [Why](#why) · [How it works](#how-it-works) · [Use it](#use-it) · [Roles](#roles) ·
[Storage](#storage-and-lifecycle) · [Troubleshooting](#troubleshooting) · [Security and limits](#security-and-limits)

## Status

| Capability | Status | Evidence |
|---|---|---|
| Chat server, page, sequential moderator, @mentions, follow-up cap, finalize to a DECISION record, stop | IMPLEMENTED+VERIFIED | `tests/test_warroom.py` (stub `claude` binary) |
| Real roles as `claude -p` sessions under your login | VERIFIED once, live, with two roles (before the QA allow list was narrowed) | manual smoke room on 2026-11-30 |
| Plan step `f3-transport-decision` (owner approval of the transport choice) | WAITING ON OWNER | `groundwork workflow status`; tasks.md F.3 |
| Packaged by `install.sh` | PLANNED (E.4) | runs from the repository checkout |

## Why

| Problem | What the War Room does |
|---|---|
| One model's view of a design, unchallenged | several roles (architect, security, SRE, developer, QA) answer and challenge each other |
| A discussion that ends without a record | Finalize asks the lead role for a DECISION record with evidence, tradeoffs, dissent and open questions |
| Agent tooling that needs an API key | each role is the unmodified `claude` CLI under your existing login (owner decision: Claude Code sessions, not the Agent SDK) |

## How it works

```mermaid
sequenceDiagram
    participant O as Owner (browser)
    participant S as warroom/server.py (127.0.0.1)
    participant M as Moderator (one worker)
    participant C as claude -p (one session per role)
    O->>S: POST /api/message (token, Origin, Host)
    S->>M: queue each @mentioned role (or every role)
    loop one role at a time
        M->>C: new messages since this role's last turn (--session-id first, then --resume)
        C-->>M: reply (JSON)
        M->>S: append to messages.jsonl
        M->>M: queue roles this reply @mentions (at most 4 follow-up rounds)
    end
    O->>S: POST /api/finalize
    M->>C: lead role writes the DECISION record
    C-->>S: decision.md
```

- Replies run one after another, so each role sees what the previous one said.
- A role only receives the messages it has not seen; its own session keeps the earlier context.
- Each turn runs with `GROUNDWORK_WORKER=1`, so the role session does not create a Groundwork task.
- A role's reply loses the harness's `Harness metadata` trailer before it is posted.
- A role that fails or exceeds 600 s posts a `could not reply` line; the room continues.

## Use it

```bash
cd <your repository>                      # the roles read this repository, read-only
python3 <groundwork>/warroom/server.py --topic "Cache for the checkout API" --task PRJ-7
# War Room room-20261130-101500: http://127.0.0.1:8770/   (room files: <ledger>/warroom/room-...)
```

| Flag | Default | Meaning |
|---|---|---|
| `--topic` | empty | shown to every role; can be changed on the page |
| `--room` | `room-<UTC time>` | reuse an id to continue a room (sessions and messages are reloaded) |
| `--task` | empty | task key the room belongs to |
| `--port` | `8770` | `0` picks a free port |
| `--roles` | `warroom/roles.json` | your own role file |

On the page: type a message (address roles with `@Architect`, `@Security`, ...; no mention asks everyone),
**Finalize** for the decision record, **Stop** to drop queued replies. Tests use `GROUNDWORK_CLAUDE_BIN` to point at a stub.

## Roles

`roles.json` holds `lead` and a list of roles: `id` (lowercase), `name`, `color`, `model`, `focus`,
`permission_mode`, optional `allowed_tools`.

| Role | Model | Permission mode | Can do |
|---|---|---|---|
| Architect (lead) | opus | `plan` | read the repository |
| Security, SRE, Developer | sonnet | `plan` | read the repository |
| QA | sonnet | `dontAsk` + `allowed_tools` | Read/Grep/Glob and four exact commands: `git status`, `git diff`, `git diff --stat`, `git log --oneline -20` |

## Storage and lifecycle

```
<config dir>/groundwork/tasks/<project key>/warroom/<room id>/
├── room.json        topic, task, each role's session id and last-seen message
├── messages.jsonl   append-only chat
└── decision.md      written by Finalize
```

Rooms are kept until you delete them. The role sessions are ordinary Claude Code sessions in your transcript history.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `run the War Room from inside a git repository` | start it from a repository checkout |
| `<Role> could not reply: ...` | the role's `claude -p` failed: check `claude` is on `PATH` and logged in; the message carries the last 300 characters of its error |
| `no reply within 600 s` | the role took too long; ask again or narrow the question |
| `403 forbidden` from a script | POSTs need the page token, a same-origin `Origin` and a `127.0.0.1`/`localhost` `Host` |
| Stray Groundwork task created by a role | a role session ran without `GROUNDWORK_WORKER=1`; the server sets it, so check you run this repository's `server.py` |

## Security and limits

- Binds `127.0.0.1` only. Every request checks `Host`; every POST also checks a per-process token
  (`compare_digest`) and `Origin`, after reading a body of at most 16 000 bytes. `GET /api/room` needs no token:
  any local process can read the chat.
- The token is embedded in the page, so any local process that can fetch the page can post. This protects against
  other websites, not against local software.
- Brainstorming roles run in `plan` mode and change nothing. QA runs in `dontAsk` mode: any tool or command not on its
  allow list is refused. The allow list holds exact commands only, because a wildcard rule such as `Bash(git diff*)`
  also permits `--output=<file>` (a write) and `Bash(python3 tests/*)` permits `python3 tests/../any.py`.
- To let QA run tests, add each test as an exact rule (`Bash(python3 tests/test_api.py)`). Tests execute repository
  code, and QA reads text from the repository and the other roles, so do this only for a repository you trust.
- Every role can read any file your account can read (plan mode and `Read` are not limited to the repository).
- Roles must not print secrets (in their instructions); nothing enforces that beyond your normal Claude Code permissions.
- Every role uses your subscription quota; a busy room with follow-ups costs several turns per message.
