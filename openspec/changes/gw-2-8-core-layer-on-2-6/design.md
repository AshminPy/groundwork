# Design: gw-2-8-core-layer-on-2-6

Terms follow `GLOSSARY.md` (Task, Request, Contract, Claim, Out-of-contract change). Decisions follow `docs/adr/0001`–`0003`.

## Base
2.6.0 (`v2.6.0`). From the first 2.8 build (on 2.7.0) only these parts are reused: the contract parser (`hooks/groundwork_contract.py`), the progress tracker (`hooks/groundwork_progress.py`, `plugins/groundwork-progress-pane`; its `groundwork_engine` import is optional), the claim and citation check, the session-bound brief and snapshot, and the core contract rule. Nothing else from 2.7.0 is carried over.

## Module layout
| Module | Role |
|---|---|
| `groundwork_task_gate.py` | The 2.6 gate: shell parser, sensitive-action asks, protected paths (now case-folded on macOS). Emits core-layer decisions; owns no core-layer policy. |
| `groundwork_core_state.py` (new) | Core-layer decisions as `(deny|ask|log, reason)`; the Bash and review change watch; risk after a call; plan-check recording; inline redaction. |
| `groundwork_tasks.py` | Ledger: session binding, contract state, plan checks, Out-of-contract records, `repo_status`, the documentation-excluding fingerprint, completion rules, `piece_on`. |
| `groundwork_contract.py` | Contract template, parser and validator. |
| `groundwork_reply_check.py` | Claims, citations, requirement changes, Out-of-contract reporting at Stop. |
| `require_material_review.py` | MATERIAL Stop gate: reviewers by `subagent_type` only; discounted reviews skipped; plan checks required. |

## Shell commands (ADR 0002, 0003)
No command list. While the session's active Task has a contract with problems, PreToolUse records `repo_status(root)` for the call's `tool_use_id` on the task (`bash_watch`, capped at 50). PostToolUse and PostToolUseFailure compare; A difference is an Out-of-contract change. It is recorded on the task with its paths, logged, and added to the call's context. Replies are blocked until one reports it, by naming a path or calling it out-of-contract in a clause that does not deny it; this holds even after an undo. A reviewer cannot launch while one is unreported.

`repo_status` hashes:
- the checked-out commit and branch;
- `git status --porcelain=v1 -z --untracked-files=all`, with each listed path's size and mtime;
- index entries flagged assume-unchanged or skip-worktree, with their size and mtime;
- the content of `info/exclude` and `core.excludesFile`, and `submodule.*.ignore`.

The fingerprint clears both index flags in its temporary index, except for sparse-checkout files left off disk.

Every Bash call in a tracked session also stores a per-session before-record outside the ledger (`<config>/groundwork/watch/<session>.json`). It holds the repository state and a signature of Groundwork's records: task state, tier, risk, change, sessions, plan-check and Out-of-contract counts, this call's watch, the contract and `settings.json`. A changed signature is recorded as "Groundwork records changed by a shell command". A ledger `change` that is not one safe path segment resolves to a directory that never exists.

Limits, stated plainly:
- Not detected:
  - files ignored by `.gitignore` rules already in place;
  - a ref other than HEAD (`git branch -f other`);
  - a change outside the Task repository;
  - a background command after it starts.
- **Shell commands can still tamper with Groundwork's records.** They are reported only when a watched Bash call changes them. Edits outside any call, edits that restore what the signature reads, and deleting both the ledger and the watch file are not caught.
- **Parallel Bash calls can produce a false report.** The future fix is an OS sandbox write-deny on `<config>/groundwork`.

## Reviews
PreToolUse of an Agent/Task call whose `subagent_type` matches `review` is denied until the plan checks pass (`REVIEW` switch logs instead). The repository state is recorded for that call (`review_watch`); when the call returns with a different state the review is not recorded, its id goes to `discounted_reviews`, the owner is told, and the next reply must report it. `require_material_review.py` skips discounted review ids.

## Owner decisions from the code review
- **Claims.**
  - Checked only in a session with a bound Task; Requests and untracked sessions are never claim-checked.
  - "Done", "fixed" and "resolved" need a passing test or plan check after the last edit.
  - "Verified" needs any successful command or read after the last edit.
  - Passive descriptions are not claims ("done at/by/to …").
- **Risk.**
  - Raised only from file-tool content, never from shell commands (ADR 0002).
  - After a call, the snapshots are taken before any write the hook makes.
  - `openspec/` and generated caches are outside the change detection.
- **Stray files.**
  - Dirty and untracked files at intake are recorded with their content hash, and unchanged ones are excluded.
  - Task changes are uncommitted changes against HEAD, plus commits by this repository's git user since the merge base with the intake commit. Commits by other authors (a pull) do not count.
  - The message never suggests reverting.
- **Ordering and carried-over tasks.**
  - A core ask is emitted after the 2.6 gate's own denials.
  - A task without a contract file (carried over from 2.6) needs none to launch a review, the same rule as completion.
- **Downgrade.** The only supported downgrade is `groundwork rollback --version 2.6.0` (or `setup.sh --rollback`). `groundwork update --version 2.6.0` runs 2.6.0's installer, which leaves `core-contract.md` in place.

## Switches
`piece_on(name)` returns false only when `HOOK_PROCESS` is set (each hook's `main`) and `GROUNDWORK_<NAME>=off`. The task CLI never sets `HOOK_PROCESS`, so `complete` and `cancel` always apply the full rules. Switched-off decisions are written to `<config>/groundwork/core-layer.log` (0600, redacted). `CLAIMS` and `SESSION_CONTEXT` are read in the reply-check and brief hooks.

## Installer
`install.sh` writes `groundwork/installed-files.txt`; files a previous manifest (or the pre-manifest list of the three retired rules) names that this release no longer ships are moved to `groundwork/retired/<time>/`. `merge_settings.py` writes hook commands with `~/.claude` for the default config directory and the absolute `CLAUDE_CONFIG_DIR` otherwise. The doctor warns when `GROUNDWORK_PROGRESS_CONFIG_DIR` or `GROUNDWORK_PROGRESS_SCRIPT` points outside the active config directory. 2.6.0 has no plugin marketplace, so the stable-marketplace-path item does not apply.

## Architecture questions (architecture-quality.md §2)
- Likely to change: the risk patterns, exempt paths and claim phrases (tables in one place each); the switches are configuration.
- Another environment or config dir: hook commands follow `CLAUDE_CONFIG_DIR`.
- Dependency unavailable: without git, `repo_status` is None and nothing is reported (fail-open, stated); without the core module the gate refuses tracked sessions.
- Observability: `core-layer.log`, task history, `groundwork task contract|show`.
- Testing: unit (`test_core_state`, `test_contract`), hook-level scenarios and bypass probes, throwaway install.
- Security boundary: file tools are gated; shell is detected, not prevented (accepted by ADR 0003); `.git` writes ask; redaction never loads code from a writable path.
- Cost: two `git status` calls per Bash call only while a contract is incomplete.

## Verification
```
/private/tmp/…/venv314/bin/python -m pytest -q tests -p no:cacheprovider
python3 tests/test_core_layer_scenarios.py
python3 tests/test_gate_bypass_probes.py
python3 tests/test_core_state.py
python3 tests/test_contract.py
openspec validate gw-2-8-core-layer-on-2-6 --strict
shellcheck install.sh
bash <scratch>/install-test-28.sh   # throwaway 2.6.0 -> 2.8.0, doctor, reinstall, rollback --version 2.6.0
```
