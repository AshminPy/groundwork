# GW-1 Phase A: native-first permission prompts

## Why
In the 7-day baseline (`baseline.md`), 84% of owner prompts (520 of 619) came from Groundwork's own "ask" check, and the largest causes were read-only commands on Groundwork's files, read-only `claude` commands and credential status commands. Claude Code auto mode already approves read-only actions, so these prompts add interruptions without adding safety. Prompts also did not say what was at stake.

## What Changes
- Read-only commands on Groundwork's files (native's documented read-only set, `sed -n` line printing, `find` without actions, `sort` without `-o`, read-only `git` without `--output`) return no Groundwork decision; the native flow decides.
- `claude --version`/`--help`/`plugin list`/`plugin validate <path>`, `gh auth status` without `-t`/`--show-token`, `gcloud auth list` and `aws configure list`/`list-profiles` return no Groundwork decision.
- Every Groundwork approval prompt names the target, expected change, risk and why approval is required.
- Unchanged: writes, redirects and risky flags on Groundwork's files, interpreters and unknown programs, session launches, token printing, logins, account switches, every other sensitive check and every deny.

## Impact
- Code: `hooks/groundwork_task_gate.py`. Tests: `tests/test_task_lifecycle.py`.
- No settings, sandbox, bypass mode or new hooks.
