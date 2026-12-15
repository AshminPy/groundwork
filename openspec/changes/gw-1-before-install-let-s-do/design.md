# Design

## Context
Claude Code 2.1.345 in auto mode: deny and ask rules apply in every mode; read-only actions are auto-approved; everything else goes to the classifier; a PreToolUse hook that returns no decision leaves the call to that flow; writes to `.claude` are protected paths decided by the classifier, not by a guaranteed prompt (permissions, hooks and permission-modes docs, read 2026-12-14).

## Decisions
DECISION: Groundwork returns no decision for read-only and status forms and keeps deterministic asks for its own controls, credentials, session launches and unchecked code.
EVIDENCE: `baseline.md` (prompt causes); `hooks/groundwork_task_gate.py` `_touches_protected`, `segment_sensitive`, `_credential_access`; https://code.claude.com/docs/en/permissions (read-only commands, compound commands, "isn't a security boundary"); https://code.claude.com/docs/en/hooks (no decision → normal flow); https://code.claude.com/docs/en/permission-modes (auto mode order, protected paths).
WHY: native auto mode already covers routine reads; native rules miss full paths, `bash -c` and variables, and do not guarantee a prompt before Groundwork's own hooks or settings change, so those asks stay. Removing the whole Groundwork gate was rejected for that reason.
TRADEOFFS: interpreters (`python3`) reading Groundwork's files still ask (48 of 170 weekly prompts), because the gate cannot tell a read from a write.
VALIDATION METHOD: `tests/test_task_lifecycle.py` `test_native_first_permissions` (allowed forms, compound commands, redirects, risky flags, full path, `bash -c`, variables, interpreters); full suite; re-run `measure_interruptions.py` after install.
UNCERTAINTY: `claude plugin validate` is assumed static (it stays a single, path-only form); `claude plugin test` stays asked.

## Architecture checks
- Variation points: the read-only set, status forms and explanations are module-level tables.
- Failure: an internal error still asks; an unparseable command still asks.
- Operator view: every prompt now states target, change, risk and reason.
- Rollback: revert the commit; reinstall.
- Security boundary: no deny or ask is removed for writes, credentials or sessions; native deny/ask rules are untouched.
- Scaling and cost: none.
