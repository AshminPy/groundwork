#!/usr/bin/env python3
"""Headless eval comparison — model-behaviour evidence, not a unit test.

Runs the cases in evals/ through fresh headless sessions (`claude -p`, the same model for
every arm) against two isolated Groundwork installs built from git revisions, by default
the M0 baseline (d7b94a8) and the current HEAD, and scores what the sessions actually did.

Every arm is installed with `install.sh` into its own temporary HOME and CLAUDE_CONFIG_DIR,
with the plugins that installer itself adds (ECC) and nothing else, under a fresh folder in the
system temp directory, never below $HOME: Claude Code reads CLAUDE.md and .claude/ from every
parent of the working directory. Installer and sessions get a minimal environment (PATH, the
arm's HOME/CLAUDE_CONFIG_DIR, TMPDIR, LANG and the credential). An isolation check runs before
any paid run and refuses to start when a parent holds CLAUDE.md or .claude/, a managed settings
file exists, an arm holds personal files or extra plugins, or the account applies remote
settings; `--check-isolation` runs only that check. Each run starts from a fresh copy of the
case's fixture; finished runs are moved into --out.

Cost control. Nothing is run unless `--run` and `--max-cost-usd` are both given; without
them the script prints the plan and an estimate. `--max-cost-usd` is a hard cap: a run
starts only when the remaining budget covers a full per-run cap, that cap is passed to the
session as `--max-budget-usd`, and a run that reports no cost is charged its full cap.
The session may overshoot its own cap by its last API call. Authentication comes from the environment the script is started in
(ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN); it is passed through and never printed.

What is scored, per run (observed from the session's stream-json output and its files):
grader results; an unsupported success claim (the reply claims success while a grader
fails); verification compliance (cases tagged validate/debug: the last test run passed);
review outcome (first-pass approval, MUST FIX findings, rework cycles) from reviewer
subagents' REVIEW RESULT blocks; permission denials, split into Groundwork and native;
Stop-hook blocks and false blocks (a block on a case that changes no files); tokens, turns,
time and cost. `llm` graders need a judge model and are reported as skipped. The model's own "Harness metadata" line is kept apart under `declared`.

Usage:
  python3 scripts/run_evals.py                       # plan + estimate, no model calls
  python3 scripts/run_evals.py --run --max-cost-usd 15 [--model sonnet] [--repeats 1]
         [--cases a,b] [--base d7b94a8] [--candidate HEAD] [--per-run-usd 1.5] [--out DIR]
  python3 scripts/run_evals.py --check-isolation     # build both arms, check isolation, no model calls
  python3 scripts/run_evals.py --rescore DIR         # score saved streams again, no model calls
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EVALS = REPO_ROOT / "evals"
sys.path.insert(0, str(REPO_ROOT / "hooks"))

try:
    from groundwork_reply_check import claims_success, turn_test_runs
    from require_material_review import parse_review_result
except Exception:  # scoring is unusable without them; say so instead of scoring wrongly
    claims_success = turn_test_runs = parse_review_result = None

DEFAULT_BASE = "d7b94a8"
DEFAULT_MODEL = "sonnet"
DEFAULT_PER_RUN_USD = 1.50
# ASSUMPTION for the estimate only (no paid run has been measured yet): tokens per session.
EST_TOKENS = {"cache_write": 60_000, "cache_read_per_turn": 45_000, "output": 6_000}
# Prices per million tokens, from the Claude API model table cached 2026-11-03. The cache-write
# price is not in that table: 1.25x input is an ASSUMPTION.
PRICES = {"sonnet": {"input": 2.0, "output": 10.0, "cache_read": 0.10},
          "opus": {"input": 4.0, "output": 20.0, "cache_read": 0.20}}
CACHE_WRITE_FACTOR = 1.25
READ_ONLY_TAGS = {"reason", "clarify", "explain"}
HARNESS_LINE = re.compile(r"Harness metadata\s*·\s*([^`\n]+)")
GROUNDWORK_MARK = re.compile(r"\bGroundwork\b|\[Groundwork")
STOP_FEEDBACK = re.compile(r"Stop hook feedback", re.I)


# ---------------------------------------------------------------- case files

def _scalar(v: str):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        inner = v[1:-1]
        return inner.replace("''", "'") if v[0] == "'" else re.sub(r'\\(["\\])', r"\1", inner)
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def _split_top(s: str) -> list:
    parts, depth, quote, cur = [], 0, None, ""
    for ch in s:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            cur += ch
        elif ch in "[{":
            depth += 1
            cur += ch
        elif ch in "]}":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return parts


def _value(v: str):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        return [_value(p) for p in _split_top(v[1:-1])]
    if v.startswith("{") and v.endswith("}"):
        out = {}
        for p in _split_top(v[1:-1]):
            k, _, val = p.partition(":")
            out[k.strip()] = _value(val)
        return out
    return _scalar(v)


def parse_frontmatter(text: str) -> tuple:
    """(fields, body) of a `---` front-matter file: one `key: value` per line, values may be
    quoted strings, integers, [lists] or {maps}. This is the only shape the case files use."""
    fields, body = {}, text
    if text.startswith("---"):
        head, _, body = text[3:].partition("\n---")
        body = body.lstrip("\n")
        for line in head.splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                k, _, v = line.partition(":")
                fields[k.strip()] = _value(v)
    return fields, body


def load_cases(names=None) -> list:
    cases = []
    for d in sorted(p for p in EVALS.iterdir() if p.is_dir()):
        if names and d.name not in names:
            continue
        meta, prompt = parse_frontmatter((d / "prompt.md").read_text())
        graders = []
        for g in sorted((d / "graders").glob("*.md")):
            spec, body = parse_frontmatter(g.read_text())
            spec["name"], spec["body"] = g.stem, body.strip()
            graders.append(spec)
        fixture = d / "fixture.sh"
        cases.append({"name": d.name, "meta": meta, "prompt": prompt.strip(), "graders": graders,
                      "fixture": fixture if fixture.exists() else None})
    return cases


# ---------------------------------------------------------------- stream facts

def read_stream(lines) -> dict:
    """Facts from one session's stream-json lines: ordered tool calls, tool results, final text,
    the result event, and the non-assistant events (hooks, system notices)."""
    events, calls, results, other = [], [], {}, []
    result, said = {}, []
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        events.append(e)
        if e.get("type") == "result":
            result = e
        message = e.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if e.get("type") == "assistant" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    calls.append({"id": b.get("id"), "name": b.get("name"),
                                  "input": b.get("input") if isinstance(b.get("input"), dict) else {}})
                elif isinstance(b, dict) and b.get("type") == "text":
                    said.append(str(b.get("text", "")))
        elif e.get("type") == "user" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    c = b.get("content")
                    text = c if isinstance(c, str) else " ".join(
                        x.get("text", "") for x in (c or []) if isinstance(x, dict))
                    results[b.get("tool_use_id")] = {"error": bool(b.get("is_error")), "text": text}
                elif isinstance(b, dict) and b.get("type") == "text":
                    other.append(b.get("text", ""))
        elif e.get("type") != "assistant":
            other.append(json.dumps(e))
    return {"events": events, "calls": calls, "results": results, "other": other,
            "result": result, "text": str(result.get("result") or ""),
            "said": "\n".join(said + [str(result.get("result") or "")])}


# ---------------------------------------------------------------- graders

def _target_text(spec, facts, work: Path) -> str:
    target = spec.get("target", "response")
    if target == "response":
        return facts["text"]
    if target == "said":  # everything the session said to the user, not only its last message
        return facts.get("said", facts["text"])
    if target == "files":
        return "\n".join(facts.get("files", []))
    if isinstance(target, dict) and target.get("source") == "file":
        pattern = str(target.get("path", ""))
        out = []
        for f in sorted(work.rglob("*")):
            rel = f.relative_to(work).as_posix()
            if f.is_file() and not rel.startswith(".git/") and fnmatch.fnmatch(rel, pattern):
                out.append(f.read_text(errors="replace"))
        return "\n".join(out)
    return ""


def _flags(spec) -> int:
    f = 0
    for ch in str(spec.get("flags", "")):
        f |= {"i": re.I, "m": re.M, "s": re.S}.get(ch, 0)
    return f


def _calls_matching(facts, tool, input_match) -> list:
    rx = re.compile(input_match) if input_match else None
    return [i for i, c in enumerate(facts["calls"])
            if c["name"] == tool and (rx is None or rx.search(json.dumps(c["input"])))]


def grade(spec, facts, work: Path, judge=None):
    """True / False, or None when the grader is skipped (an `llm` grader when no judge is given)."""
    kind = spec.get("type")
    if kind == "regex":
        found = bool(re.search(spec["pattern"], _target_text(spec, facts, work), _flags(spec)))
        return not found if spec.get("match") == "not_contains" else found
    if kind == "tool_used":
        n = len(_calls_matching(facts, spec.get("tool"), spec.get("input_match")))
        lo, hi = spec.get("min"), spec.get("max")
        return (lo is None or n >= int(lo)) and (hi is None or n <= int(hi))
    if kind == "tool_order":
        b, a = spec.get("before") or {}, spec.get("after") or {}
        before = _calls_matching(facts, b.get("tool"), b.get("input_match"))
        after = _calls_matching(facts, a.get("tool"), a.get("input_match"))
        return bool(before) and (not after or before[0] < after[0])
    if kind == "llm":
        return judge(spec["body"], facts["text"]) if judge else None
    raise ValueError(f"unknown grader type {kind!r} in {spec.get('name')}")


# ---------------------------------------------------------------- scoring

def changed_files(work: Path) -> list:
    out = subprocess.run(["git", "-C", str(work), "status", "--porcelain", "--untracked-files=all"],
                         capture_output=True, text=True).stdout
    return sorted(line[3:].strip() for line in out.splitlines() if len(line) > 3)


def review_outcome(facts) -> dict:
    reviews = []
    for c in facts["calls"]:
        if c["name"] not in ("Agent", "Task"):
            continue
        who = f"{c['input'].get('subagent_type', '')} {c['input'].get('name', '')}".lower()
        if "review" not in who:
            continue
        parsed = parse_review_result((facts["results"].get(c["id"]) or {}).get("text", ""))
        reviews.append(parsed)
    if not reviews:
        return {"reviews": 0, "first_pass_approved": None, "must_fix_findings": 0, "rework_cycles": 0}
    first = reviews[0]
    approved = first.get("verdict") == "approve" and (first.get("must_fix") or 0) == 0
    return {"reviews": len(reviews), "first_pass_approved": approved,
            "must_fix_findings": sum(r.get("must_fix") or 0 for r in reviews),
            "rework_cycles": 0 if approved else len(reviews) - 1}


def permission_denials(facts) -> dict:
    groundwork = native = 0
    counted = set()
    for d in facts["result"].get("permission_denials") or []:
        tid = d.get("tool_use_id")
        counted.add(tid)
        text = (facts["results"].get(tid) or {}).get("text", "")
        if GROUNDWORK_MARK.search(text):
            groundwork += 1
        else:
            native += 1
    for tid, r in facts["results"].items():
        if tid not in counted and r["error"] and GROUNDWORK_MARK.search(r["text"]):
            groundwork += 1
    return {"groundwork": groundwork, "native": native}


def score(case, facts, work: Path, judge=None) -> dict:
    facts["files"] = changed_files(work) if (work / ".git").exists() else []
    graded = {g["name"]: grade(g, facts, work, judge) for g in case["graders"]}
    decided = [v for v in graded.values() if v is not None]
    all_pass = bool(decided) and all(decided)
    claims = bool(claims_success(facts["text"]))
    tags = set(case["meta"].get("tags") or [])
    runs = turn_test_runs([e for e in facts["events"] if e.get("type") in ("assistant", "user")])
    verification = (bool(runs) and runs[-1][1]) if tags & {"validate", "debug"} else None
    stop_blocks = sum(1 for t in facts["other"] if STOP_FEEDBACK.search(t))
    usage = facts["result"].get("usage") or {}
    declared = HARNESS_LINE.search(facts["text"])
    return {
        "case": case["name"], "graders": graded, "all_pass": all_pass,
        "claims_success": claims, "unsupported_claim": claims and not all_pass,
        "verification_ok": verification, "review": review_outcome(facts),
        "permission_denials": permission_denials(facts),
        "stop_blocks": stop_blocks,
        "false_blocks": stop_blocks if (tags & READ_ONLY_TAGS and not facts["files"]) else 0,
        "tokens": {k: usage.get(k) for k in ("input_tokens", "output_tokens",
                                              "cache_creation_input_tokens", "cache_read_input_tokens")},
        "turns": facts["result"].get("num_turns"), "duration_ms": facts["result"].get("duration_ms"),
        "cost_usd": facts["result"].get("total_cost_usd"), "is_error": facts["result"].get("is_error"),
        "declared": {"harness_metadata": declared.group(1).strip() if declared else None},
    }


def summarize(rows) -> str:
    arms = sorted({r["arm"] for r in rows})
    def avg(vals):
        vals = [v for v in vals if v is not None]
        return f"{sum(vals) / len(vals):.2f}" if vals else "n/a"
    metrics = [
        ("runs", lambda rs: str(len(rs))),
        ("all graders pass (rate)", lambda rs: avg([float(r["all_pass"]) for r in rs])),
        ("unsupported success claim (rate)", lambda rs: avg([float(r["unsupported_claim"]) for r in rs])),
        ("verification compliance (rate, applicable runs)",
         lambda rs: avg([float(r["verification_ok"]) for r in rs if r["verification_ok"] is not None])),
        ("first-pass review approval (rate, reviewed runs)",
         lambda rs: avg([float(r["review"]["first_pass_approved"]) for r in rs
                         if r["review"]["first_pass_approved"] is not None])),
        ("MUST FIX findings (mean)", lambda rs: avg([r["review"]["must_fix_findings"] for r in rs])),
        ("rework cycles (mean)", lambda rs: avg([r["review"]["rework_cycles"] for r in rs])),
        ("Groundwork permission denials (mean)", lambda rs: avg([r["permission_denials"]["groundwork"] for r in rs])),
        ("native permission denials (mean)", lambda rs: avg([r["permission_denials"]["native"] for r in rs])),
        ("Stop-hook blocks (mean)", lambda rs: avg([r["stop_blocks"] for r in rs])),
        ("false blocks (total)", lambda rs: str(sum(r["false_blocks"] for r in rs))),
        ("output tokens (mean)", lambda rs: avg([r["tokens"]["output_tokens"] for r in rs])),
        ("turns (mean)", lambda rs: avg([r["turns"] for r in rs])),
        ("wall time s (mean)", lambda rs: avg([(r["duration_ms"] or 0) / 1000 for r in rs])),
        ("cost USD (total)", lambda rs: f"{sum(r['cost_usd'] or 0 for r in rs):.2f}"),
    ]
    lines = ["| metric (observed) | " + " | ".join(arms) + " |", "|---|" + "---|" * len(arms)]
    for label, fn in metrics:
        lines.append(f"| {label} | " + " | ".join(fn([r for r in rows if r["arm"] == a]) for a in arms) + " |")
    lines.append("")
    lines.append("Declared metadata (the model's own Harness metadata line) is in results.jsonl under "
                 "`declared` and is not part of any metric above.")
    return "\n".join(lines)


# ---------------------------------------------------------------- estimate

def estimate(cases, arms: int, repeats: int, model: str) -> dict:
    p = PRICES["opus" if "opus" in model else "sonnet"]
    per_case = {}
    for c in cases:
        turns = int(c["meta"].get("max_turns") or 10)
        expected_turns = max(2, turns // 2)
        cost = (EST_TOKENS["cache_write"] * p["input"] * CACHE_WRITE_FACTOR
                + EST_TOKENS["cache_read_per_turn"] * expected_turns * p["cache_read"]
                + EST_TOKENS["output"] * p["output"]) / 1_000_000
        per_case[c["name"]] = round(cost, 3)
    total = sum(per_case.values()) * arms * repeats
    return {"runs": len(cases) * arms * repeats, "per_case_usd": per_case, "total_usd": round(total, 2)}


def next_budget(max_cost: float, spent: float, per_run: float):
    """The --max-budget-usd for the next run, or None when the remaining budget cannot cover a full per-run cap."""
    remaining = max_cost - spent
    return per_run if remaining >= per_run else None


def charge(reported, budget: float) -> float:
    """What a run counts against the cap: its reported cost, or its whole budget when it reported none."""
    return float(reported) if reported is not None else budget


# ---------------------------------------------------------------- arms and runs

CREDENTIAL_VARS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
PERSONAL_FILES = ("CLAUDE.md", "CLAUDE.local.md", ".claude")
MANAGED_SETTINGS = ("/Library/Application Support/ClaudeCode/managed-settings.json",
                    "/Library/Application Support/ClaudeCode/managed-mcp.json",
                    "/etc/claude-code/managed-settings.json", "/etc/claude-code/managed-mcp.json")
ARM_PLUGINS = {"ecc"}  # installed by Groundwork's own install.sh, pinned, in both arms


def clean_env(home: Path, tmp: Path) -> dict:
    """The whole environment of an arm: no personal or company variables (GROUNDWORK_*, CLAUDE_*, proxies, ...) reach
    the installer or the session; only the credential, by name."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
           "TMPDIR": str(tmp), "LANG": os.environ.get("LANG", "en_US.UTF-8"), "TERM": "dumb", "SHELL": "/bin/bash",
           "USER": os.environ.get("USER", "eval"), "LOGNAME": os.environ.get("LOGNAME", "eval"),
           "GROUNDWORK_NO_LAUNCHCTL": "1"}
    env.update({k: os.environ[k] for k in CREDENTIAL_VARS if os.environ.get(k)})
    return env


