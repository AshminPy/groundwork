# Design: Autopilot controller

## Status

Implemented with unit tests. Runtime validation (a real Herdr click driving a real auto-mode session in the isolated
profile, contract §8) is RUNTIME VALIDATION REQUIRED and depends on the parallel plan-approval gate and Herdr pieces.

## Shape

One module, `hooks/groundwork_autopilot.py`, is both the CLI and the Autopilot session hook. It sits in `hooks/`
beside `groundwork_workflows.py`, which it imports read-only for the PR identity checks (`config`, `gh_login`,
`gh_get`, `origin_identity`, `_check_pr`), the request reader and the global workflow lock. Workflows are created,
listed and resumed only by running the workflow CLI as a subprocess (`start --request -`, `list --all`, `status`,
`resume`, `plan-show`), so the controller never writes the task ledger.

Files under `$CLAUDE_CONFIG_DIR/groundwork/autopilot/` (directory 0700, files 0600):

| File | Writer | Content |
|---|---|---|
| `state.json` | CLI only | owner state, enrolled PRs, Autopilot workflow ids, launch offers, blocked workflows, metrics |
| `leases.json` | CLI (`launched`, `released`) and the hook | leases; per workflow the last session id and transcript; pending permission |
| `events.jsonl` | both, append-only | start, pause, stop, enroll, unenroll, discovery, offer, launched, released, blocked, permission_pending, permission_cleared |

Every read-modify-write runs under the existing global workflow lock. State-changing CLI verbs also hold a dispatch
lock for their whole run, because `next` runs workflow subprocesses that take the global lock themselves.

## Decisions

DECISION            A launch is recorded as an offer in `state.json`; `launched` must match an unconfirmed offer. An unconfirmed offer never lapses by time: after 10 minutes it shows as a blocker and keeps holding the writer slot until `launched` or `released` reports the tab, the owner re-enrolls the PR, or the workflow ends.
EVIDENCE            Contract §3.1: one writer, no relaunch with a live lease; §7: an unreported tab "becomes a visible blocker that keeps holding new launches (never a silent expiry that allows a relaunch)"; Herdr calls `next` every 15 s.
WHY                 Without a record, every 15 s call between `next` and `launched` would hand out a second launch. Tying `launched` to an offer also means a client cannot record a tab Groundwork never asked for.
TRADEOFFS           `next` writes offer timestamps besides discovery timestamps. A client that crashes before reporting the tab stalls Autopilot until the owner acts. A session the hook saw working in the last 20 minutes also holds the slot.
VALIDATION METHOD   `test_dispatch_new_launch`, `test_dispatch_resume_limits`.
UNCERTAINTY         None for the logic; Herdr's timing is untested here.

DECISION            A workflow whose Autopilot run ended cancelled or failed halts discovery for that PR until it is re-enrolled. A completed one does not.
EVIDENCE            `groundwork_workflows.start` skips items processed by a completed workflow, but not items of a cancelled one.
WHY                 A rejected plan ends as `cancelled`; starting a new all-eligible workflow would relaunch the same feedback, which the contract forbids.
TRADEOFFS           The owner re-enrolls to retry a cancelled PR.
VALIDATION METHOD   `test_dispatch_owner_wait_and_terminal`, `test_dispatch_discovery`.
UNCERTAINTY         None.

DECISION            Autopilot identifies a workflow by its id and the real path of its worktree (`GW-n@/path`) in every state and lease key, because workflow ids are numbered per repository ledger.
EVIDENCE            `hooks/groundwork_workflows.py` keeps one ledger per worktree root and its `find` rejects an id found in two ledgers as `ambiguous` without `--worktree`.
WHY                 With bare ids, a second repository's `GW-1` would inherit the first one's offers, resume count and block.
TRADEOFFS           `launched` and `released` still take the bare id; they resolve it through the single unconfirmed offer (one writer).
VALIDATION METHOD   `test_same_id_in_two_ledgers`.
UNCERTAINTY         None.

DECISION            Every recovery first runs `workflow resume <id> --worktree <enrolled worktree>`; a refusal or a launch directory other than the enrolled worktree blocks the workflow for the owner.
EVIDENCE            Contract §3.1 (resume re-verifies worktree, branch, head and pull request); `resume` in `hooks/groundwork_workflows.py` performs those checks.
WHY                 Resuming a known session with `--resume` alone would skip the checks the workflow CLI owns.
TRADEOFFS           One subprocess call per recovery.
VALIDATION METHOD   `test_recovery_reverifies`, `test_dispatch_resume_limits`.
UNCERTAINTY         None.

