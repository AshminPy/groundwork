# User guide

Every Core capability in Groundwork `3.0.0-rc.3`: how it works, an example, its commands, why it helps and where it stops. New here? Do the [Quickstart](QUICKSTART.md) first.

**Status words.** *Enforced*: a hook blocks the action. *Implemented*: works, but blocks nothing. *Advisory*: guidance Claude is asked to follow. *Experimental*: off by default. *Unverified* and *future* items are [listed at the end](#unverified-and-future).

| Getting started | Planning | Safety | Evidence | Working day to day |
|---|---|---|---|---|
| [1 Installer](#1-installer-and-health-checks) | [4 Intake](#4-task-intake-and-ledger) | [8 Prompts](#8-permission-prompts) | [11 Checks](#11-checks-and-evidence) | [17 Blockers](#17-blockers) |
| [2 Core rule](#2-core-rule-and-task-sizing) | [5 OpenSpec](#5-openspec-plans) | [9 Push guard](#9-protected-branch-push-guard) | [12 Review](#12-independent-review) | [18 Tracker](#18-workflow-tracker) |
| [3 Skills](#3-on-demand-skills) | [6 Approval](#6-plan-approval) | [10 Fail-closed](#10-fail-closed-hooks) | [13 PR gates](#13-pull-request-and-push-gates) | [19 Continuity](#19-continuity-between-sessions) |
| | [7 One task](#7-one-task-per-session) | | [14 Cross-repo](#14-cross-repository-tasks) | [20 Handover](#20-subagent-handover) |
| | | | [15 Acceptance](#15-acceptance-tests) | [21 Routing](#21-model-routing) |
| | | | [16 Completion](#16-completion-and-outcomes) | [22 Telemetry](#22-usage-telemetry-and-dashboard) |
| | | | | [23 Scope and notes](#23-scope-warnings-and-task-notes) |

Two terms used throughout:

- **Task key**: a ticket-style name such as `COR-123`. Groundwork creates `GW-1`, `GW-2`… when you give none.
- **Material task**: higher-risk work. Groundwork decides from words in your prompt about cloud, infrastructure, data, security, production or deployment. Everything else is a **standard** task.

---

## 1. Installer and health checks

**Status:** Implemented.

- **How it works:** `setup.sh` backs up `~/.claude`, installs the plugin, rule and hooks, adds its entries to `settings.json`, and verifies the result.
- **Example:** after a Claude Code update something feels off. `groundwork doctor` shows a `FAIL` row naming the missing file.
- **Commands:** `./setup.sh`, `./setup.sh --verify`, `./setup.sh --doctor`, `groundwork doctor`, `groundwork version`.
- **Benefit:** safe to re-run, and a broken install is visible.
- **Limits:** does not install Claude Code. `groundwork update` installs stable releases only and refuses to go back to an older one; release candidates are installed from their tag.

## 2. Core rule and task sizing

**Status:** Advisory.

- **How it works:** one short rule file ([rules/core.md](../rules/core.md)) loads in every session. It tells Claude to size the work, label claims (VERIFIED, INFERENCE, UNKNOWN…), ask only when it matters and lead replies with the result.
- **Example:** "Why is the build slow?" gets an answer that separates what Claude measured from what it guesses.
- **Commands:** none; always on.
- **Benefit:** consistent, honest answers at a small context cost.
- **Limits:** guidance. Claude can still get it wrong, and the hooks below do not check tone or labels.

## 3. On-demand skills

**Status:** Advisory.

- **How it works:** six procedures load only when needed. The prompt hook may suggest one (`[Groundwork] Route: …`).
- **Commands:**

| Skill | Use it for |
|---|---|
| `/groundwork:clarify` | A request that could mean two different things |
| `/groundwork:plan` | Planning a change |
| `/groundwork:reason` | Investigations, comparisons, recommendations |
| `/groundwork:validate` | Proving a change works |
| `/groundwork:debug` | Something broken, failing or slow |
| `/groundwork:status` | Where a task stands |

- **Example:** `/groundwork:debug the nightly export fails with a timeout`.
- **Benefit:** repeatable methods without filling every session with instructions.
- **Limits:** guidance, not enforcement.

## 4. Task intake and ledger

**Status:** Implemented.

- **How it works:** a hook reads each prompt. Engineering work with a ticket key, or material work without one, becomes a task stored outside your repository in `~/.claude/groundwork/tasks/`. Material work without a key is recorded when the first change is made.

| You type | Result |
|---|---|
| `How does the cache work?` | Question. Not tracked. |
| `Fix the typo in the README` | Small, no key. Not tracked. |
| `COR-12: fix the typo in the README` | Standard task |
| `COR-13: add a subnet for the staging cluster` | Material task, with a plan required |

- **Commands:** `groundwork task list`, `groundwork task show COR-12`, `groundwork task intake "<description>"` (record something it missed), `groundwork task cancel COR-12`.
- **Benefit:** work survives restarts and has one honest record.
- **Limits:** based on keywords, so it can miss risky work or over-classify harmless work. Cancel a wrong one.

## 5. OpenSpec plans

**Status:** Implemented.

- **How it works:** a material task gets an [OpenSpec](https://github.com/Fission-AI/OpenSpec) change in `openspec/changes/<key>-<name>/`: why, design, requirements and a checklist. Groundwork reads these files as the plan.
- **Example:** a `tasks.md` Groundwork understands:

```markdown
## 1. Build
- [ ] 1.1 Add the validator `pytest -q tests/test_validator.py`
- [ ] 1.2 Document it (after: 1.1)

## Verification
- `pytest -q tests/test_validator.py`

## Outcome
pr: merged

## Acceptance
- none: no runtime behaviour
```

- **Commands:** `/opsx:propose`, `/opsx:apply`, `/opsx:archive` in Claude Code (run `openspec init --tools claude` once per repository if they are missing); `openspec validate <change> --strict`.
- **Benefit:** the plan is a reviewable file, not chat history.
- **Limits:** adds an `openspec/` folder to the repository. To keep it out, [use an OpenSpec store](TASK-LIFECYCLE.md#keeping-openspec-files-out-of-the-repository-opt-in).

## 6. Plan approval

**Status:** Enforced, for material tasks.

- **How it works:** until you approve, Claude's edits, commits, pushes and pull requests are refused. Reading and editing the plan itself are allowed. Claude cannot approve for you.
- **Example:** Claude shows a plan naming `COR-13`. You approve it in Plan mode. Work starts.
- **Commands:** Shift+Tab switches to Plan mode. Fallback, in your own terminal inside the repository: `groundwork task approve COR-13`; undo with `groundwork task approve COR-13 --revoke`.
- **Benefit:** nothing risky starts before you have seen the plan.
- **Limits:** lasts until you cancel, revoke or re-approve, and covers only the repositories the plan lists. Programs Claude runs are not inspected for hidden edits.

## 7. One task per session

**Status:** Enforced.

- **How it works:** a session owns the task it started. A prompt that starts a different engineering task is blocked, with a command to open a new session.
- **Example:** working on `COR-13`, you type `COR-14: rotate the certificates`. It is refused. `How does COR-14 relate?` is answered normally.
- **Commands:** `continue COR-13` in a new session resumes that task.
- **Benefit:** approvals and evidence from one task can never be used for another.
- **Limits:** separates records and files only, not credentials or cloud access. See [Coordination](COORDINATION.md) for parallel work.

## 8. Permission prompts

**Status:** Enforced, in every repository, with or without a task.

- **How it works:** routine work runs. Before sensitive actions, Claude Code's normal permission prompt appears and says what, where, whether it can be undone and why: cloud and cluster changes, credentials, and changes to Claude's own settings. Google Cloud changes are refused. Deletes that can lose work go through a guarded command that backs up first.
- **Example:** Claude runs `terraform apply` on an AWS folder. You see a prompt. Refuse, and Claude must find another way.
- **Commands:** none; answer the prompt. While one waits, the tracker shows it.
- **Benefit:** ordinary work flows; risky work stops for you.
- **Limits:** not a sandbox. A script can call an API the hook cannot see. With nobody to answer (`claude -p`), the action is denied. Full list: [Permissions](PERMISSIONS.md).

## 9. Protected-branch push guard

**Status:** Enforced.

- **How it works:** refuses pushes to `main`, `master`, `production`, `prod` and `release`, and any forced push.
- **Example:** `git push` while on `main` is refused. Claude makes a branch and opens a pull request.
- **Commands:** none.
- **Benefit:** no accidental direct push.
- **Limits:** reads command text, so it is a second line of defence. Also protect the branch on GitHub.

## 10. Fail-closed hooks

**Status:** Enforced on Claude Code 2.1.295 or newer.

- **How it works:** if a mandatory safety hook crashes, times out or prints nonsense, the action is blocked instead of allowed. A check at session start warns about broken hooks.
- **Example:** Python is uninstalled. Claude's next command is blocked with a message to run `groundwork doctor`.
- **Commands:** `groundwork doctor`.
- **Benefit:** a broken guard is not a silent open door.
- **Limits:** covers the push guard, the task gate and the finishing check. Recording-only hooks fail open. If all hooks are disabled in settings, nothing runs.

## 11. Checks and evidence

**Status:** Enforced, for tasks whose plan declares checks.

- **How it works:** the plan lists commands under `## Verification`. Results are tied to a **fingerprint** of the code. Change a file and earlier results become stale; a check that names its files (`(paths: api/)`) goes stale only for those and for files no check covers.
- **Example:** `groundwork task check COR-13 -- pytest -q` runs the check and records pass or fail.
- **Commands:** `groundwork task check KEY -- <command>`, `groundwork task fingerprint`.
- **Benefit:** "tests pass" refers to this code, not an older version.
- **Limits:** covers repository files only, not cloud state, credentials or installed copies. Untracked files count. Run each check on its own; `cmd1; cmd2` is not recorded.

## 12. Independent review

**Status:** Enforced, for material tasks.

- **How it works:** the read-only `groundwork:reviewer` agent, which did not write the code, checks it against the requirements. It must report `Must-fix: 0` for the current fingerprint.
- **Example:** the review finds a missing error case. Claude fixes it, re-runs the affected checks and asks a fresh reviewer, who looks only at the fix unless it touches hooks, permissions, gates or installation. This goes on without you while each round makes progress; [when it does not](TASK-LIFECYCLE.md#limits), the task is blocked for your decision.
- **Commands:** ask Claude to "run the groundwork reviewer".
- **Benefit:** a second pair of eyes before your own.
- **Limits:** it is also an AI model and can miss things. Each round costs tokens. It cannot run commands.

## 13. Pull request and push gates

**Status:** Enforced inside Claude Code.

- **How it works:** `gh pr create` is refused unless the task's checks passed and, for material work, the review is clean for that exact commit. New pushes to an open recorded pull request are checked the same way.
- **Example:** Claude edits a file after the review. The pull request is refused until the checks and one new review pass.
- **Commands:** `gh pr create`, on its own, after commit and push.
- **Benefit:** what you are asked to merge is what was tested.
- **Limits:** needs a tracked task, so use a ticket key. Does not cover pull requests you open yourself outside Claude. Groundwork never merges for you.

## 14. Cross-repository tasks

**Status:** Enforced.

- **How it works:** one plan can cover several repositories. Each check names its repository, and each pull request is gated only by its own checks.
- **Example:**

```markdown
## Verification
- `pytest -q`
- `terraform validate` (repo: my-org/infra)

## Outcome
pr: merged
pr: my-org/infra
```

- **Commands:** as above, run from the right checkout.
- **Benefit:** one task, honest evidence per repository.
- **Limits:** a declared repository with no checks of its own is refused. [Details](TASK-LIFECYCLE.md#tasks-that-span-repositories).

## 15. Acceptance tests

**Status:** Enforced, for material tasks approved on RC2. The gate is built and tested; it is still [being proven in the pilot](#unverified-and-future).

- **How it works:** the plan's `## Acceptance` section lists what must be true in the real environment. Every item must pass, be observed, or be waived by you. Items only you can do are marked `by: owner` in the plan and done in one session after the merge.
- **Example:**

```markdown
## Acceptance
- A1 The service answers
  - req: R1
  - run: `curl -s https://staging.example.com/health`
  - expect: /ok/
- A2 The dashboard shows the new service
  - req: R2
  - observe: the staging dashboard lists the service
```

- **Commands:** `groundwork task check KEY -- <command>` for `run:` items; `groundwork task check KEY --observe A2 --evidence "<where you looked and what you saw>"`; `groundwork task acceptance-report KEY`. Yours only, in your own terminal: `groundwork task waive KEY A2 "<reason>"`.
- **Benefit:** "done" means it works where it matters.
- **Limits:** an observation is trusted, not re-checked. Manual cloud changes do not make a result stale. Documentation-only work writes `- none: <reason>`.

## 16. Completion and outcomes

**Status:** Enforced.

- **How it works:** `complete` refuses until everything is in place, and lists what is missing.

| Task | Needs |
|---|---|
| Standard | Any declared outcome, and a [task note](#23-scope-warnings-and-task-notes) |
| Material | Approval, every checklist item, checks, review, outcome (such as a merged pull request), acceptance, task note |

Material tasks also record how they finished:

| Outcome | Meaning |
|---|---|
| `VERIFIED` | Every acceptance item passed or was observed, or none was needed |
| `EXCEPTIONS` | You waived at least one; each is listed |
| `UNGATED` | Approved before RC2, so acceptance was not checked |

- **Commands:** ask Claude to complete the task (it runs `groundwork task complete KEY`). In a plain terminal the notes folder is not visible, so it is refused.
- **Benefit:** DONE is a fact with evidence. A merged pull request alone is not DONE.
- **Limits:** Claude may still stop early; the finishing check objects once, then the task is recorded as PARTIAL, not DONE. A DONE task is never reopened; new work on that ticket gets a new key.

## 17. Blockers

**Status:** Implemented.

- **How it works:** a blocked task records why and who it waits for.
- **Example:** `groundwork task block COR-13 "waiting for DNS access" --on external`.
- **Commands:** `--on owner` (you), `--on external` (another team), `--on claude` (default); `groundwork task block KEY --clear`; add `--partial` when some work is finished.
- **Benefit:** "Needs you" shows only what really needs you.
- **Limits:** someone has to record and clear it.

## 18. Workflow tracker

**Status:** Implemented.

- **How it works:** a read-only pane beside the chat shows the task's steps. It makes no model calls.

| Section | Shows |
|---|---|
| Needs you | Plans to approve, pull requests to merge, blockers on you |
| Waiting on others | External blockers |
| Claude to fix | Failed or outdated checks, Claude's own blockers |
| In progress | Running steps |

A ✓ means reported done. ✓ with `verified` means a passing check proves it.

- **Commands:** `/gw-status` or `/gw-status KEY` in Claude Code; `groundwork task status KEY` (add `--json` for scripts) in a terminal.
- **Benefit:** see progress without asking or spending tokens.
- **Limits:** needs a Claude Code version with Mods. Shows only the task linked to this session. No percentages or time estimates.

## 19. Continuity between sessions

**Status:** Implemented.

- **How it works:** at session start, hooks give Claude the branch, open tasks and a short saved brief: goal, decisions and next step. The brief is saved before context compaction.
- **Example:** after a weekend, open a session and type `continue COR-13`.
- **Commands:** `continue KEY`.
- **Benefit:** no re-explaining.
- **Limits:** summaries are hints; Claude should re-check the repository. Turn off with `GROUNDWORK_SNAPSHOT=off` or `GROUNDWORK_BRIEF=off` in the `env` of `settings.json`.

## 20. Subagent handover

**Status:** Implemented.

- **How it works:** a helper agent is told its task and ends with a `HANDOVER RESULT`. Its step becomes "reported complete", or "blocked" with a reason.
- **Example:** a prompt to an agent containing `Step: 2.1` marks that step as running, and warns if another agent already has it.
- **Commands:** none.
- **Benefit:** delegated work is not lost or repeated.
- **Limits:** a helper's report is a claim, not evidence. With no handover block, the outcome is recorded as unknown.

## 21. Model routing

**Status:** Experimental. Off by default, and the saving is not yet measured.

- **How it works:** `baseline` (default) changes nothing. `hybrid` runs routine helper agents on Sonnet. Reviewers, security, architecture, planning, audit, debugging and incident agents keep the session's model.
- **Commands:** to opt in, add `"GROUNDWORK_ROUTING_PROFILE": "hybrid"` to the `env` of `settings.json` and restart; `groundwork task routing` shows the active profile.
- **Benefit:** may lower token use.
- **Limits:** affects helper agents only, never your main session, and cannot set effort per helper.

## 22. Usage telemetry and dashboard

**Status:** Implemented.

- **How it works:** local records of tools used, outcomes and tokens, plus a local web page. No prompts, commands or secrets are stored and nothing is sent anywhere.
- **Commands:**

```bash
groundwork usage --window 7d
```

```bash
groundwork telemetry inventory
```

```bash
python3 ~/.claude/groundwork/bin/groundwork_report.py generate
```

- **Example:** `groundwork usage` lists which sessions used most of your plan.
- **Benefit:** see where tokens go.
- **Limits:** missing data is shown as unknown. Automatic scheduling works on macOS only. Turn off with `GROUNDWORK_TELEMETRY=off`.

## 23. Scope warnings and task notes

**Status:** Warnings are implemented. The task note is enforced at completion.

- **How it works:** `show` and `complete` warn about changed files the plan never mentions. Completion needs a short Markdown note, so the next engineer can learn from the work.
- **Note requirements:** in your configured folder; names the task key; has the headings **Outcome**, **Evidence**, **Decisions** and **Limitations**; names the final commit (first 12 characters) or pull request; written after the last check; no secrets.
- **Example:** different folders for work and personal repositories, in the `env` of `settings.json`:

```json
"GROUNDWORK_NOTE_VAULTS": "work=~/work-notes;personal=~/personal-notes",
"GROUNDWORK_NOTE_VAULT_MAP": "~/company=work;*=personal"
```

- **Commands:** `groundwork task note-ref KEY <path>`, `groundwork task vaults` (check the setup, from inside Claude Code), `groundwork task note KEY "<unrelated finding>"`.
- **Benefit:** less scope creep, and a written record.
- **Limits:** [must be set up by hand](QUICKSTART.md#4-set-up-the-notes-folder). Scope warnings never block.

---

## Beyond Core

Optional extras, off unless you use them:

| Extra | What it does | Status | Read |
|---|---|---|---|
| Routines | Scheduled jobs such as a daily digest | Implemented, optional | [Routines](ROUTINES.md) |
| Integration Catalog | Shows which tools (GitHub, Jira, cloud) are ready | Implemented, read-only | [Integrations](INTEGRATIONS.md) |
| Status line | Model, context and usage at the bottom of Claude Code | Implemented | `groundwork statusline config list` |
| Copilot explain | Explains an error in your terminal; runs nothing | Implemented | `groundwork copilot explain --help` |
| Agent Teams | Claude Code's own multi-agent feature | Experimental | [Claude Code docs](https://code.claude.com/docs/en/agent-teams) |

## Unverified and future

**Unverified.** Built and covered by automated tests, but not yet proven in live use:

- acceptance tests across a complete real ticket;
- the tracker across context compaction and restart;
- one task per session and subagent handover across several repositories;
- whether `hybrid` routing saves tokens without losing accuracy;
- several Claude Code Desktop flows;
- permission prompts under `bypassPermissions` mode: do not use that mode with Groundwork.

**Future.** Not available in RC3:

- installing release candidates with `groundwork update`;
- wider plans: [3.0 blueprint](GW-3.0.md) and [Future scope](FUTURE-SCOPE.md).

## Turning things off

Set these in the `env` block of `~/.claude/settings.json`, then restart:

| Setting | Effect |
|---|---|
| `"GROUNDWORK_TASK_GATE": "off"` | Turns off task tracking, approval and pull request gates, **and Groundwork's permission prompts**. The push guard, the finishing check and the `permissions.deny` rules stay. |
| `"GROUNDWORK_TELEMETRY": "off"` | No usage records |
| `"GROUNDWORK_BRIEF": "off"` | No saved task brief |
| `"GROUNDWORK_SNAPSHOT": "off"` | No session-start snapshot |