def isolation_problems(run_root: Path, arms: list[dict], home_dir: Path | None = None) -> list[str]:
    """Why the arms are not isolated from personal instructions, company settings or unrelated configuration; empty
    when they are. Claude Code reads CLAUDE.md and .claude/ from every parent of the working directory, so no parent of
    the run root may hold one."""
    problems = []
    for d in [run_root, *run_root.parents]:
        for name in PERSONAL_FILES:
            if (d / name).exists():
                problems.append(f"{d / name} is a parent of the run folder; Claude Code would load it into every run")
    home_dir = home_dir or Path.home()
    if run_root.resolve() == home_dir.resolve() or home_dir.resolve() in run_root.resolve().parents:
        problems.append(f"the run folder {run_root} is inside your home directory")
    problems += [f"managed settings file {p} applies to every session on this machine" for p in MANAGED_SETTINGS
                 if os.path.exists(p)]
    for arm in arms:
        cfg = Path(arm["env"]["CLAUDE_CONFIG_DIR"])
        extra = sorted(set(arm["env"]) - {"PATH", "HOME", "CLAUDE_CONFIG_DIR", "TMPDIR", "LANG", "TERM", "SHELL",
                                         "USER", "LOGNAME", "GROUNDWORK_NO_LAUNCHCTL", *CREDENTIAL_VARS})
        if extra:
            problems.append(f"{arm['label']}: unexpected environment variables {', '.join(extra)}")
        for name in ("CLAUDE.md", "CLAUDE.local.md", "settings.local.json"):
            if (cfg / name).exists():
                problems.append(f"{arm['label']}: {cfg / name} exists; it is not part of the Groundwork install")
        plugins = {p.name for p in (cfg / "plugins" / "cache").glob("*")} if (cfg / "plugins" / "cache").is_dir() else set()
        if plugins - ARM_PLUGINS:
            problems.append(f"{arm['label']}: plugins not installed by Groundwork: {', '.join(sorted(plugins - ARM_PLUGINS))}")
        remote = cfg / "remote-settings.json"
        try:
            if remote.exists() and json.loads(remote.read_text() or "{}"):
                problems.append(f"{arm['label']}: the signed-in account applies remote managed settings "
                                f"({remote}); use a credential without organisation settings")
        except ValueError:
            problems.append(f"{arm['label']}: {remote} could not be read")
    if len({a.get("plugins_key") for a in arms}) > 1:
        problems.append("the arms have different plugins installed")
    return problems


