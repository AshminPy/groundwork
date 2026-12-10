# FAQ

- [Installing and updating](#installing-and-updating)
- [Permissions](#permissions)
- [Approvals](#approvals)
- [Blocked tasks](#blocked-tasks)
- [Session management](#session-management)
- [Workflow tracker](#workflow-tracker)
- [Model routing](#model-routing)
- [Token usage](#token-usage)
- [Acceptance testing](#acceptance-testing)
- [Independent review](#independent-review)

## Installing and updating

**Which version should I install?**
The `v3.0.0-rc.2` tag. See the [Quickstart](QUICKSTART.md#2-install).

**Why must I not run `groundwork update`?**
It only knows stable releases. The newest is 2.7.0, so it would downgrade RC2. `groundwork update --check` changes nothing; on RC2 it prints `UNKNOWN`, which is expected. If you already ran it, [reinstall RC2](UPGRADE-ROLLBACK.md#if-you-ran-groundwork-update-by-mistake).

**Why do the docs in my checkout look different?**
The tag is older than this documentation. Read it on [`main`](https://github.com/AshminPy/groundwork).

**Will it overwrite my Claude Code setup?**
No. It adds its own entries and backs up `~/.claude` first. See [Existing Claude Code users](QUICKSTART.md#existing-claude-code-users).

## Permissions

**What asks for permission?**
Cloud and cluster changes, deletes outside the working folder, git commands that destroy history, credentials, and changes to Claude's settings. Reading, editing, testing, committing and pushing a feature branch do not. [Full list](PERMISSIONS.md).

**What is always refused?**
`sudo`, pushes to protected branches, forced pushes, and pull requests without the evidence they need.

**Can I use `bypassPermissions`?**
Do not. Groundwork's prompts are not verified in that mode.

**Does this make Claude safe to run unattended?**
No. Groundwork is not a sandbox. Keep production, destructive and credential work in sessions where you can answer prompts.

## Approvals

**How do I approve a plan?**
Claude shows it in Plan mode; choose approve. If no plan appears, press Shift+Tab to reach Plan mode and ask for it.

**I approved, but Claude is still refused. Why?**
The approval counts only when the plan named the task key and you approved it in Plan mode. Run this in your own terminal, inside the repository:

```bash
groundwork task approve COR-123
```

**Can Claude approve its own plan?**
No. That command is refused inside Claude Code.

**Why did my small request need a plan?**
A word such as "server", "deploy" or "token" made it material, or a standard task reached a sensitive operation. If that is wrong: `groundwork task cancel KEY`, then rephrase.

## Blocked tasks

**How do I see what is missing?**

```bash
groundwork task status COR-123
```

**How do I unblock it?**
Fix the cause, then `groundwork task block COR-123 --clear`.

**`complete` refuses. What now?**
It lists each missing item. The common ones:

| Message | Do this |
|---|---|
| note vault configuration | [Set up the notes folder](QUICKSTART.md#4-set-up-the-notes-folder), restart, and complete from inside Claude Code, not a plain terminal |
| no note reference recorded | Ask Claude to write the note, then `groundwork task note-ref KEY <path>` |
| verification has no passing run | `groundwork task check KEY -- <command>` |
| no verified independent review | Ask Claude to run the groundwork reviewer |
| no plan approval | [Approve the plan](#approvals) |
| an acceptance item is pending | [Run, observe or waive it](#acceptance-testing) |

**The pull request is refused: "no Groundwork task records this change".**
Pull requests from Claude need a tracked task. Name a key at the start of your prompt: `COR-123: …`.

## Session management

**Why was my prompt blocked with "one engineering task per session"?**
The session already owns another task. Open a new session with the command shown. Questions and corrections are never blocked.

**How do I resume tomorrow?**
Open a session in the same folder and type `continue COR-123`.

**Can I run several tasks at once?**
Yes: one session and one git worktree each. See [Coordination](COORDINATION.md).

**Does a new session lose context?**
Your chat, yes. The task, plan, evidence and brief are kept.

## Workflow tracker

**How do I open it?**
`/gw-status` in Claude Code.

**The pane is empty or missing.**
The session has no linked task (type `continue KEY`), or your Claude Code has no Mods support. `groundwork task status KEY` shows the same information.

**A step is ticked but not "verified".**
Claude reports it done, but no check proves it. That is normal for steps with no linked command.

**What does "stale" mean?**
The code changed after that check. Run it again.

## Model routing

**Does Groundwork change my model?**
No, by default. The `hybrid` option runs routine helper agents on Sonnet and never touches your main session or reviewers. It is experimental: [how to turn it on](USER-GUIDE.md#21-model-routing).

## Token usage

**What does Groundwork cost?**
The rule file and session summary are small. Plans and reviews of material work cost the most. The tracker, gates and telemetry make no model calls.

**How do I see usage?**
`groundwork usage --window 7d`.

**How do I use less?**
Use small tasks and fresh sessions, put ticket keys only on work you want tracked, and finish the change before asking for a review, because each new edit needs another one.

## Acceptance testing

**How is it different from the checks?**
Checks prove the code. Acceptance proves the result in the real environment, usually after the merge.

**How do I record one?**

```bash
groundwork task check COR-123 --observe A2 --evidence "staging dashboard: new service listed, 10:42"
```

**Can I skip one?**
Only you can, in your own terminal. The reason is kept, and the task finishes as `EXCEPTIONS`, not `VERIFIED`:

```bash
groundwork task waive COR-123 A2 "no staging environment this week"
```

**My change has no runtime behaviour.**
Write `- none: <reason>` under `## Acceptance`.

## Independent review

**When is it required?**
For material tasks, before the pull request and before DONE.

**Why must it run again after a tiny edit?**
A review covers an exact fingerprint. Any file change makes it stale, except changes inside `openspec/`.

**Does it replace my review?**
No. It is an AI reading the code. You still decide whether to merge.

**CI `review-check` fails on this repository. Why?**
The pull request description must end with the reviewer's `REVIEW RESULT` block for the current commit. See [Permissions](PERMISSIONS.md#what-the-pull-request-review-check-proves).
