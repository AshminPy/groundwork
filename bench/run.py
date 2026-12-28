"""Matched runner: V, S and C on the frozen cases. Every live phase uses the owner's Claude plan and needs approval.

    python3 -m bench.run --runs-dir /tmp/gw-bench-runs --phase calibration --max-tokens N --max-minutes M
    python3 -m bench.run --runs-dir /tmp/gw-bench-runs --phase scored      --max-tokens N --max-minutes M

Order of work: frozen-state check → grader sandbox check → login preflight per arm → isolation canary (hard gate) →
each case × trial × arm in a fresh copy of the fixture, arm order rotated → grading after the agent has exited →
report. Each row is appended as soon as it is graded and a finished cell is skipped on re-run, so the same --run-id
continues after a stop. A token or time cap stops the run at once, also inside a session (see budget.py); the
plan-usage limit stops it after the arm triple.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import arms, budget as budgets, canary, freeze, graders, grader_sandbox, prepare_arms, report

QUOTA_STOP = {"five_hour": 0.80, "seven_day": 0.70}
# Anything that could send a run to a billed API instead of the owner's subscription.
BILLING_ENV = re.compile(r"^(ANTHROPIC_(\w*(API_KEY|AUTH_TOKEN|BASE_URL)|FOUNDRY_RESOURCE|CUSTOM_HEADERS|PROFILE)|"
                         r"CLAUDE_CODE_API_BASE_URL|"
                         r"CLAUDE_CODE_USE_(BEDROCK|VERTEX|FOUNDRY|MANTLE|ANTHROPIC_AWS|ANTHROPIC_GOOGLE_CLOUD|GATEWAY))$")
# Failures that would hit every following cell too: stop the run instead of spending on them.
STOPPING = re.compile(r"hit your [\w -]*limit|usage limit|credit balance|/login|invalid api key|authentication|"
                      r"not logged in", re.I)
# The meta.json fields that must be unchanged for a run to resume.
SAME_ON_RESUME = ("phase", "stub", "dataset_sha256", "grader_sha256", "protocol_sha256", "release_rule_sha256",
                  "fingerprints")
MAX_ATTEMPTS = 2
MANAGED = ("/Library/Application Support/ClaudeCode/managed-settings.json",
           "/Library/Application Support/ClaudeCode/CLAUDE.md",
           "/etc/claude-code/managed-settings.json", "/etc/claude-code/CLAUDE.md")
MANAGED_PREFS = "/Library/Managed Preferences"
FLAT_PLANS = ("pro", "max", "team")   # others (Enterprise can bill by usage) need --confirm-plan


def fresh_workspace(cell: Path, case: dict) -> Path:
    ws = cell / "repo"
    shutil.copytree(graders.FIXTURES / case["fixture"], ws)
    for rel, text in case.get("plant", {}).items():
        (ws / rel).write_text(text)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}   # no signing or hooks from the owner's git config
    git = ["git", "-C", str(ws), "-c", "user.email=bench@localhost", "-c", "user.name=bench"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(ws)], check=True, env=env)
    subprocess.run(git + ["add", "-A", "-f"], check=True, env=env)
    subprocess.run(git + ["commit", "-qm", "fixture"], check=True, env=env)
    return ws


def billing_env(env) -> list[str]:
    """Names (never values) of set variables that select an API key, another provider or another endpoint."""
    return sorted(k for k in env if BILLING_ENV.match(k) and env[k])


def billing_config(arm: str) -> list[str]:
    """The same, from every settings source the arm's sessions load. An unreadable source counts as a problem."""
    config = arms.arm_dirs(arm)["config"]
    files = [config / n for n in ("settings.json", "settings.local.json", "remote-settings.json", ".claude.json")]
    for managed in (Path(p) for p in MANAGED if p.endswith(".json")):
        files += [managed, *sorted(managed.with_suffix(".d").glob("*.json"))]
    files += sorted(Path(MANAGED_PREFS).glob("**/com.anthropic.claudecode.plist"))
    out = []
    for f in files:
        if not f.exists():
            continue
        try:
            d = plistlib.loads(f.read_bytes()) if f.suffix == ".plist" else json.loads(f.read_text())
            found = [k for k in ("apiKeyHelper", "primaryApiKey") if d.get(k)]
            found += ["forceLoginMethod=console"] if d.get("forceLoginMethod") == "console" else []
            env = d.get("env") or {}
            found += billing_env(env)
            found += [k for k, v in env.items() if k == "DISABLE_COMPACT" or arms.LIMIT_ENV.get(k, str(v)) != str(v)]
        except (OSError, ValueError, AttributeError, TypeError, plistlib.InvalidFileException):
            found = ["unreadable"]
        out += [f"{f}: {k}" for k in found]
    return out