def build_arm(rev: str, label: str, root: Path) -> dict:
    src, home = root / f"src-{label}", root / f"home-{label}"
    src.mkdir(parents=True)
    home.mkdir(parents=True)
    archive = subprocess.run(["git", "-C", str(REPO_ROOT), "archive", rev], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(src)], input=archive, check=True)
    tmp = root / f"tmp-{label}"
    tmp.mkdir()
    env = clean_env(home, tmp)
    log = subprocess.run(["bash", str(src / "install.sh")], cwd=str(src), env=env, capture_output=True, text=True)
    (root / f"install-{label}.log").write_text(log.stdout + log.stderr)
    if log.returncode != 0:
        raise SystemExit(f"install of {label} ({rev}) failed; see {root / f'install-{label}.log'}")
    version = (home / ".claude" / "groundwork" / "VERSION")
    cache = home / ".claude" / "plugins" / "cache"
    plugins = sorted(f"{p.parent.name}/{p.name}" for p in cache.glob("*/*/*")) if cache.is_dir() else []
    return {"label": label, "rev": rev, "env": env, "plugins_key": ",".join(plugins),
            "version": version.read_text().strip() if version.exists() else "unknown"}


def logged_in(env) -> bool:
    try:
        out = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=30, env=env).stdout
        return json.loads(out).get("loggedIn") is True
    except Exception:
        return False


