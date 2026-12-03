# Groundwork 2.8.0: enforced core layer, built on 2.6.0

## Why
A real CloudOps task (an EC2 proxy host: instance, security group, IAM role) took about 5h44m and did not finish. Claude stated unchecked facts, dropped and overrode the owner's requirements, and used reviewers as its test loop. The evidence rules were loaded and were not followed. Rule text does not make Claude reliable; checks that block do.

A first build of 2.8 on 2.7.0 judged shell commands against a read-only allowlist. Attack passes kept finding forms the list missed, so the owner decided (docs/adr/0002, docs/adr/0003) that shell commands are never judged by their text: Groundwork instead compares the Task repository's state before and after each command and makes the next reply report any change. 2.7.0's additions (backups, session approvals and scopes, targets, the 2.7 gate code, compact-reply rules) are not carried over; 2.8.0 is built on 2.6.0 plus the progress tracker.

## What changes
Eight pieces, each with its own off switch (`GROUNDWORK_<PIECE>=off`, read only inside hooks and logged when used):
- **Claims** (`CLAIMS`): replies that say pushed, merged, tests pass, plan ran, done, fixed or verified are blocked unless the session's tool output supports them; negations, questions and quotes are not claims; citations resolve across every repository the session touched.
- **Rules**: one short `rules/core-contract.md` replaces engineering-workflow, output-contract and task-routing; evidence-policy and architecture-quality stay; no per-prompt reminder or playbook injection.
- **Contract** (`CONTRACT`): a Task (ticket key or `task:`) bound to the session cannot change files with the file tools until its contract validates; exempt paths are listed; writes into `.git` ask; cancel asks every time; shell changes made while the contract is incomplete are reported as Out-of-contract changes.
- **Done rules** (`DONE`): completion needs a valid contract, every plan check passing on the current fingerprint, non-trivial checks and no stray changed files outside the plan.
- **Risk raise** (`RISK`): IAM, security group, firewall and network patterns in edits or commands (also failed ones) make the Task MATERIAL with high risk; documentation is excluded.
- **Review rules** (`REVIEW`): a reviewer is identified by `subagent_type` only, is launched only after the plan checks pass, and a review during which the repository changed does not count; the fingerprint excludes only documentation.
- **Session context** (`SESSION_CONTEXT`): tasks record their sessions; the snapshot and brief show only the session's own Tasks (others as a count); briefs expire after 7 days.
- **Installer**: a manifest of installed files retires files no longer shipped; hooks name the active config directory, so an install into a fresh config directory works; the doctor warns when progress-pane keys point at another config directory.

## Not in this release
Intake from Jira, Teams or Freshdesk; parallel task sessions; an OS sandbox; anything from 2.7.0 except the progress tracker.

## Impact
Hooks: `groundwork_task_gate.py`, `groundwork_tasks.py`, `groundwork_reply_check.py`, `require_material_review.py`, `groundwork_brief.py`, `groundwork_session_snapshot.py`; new `groundwork_contract.py`, `groundwork_core_state.py`, `groundwork_progress.py`. Rules: new `rules/core-contract.md`; three rules removed. Installer: `install.sh`, `setup.sh`, `uninstall.sh`, `scripts/merge_settings.py`, `scripts/groundwork_cli.py`. Rollback: `groundwork rollback --version 2.6.0`.
