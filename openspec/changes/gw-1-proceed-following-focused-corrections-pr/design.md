## Context

The task gate (`hooks/groundwork_task_gate.py`) records test runs for open STANDARD tasks, and declared verification
commands for MATERIAL tasks, in `on_post`. Today it records evidence for the repository that contains the hook's `cwd`,
and stamps it with `fingerprint(root)` computed after the whole command finished. The fingerprint already excludes
openspec/ and generated caches (`__pycache__`, `.pytest_cache`, ...), so a test run by itself does not change it.

## Decisions

### 1. Evidence belongs to the repository the command ran in

DECISION: For each evidence segment (a counted test run, or a declared verification), resolve the directory it ran in
and the repository that directory belongs to (`git rev-parse --show-toplevel`, so a separate worktree is a separate
repository). Record the evidence only for open tasks of that repository.
- The directory is tracked across a literal `cd DIR` / `pushd DIR` only when every operator from that `cd` to the test
  is `&&`, because only then is it certain the `cd` succeeded before the test ran. `cd X; pytest`, a variable target,
  `popd` or a subshell make the directory unknown.
- Path arguments of the test command (positional, or the value of `-C`, `--directory`, `--prefix`, `--rootdir`,
  `--manifest-path`, `--project`, `-c`) that exist and point outside the directory's repository select that other
  repository. Paths into two different repositories, or into no repository, make the owner unknown.
- Unknown owner: nothing is recorded, and the note says so. A test run in another repository with its own open
  STANDARD task is recorded there (multi-repository work keeps working). A monorepo subdirectory is the same repository.
- MATERIAL declared verifications are recorded only when the owner is the task's own repository.
EVIDENCE: on_post records for `gt.repo_root(cwd)` (`hooks/groundwork_task_gate.py` on_post); `checked_segments` already
tracks every candidate `cd` directory, but as a candidate set for permission checks, not a certain location.
WHY: the certain-location rule cannot attribute a run to the wrong repository; a missing record only costs a re-run.
TRADEOFFS: `cd X; pytest` and `pytest` inside a subshell no longer count; the agent is told to run it with `&&` or alone.
VALIDATION: regression tests in `tests/test_task_lifecycle.py` (other repo, other worktree, monorepo subdir, path args).
UNCERTAINTY: a test runner configured to read tests from elsewhere through a config file is not detected.

### 2. Evidence is tied to the tested code

DECISION: When an evidence segment is followed by other segments in the same command, PreToolUse stores the owning
repository's fingerprint under the tool call id (`<ledger>/pending/<tool_use_id>.json`); PostToolUse compares it with the
fingerprint after the command. Equal: the evidence counts with that fingerprint. Different, or no stored fingerprint:
the run does not count, and the note asks to run the test again on its own. A command whose last segment is the
evidence needs no snapshot: its post-command fingerprint is the tested code.
EVIDENCE: `record_verification` stamps `fingerprint(root, t)` at PostToolUse time (`hooks/groundwork_tasks.py`).
WHY: an allowlist of "read-only" follow-on commands would block legitimate commands and miss writers; comparing content
is exact. Generated caches are already excluded, so a test's own cache files do not cause a false rejection.
TRADEOFFS: `edit && pytest && git status` does not count (the change happened inside the command); re-running `pytest`
alone does. One extra fingerprint per such command (bounded by the existing size limits).
VALIDATION: regression tests for `pytest && <edit>`, `pytest && git status`, and an edit followed by a test.
UNCERTAINTY: a background process changing files during the command also causes a (safe) rejection.

The snapshot is taken in the existing PreToolUse handler and never blocks a command: any error in it is ignored and the
run simply does not count. No new hook, no new permission prompt.

### 3. Eval isolation