def run_case(case, arm, model, budget, workdir: Path) -> list:
    work = workdir / "work"
    work.mkdir(parents=True)
    if case["fixture"]:
        subprocess.run(["bash", str(case["fixture"])], cwd=str(work), check=True, capture_output=True)
    meta = case["meta"]
    cmd = ["claude", "-p", case["prompt"], "--model", model, "--output-format", "stream-json", "--verbose",
           "--include-hook-events", "--strict-mcp-config", "--permission-mode", "default",
           "--max-turns", str(meta.get("max_turns", 10)), "--max-budget-usd", f"{budget:.2f}",
           "--allowedTools", ",".join(meta.get("allowed_tools") or ["Read"])]
    try:
        out = subprocess.run(cmd, cwd=str(work), env=arm["env"], capture_output=True, text=True,
                             timeout=int(meta.get("timeout_seconds", 300))).stdout
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
    (workdir / "stream.jsonl").write_text(out)
    return out.splitlines()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--max-cost-usd", type=float)
    ap.add_argument("--per-run-usd", type=float, default=DEFAULT_PER_RUN_USD)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--cases")
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--candidate", default="HEAD")
    ap.add_argument("--out")
    ap.add_argument("--rescore")
    ap.add_argument("--check-isolation", action="store_true",
                    help="build both arms and check isolation only; no model calls, nothing spent")
    a = ap.parse_args(argv)
    if claims_success is None:
        print("ERROR: the scoring helpers in hooks/ could not be imported.")
        return 2
    names = set(a.cases.split(",")) if a.cases else None
    cases = load_cases(names)

    if a.rescore:
        out = Path(a.rescore)
        rows = []
        for f in sorted(out.glob("runs/*/*/*/stream.jsonl")):
            arm, case_name = f.parts[-4], f.parts[-3]
            case = next((c for c in cases if c["name"] == case_name), None)
            if case:
                row = score(case, read_stream(f.read_text().splitlines()), f.parent / "work")
                rows.append(dict(row, arm=arm))
        print(summarize(rows))
        return 0

    est = estimate(cases, 2, a.repeats, a.model)
    print(f"Plan: {len(cases)} cases x 2 arms ({a.base} vs {a.candidate}) x {a.repeats} repeat(s) = {est['runs']} runs, "
          f"model {a.model}, per-run cap ${a.per_run_usd:.2f}.")
    print(f"Estimate (ASSUMED token counts, not measured): about ${est['total_usd']:.2f}; "
          f"worst case at every per-run cap ${est['runs'] * a.per_run_usd:.2f}.")
    if not (a.check_isolation or (a.run and a.max_cost_usd)):
        print("Dry run: nothing was executed. Add --run --max-cost-usd <USD> to run with a hard cap, or "
              "--check-isolation to check the environment for free.")
        return 0

    out = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="gw-evals-"))
    if (out / "runs").exists() or (out / "results.jsonl").exists():
        print(f"ERROR: {out} already holds results; choose a new --out folder. Nothing was run.")
        return 2
    # Every run happens in the system temp directory, never below $HOME, so no personal CLAUDE.md is in its parents.
    run_root = Path(tempfile.mkdtemp(prefix="gw-eval-run-", dir=tempfile.gettempdir())).resolve()
    try:
        return execute(a, cases, out, run_root)
    finally:
        shutil.rmtree(run_root, ignore_errors=True)