DECISION            `start`, `enroll` and `unenroll` refuse (`owner_only`) when `CLAUDECODE`, `GROUNDWORK_AUTOPILOT` or `GROUNDWORK_WORKFLOW` is set.
EVIDENCE            Contract §5 tripwire; Claude Code sets `CLAUDECODE` in the environment of the commands it runs.
WHY                 A second line behind the task gate's denial of these verbs.
TRADEOFFS           An owner script run from inside a Claude session cannot enroll; it must run outside one.
VALIDATION METHOD   `test_owner_tripwire`.
UNCERTAINTY         None.

DECISION            The resume session id comes from the lease (`launched.session_id`) or from the hook's record of the session; without one the resume is a new session with the workflow's own `resume` brief.
EVIDENCE            Claude Code hooks receive `session_id` and `transcript_path` (code.claude.com/docs/en/hooks, read 2027-01-01); transcripts are `projects/<project>/<session-id>.jsonl` under the config directory (code.claude.com/docs/en/sessions).
WHY                 Herdr may not know the session id; the hook always does.
TRADEOFFS           None material.
VALIDATION METHOD   `test_dispatch_resume_limits`, `test_dispatch_resume_without_session`.
UNCERTAINTY         `claude --resume <uuid> --permission-mode auto` as one command line is inferred from the CLI reference, which documents both flags but not the combination: RUNTIME VALIDATION REQUIRED.

DECISION            The pending permission clears on `PostToolUse`, `PostToolUseFailure`, or the lease's release.
EVIDENCE            Hooks reference: a user's denial fires no PostToolUse; `permission_prompt` notifications arrive about 6 s after the prompt.
WHY                 Contract §4 says "clears on the next tool result"; a denial would otherwise leave it set until the next tool call.
TRADEOFFS           After a denial the flag stays until the session's next tool result or the tab closes.
VALIDATION METHOD   `test_hook_permission`.
UNCERTAINTY         The ~6 s delay means a prompt answered within 6 s may show briefly as pending after the tool ran.

DECISION            The hook refuses to write unless `CLAUDE_CONFIG_DIR` is set and is not `~/.claude`.
EVIDENCE            Hooks reference: with `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` hooks lose `CLAUDE_CONFIG_DIR`.
WHY                 Without it the hook would write Autopilot files into the owner's stable profile.
TRADEOFFS           In a scrubbed session no pending permission is shown.
VALIDATION METHOD   `test_hook_permission`, `test_no_profile_writes_nothing`.
UNCERTAINTY         None.

## Architecture checks

- Likely change: more workflows, more writers, real-work enablement. Each is a configuration value already read and
  refused with a warning (`max_writers`, `real_work`), and the workflow name is a single constant.
- Profile path: `CLAUDE_CONFIG_DIR` must be absolute with no `~`, and every write goes to the same checked path (other modules read the variable verbatim).
- Dependency failure: an unreadable state file, a failed workflow call or a failed `claude auth status` refuses or
  returns `action: none`; nothing is launched on uncertainty.
- Observability: the projection, `events.jsonl`, and typed rejections with a code and message.
- Security boundary: launches carry exactly three environment keys and one of two argv shapes, checked before every
  return; no tokens; all owner-only verbs are typed requests; the plan-decision and write denials are the gate's
  (parallel change).
- Scale and cost: at most 20 enrolled PRs; discovery runs at most every 5 minutes per PR; `next` costs one
  `claude auth status` and one `workflow list` per call.

## Verification

- `/opt/homebrew/bin/python3 tests/test_autopilot.py` (paths: tests/test_autopilot.py, hooks/groundwork_autopilot.py) (local)
- `/opt/homebrew/bin/python3 tests/test_hooks.py` (paths: scripts/merge_settings.py) (local)
- `/opt/homebrew/bin/python3 tests/test_setup.py` (paths: install.sh, uninstall.sh) (local)
- `(rc=0; for f in tests/test_*.py; do /opt/homebrew/bin/python3 "$f" > /dev/null 2>&1 || { echo "FAILED $f"; rc=1; }; done; exit $rc)` (local)
- `openspec validate add-autopilot-controller --strict` (paths: openspec/changes/add-autopilot-controller) (local)