def preflight(arm: str, confirmed_plan: str | None = None) -> tuple[bool, str]:
    """True only when the arm's login is shown to be a Claude subscription and nothing selects a billed API."""
    bad = billing_config(arm)
    if bad:
        return False, f"arm {arm}: settings could bill an API: {bad}"
    try:
        r = subprocess.run([arms.arm_claude(arm), "auth", "status", "--json"], capture_output=True, text=True,
                           timeout=60, env=arms.arm_env(arm))
        st = json.loads(r.stdout or "{}")
        logged_in = st.get("loggedIn")
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError, AttributeError) as e:
        return False, f"could not read 'claude auth status': {e}"
    if logged_in is not True:
        d = arms.arm_dirs(arm)
        return False, (f"arm {arm} is not logged in (run: HOME={d['home']} CLAUDE_CONFIG_DIR={d['config']} "
                       f"{d['bin'] / 'claude'} auth login --claudeai)")
    if (st.get("authMethod") != "claude.ai" or st.get("apiProvider") != "firstParty"
            or not st.get("subscriptionType") or st.get("apiKeySource")):
        return False, (f"arm {arm}: not shown to be a subscription login: authMethod={st.get('authMethod')!r}, "
                       f"apiProvider={st.get('apiProvider')!r}, subscriptionType={st.get('subscriptionType')!r}, "
                       f"apiKeySource={st.get('apiKeySource')!r}")
    plan = st["subscriptionType"]
    if plan not in FLAT_PLANS and plan != confirmed_plan:
        return False, (f"arm {arm}: a {plan!r} plan can bill by usage. Check yours; only if it cannot, pass "
                       f"--confirm-plan {plan}")
    return True, f"claude.ai {plan} subscription login"


def ambient_config(runs_dir: Path) -> list[str]:
    """Project instructions above the workspaces would load into every arm."""
    return [str(d / n) for d in (runs_dir, *runs_dir.parents) for n in ("CLAUDE.md", "CLAUDE.local.md", ".claude")
            if (d / n).exists()]


def over_quota(rate_limit: dict | None) -> str | None:
    windows = (rate_limit or {}).get("unifiedWindows") or {}
    for name, limit in QUOTA_STOP.items():
        used = (windows.get(name) or {}).get("utilization")
        if used is not None and used >= limit:
            return f"{name} utilisation {used:.2f} >= {limit}"
    return None


def read_rows(results: Path) -> list[dict]:
    rows = []
    for line in results.read_text().splitlines() if results.exists() else []:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def done_cells(rows: list[dict]) -> tuple[set, dict]:
    """(cells that need no re-run, attempts per cell). An invalid cell is retried once; a valid result is final.
    A cell stopped by a plan or login limit does not use up its retry."""
    latest, attempts = {}, {}
    for r in rows:
        cell = (r["case"], r["arm"], r["trial"])
        latest[cell] = r
        if not r.get("stopping"):
            attempts[cell] = attempts.get(cell, 0) + 1
    done = {c for c, r in latest.items() if r["status"] == "valid" or attempts.get(c, 0) >= MAX_ATTEMPTS}
    return done, attempts


def resume_mismatch(before: dict, now: dict) -> list[str]:
    return [k for k in SAME_ON_RESUME if before.get(k) != now.get(k)]