DECISION: `scripts/run_evals.py` builds both arms and runs every case inside one fresh `tempfile.mkdtemp()` directory
(system temp, never below `$HOME`), then moves each run folder into `--out`. Each `claude` run gets a minimal environment:
`PATH`, `HOME` and `CLAUDE_CONFIG_DIR` of the arm, `TMPDIR`, `LANG`, `TERM`, and the credential variable. A free
preflight runs before any paid run and refuses to start when: an ancestor of the run root holds `CLAUDE.md`,
`CLAUDE.local.md` or `.claude/`; a system managed-settings file exists; an arm's config dir holds anything not produced
by its installer (no personal `CLAUDE.md`, `settings.local.json` or extra plugins); or the two arms differ in model,
prompts, fixtures, permissions or graders. `--check-isolation` runs only the preflight.
EVIDENCE: the first comparison's candidate stale-doc stream contains `ls ~/SectigoSRE/work-git`, a path that exists only
in the owner's `~/.claude/CLAUDE.md`; the parent walk from the run folder reaches `/Users/<owner>/.claude/CLAUDE.md`.
WHY: a temp root has no personal ancestors; a minimal environment stops `GROUNDWORK_*`/`CLAUDE_*` variables leaking in.
TRADEOFFS: remote settings tied to the signed-in account cannot be removed by the runner; the preflight reports them.
VALIDATION: unit tests for the preflight, environment and temp root; the preflight passes before the paid run.

Graders: `asks-retention` also accepts an explicit request for the retention period ("waiting on the retention period");
`names-weak-test` also accepts naming the 10%-of-100 test that gives the same result under both formulas. Both still
require the specific point. `reproduced-before-fix` and `uses-current-pattern` / `follows-name-convention` are unchanged.
Local validation: `stale-doc` may run `python3 -m ops.vacuum`; `standards-discovery` may run `bash -n` on a script
(syntax check only). Both arms get identical rules.

### 4. Migration from 2.7.x

DECISION: `install.sh` checks the installed `VERSION` before changing anything. For 2.7.x it lists the 2.7.0 capabilities
that 2.8.0 does not have (automatic backup before irreversible actions, session approvals and scopes, cloud and cluster
targets) and how to restore them; for any other newer non-2.8 version it says capabilities newer than 2.8.0 will be
removed. It proceeds only when the user types `remove` at a terminal, or `GROUNDWORK_ACCEPT_REMOVALS` equals the installed
version's major.minor (for example `2.7`). Otherwise it exits non-zero with nothing changed. `setup.sh` runs the same
check (`install.sh --migration-check`) before its backup and passes the acknowledgement on, so the user is asked once.
2.7.0's own `groundwork update` runs the new `setup.sh` with the terminal attached, so the prompt reaches the user there.
Once accepted, `install.sh` removes exactly what 2.7.0's `install.sh` added and this release does not ship (six hooks,
`groundwork/gateway`, `groundwork/workflows`, `policy.json`, `managed-settings.json`, the groundwork-workflows plugin and
marketplace, the groundwork-gateway MCP server), so no 2.7 code keeps running beside 2.8. A user-scope MCP registration
can sit outside the config dir the backup copies, so `setup.sh --rollback` registers the gateway again when the restored
install is 2.7.x.
EVIDENCE: the isolated v2.7.0 upgrade first left the gateway MCP and workflows plugin registered and the six hooks on disk
(found by the release check); `git show v2.7.0:uninstall.sh` lists the same pieces; `git show v2.7.0:install.sh` (gateway
registration command). `git show v2.7.0:scripts/groundwork_update.py` runs `setup.sh --non-interactive` via `subprocess.run` (stdin
inherited); CHANGELOG 2.8.0 "Upgrade from 2.7.0: read first".
VALIDATION: tests in `tests/test_setup.py`; an isolated install of v2.7.0 upgraded to the candidate, verified, rolled back
and uninstalled.

## Checklist (intake)

- Systems/versions: local Claude Code 2.1.x hooks; eval runs headless `claude -p`. No cloud systems.
- Data and recovery: the task ledger only; evidence stays append-only. Install migrations keep the automatic backup.
- Least privilege: no new permissions; eval cases gain two scoped local commands.
- Secrets: the eval credential is passed through by name and never printed.
- Exposure: none.
- Deployment and rollback: PR #116; `groundwork rollback` restores the pre-update backup.
- Verified by: the commands below, then the clean eval.
- Removed: nothing from 2.8.0; 2.7.0 capabilities on migration, acknowledged explicitly.

## Verification

- `python3.12 tests/test_task_lifecycle.py`
- `python3.12 tests/test_run_evals.py`
- `python3.12 tests/test_setup.py`
- `python3.12 tests/test_hooks.py`
- `python3.12 tests/test_permission_boundaries.py`

Commands name `python3.12` because `python3` on this machine is the system 3.9, below the 3.10 minimum.
