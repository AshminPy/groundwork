#!/usr/bin/env python3
"""The `groundwork` command — a single, discoverable entry point that dispatches to Groundwork's
existing, already-tested functionality. It does not reimplement any logic: `doctor` shells out to
the installed copy of setup.sh's own `--doctor` mode so output is identical by construction,
`version` reads the same `$CLAUDE_CONFIG_DIR/groundwork/VERSION` file `setup.sh --verify` reads, and
`integrations` forwards every argument verbatim to the installed Integration Catalog script.

Phase 1 (openspec/changes/groundwork-cli-foundation/): --help, version, doctor.
Phase 2 (openspec/changes/groundwork-integrations-cli/): integrations (list/show/refresh/doctor),
a pure pass-through — see `cmd_integrations`.
Phase 3 (openspec/changes/groundwork-update-lifecycle/): update/rollback, also a pure pass-through
to the installed groundwork_update.py — see `cmd_update`/`cmd_rollback`.
Phase 4 (openspec/changes/groundwork-routine-cli-ux/): routines (list/run/doctor/schedule), also a
pure pass-through to the installed groundwork_routines.py — see `cmd_routines`.

Installed as `$CLAUDE_CONFIG_DIR/groundwork/bin/groundwork` (no .py extension, executable bit
set) by install.sh, and made reachable via PATH by the env-script mechanism install.sh also sets
up (see merge_settings.py-style additive/idempotent pattern — scripts/groundwork_cli.py itself
never touches PATH or shell rc files; that is install.sh's job).
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
VERSION_PATH = CLAUDE_DIR / "groundwork" / "VERSION"
# The installed copy of setup.sh exists solely so `doctor` can invoke its --doctor mode with an
# identical, already-tested code path (DECISION 1: dispatch, never reimplement). Its --doctor/
# --verify modes are fully self-contained against $CLAUDE_DIR (confirmed by reading setup.sh
# directly: verify_install()/verify_capabilities() and everything they call resolve only
# $CLAUDE_DIR-relative paths, never $HERE-relative ones). Its --setup/--configure/--rollback/
# --uninstall modes DO depend on $HERE-relative files (install.sh, scripts/merge_settings.py)
# that are not copied alongside it, and are never invoked from this installed location — only
# --doctor is ever passed to it from here.
INSTALLED_SETUP_SH = CLAUDE_DIR / "groundwork" / "bin" / "setup.sh"
# Phase 2 (openspec/changes/groundwork-integrations-cli/): `integrations` is a pure pass-through to
# the installed Integration Catalog script — every arg after "integrations" is forwarded verbatim
# (argparse.REMAINDER), including "--help", so its own subcommands/help text are the single source
# of truth and can never drift from what this CLI documents. No business logic — not even the list
# of subcommand names — is duplicated here.
INSTALLED_INTEGRATIONS_PY = CLAUDE_DIR / "groundwork" / "bin" / "groundwork_integrations.py"
# Phase 3 (openspec/changes/groundwork-update-lifecycle/): `update`/`rollback` are the same kind of
# pure pass-through as `integrations` — every arg after the subcommand name is forwarded verbatim
# to the installed groundwork_update.py, which owns all version/release/backup logic itself. No
# installer or release logic is duplicated here.
INSTALLED_UPDATE_PY = CLAUDE_DIR / "groundwork" / "bin" / "groundwork_update.py"
# Phase 4 (openspec/changes/groundwork-routine-cli-ux/): `routines` is the same kind of pure
# pass-through as `integrations`/`update` — every arg after "routines" is forwarded verbatim to the
# installed groundwork_routines.py, which already has its own complete, tested list/run/schedule/
# doctor CLI (installed unconditionally since Groundwork 2.1, unchanged by this phase except
# `doctor` gaining an optional routine-name filter inside that script itself). No routine
# execution, readiness, or scheduling logic is duplicated here.
INSTALLED_ROUTINES_PY = CLAUDE_DIR / "groundwork" / "bin" / "groundwork_routines.py"
# `statusline` is the same kind of pass-through — every arg after "statusline" is forwarded
# verbatim to the installed groundwork_statusline.py's own `config get/set/unset/list` CLI, which
# owns statusline-config.json entirely (defaults/schema/validation live there, not here, so they
# can never drift). Unlike the others, a bare "groundwork statusline" with no further args is
# never forwarded: groundwork_statusline.py's zero-argv path is reserved for Claude Code's own
# statusLine invocation (JSON on stdin) and would otherwise hang waiting for stdin here.
INSTALLED_STATUSLINE_PY = CLAUDE_DIR / "groundwork" / "bin" / "groundwork_statusline.py"
# `copilot` is the same kind of pass-through: every arg after "copilot" is forwarded verbatim to the installed
# groundwork_copilot.py, which owns terminal resolution, redaction and the (tool-less) model call.
INSTALLED_COPILOT_PY = CLAUDE_DIR / "groundwork" / "bin" / "groundwork_copilot.py"
# groundwork_policy.py owns the central policy (deny / ask / allow): show, doctor, apply, managed.
INSTALLED_POLICY_PY = CLAUDE_DIR / "groundwork" / "bin" / "groundwork_policy.py"
# `task` is the same kind of pass-through to the task ledger (openspec/changes/add-task-lifecycle-gate/). It lives in
# hooks/ because the task gate hook imports it as a sibling module; one installed copy serves both.
INSTALLED_TASKS_PY = CLAUDE_DIR / "hooks" / "groundwork_tasks.py"
# `workflow` is the same kind of pass-through to the workflow state engine (openspec/changes/cloudops-platform-mvp/,
# section 9), which imports the task ledger as a sibling module. From a repository clone the clone's own engine runs;
# installed, the installed copy does.
CLONE_ENGINE_PY = Path(__file__).resolve().parent.parent / "hooks" / "groundwork_engine.py"
INSTALLED_ENGINE_PY = CLAUDE_DIR / "hooks" / "groundwork_engine.py"
CLONE_PROGRESS_PY = Path(__file__).resolve().parent.parent / "hooks" / "groundwork_progress.py"
INSTALLED_PROGRESS_PY = CLAUDE_DIR / "hooks" / "groundwork_progress.py"


def _read_version() -> str | None:
    try:
        text = VERSION_PATH.read_text().strip()
        return text or None
    except OSError:
        return None


def cmd_version(_args) -> int:
    version = _read_version()
    if version is None:
        print(f"Groundwork version not found at {VERSION_PATH} — is Groundwork installed?", file=sys.stderr)
        return 1
    print(f"Groundwork {version}")
    return 0


def cmd_doctor(_args) -> int:
    if not INSTALLED_SETUP_SH.exists():
        print(f"doctor: {INSTALLED_SETUP_SH} not found — is Groundwork installed? "
              "(re-run install.sh, or run ./setup.sh --doctor directly from a repo clone)", file=sys.stderr)
        return 1
    result = subprocess.run(["bash", str(INSTALLED_SETUP_SH), "--doctor"])
    return result.returncode


def cmd_integrations(extra_argv: list[str]) -> int:
    if not INSTALLED_INTEGRATIONS_PY.exists():
        print(f"integrations: {INSTALLED_INTEGRATIONS_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_integrations.py directly from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_INTEGRATIONS_PY), *extra_argv])
    return result.returncode


def cmd_update(extra_argv: list[str]) -> int:
    if not INSTALLED_UPDATE_PY.exists():
        print(f"update: {INSTALLED_UPDATE_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_update.py directly from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_UPDATE_PY), "update", *extra_argv])
    return result.returncode


def cmd_rollback(extra_argv: list[str]) -> int:
    if not INSTALLED_UPDATE_PY.exists():
        print(f"rollback: {INSTALLED_UPDATE_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_update.py directly from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_UPDATE_PY), "rollback", *extra_argv])
    return result.returncode


def cmd_routines(extra_argv: list[str]) -> int:
    if not INSTALLED_ROUTINES_PY.exists():
        print(f"routines: {INSTALLED_ROUTINES_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_routines.py directly from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_ROUTINES_PY), *extra_argv])
    return result.returncode


def cmd_statusline(extra_argv: list[str]) -> int:
    if not extra_argv:
        print("statusline: see 'groundwork statusline config --help' to view or change statusline "
              "display settings", file=sys.stderr)
        return 1
    if not INSTALLED_STATUSLINE_PY.exists():
        print(f"statusline: {INSTALLED_STATUSLINE_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_statusline.py directly from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_STATUSLINE_PY), *extra_argv])
    return result.returncode


def cmd_usage(extra_argv: list[str]) -> int:
    # The statusline script writes the usage records, so it also owns the report: one file, one schema.
    if not INSTALLED_STATUSLINE_PY.exists():
        print(f"usage: {INSTALLED_STATUSLINE_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_statusline.py usage from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_STATUSLINE_PY), "usage", *extra_argv])
    return result.returncode


def cmd_copilot(extra_argv: list[str]) -> int:
    if not INSTALLED_COPILOT_PY.exists():
        print(f"copilot: {INSTALLED_COPILOT_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_copilot.py directly from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_COPILOT_PY), *extra_argv])
    return result.returncode


def cmd_policy(extra_argv: list[str]) -> int:
    if not INSTALLED_POLICY_PY.exists():
        print(f"policy: {INSTALLED_POLICY_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run scripts/groundwork_policy.py directly from a repo clone)",
              file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_POLICY_PY), *extra_argv])
    return result.returncode


def cmd_task(extra_argv: list[str]) -> int:
    if not INSTALLED_TASKS_PY.exists():
        print(f"task: {INSTALLED_TASKS_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run hooks/groundwork_tasks.py directly from a repo clone)", file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(INSTALLED_TASKS_PY), *extra_argv])
    return result.returncode


def cmd_progress(extra_argv: list[str]) -> int:
    script = CLONE_PROGRESS_PY if CLONE_PROGRESS_PY.is_file() else INSTALLED_PROGRESS_PY
    if not script.exists():
        print(f"progress: {INSTALLED_PROGRESS_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run hooks/groundwork_progress.py directly from a repo clone)", file=sys.stderr)
        return 1
    return subprocess.run([sys.executable, str(script), *extra_argv]).returncode


def cmd_workflow(extra_argv: list[str]) -> int:
    engine = CLONE_ENGINE_PY if CLONE_ENGINE_PY.is_file() else INSTALLED_ENGINE_PY
    if not engine.exists():
        print(f"workflow: {INSTALLED_ENGINE_PY} not found — is Groundwork installed? "
              "(re-run install.sh, or run hooks/groundwork_engine.py directly from a repo clone)", file=sys.stderr)
        return 1
    result = subprocess.run([sys.executable, str(engine), *extra_argv])
    return result.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="groundwork",
        description="Groundwork — evidence-first governance layer for Claude Code. "
                     "This CLI dispatches to Groundwork's existing, already-tested functionality; "
                     "it does not reimplement it.",
    )
    sub = parser.add_subparsers(dest="command")
    p_version = sub.add_parser("version", help="print the installed Groundwork version")
    p_version.set_defaults(func=cmd_version)
    p_doctor = sub.add_parser("doctor", help="read-only health check (identical to ./setup.sh --doctor)")
    p_doctor.set_defaults(func=cmd_doctor)
    # Listed here only so it appears in `groundwork --help`'s subcommand summary; main() intercepts
    # "integrations" before this subparser ever runs (see the comment there for why: argparse's
    # REMAINDER does not reliably coexist with -h/--help interception across parser levels —
    # https://bugs.python.org/issue9334 — so a plain forward-everything subparser can't be trusted
    # to pass "--help" through to the installed script).
    sub.add_parser(
        "integrations",
        help="Integration Catalog: list/show/refresh/doctor (see 'groundwork integrations --help')",
        add_help=False,
    )
    # Same reasoning as "integrations" above: listed only for `groundwork --help`'s summary; main()
    # intercepts both names before this subparser ever runs.
    sub.add_parser(
        "update",
        help="check for, or install, a published Groundwork release (see 'groundwork update --help')",
        add_help=False,
    )
    sub.add_parser(
        "rollback",
        help="restore a prior installation from an existing backup (see 'groundwork rollback --help')",
        add_help=False,
    )
    sub.add_parser(
        "routines",
        help="Routines: list/run/doctor/schedule (see 'groundwork routines --help')",
        add_help=False,
    )
    sub.add_parser(
        "copilot",
        help="read-only help with what happened in this terminal: explain (see 'groundwork copilot --help')",
        add_help=False,
    )
    sub.add_parser(
        "statusline",
        help="statusline display settings: config list/get/set/unset (see 'groundwork statusline config --help')",
        add_help=False,
    )
    sub.add_parser(
        "usage",
        help="which sessions used the plan most in the last 5h or 7d (see 'groundwork usage --help')",
        add_help=False,
    )
    sub.add_parser(
        "task",
        help="engineering task tracking: list/show/complete/cancel/block (see 'groundwork task --help')",
        add_help=False,
    )
    sub.add_parser(
        "policy",
        help="central permission policy: show/doctor/apply/managed (see 'groundwork policy --help')",
        add_help=False,
    )
    sub.add_parser(
        "progress",
        help="where the current task stands: show / line / html / serve (see 'groundwork progress --help')",
        add_help=False,
    )
    sub.add_parser(
        "workflow",
        help="workflow state engine: list/start/status/next/claim/submit/fail/approve/resume/cancel/diagram "
             "(see 'groundwork workflow --help')",
        add_help=False,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # Handled before argparse ever sees it: everything after "integrations"/"update"/"rollback"/
    # "routines"/"statusline" (including "--help") must reach the installed script byte-for-byte,
    # and argparse's REMAINDER cannot reliably do that across parser levels (see the comment in
    # build_parser()).
    if argv and argv[0] == "integrations":
        return cmd_integrations(argv[1:])
    if argv and argv[0] == "update":
        return cmd_update(argv[1:])
    if argv and argv[0] == "rollback":
        return cmd_rollback(argv[1:])
    if argv and argv[0] == "routines":
        return cmd_routines(argv[1:])
    if argv and argv[0] == "statusline":
        return cmd_statusline(argv[1:])
    if argv and argv[0] == "copilot":
        return cmd_copilot(argv[1:])
    if argv and argv[0] == "task":
        return cmd_task(argv[1:])
    if argv and argv[0] == "policy":
        return cmd_policy(argv[1:])
    if argv and argv[0] == "workflow":
        return cmd_workflow(argv[1:])
    if argv and argv[0] == "progress":
        return cmd_progress(argv[1:])
    if argv and argv[0] == "usage":
        return cmd_usage(argv[1:])
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