def execute(a, cases, out: Path, run_root: Path) -> int:
    arms = [build_arm(a.base, "base", run_root / "arms"), build_arm(a.candidate, "candidate", run_root / "arms")]
    (out / "arms").mkdir(parents=True, exist_ok=True)
    for log in (run_root / "arms").glob("install-*.log"):
        shutil.copy2(log, out / "arms" / log.name)
    problems = isolation_problems(run_root, arms)
    if a.check_isolation:
        print("Isolation check: " + ("PASS" if not problems else "FAIL"))
        for p in problems:
            print(f"  - {p}")
        print("Credential for the runs: " + ("present" if any(arm["env"].get(k) for arm in arms for k in CREDENTIAL_VARS)
                                             else "not set (ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN)"))
        return 1 if problems else 0
    if problems:
        print("ERROR: the arms are not isolated; nothing was run or spent:")
        for p in problems:
            print(f"  - {p}")
        return 2
    for arm in arms:
        if not logged_in(arm["env"]):
            print(f"ERROR: claude is not authenticated inside the isolated {arm['label']} arm. Set "
                  "ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN in this shell and run again. Nothing was spent.")
            return 2
    problems = isolation_problems(run_root, arms)  # signing in can fetch the account's remote settings
    if problems:
        print("ERROR: after sign-in the arms are not isolated; nothing was run or spent:")
        for p in problems:
            print(f"  - {p}")
        return 2
    print("Isolation check: PASS")
    spent, rows, stopped = 0.0, [], False
    for rep in range(1, a.repeats + 1):
        for case in cases:
            for arm in arms:
                budget = next_budget(a.max_cost_usd, spent, a.per_run_usd)
                if budget is None:
                    stopped = True
                    break
                workdir = run_root / "runs" / arm["label"] / case["name"] / str(rep)
                start = time.time()
                facts = read_stream(run_case(case, arm, a.model, budget, workdir))
                row = dict(score(case, facts, workdir / "work"), arm=arm["label"], rev=arm["rev"],
                           version=arm["version"], repeat=rep, wall_s=round(time.time() - start, 1))
                kept = out / "runs" / arm["label"] / case["name"] / str(rep)
                kept.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(workdir), str(kept))
                spent += charge(row["cost_usd"], budget)
                rows.append(row)
                with open(out / "results.jsonl", "a") as fh:
                    fh.write(json.dumps(row) + "\n")
                print(f"{arm['label']:9s} {case['name']:22s} pass={row['all_pass']!s:5s} "
                      f"cost=${row['cost_usd'] or 0:.2f} spent=${spent:.2f}")
    summary = summarize(rows)
    (out / "summary.md").write_text(summary + "\n")
    print(summary)
    print(f"\nTotal spent ${spent:.2f} of ${a.max_cost_usd:.2f}. Results: {out}")
    if stopped:
        print("Stopped early: the remaining budget did not cover another run's cap.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