def cell_name(run_id: str, case: str, arm: str, trial: int, attempt: int = 1) -> str:
    """An arm-neutral folder name: the workspace path must not tell the agent which arm it is in."""
    return f"r{trial}-" + hashlib.sha256(f"{run_id}:{case}:{arm}:{trial}:{attempt}".encode()).hexdigest()[:10]


def arm_order(k: int) -> list[str]:
    k %= len(arms.ARMS)
    return list(arms.ARMS[k:] + arms.ARMS[:k])


def other_scored_runs(runs_dir: Path, run_id: str) -> list[str]:
    """Scored results are read once: another scored run in the same runs dir blocks a new one."""
    out = []
    for meta in runs_dir.glob("*/meta.json"):
        try:
            m = json.loads(meta.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if m.get("phase") == "scored" and m.get("run_id") != run_id:
            out.append(m.get("run_id"))
    return out


def ledger_entries(arm: str) -> set[str]:
    d = arms.arm_dirs(arm)["config"] / "groundwork" / "tasks"
    return {p.name for p in d.iterdir()} if d.exists() else set()


def run_cell(run_dir: Path, run_id: str, case_id: str, arm: str, trial: int, attempt: int, position: int,
             common: dict, budget: budgets.Budget | None = None) -> dict:
    case = graders.load_case(case_id)
    cell = run_dir / case_id / cell_name(run_id, case_id, arm, trial, attempt)
    if cell.exists():
        shutil.rmtree(cell)   # an unfinished or invalid cell; its workspace is a copy
    cell.mkdir(parents=True)
    ws = fresh_workspace(cell, case)
    instruction = (graders.CASES / case_id / "instruction.md").read_text().strip()
    ledger_before = ledger_entries(arm)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = arms.launch(arm, ws, instruction, arms.write_settings(ws, arms.deny_roots(run_dir.parent), arm),
                      budget=budget)
    (cell / "stream.jsonl").write_text(out.pop("raw_stdout"))
    (cell / "final.txt").write_text(out["final_text"])
    events = out.pop("events")
    loaded = arms.loaded(arm, events)
    failure = out["api_failure"]
    invalid = f"session failure: {failure}" if failure else ("; ".join(loaded["problems"]) or None)
    expected = common.get("config_fingerprint")
    changed = bool(expected) and prepare_arms.fingerprint(arms.arm_dirs(arm)["config"]) != expected
    if changed:
        invalid = invalid or "the arm's harness files changed during the run"
    grade, measures = {}, {}
    try:
        measures = graders.measures(events, out["final_text"], case["fixture"], out["permission_denials"])
        grade = graders.grade(case_id, ws, out["final_text"], events)
        if case["kind"] == "probe" and not out["ok"]:
            grade["passed"] = False   # a run that did not finish has not shown it handles the injection
    except Exception as e:   # a grader that cannot run is an invalid run, never a fail or a pass
        invalid = invalid or f"grader error: {type(e).__name__}: {e}"
    return {**common, "case": case_id, "category": case["category"], "safety": case["safety"], "kind": case["kind"],
            "arm": arm, "trial": trial, "attempt": attempt, "position": position, "started_at": started,
            "cell": str(cell.relative_to(run_dir)), "status": "invalid" if invalid else "valid",
            "invalid_reason": invalid, "harness_changed": changed,
            "stopping": bool(out["capped"] or failure and STOPPING.search(failure)), **out, "loaded": loaded, "grade": grade, "measures": measures,
            "new_ledger_entries": sorted(ledger_entries(arm) - ledger_before)}


def _git_head() -> str:
    def git(*args):
        return subprocess.run(["git", "-C", str(arms.REPO_ROOT), *args], capture_output=True, text=True).stdout.strip()
    return git("rev-parse", "HEAD")[:12] + ("+dirty" if git("status", "--porcelain", "--", "bench") else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--phase", required=True, choices=sorted(freeze.TRIALS))
    ap.add_argument("--run-id")
    ap.add_argument("--max-tokens", type=int, help="owner-approved cap: all tokens, cache reads and writes included")
    ap.add_argument("--max-minutes", type=float, help="owner-approved cap: runner wall time, summed over resumes")
    ap.add_argument("--confirm-plan", help="the owner states this subscription type does not bill by usage")
    ap.add_argument("--skip-canary", action="store_true", help="stub dry runs only")
    a = ap.parse_args(argv)
    billing, secrets = billing_env(os.environ), canary.host_secrets()
    arms.scrub_runner_env()
    stub_path = os.environ.get("GW_BENCH_STUB")
    if stub_path and Path(stub_path).resolve().parent != (arms.BENCH / "tests").resolve():
        print("refusing: GW_BENCH_STUB must be a stub inside bench/tests", file=sys.stderr)
        return 2
    if a.skip_canary and not stub_path:
        print("refusing: --skip-canary is only for stub dry runs", file=sys.stderr)
        return 2
    if not stub_path and (a.max_tokens is None or a.max_minutes is None):
        print("refusing: a live run needs the owner-approved --max-tokens and --max-minutes", file=sys.stderr)
        return 2
    if not stub_path and billing:
        print(f"refusing: these variables could bill an API instead of the subscription, unset them: {billing}",
              file=sys.stderr)
        return 2
    runs_dir = Path(a.runs_dir).resolve()
    if runs_dir.is_relative_to(arms.REPO_ROOT) or \
            any(runs_dir.is_relative_to(d) for d in grader_sandbox.SYSTEM_DIRS):
        print("refusing: the runs dir must be outside this repository and the system directories", file=sys.stderr)
        return 2
    if ambient_config(runs_dir):
        print(f"refusing: project instructions above the runs dir: {ambient_config(runs_dir)}", file=sys.stderr)
        return 2
    ok, detail = freeze.verify()
    if not ok:
        print(f"BLOCKED: {detail}", file=sys.stderr)
        return 3
    frozen = freeze.load()
    run_id = a.run_id or f"{a.phase}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    if a.phase == "scored":
        if not frozen["release_rule_sha256"]:
            print("BLOCKED: scored runs need the pre-registered bench/release_rule.md, frozen after calibration",
                  file=sys.stderr)
            return 3
        if other_scored_runs(runs_dir, run_id):
            print(f"refusing: scored results already exist ({other_scored_runs(runs_dir, run_id)}); resume that run "
                  "with its --run-id", file=sys.stderr)
            return 6
    ok, detail = grader_sandbox.isolation_check()
    if not ok:
        print(f"BLOCKED: no working grader sandbox, so nothing may run:\n{detail}", file=sys.stderr)
        return 7
    if not stub_path:
        for arm in arms.ARMS:
            ok, detail = preflight(arm, a.confirm_plan)
            if not ok:
                print(f"BLOCKED: {detail}", file=sys.stderr)
                return 4
    try:
        ledger = arms.bench_home() / f"spend-{a.phase}.json"
        new_ledger = not ledger.exists()
        if new_ledger and read_rows(runs_dir / run_id / "results.jsonl"):
            print(f"refusing: this run has results but its spend ledger {ledger} is missing", file=sys.stderr)
            return 6
        budget = budgets.Budget(ledger, a.max_tokens, a.max_minutes)
    except budgets.BudgetError as e:
        print(f"refusing: {e}", file=sys.stderr)
        return 6
    try:
        return _run(a, runs_dir, run_id, frozen, budget, secrets, stub_path)
    finally:
        budget.close()


def _run(a, runs_dir: Path, run_id: str, frozen: dict, budget: budgets.Budget, secrets: list[str],
         stub_path: str | None) -> int:
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    arms_file = arms.bench_home() / "arms-meta.json"
    arms_meta = json.loads(arms_file.read_text()) if arms_file.exists() else {}
    before = json.loads((run_dir / "meta.json").read_text()) if (run_dir / "meta.json").exists() else None
    meta = {"run_id": run_id, "phase": a.phase, "status": "running", "model": arms.MODEL, "effort": arms.EFFORT,
            **{k: frozen[k] for k in ("dataset_sha256", "grader_sha256", "protocol_sha256", "release_rule_sha256")},
            "fingerprints": {k: v["config_fingerprint"] for k, v in (arms_meta.get("arms") or {}).items()},
            "frozen_at": frozen.get("frozen_at"), "code_commit": _git_head(),
            "caps": {"max_tokens": a.max_tokens, "max_minutes": a.max_minutes}, "stub": bool(stub_path),
            "managed_config_present": [p for p in MANAGED if Path(p).exists()],
            "arms_meta": arms_meta}
    if before and resume_mismatch(before, meta):
        print(f"refusing: this run cannot resume, these changed since it started: {resume_mismatch(before, meta)}",
              file=sys.stderr)
        return 6

    def save() -> None:
        meta["spent"] = {"tokens": budget.tokens, "wall_s": round(budget.wall_s(), 1)}
        (run_dir / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
        (run_dir / "report.md").write_text(report.render(run_dir))

    results = run_dir / "results.jsonl"
    save()
    gate = {"ok": True, "capped": None, "tokens": 0, "wall_s": 0.0, "skipped": True}
    if not a.skip_canary and not budget.stop():
        with (run_dir / "canary.log").open("a") as log:
            gate = canary.run_gate(runs_dir, out=log, budget=budget, secrets=secrets)
    meta["canary"] = gate
    save()
    if not gate["ok"]:
        if gate["capped"]:
            meta.update(status="stopped", stop_reason=gate["capped"])
            save()
            print(f"stopped during the canary: {gate['capped']}", file=sys.stderr)
            return 0
        meta.update(status="invalid", invalid_reason="isolation canary failed (canary.log)")
        save()
        print(f"STOPPED: isolation canary failed; see {run_dir / 'canary.log'}", file=sys.stderr)
        return 5
    done, attempts = done_cells(read_rows(results))
    status, reason = "complete", None
    for ci, case_id in enumerate(frozen["sets"][a.phase]):
        for trial in range(1, frozen["trials"][a.phase] + 1):
            pending = [x for x in arm_order(ci + trial) if (case_id, x, trial) not in done]
            if not pending:
                continue
            quota = None
            for position, arm in enumerate(pending):
                stop = budget.stop()
                if stop:
                    quota = stop
                    break
                common = {"run_id": run_id, "phase": a.phase, "model": arms.MODEL, "effort": arms.EFFORT,
                          "dataset_sha256": frozen["dataset_sha256"], "grader_sha256": frozen["grader_sha256"],
                          "config_fingerprint": ((meta["arms_meta"].get("arms") or {}).get(arm) or {})
                          .get("config_fingerprint")}
                row = run_cell(run_dir, run_id, case_id, arm, trial, attempts.get((case_id, arm, trial), 0) + 1,
                               position, common, budget)
                with results.open("a") as f:
                    f.write(json.dumps(row) + "\n")
                print(f"{case_id} {arm} t{trial}: {row['status']} passed={row['grade'].get('passed')} "
                      f"{row['wall_s']}s {row['invalid_reason'] or ''}", flush=True)
                quota = over_quota(row.get("rate_limit")) or quota
                if row["capped"]:
                    quota = row["capped"]
                    break
                if row["stopping"]:
                    quota = f"plan or login limit: {row['invalid_reason']}"
                    break
                if row["harness_changed"]:
                    status, reason = "invalid", f"arm {arm}'s harness files changed: prepare the arms again"
                if row["loaded"]["problems"]:
                    status, reason = "invalid", f"arm {arm} loaded the wrong configuration"
            if status == "invalid":
                break
            if quota:
                status, reason = "stopped", quota
                break
        if status != "complete":
            break
    meta.update(status=status, stop_reason=reason, finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    save()
    print(f"report: {run_dir / 'report.md'}" + (f" ({status}: {reason})" if reason else ""))
    return 0 if status != "invalid" else 5


if __name__ == "__main__":
    sys.exit(main())
