#!/usr/bin/env python3
"""groundwork-report — deterministic Groundwork health dashboard from local telemetry.

    events.jsonl  →  this generator (aggregate, compute)  →  dashboard.html (+ dated snapshots, .md)

No server, no LLM, no network, stdlib only. The browser never parses the raw telemetry file: the
generator aggregates it into small day-level buckets (bounded), embeds those, and the page's
JavaScript recomputes every metric client-side when a filter changes. The same computation is
implemented once in Python (for the Markdown snapshot and tests) and once in JS (for filters);
tests assert the two agree.

Commands
  generate  [--window DAYS] [--snapshot] [--events PATH] [--out DIR] [--now YYYY-MM-DD]
  schedule  disabled|daily|weekly|monthly|yearly  [--hour H]      (macOS launchd, no Claude needed)
  status
  architecture [--inventory PATH] [--tasks DIR] [--audit PATH] [--out DIR]   (platform view, architecture.html)

Config: <config dir>/groundwork/report.json  {"schedule": "weekly", "window_days": 30, "hour": 8}
Config dir = $CLAUDE_CONFIG_DIR or ~/.claude. Reports: <config dir>/groundwork/reports/.

Failure isolation: this is a separate process run by launchd or by hand; it never runs inside a
hook, so nothing here can affect task execution or telemetry collection.
"""
import argparse
import datetime as dt
import html
import json
import os
import plistlib
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

VERSION = "1"
MAX_BYTES = 64 * 1024 * 1024       # never read more than the last 64 MB of telemetry
MAX_BUCKETS = 4000                 # above this, days collapse into ISO weeks
TOOL_NAME_CAP = 80                 # defensive bound only, matches hooks/groundwork_telemetry.py's own cap
MIN_TREND_N = 5                    # both periods need at least this many known outcomes
OUTCOMES = ("complete", "partial", "blocked", "failed", "unknown")
VALIDATIONS = ("verified", "partial", "not_verified", "unknown")
EXEC_MODES = ("single_agent", "subagents", "agent_team", "unknown")
FREQS = ("disabled", "daily", "weekly", "monthly", "yearly")
LABEL = "com.groundwork.report"


# ---------------------------------------------------------------- paths / config
def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))


def events_path() -> Path:
    return Path(os.path.expanduser(os.environ.get("GROUNDWORK_TELEMETRY_PATH") or str(config_dir() / "groundwork" / "telemetry" / "events.jsonl")))


def tool_events_path() -> Path:
    """The per-tool-call sibling file (hooks/groundwork_telemetry.py's PostToolUse/
    PostToolUseFailure records) — a separate file and schema from events.jsonl; see that hook's
    module docstring for why. Read-only here, same as events_path()."""
    return Path(os.path.expanduser(os.environ.get("GROUNDWORK_TOOL_TELEMETRY_PATH") or str(config_dir() / "groundwork" / "telemetry" / "tool_events.jsonl")))


def reports_dir() -> Path:
    return config_dir() / "groundwork" / "reports"


def config_path() -> Path:
    return config_dir() / "groundwork" / "report.json"


DEFAULT_CONFIG = {"schedule": "weekly", "window_days": 30, "hour": 8}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        data = json.loads(config_path().read_text())
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
    except Exception:
        pass
    if cfg["schedule"] not in FREQS:
        cfg["schedule"] = "weekly"
    try:
        cfg["window_days"] = max(1, int(cfg["window_days"]))
        cfg["hour"] = min(23, max(0, int(cfg["hour"])))
    except Exception:
        cfg["window_days"], cfg["hour"] = 30, 8
    return cfg


def save_config(cfg: dict) -> None:
    config_path().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    config_path().write_text(json.dumps(cfg, indent=2) + "\n")


# ---------------------------------------------------------------- load + normalise
def _label(v, default="unknown") -> str:
    v = str(v or "").strip().lower()
    return v[:32] if v and v.replace("_", "").replace("-", "").replace(":", "").replace(" ", "").replace(".", "").isalnum() else default


def normalise(raw: dict):
    """One telemetry line (schema 1 flat or schema 2) → a small flat record, or None."""
    if not isinstance(raw, dict):
        return None
    ts = str(raw.get("ts") or "")
    if len(ts) < 10 or not ts[:4].isdigit():
        return None
    try:
        day = dt.date.fromisoformat(ts[:10])
    except ValueError:
        return None
    if raw.get("schema") == 2:
        ob = raw.get("observed") if isinstance(raw.get("observed"), dict) else {}
        de = raw.get("declared") if isinstance(raw.get("declared"), dict) else {}
        block = bool(de.get("block_present", True))
    else:  # schema 1: flat, always had a block
        ob = de = raw
        block = True
    outcome = _label(de.get("outcome"))
    validation = _label(de.get("validation"))
    ex = _label(de.get("execution_mode"))
    return {
        "day": day.isoformat(),
        "profile": _label(ob.get("profile")),
        "playbook": _label(de.get("playbook")).upper()[:16],
        "version": _label(raw.get("harness_version")),
        "environment": _label(de.get("environment")),
        "exec": ex if ex in EXEC_MODES else "unknown",
        "outcome": outcome if outcome in OUTCOMES else "unknown",
        "validation": validation if validation in VALIDATIONS else "unknown",
        "block": block,
        "evidence": bool(de.get("evidence_sources")) if isinstance(de.get("evidence_sources"), list) else False,
        "tests": bool(ob.get("tests_run")),
        "impl": bool(ob.get("implementation_performed")),
        "deploy": bool(ob.get("deployment_performed")),
        "clarify": bool(de.get("clarification_required")),
        "tools": [str(t)[:40] for t in (ob.get("tools") or []) if isinstance(t, str)][:40],
        "mcp": [str(t)[:40] for t in (ob.get("mcp_servers") or []) if isinstance(t, str)][:20],
        # for context_bands() only — never copied into buckets, so the page never embeds them
        "ctx": _ctx(ob.get("ctx_pct")),
        "sid": str(raw.get("session_id") or "")[:80],
        "ts": ts[:20],
    }


def _ctx(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100 else None


def load_events(path: Path):
    """Bounded, tolerant read: malformed lines are counted and skipped."""
    records, stats = [], {"lines": 0, "malformed": 0, "bytes_skipped": 0}
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > MAX_BYTES:
                f.seek(size - MAX_BYTES)
                f.readline()  # drop the partial line
                stats["bytes_skipped"] = size - MAX_BYTES
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                stats["lines"] += 1
                try:
                    rec = normalise(json.loads(raw))
                except Exception:
                    rec = None
                if rec is None:
                    stats["malformed"] += 1
                else:
                    records.append(rec)
    except FileNotFoundError:
        pass
    return records, stats


def normalise_tool(raw: dict):
    """One tool_events.jsonl line (hooks/groundwork_telemetry.py's per-call schema) -> a small flat
    record, or None. Deliberately separate from normalise() above: different file, different
    schema, no shared dimensions (no profile/playbook/version/environment — a single tool call
    carries none of those) — folding the two into one normaliser would just be two unrelated
    branches pretending to be one function."""
    if not isinstance(raw, dict) or raw.get("schema") != 1:
        return None
    ts = str(raw.get("ts") or "")
    if len(ts) < 10 or not ts[:4].isdigit():
        return None
    try:
        day = dt.date.fromisoformat(ts[:10])
    except ValueError:
        return None
    # Unlike _label() fields below, the tool name is kept at its original case: it is an
    # identifier (e.g. "Bash", "mcp__github__list_prs"), not a free-text label to fold/validate —
    # normalise() above treats the per-turn record's own `tools` list the same way.
    tool = str(raw.get("tool") or "").strip()[:TOOL_NAME_CAP]
    if not tool:
        return None
    category = _label(raw.get("category"))
    return {"day": day.isoformat(), "tool": tool, "category": category if category in ("builtin", "mcp") else "unknown",
            "success": bool(raw.get("success")), "interrupted": raw.get("interrupted") is True}


def load_tool_events(path: Path):
    """Bounded, tolerant read of the per-tool-call sibling file — same shape of contract as
    load_events() (malformed lines counted and skipped, never raises on a missing file)."""
    records, stats = [], {"lines": 0, "malformed": 0, "bytes_skipped": 0}
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > MAX_BYTES:
                f.seek(size - MAX_BYTES)
                f.readline()
                stats["bytes_skipped"] = size - MAX_BYTES
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                stats["lines"] += 1
                try:
                    rec = normalise_tool(json.loads(raw))
                except Exception:
                    rec = None
                if rec is None:
                    stats["malformed"] += 1
                else:
                    records.append(rec)
    except FileNotFoundError:
        pass
    return records, stats


# ---------------------------------------------------------------- context bands
CTX_BANDS = ((0, 30), (30, 50), (50, 70), (70, 85), (85, 101))
CTX_MAX_AGE_S = 15 * 60            # same limit as hooks/groundwork_telemetry.py: older readings are not this task's


def usage_path() -> Path:
    override = os.environ.get("GROUNDWORK_USAGE_PATH")
    return Path(os.path.expanduser(override)) if override else config_dir() / "groundwork" / "telemetry" / "usage.jsonl"


def _epoch(ts: str):
    try:
        return dt.datetime.strptime(ts[:20], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except Exception:
        return None


def load_usage(path: Path) -> dict:
    """session_id -> sorted [(epoch, ctx_pct)] from the statusLine usage records (kept about 8 days)."""
    out = defaultdict(list)
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > MAX_BYTES:
                f.seek(size - MAX_BYTES)
                f.readline()
            for raw in f:
                try:
                    r = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(r, dict):
                    continue
                t, pct = _epoch(str(r.get("ts") or "")), _ctx(r.get("ctx_pct"))
                if t is not None and pct is not None and r.get("session_id"):
                    out[str(r["session_id"])[:80]].append((t, pct))
    except (FileNotFoundError, OSError):
        pass
    for v in out.values():
        v.sort()
    return out


def _ctx_from_usage(usage: dict, sid: str, ts: str):
    """Latest statusLine reading for the session at or before the task ended, if recent enough."""
    end = _epoch(ts)
    if end is None or sid not in usage:
        return None
    best = None
    for t, pct in usage[sid]:
        if t > end:
            break
        best = (t, pct)
    return best[1] if best and end - best[0] <= CTX_MAX_AGE_S else None


def context_bands(records: list, usage: dict, window_days, ref: dt.date) -> dict:
    """Outcome rates by context-window fill at task end, for the same period as the main report.
    Uses the context % the telemetry hook recorded; for older records, the statusLine reading
    at or just before the task ended. Same rate definitions as _summarise()."""
    if window_days:
        start = ref - dt.timedelta(days=window_days)
        sel = [r for r in records if start < dt.date.fromisoformat(r["day"]) <= ref]
    else:
        sel = records
    acc = [Counter() for _ in CTX_BANDS]
    recorded = joined = unmatched = 0
    for r in sel:
        pct = r.get("ctx")
        if pct is not None:
            recorded += 1
        else:
            pct = _ctx_from_usage(usage, r.get("sid", ""), r.get("ts", ""))
            if pct is None:
                unmatched += 1
                continue
            joined += 1
        i = next(i for i, (lo, hi) in enumerate(CTX_BANDS) if lo <= pct < hi)
        c = acc[i]
        c["n"] += 1
        c[r["outcome"]] += 1
        c["corroborated"] += 1 if (r["outcome"] == "complete" and (r["tests"] or r["deploy"])) else 0
    bands = []
    for (lo, hi), c in zip(CTX_BANDS, acc):
        known = sum(c[o] for o in OUTCOMES if o != "unknown")
        bands.append({"band": f"{lo}–{min(hi, 100)}%", "n": c["n"], "known": known,
                      "completion": _rate(c["complete"], known),
                      "verified_outcome": _rate(c["corroborated"], c["complete"]),
                      "gap": _rate(c["partial"] + c["blocked"] + c["failed"], known),
                      "low_n": known < MIN_TREND_N})
    return {"bands": bands, "recorded": recorded, "joined": joined, "unmatched": unmatched}


CTX_NOTE = ("Context fill = how full the context window was when the task ended (from the statusLine; the reading can lag by up to 15 minutes). "
            "This shows association, not cause: fuller contexts often mean longer, harder tasks. "
            "Outcome is what the model declared; verified outcome needs an observed test or deploy run. "
            f"Bands with fewer than {MIN_TREND_N} known outcomes are marked low data. "
            "Tasks with no statusLine reading (headless runs, statusLine off, or older than the ~8 days of usage records) are not placed in a band.")


def aggregate_tool_calls(records: list, window_days, ref: dt.date, top_n: int = 15) -> dict:
    """Per-tool call counts and success rate within the same (ref - window, ref] period compute()
    uses for the main report — a small, separate computation (no shared buckets with aggregate()/
    compute(): this data has no profile/playbook/version/environment dimensions to key by, and no
    interactive filters reference it, so it is not wired into render_html()/the JS twin — see
    hooks/groundwork_telemetry.py's module docstring and the CHANGELOG entry for why this stays a
    Markdown-only addition rather than a new dashboard panel)."""
    if window_days:
        start = ref - dt.timedelta(days=window_days)
        sel = [r for r in records if start < dt.date.fromisoformat(r["day"]) <= ref]
    else:
        sel = records
    by_tool = {}
    for r in sel:
        b = by_tool.setdefault(r["tool"], {"category": r["category"], "n": 0, "ok": 0, "intr": 0})
        b["n"] += 1
        b["ok"] += 1 if r["success"] else 0
        b["intr"] += 1 if r.get("interrupted") else 0
    top = sorted(by_tool.items(), key=lambda kv: (-kv[1]["n"], kv[0]))[:top_n]
    total = len(sel)
    ok_total = sum(b["ok"] for b in by_tool.values())
    intr_total = sum(b["intr"] for b in by_tool.values())
    # An interrupted call ended as an abort, not as an error the tool reported (Claude Code hooks
    # docs): neither a success nor a tool failure, so it stays out of every success-rate denominator.
    return {"total": total, "interrupted": intr_total, "success": _rate(ok_total, total - intr_total),
            "by_tool": [{"tool": t, "category": b["category"], "n": b["n"], "ok": b["ok"], "interrupted": b["intr"],
                          "rate": _rate(b["ok"], b["n"] - b["intr"])} for t, b in top]}


# ---------------------------------------------------------------- aggregate
def aggregate(records: list):
    """Day-level buckets keyed by the filterable dimensions; counters only, no identifiers."""
    def build(day_of):
        acc = {}
        for r in records:
            k = (day_of(r["day"]), r["profile"], r["playbook"], r["version"], r["environment"], r["exec"])
            b = acc.get(k)
            if b is None:
                b = acc[k] = {"n": 0, "outcome": Counter(), "validation": Counter(), "block": 0, "evidence": 0,
                              "tests": 0, "impl": 0, "deploy": 0, "clarify": 0, "corroborated": 0,
                              "impl_unverified": 0, "tools": Counter(), "mcp": Counter()}
            b["n"] += 1
            b["outcome"][r["outcome"]] += 1
            b["validation"][r["validation"]] += 1
            b["block"] += r["block"]
            b["evidence"] += r["evidence"]
            b["tests"] += r["tests"]
            b["impl"] += r["impl"]
            b["deploy"] += r["deploy"]
            b["clarify"] += r["clarify"]
            b["corroborated"] += 1 if (r["outcome"] == "complete" and (r["tests"] or r["deploy"])) else 0
            b["impl_unverified"] += 1 if (r["impl"] and r["validation"] != "verified") else 0
            for t in r["tools"]:
                b["tools"][t] += 1
            for t in r["mcp"]:
                b["mcp"][t] += 1
        return acc

    acc = build(lambda d: d)
    granularity = "day"
    if len(acc) > MAX_BUCKETS:
        acc = build(lambda d: (dt.date.fromisoformat(d) - dt.timedelta(days=dt.date.fromisoformat(d).weekday())).isoformat())
        granularity = "week"
    out = []
    for (day, profile, playbook, version, env, ex), b in sorted(acc.items()):
        out.append({"day": day, "profile": profile, "playbook": playbook, "version": version, "environment": env, "exec": ex,
                    "n": b["n"], "outcome": dict(b["outcome"]), "validation": dict(b["validation"]), "block": b["block"],
                    "evidence": b["evidence"], "tests": b["tests"], "impl": b["impl"], "deploy": b["deploy"],
                    "clarify": b["clarify"], "corroborated": b["corroborated"], "impl_unverified": b["impl_unverified"],
                    "tools": dict(b["tools"].most_common(40)), "mcp": dict(b["mcp"].most_common(20))})
    return out, granularity


# ---------------------------------------------------------------- compute (Python twin of the JS)
def pct0(rate: float) -> int:
    """Whole percent, round half up — identical to the JS pct0 so both renderers print the same digits."""
    return int(rate + 0.5)


def _rate(num: int, den: int):
    # one decimal, round half up — the same rule as the JS rate(), so the two twins never differ
    return None if den <= 0 else {"rate": int(1000.0 * num / den + 0.5) / 10.0, "num": num, "den": den}


def _in(b: dict, f: dict) -> bool:
    for k in ("profile", "playbook", "version", "environment"):
        v = f.get(k, "all")
        if v != "all" and b[k] != v:
            return False
    return True


def _summarise(buckets: list) -> dict:
    n = sum(b["n"] for b in buckets)
    oc = Counter()
    vc = Counter()
    for b in buckets:
        oc.update(b["outcome"])
        vc.update(b["validation"])
    known = sum(oc[o] for o in OUTCOMES if o != "unknown")
    vknown = sum(vc[v] for v in VALIDATIONS if v != "unknown")
    block = sum(b["block"] for b in buckets)
    return {
        "total": n,
        "completion": _rate(oc["complete"], known),
        "gap": _rate(oc["partial"] + oc["blocked"] + oc["failed"], known),
        "verified_outcome": _rate(sum(b["corroborated"] for b in buckets), oc["complete"]),
        "validation": _rate(vc["verified"], vknown),
        "evidence": _rate(sum(b["evidence"] for b in buckets), block),
        "compliance": _rate(block, n),
        "outcomes": {o: oc[o] for o in OUTCOMES},
        "validations": {v: vc[v] for v in VALIDATIONS},
        "impl_unverified": sum(b["impl_unverified"] for b in buckets),
        "clarify": sum(b["clarify"] for b in buckets),
        "known": known,
    }


def compute(buckets: list, window_days, ref: dt.date, filters=None) -> dict:
    """window_days: int or None (all data). Current period = (ref - window, ref]; previous = the
    equivalent period before it. Everything is derived from bucket counters only."""
    f = filters or {}
    sel = [b for b in buckets if _in(b, f)]
    if window_days:
        start = ref - dt.timedelta(days=window_days)
        prev_start = start - dt.timedelta(days=window_days)
        cur = [b for b in sel if start < dt.date.fromisoformat(b["day"]) <= ref]
        prev = [b for b in sel if prev_start < dt.date.fromisoformat(b["day"]) <= start]
    else:
        cur, prev = sel, []
    s = _summarise(cur)
    p = _summarise(prev) if prev else None
    trends = {}
    for m in ("completion", "gap", "verified_outcome", "validation", "evidence", "compliance"):
        a, b = s.get(m), (p or {}).get(m)
        if a and b and a["den"] >= MIN_TREND_N and b["den"] >= MIN_TREND_N:
            trends[m] = round(a["rate"] - b["rate"], 1)
    by_playbook = {}
    for pb in sorted({b["playbook"] for b in cur}):
        by_playbook[pb] = _summarise([b for b in cur if b["playbook"] == pb])
    exec_modes = Counter()
    versions = Counter()
    tools = Counter()
    mcp = Counter()
    for b in cur:
        exec_modes[b["exec"]] += b["n"]
        versions[b["version"]] += b["n"]
        tools.update(b["tools"])
        mcp.update(b["mcp"])
    weeks = defaultdict(list)
    for b in cur:
        d = dt.date.fromisoformat(b["day"])
        weeks[(d - dt.timedelta(days=d.weekday())).isoformat()].append(b)
    series = []
    for wk in sorted(weeks):
        ws = _summarise(weeks[wk])
        series.append({"week": wk, "n": ws["total"], "completion": ws["completion"], "gap": ws["gap"],
                       "validation": ws["validation"], "evidence": ws["evidence"]})
    top = lambda c, k: dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:k])
    return {"summary": s, "previous": p, "trends": trends, "by_playbook": by_playbook,
            "exec_modes": dict(exec_modes), "versions": dict(versions), "tools": top(tools, 12),
            "mcp": top(mcp, 12), "series": series, "gaps": gap_findings(s, by_playbook),
            "rework": None, "accuracy": None}  # not collected by telemetry → insufficient data


def gap_findings(s: dict, by_playbook: dict) -> list:
    """Deterministic attention items — sentences built only from counts."""
    out = []
    if s["total"] == 0:
        return ["No tasks recorded in this period."]
    worst = None
    for pb, v in by_playbook.items():
        g = v["gap"]
        if g and g["den"] >= 3 and (worst is None or g["rate"] > worst[1]["rate"]):
            worst = (pb, g)
    if worst and worst[1]["rate"] > 0:
        pb, g = worst
        out.append(f"{pb} has the highest gap rate: {pct0(g['rate'])}% ({g['num']}/{g['den']} known outcomes not complete).")
    if s["compliance"] and s["compliance"]["rate"] < 100:
        out.append(f"Metadata compliance is {pct0(s['compliance']['rate'])}% ({s['compliance']['den'] - s['compliance']['num']} of {s['compliance']['den']} tool-using tasks had no Harness metadata block).")
    if s["impl_unverified"]:
        out.append(f"{s['impl_unverified']} task(s) that changed files did not declare verified validation.")
    unk = s["outcomes"]["unknown"]
    if unk:
        out.append(f"{unk} task(s) had no recognisable outcome (status sentence missing or ambiguous).")
    if s["outcomes"]["blocked"]:
        out.append(f"{s['outcomes']['blocked']} task(s) ended blocked; {s['clarify']} asked a clarifying question.")
    if s["outcomes"]["failed"]:
        out.append(f"{s['outcomes']['failed']} task(s) ended failed.")
    if s["verified_outcome"] and s["verified_outcome"]["rate"] < 100:
        out.append(f"{s['verified_outcome']['den'] - s['verified_outcome']['num']} of {s['verified_outcome']['den']} completed tasks had no observed test or deploy run backing the outcome.")
    return out or ["No gaps detected in this period."]


# ---------------------------------------------------------------- render: markdown
def fmt(r) -> str:
    return f"{pct0(r['rate'])}% ({r['num']}/{r['den']})" if r else "N/A (insufficient data)"


def fmt_trend(v) -> str:
    return "" if v is None else f" {'↑' if v > 0 else '↓' if v < 0 else '→'}{pct0(abs(v))}%"


def render_markdown(m: dict, meta: dict, tool_metrics: dict = None, ctx_bands: dict = None) -> str:
    s, t = m["summary"], m["trends"]
    lines = [f"# Groundwork health — {meta['generated']}", "",
             f"Window: last {meta['window_days']} days (to {meta['ref']}) · filters: none · source: {meta['events']} ({meta['stats']['lines']} lines, {meta['stats']['malformed']} skipped)", "",
             "## Summary", "",
             f"- Total tasks: {s['total']}",
             f"- Completion: {fmt(s['completion'])}{fmt_trend(t.get('completion'))}",
             f"- Verified outcome (complete + observed test/deploy): {fmt(s['verified_outcome'])}{fmt_trend(t.get('verified_outcome'))}",
             f"- Gap rate: {fmt(s['gap'])}{fmt_trend(t.get('gap'))}",
             f"- Validation pass: {fmt(s['validation'])}{fmt_trend(t.get('validation'))}",
             f"- Evidence coverage: {fmt(s['evidence'])}{fmt_trend(t.get('evidence'))}",
             f"- Metadata compliance: {fmt(s['compliance'])}{fmt_trend(t.get('compliance'))}",
             "- Rework rate: N/A (not collected)",
             "- Verified accuracy: Insufficient data (no objective ground truth collected)", "",
             "## Gaps / attention", ""] + [f"- {g}" for g in m["gaps"]] + ["", "## By playbook", "", "| Playbook | Tasks | Completion | Gap | Validation |", "|---|---|---|---|---|"]
    for pb, v in m["by_playbook"].items():
        lines.append(f"| {pb} | {v['total']} | {fmt(v['completion'])} | {fmt(v['gap'])} | {fmt(v['validation'])} |")
    lines += ["", "## Execution modes", ""] + [f"- {k}: {v}" for k, v in sorted(m["exec_modes"].items())]
    lines += ["", "## Harness versions", ""] + [f"- {k}: {v}" for k, v in sorted(m["versions"].items())]
    lines += ["", "## Tools (top)", ""] + [f"- {k}: {v}" for k, v in m["tools"].items()]
    if tool_metrics and tool_metrics["total"]:
        lines += ["", "## Tool call reliability (per call)", "",
                   f"- Executed tool calls observed in this period: {tool_metrics['total']}",
                   f"- Overall success rate: {fmt(tool_metrics['success'])}"]
        if tool_metrics.get("interrupted"):
            lines.append(f"- Interrupted before finishing (not a tool failure, excluded from the success rate): {tool_metrics['interrupted']}")
        lines += ["", "| Tool | Category | Calls | Success rate |", "|---|---|---|---|"]
        for row in tool_metrics["by_tool"]:
            lines.append(f"| {row['tool']} | {row['category']} | {row['n']} | {fmt(row['rate'])} |")
        lines += ["", "_Per-call data (PostToolUse/PostToolUseFailure): which tools and MCP servers are actually used, and whether each call succeeded — tool name, category, success/failure and timestamp only, never command, prompt, response or tool-input/output content. Only calls that finished or failed are counted: calls denied by permissions or rejected before execution fire neither hook, and a tool cancelled mid-run fires no failure event, so none of them appear here. Not broken down by profile/playbook/version/environment (a single tool call carries none of those) and not part of the filterable dashboard above._", ""]
    if ctx_bands and not (ctx_bands["recorded"] + ctx_bands["joined"]):
        # no table without data: an empty table would read as rates, and band labels contain "0%"
        lines += ["", "## Outcome by context fill at task end", "",
                  f"- No task in this period has a context reading ({ctx_bands['unmatched']} not placed)."]
    elif ctx_bands:
        lines += ["", "## Outcome by context fill at task end", "",
                  f"- Tasks placed in a band: {ctx_bands['recorded'] + ctx_bands['joined']} ({ctx_bands['recorded']} recorded by the hook, {ctx_bands['joined']} matched from statusLine records); not placed: {ctx_bands['unmatched']}",
                  "", "| Context fill | Tasks | Completion | Verified outcome | Gap rate |", "|---|---|---|---|---|"]
        for b in ctx_bands["bands"]:
            low = " (low data)" if b["low_n"] and b["n"] else ""
            lines.append(f"| {b['band']}{low} | {b['n']} | {fmt(b['completion'])} | {fmt(b['verified_outcome'])} | {fmt(b['gap'])} |")
        lines += ["", f"_{CTX_NOTE}_"]
    lines += ["", "_Declared fields (outcome, validation, evidence, playbook) are what the model stated; observed fields (tools, files, tests, deploys, profile) were determined by the hook. No prompts, responses, code or secrets are stored._", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- render: html
CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2430;--muted:#66717f;--line:#e3e7ec;--ok:#2f8f5b;--bad:#c9463d}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
header{background:var(--card);border-bottom:1px solid var(--line);padding:14px 22px;display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}
header h1{font-size:17px;margin:0 14px 0 0;font-weight:650}header .meta{color:var(--muted);font-size:12px;margin-left:auto}
label.f{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--muted)}select{font:inherit;font-size:13px;padding:4px 6px;border:1px solid var(--line);border-radius:6px;background:#fff;color:var(--ink)}
main{padding:18px 22px;max-width:1280px;margin:0 auto}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.card .k{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.03em}.card .v{font-size:24px;font-weight:650;margin:4px 0 2px}
.card .s{font-size:11.5px;color:var(--muted)}.card .t{font-size:12px;font-weight:600;margin-left:6px}.up{color:var(--ok)}.down{color:var(--bad)}.flat{color:var(--muted)}.na .v{color:var(--muted);font-size:18px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px;margin-bottom:18px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;min-height:120px}.panel h2{font-size:13.5px;margin:0 0 8px;font-weight:650}
.panel.wide{grid-column:1/-1}svg{width:100%;height:auto;display:block}.legend{display:flex;flex-wrap:wrap;gap:12px;font-size:12px;color:var(--muted);margin-top:6px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.empty{color:var(--muted);font-size:13px;padding:20px 0;text-align:center}
ul.gaps{margin:0;padding-left:18px}ul.gaps li{margin:4px 0}
table.ctx{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}table.ctx th,table.ctx td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line)}table.ctx th{color:var(--muted);font-weight:600;font-size:12px}.note{color:var(--muted);font-size:12px;margin:6px 0}.low{color:var(--bad);font-size:11px}
footer{color:var(--muted);font-size:12px;padding:8px 22px 26px;max-width:1280px;margin:0 auto}footer p{margin:4px 0}
@media (max-width:600px){header{padding:12px}main{padding:12px}.card .v{font-size:20px}}
"""

# The JS twin of compute(): same inputs (buckets, window, ref, filters), same numbers.
JS = r"""
const OUTCOMES=["complete","partial","blocked","failed","unknown"],VALS=["verified","partial","not_verified","unknown"],MIN_TREND_N=5;
function rate(n,d){return d>0?{rate:Math.round(1000*n/d)/10,num:n,den:d}:null}
function pct0(r){return Math.floor(r+0.5)}
function count(bs,key){const c={};for(const b of bs)for(const k in b[key])c[k]=(c[k]||0)+b[key][k];return c}
function sum(bs,k){let s=0;for(const b of bs)s+=b[k];return s}
function summarise(bs){const n=sum(bs,"n"),oc=count(bs,"outcome"),vc=count(bs,"validation");const g=k=>oc[k]||0,v=k=>vc[k]||0;
 const known=g("complete")+g("partial")+g("blocked")+g("failed"),vknown=v("verified")+v("partial")+v("not_verified"),block=sum(bs,"block");
 return{total:n,completion:rate(g("complete"),known),gap:rate(g("partial")+g("blocked")+g("failed"),known),verified_outcome:rate(sum(bs,"corroborated"),g("complete")),
 validation:rate(v("verified"),vknown),evidence:rate(sum(bs,"evidence"),block),compliance:rate(block,n),outcomes:Object.fromEntries(OUTCOMES.map(o=>[o,g(o)])),
 validations:Object.fromEntries(VALS.map(x=>[x,v(x)])),impl_unverified:sum(bs,"impl_unverified"),clarify:sum(bs,"clarify"),known}}
function dstr(d){return d.toISOString().slice(0,10)}
function addDays(d,n){const x=new Date(d.getTime());x.setUTCDate(x.getUTCDate()+n);return x}
function weekStart(s){const d=new Date(s+"T00:00:00Z");return dstr(addDays(d,-((d.getUTCDay()+6)%7)))}
function gapFindings(s,byPb){const out=[];if(s.total===0)return["No tasks recorded in this period."];
 let worst=null;for(const pb in byPb){const g=byPb[pb].gap;if(g&&g.den>=3&&(!worst||g.rate>worst[1].rate))worst=[pb,g]}
 if(worst&&worst[1].rate>0)out.push(`${worst[0]} has the highest gap rate: ${pct0(worst[1].rate)}% (${worst[1].num}/${worst[1].den} known outcomes not complete).`);
 if(s.compliance&&s.compliance.rate<100)out.push(`Metadata compliance is ${pct0(s.compliance.rate)}% (${s.compliance.den-s.compliance.num} of ${s.compliance.den} tool-using tasks had no Harness metadata block).`);
 if(s.impl_unverified)out.push(`${s.impl_unverified} task(s) that changed files did not declare verified validation.`);
 if(s.outcomes.unknown)out.push(`${s.outcomes.unknown} task(s) had no recognisable outcome (status sentence missing or ambiguous).`);
 if(s.outcomes.blocked)out.push(`${s.outcomes.blocked} task(s) ended blocked; ${s.clarify} asked a clarifying question.`);
 if(s.outcomes.failed)out.push(`${s.outcomes.failed} task(s) ended failed.`);
 if(s.verified_outcome&&s.verified_outcome.rate<100)out.push(`${s.verified_outcome.den-s.verified_outcome.num} of ${s.verified_outcome.den} completed tasks had no observed test or deploy run backing the outcome.`);
 return out.length?out:["No gaps detected in this period."]}
function computeMetrics(buckets,windowDays,refStr,filters){const f=filters||{};const ref=new Date(refStr+"T00:00:00Z");
 const sel=buckets.filter(b=>["profile","playbook","version","environment"].every(k=>!f[k]||f[k]==="all"||b[k]===f[k]));
 let cur=sel,prev=[];if(windowDays){const start=dstr(addDays(ref,-windowDays)),pstart=dstr(addDays(ref,-2*windowDays));cur=sel.filter(b=>b.day>start&&b.day<=refStr);prev=sel.filter(b=>b.day>pstart&&b.day<=start)}
 const s=summarise(cur),p=prev.length?summarise(prev):null,trends={};
 for(const m of["completion","gap","verified_outcome","validation","evidence","compliance"]){const a=s[m],b=p&&p[m];if(a&&b&&a.den>=MIN_TREND_N&&b.den>=MIN_TREND_N)trends[m]=Math.round(10*(a.rate-b.rate))/10}
 const byPb={};for(const pb of[...new Set(cur.map(b=>b.playbook))].sort())byPb[pb]=summarise(cur.filter(b=>b.playbook===pb));
 const ex={},ver={},tools={},mcp={};for(const b of cur){ex[b.exec]=(ex[b.exec]||0)+b.n;ver[b.version]=(ver[b.version]||0)+b.n;for(const t in b.tools)tools[t]=(tools[t]||0)+b.tools[t];for(const t in b.mcp)mcp[t]=(mcp[t]||0)+b.mcp[t]}
 const top=(o,k)=>Object.fromEntries(Object.entries(o).sort((a,b)=>b[1]-a[1]||(a[0]<b[0]?-1:1)).slice(0,k));
 const weeks={};for(const b of cur){const w=weekStart(b.day);(weeks[w]=weeks[w]||[]).push(b)}
 const series=Object.keys(weeks).sort().map(w=>{const ws=summarise(weeks[w]);return{week:w,n:ws.total,completion:ws.completion,gap:ws.gap,validation:ws.validation,evidence:ws.evidence}});
 return{summary:s,previous:p,trends,by_playbook:byPb,exec_modes:ex,versions:ver,tools:top(tools,12),mcp:top(mcp,12),series,gaps:gapFindings(s,byPb),rework:null,accuracy:null}}
if(typeof module!=="undefined")module.exports={computeMetrics};
"""

JS_UI = r"""
const D=JSON.parse(document.getElementById("gw-data").textContent);
const $=s=>document.querySelector(s),esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const C={completion:"#2b6cb0",gap:"#c9463d",validation:"#2f8f5b",evidence:"#7c5cbf"};
function pct(r){return r?`${pct0(r.rate)}%`:"N/A"}
function card(k,r,t,sub,raw){const na=!r&&raw==null;const tr=t==null?"":`<span class="t ${t>0?"up":t<0?"down":"flat"}">${t>0?"↑":t<0?"↓":"→"}${pct0(Math.abs(t))}%</span>`;
 return`<div class="card${na?" na":""}"><div class="k">${esc(k)}</div><div class="v">${raw!=null?esc(raw):na?"N/A":pct(r)}${tr}</div><div class="s">${esc(sub||(r?`${r.num}/${r.den}`:"insufficient data"))}</div></div>`}
function bars(obj,color,fmtv){const es=Object.entries(obj);if(!es.length)return'<div class="empty">No data</div>';const val=v=>v!=null&&v.v!=null?v.v:+v;const max=Math.max(...es.map(e=>val(e[1])),1),h=22,w=520;
 let s=`<svg viewBox="0 0 ${w} ${es.length*h+4}" role="img">`;es.forEach(([k,v],i)=>{const x=val(v),y=i*h+2,bw=Math.max(2,(w-190)*x/max);
 s+=`<text x="0" y="${y+15}" font-size="12" fill="#66717f">${esc(k.length>22?k.slice(0,21)+"…":k)}</text><rect x="150" y="${y+4}" width="${bw.toFixed(1)}" height="${h-8}" rx="3" fill="${(v&&v.c)||color}"/><text x="${(154+bw).toFixed(1)}" y="${y+15}" font-size="12" fill="#1c2430">${esc(fmtv?fmtv(v):x)}</text>`});return s+"</svg>"}
function donut(obj,colors){const es=Object.entries(obj).filter(e=>e[1]>0),tot=es.reduce((a,e)=>a+e[1],0);if(!tot)return'<div class="empty">No data</div>';let a=-Math.PI/2,s=`<svg viewBox="0 0 320 130"><g transform="translate(65,65)">`;
 es.forEach(([k,v],i)=>{const t=a+2*Math.PI*v/tot,x1=55*Math.cos(a),y1=55*Math.sin(a),x2=55*Math.cos(t),y2=55*Math.sin(t),lg=t-a>Math.PI?1:0;
 s+=es.length===1?`<circle r="55" fill="${colors[i%colors.length]}"/>`:`<path d="M${x1.toFixed(2)},${y1.toFixed(2)} A55,55 0 ${lg},1 ${x2.toFixed(2)},${y2.toFixed(2)} L0,0Z" fill="${colors[i%colors.length]}"/>`;a=t});
 s+=`<circle r="34" fill="#fff"/><text text-anchor="middle" y="5" font-size="16" font-weight="600" fill="#1c2430">${tot}</text></g>`;
 es.forEach(([k,v],i)=>{s+=`<rect x="140" y="${18+i*22}" width="10" height="10" rx="2" fill="${colors[i%colors.length]}"/><text x="156" y="${28+i*22}" font-size="12" fill="#1c2430">${esc(k)} · ${v} (${Math.round(100*v/tot)}%)</text>`});return s+"</svg>"}
function lines(series){const pts=series.filter(p=>p.n>0);if(pts.length<2)return'<div class="empty">Not enough weeks in this period for a trend (need 2+)</div>';const w=860,h=200,l=40,r=10,t=10,b=28,iw=w-l-r,ih=h-t-b;
 let s=`<svg viewBox="0 0 ${w} ${h}">`;for(let g=0;g<=4;g++){const y=t+ih*g/4;s+=`<line x1="${l}" x2="${w-r}" y1="${y}" y2="${y}" stroke="#e3e7ec"/><text x="${l-6}" y="${y+4}" font-size="11" text-anchor="end" fill="#66717f">${100-25*g}%</text>`}
 const x=i=>l+iw*(i/(pts.length-1));const step=Math.ceil(pts.length/8);pts.forEach((p,i)=>{if(i%step===0||i===pts.length-1)s+=`<text x="${x(i).toFixed(1)}" y="${h-8}" font-size="11" text-anchor="middle" fill="#66717f">${p.week.slice(5)}</text>`});
 for(const m of["completion","gap","validation","evidence"]){let d="",on=false;pts.forEach((p,i)=>{const v=p[m];if(!v){on=false;return}const y=t+ih*(1-v.rate/100);d+=(on?"L":"M")+x(i).toFixed(1)+","+y.toFixed(1);on=true;s+=`<circle cx="${x(i).toFixed(1)}" cy="${y.toFixed(1)}" r="3" fill="${C[m]}"><title>${p.week} ${m}: ${v.rate}% (${v.num}/${v.den})</title></circle>`});s+=`<path d="${d}" fill="none" stroke="${C[m]}" stroke-width="2"/>`}
 return s+"</svg>"}
function render(){const win=$("#win").value,f={profile:$("#profile").value,playbook:$("#playbook").value,version:$("#version").value,environment:$("#environment").value};
 const m=computeMetrics(D.buckets,win==="all"?null:+win,D.ref,f),s=m.summary,t=m.trends;
 $("#cards").innerHTML=[card("Total tasks",null,null,`${s.known} with a known outcome`,String(s.total)),card("Completion",s.completion,t.completion),card("Verified outcome",s.verified_outcome,t.verified_outcome,s.verified_outcome?`${s.verified_outcome.num}/${s.verified_outcome.den} completed, test or deploy observed`:null),
  card("Gap rate",s.gap,t.gap),card("Validation pass",s.validation,t.validation),card("Evidence coverage",s.evidence,t.evidence),card("Metadata compliance",s.compliance,t.compliance),
  card("Rework rate",null,null,"not collected"),card("Verified accuracy",null,null,"insufficient data — no ground truth")].join("");
 $("#trend").innerHTML=lines(m.series);
 const pbs={};for(const pb in m.by_playbook)pbs[pb]=m.by_playbook[pb].total;$("#playbooks").innerHTML=bars(pbs,"#2b6cb0");
 const gp={};for(const pb in m.by_playbook){const g=m.by_playbook[pb].gap;if(g)gp[pb]={v:g.rate,c:g.rate>=50?"#c9463d":g.rate>0?"#c98a1b":"#2f8f5b",num:g.num,den:g.den}}$("#gaps-pb").innerHTML=Object.keys(gp).length?bars(gp,"#c98a1b",v=>`${pct0(v.v)}% (${v.num}/${v.den})`):'<div class="empty">No known outcomes yet</div>';
 $("#exec").innerHTML=bars(m.exec_modes,"#7c5cbf");$("#tools").innerHTML=bars(Object.assign({},m.tools,Object.fromEntries(Object.entries(m.mcp).map(([k,v])=>["mcp:"+k,v]))),"#2f8f5b");
 $("#versions").innerHTML=bars(m.versions,"#2b6cb0");$("#validation").innerHTML=donut(s.validations,["#2f8f5b","#c98a1b","#c9463d","#9aa4b1"]);
 $("#gaps").innerHTML=m.gaps.map(g=>`<li>${esc(g)}</li>`).join("");
 const pn=m.previous?`previous ${win==="all"?"":win+"-day "}period: ${m.previous.total} tasks`:"no previous period";$("#period").textContent=`${s.total} tasks in period · ${pn} · trends shown only when both periods have ≥${MIN_TREND_N} known outcomes`}
function fill(id,vals){const el=$(id);for(const v of vals){const o=document.createElement("option");o.value=v;o.textContent=v;el.appendChild(o)}}
fill("#profile",D.dims.profile);fill("#playbook",D.dims.playbook);fill("#version",D.dims.version);fill("#environment",D.dims.environment);$("#win").value=String(D.window_days);
for(const id of["#win","#profile","#playbook","#version","#environment"])$(id).addEventListener("change",render);render();
"""


def ctx_panel_html(cb) -> str:
    """Static table (computed in Python, not by the page filters): no identifiers, counts and rates only."""
    if not cb:
        return ""
    placed = cb["recorded"] + cb["joined"]
    if not placed:
        return (f'<div class="panel wide" id="ctx-bands"><h2>Outcome by context fill at task end</h2>'
                f'<p class="note">No task in this period has a context reading ({cb["unmatched"]} not placed).</p></div>')
    cell = lambda r: html.escape(fmt(r))
    low = ' <span class="low">low data</span>'
    rows = "".join(
        f"<tr><td>{html.escape(b['band'])}{low if b['low_n'] and b['n'] else ''}</td>"
        f"<td>{b['n']}</td><td>{cell(b['completion'])}</td><td>{cell(b['verified_outcome'])}</td><td>{cell(b['gap'])}</td></tr>"
        for b in cb["bands"])
    return (f'<div class="panel wide" id="ctx-bands"><h2>Outcome by context fill at task end</h2>'
            f'<p class="note">Selected period only; not changed by the filters above. {placed} task(s) placed in a band, {cb["unmatched"]} without a context reading.</p>'
            f'<table class="ctx"><thead><tr><th>Context fill</th><th>Tasks</th><th>Completion</th><th>Verified outcome</th><th>Gap rate</th></tr></thead>'
            f'<tbody>{rows}</tbody></table><p class="note">{html.escape(CTX_NOTE)}</p></div>')


def render_html(buckets: list, meta: dict, ctx_bands: dict = None) -> str:
    dims = {k: sorted({b[k] for b in buckets}) for k in ("profile", "playbook", "version", "environment")}
    data = {"buckets": buckets, "dims": dims, "ref": meta["ref"], "window_days": meta["window_days"], "granularity": meta["granularity"]}
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    sel = lambda i, label: f'<label class="f">{label} <select id="{i}"><option value="all">all</option></select></label>'
    win_opts = "".join(f'<option value="{v}">{l}</option>' for v, l in ((7, "7 days"), (30, "30 days"), (90, "90 days"), (365, "year"), ("all", "all data")))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Groundwork health</title>
<style>{CSS}</style></head>
<body>
<header><h1>Groundwork health</h1>
<label class="f">Period <select id="win">{win_opts}</select></label>
{sel("profile", "Profile")}{sel("playbook", "Playbook")}{sel("version", "Version")}{sel("environment", "Environment")}
<span class="meta">generated {html.escape(meta["generated"])} · {meta["stats"]["lines"]} records ({meta["stats"]["malformed"]} skipped) · {html.escape(meta["granularity"])} buckets · local only</span></header>
<main>
<div id="period" class="empty" style="text-align:left;padding:0 0 10px"></div>
<div class="cards" id="cards"></div>
<div class="grid">
<div class="panel wide"><h2>Harness health trend (weekly)</h2><div id="trend"></div><div class="legend"><span><i style="background:#2b6cb0"></i>completion</span><span><i style="background:#c9463d"></i>gap rate</span><span><i style="background:#2f8f5b"></i>validation pass</span><span><i style="background:#7c5cbf"></i>evidence coverage</span></div></div>
<div class="panel"><h2>Playbook usage</h2><div id="playbooks"></div></div>
<div class="panel"><h2>Gap rate by playbook</h2><div id="gaps-pb"></div></div>
<div class="panel"><h2>Execution mode</h2><div id="exec"></div></div>
<div class="panel"><h2>Validation state (declared)</h2><div id="validation"></div></div>
<div class="panel"><h2>Tool / MCP usage (observed)</h2><div id="tools"></div></div>
<div class="panel"><h2>Harness version</h2><div id="versions"></div></div>
<div class="panel wide"><h2>Gaps / attention</h2><ul class="gaps" id="gaps"></ul></div>
{ctx_panel_html(ctx_bands)}
</div>
</main>
<footer>
<p><b>Definitions.</b> Completion = declared outcome <i>complete</i> ÷ tasks with a known outcome. Gap rate = partial + blocked + failed ÷ known outcomes. Verified outcome = completed tasks with an observed test or deploy run ÷ completed tasks. Validation pass = declared <i>verified</i> ÷ tasks with a known validation state. Evidence coverage = tasks declaring at least one evidence source ÷ tasks with a metadata block. Metadata compliance = tasks with a metadata block ÷ all tool-using tasks. Rework rate and verified accuracy need ground truth the telemetry does not collect, so they show N/A rather than 0%.</p>
<p><b>Observed vs declared.</b> Tools, files, tests, deploys, profile and version were determined by the hook; outcome, validation, evidence and playbook are what the model stated and are not independently verified.</p>
<p><b>Privacy.</b> This page embeds only aggregated counters (no prompts, responses, code, paths, identifiers or secrets) and makes no network requests.</p>
</footer>
<script id="gw-data" type="application/json">{payload}</script>
<script>{JS}</script>
<script>{JS_UI}</script>
</body></html>
"""


# ---------------------------------------------------------------- generate
def generate(args) -> dict:
    cfg = load_config()
    window = int(args.window) if args.window else cfg["window_days"]
    ref = dt.date.fromisoformat(args.now) if args.now else dt.date.today()
    ev = Path(os.path.expanduser(args.events)) if args.events else events_path()
    tool_ev = Path(os.path.expanduser(args.tool_events)) if args.tool_events else tool_events_path()
    out = Path(os.path.expanduser(args.out)) if args.out else reports_dir()
    records, stats = load_events(ev)
    buckets, granularity = aggregate(records)
    tool_records, tool_stats = load_tool_events(tool_ev)
    tool_metrics = aggregate_tool_calls(tool_records, window, ref)
    ctx_bands = context_bands(records, load_usage(usage_path()), window, ref)
    meta = {"generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "ref": ref.isoformat(), "window_days": window,
            "events": str(ev), "stats": stats, "granularity": granularity}
    metrics = compute(buckets, window, ref)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    page = render_html(buckets, meta, ctx_bands)
    md = render_markdown(metrics, meta, tool_metrics, ctx_bands)
    written = []
    targets = [("dashboard.html", page)]
    if args.snapshot:
        targets += [(f"{ref.isoformat()}.html", page), (f"{ref.isoformat()}.md", md)]
    for name, text in targets:
        tmp = out / (name + ".tmp")
        tmp.write_text(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, out / name)
        written.append(str(out / name))
    return {"written": written, "records": len(records), "buckets": len(buckets), "stats": stats, "summary": metrics["summary"],
            "tool_calls": tool_metrics["total"], "tool_stats": tool_stats,
            "ctx_placed": ctx_bands["recorded"] + ctx_bands["joined"]}


# ---------------------------------------------------------------- architecture report (platform view)
# A second, separate page (architecture.html). Component data comes only from docs/inventory.json, which
# scripts/groundwork_inventory.py generates from repository files; runtime data comes only from local files
# (task ledger, engine run state, gateway audit log, telemetry). Observed data and AI-reported data are kept
# in separate fields and labelled separately on the page.
ARCH_MAX_LINES = 20000             # bounded tail read of each JSONL file
ARCH_RECENT = 25


def inventory_default_path() -> Path:
    """The repository copy when run from a checkout, else an installed copy under the config dir."""
    repo_copy = Path(__file__).resolve().parent.parent / "docs" / "inventory.json"
    return repo_copy if repo_copy.exists() else config_dir() / "groundwork" / "inventory.json"


def gateway_audit_path() -> Path:
    return Path(os.path.expanduser(os.environ.get("GROUNDWORK_GATEWAY_AUDIT_PATH") or str(config_dir() / "groundwork" / "telemetry" / "gateway-audit.jsonl")))


def load_inventory(path: Path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) and isinstance(data.get("components"), list) else None
    except Exception:
        return None


def read_jsonl_tail(path: Path, max_lines: int = ARCH_MAX_LINES):
    """(dict rows, malformed count). Missing file -> ([], 0); never raises."""
    rows, bad = [], 0
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > MAX_BYTES:
                f.seek(size - MAX_BYTES)
                f.readline()
            lines = f.read().splitlines()[-max_lines:]
    except OSError:
        return rows, bad
    for raw in lines:
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            bad += 1
            continue
        if isinstance(obj, dict):
            rows.append(obj)
        else:
            bad += 1
    return rows, bad


def gateway_summary(path: Path) -> dict:
    """Observed: every line was written by the gateway process itself, not by the model."""
    rows, bad = read_jsonl_tail(path)
    by_decision, by_op, by_ctx = Counter(), Counter(), Counter()
    recent = []
    for r in rows:
        dec = _label(r.get("decision"))
        op = str(r.get("operation") or "unknown")[:60]
        by_decision[dec] += 1
        by_op[f"{op} ({dec})"] += 1
        by_ctx[str(r.get("context") or "unknown")[:60]] += 1
    for r in rows[-ARCH_RECENT:][::-1]:
        recent.append({"ts": str(r.get("ts") or "")[:19], "decision": _label(r.get("decision")),
                       "operation": str(r.get("operation") or "")[:60], "context": str(r.get("context") or "")[:60],
                       "namespace": str(r.get("namespace") or "")[:60], "exit_code": r.get("exit_code") if isinstance(r.get("exit_code"), int) else None,
                       "task": str(r.get("task_key") or r.get("task") or "")[:20]})
    return {"present": path.exists(), "lines": len(rows), "malformed": bad, "by_decision": dict(by_decision),
            "by_operation": dict(by_op.most_common(15)), "by_context": dict(by_ctx.most_common(10)), "recent": recent}


def agent_activity(path: Path) -> dict:
    """Observed agent calls (counted by the telemetry hook) next to declared execution mode (stated by the model)."""
    rows, bad = read_jsonl_tail(path)
    obs_types, dec_modes, dec_roles = Counter(), Counter(), Counter()
    obs_calls = turns = 0
    for r in rows:
        if r.get("schema") != 2:
            continue
        ob = r.get("observed") if isinstance(r.get("observed"), dict) else {}
        de = r.get("declared") if isinstance(r.get("declared"), dict) else {}
        turns += 1
        calls = ob.get("agent_calls")
        obs_calls += calls if isinstance(calls, int) and calls > 0 else 0
        for t in ob.get("agent_types") if isinstance(ob.get("agent_types"), list) else []:
            if isinstance(t, str):
                obs_types[t[:40]] += 1
        dec_modes[_label(de.get("execution_mode"))] += 1
        for t in de.get("agent_roles") if isinstance(de.get("agent_roles"), list) else []:
            if isinstance(t, str):
                dec_roles[t[:40]] += 1
    return {"turns": turns, "malformed": bad, "observed_agent_calls": obs_calls, "observed_types": dict(obs_types.most_common(15)),
            "declared_modes": dict(dec_modes), "declared_roles": dict(dec_roles.most_common(15))}


def _engine_module():
    """hooks/groundwork_engine.py (installed copy first, then this checkout), or None when not present."""
    import importlib.util
    for p in (config_dir() / "hooks" / "groundwork_engine.py", Path(__file__).resolve().parent.parent / "hooks" / "groundwork_engine.py"):
        if not p.exists():
            continue
        try:
            if str(p.parent) not in sys.path:
                sys.path.insert(0, str(p.parent))  # the engine imports its sibling ledger module
            spec = importlib.util.spec_from_file_location("gw_report_engine", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if callable(getattr(mod, "runs_summary", None)):
                return mod
        except Exception:
            continue
    return None


def _num(v) -> float:
    try:
        return float(v) if not isinstance(v, bool) else 0.0
    except (TypeError, ValueError):
        return 0.0


RUN_TEXT_KEYS = ("title", "mission", "prompt", "description", "reason", "summary", "message", "text", "note")


def _counts_only(v, depth: int = 0):
    """Keep numbers, booleans and short label-like strings from runs_summary(); drop free text, so run or task
    titles can never reach the page whatever the engine returns."""
    if depth > 5:
        return None
    if isinstance(v, bool) or isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        return v[:40] if re.fullmatch(r"[A-Za-z0-9_.:\-]{1,40}", v) else None
    if isinstance(v, dict):
        out = {}
        for k, x in list(v.items())[:200]:
            k = str(k)
            if not re.fullmatch(r"[A-Za-z0-9_.:\-]{1,40}", k) or any(w in k.lower() for w in RUN_TEXT_KEYS):
                continue
            x = _counts_only(x, depth + 1)
            if x is not None:
                out[k] = x
        return out
    if isinstance(v, (list, tuple)):
        return [x for x in (_counts_only(i, depth + 1) for i in list(v)[:200]) if x is not None]
    return None


def task_progress(root: Path) -> dict:
    """Progress from persisted state only: engine runs_summary(repo root) when the engine exists, else the ledger."""
    engine = _engine_module()
    repos, by_state, by_tier, tasks = [], Counter(), Counter(), []
    evidence = {"tasks": 0, "with_verification": 0, "with_review": 0, "with_operations": 0}
    try:
        ledgers = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        ledgers = []
    for led in ledgers:
        repo_root, n = None, 0
        for f in sorted(led.glob("*.json")):
            try:
                t = json.loads(f.read_text())
            except Exception:
                continue
            if not isinstance(t, dict) or not t.get("key"):
                continue
            n += 1
            repo_root = repo_root or t.get("repo_root")
            state, tier = _label(t.get("state")), _label(t.get("tier")).upper()
            by_state[state] += 1
            by_tier[tier] += 1
            ev = t.get("evidence") if isinstance(t.get("evidence"), dict) else {}
            ver, rev, ops = (len(ev[k]) if isinstance(ev.get(k), list) else 0 for k in ("verifications", "reviews", "operations"))
            evidence["tasks"] += 1
            evidence["with_verification"] += 1 if ver else 0
            evidence["with_review"] += 1 if rev else 0
            evidence["with_operations"] += 1 if ops else 0
            tasks.append({"repo": led.name[:60], "key": str(t.get("key"))[:20], "state": state, "tier": tier,
                          "verifications": ver, "reviews": rev, "updated": _num(t.get("updated_at"))})
        runs = None
        if engine and repo_root:
            try:
                runs = _counts_only(engine.runs_summary(repo_root))
            except Exception as e:
                runs = {"error": f"runs_summary failed: {type(e).__name__}"}
        repos.append({"repo": led.name[:60], "tasks": n, "runs": runs})
    tasks.sort(key=lambda t: -t["updated"])
    for t in tasks:
        t.pop("updated")
    return {"source": "engine runs_summary()" if engine else "task ledger (engine not installed)", "repos": repos,
            "by_state": dict(by_state), "by_tier": dict(by_tier), "recent": tasks[:40], "evidence": evidence}


def declared_vs_observed(records: list) -> dict:
    """Validation the model declared next to test runs the hook observed, per task turn."""
    dec = Counter(r["validation"] for r in records)
    return {"turns": len(records), "declared_verified": dec.get("verified", 0), "observed_tests": sum(1 for r in records if r["tests"]),
            "declared_verified_with_observed_tests": sum(1 for r in records if r["validation"] == "verified" and r["tests"]),
            "observed_implementation": sum(1 for r in records if r["impl"])}


def installed_names():
    """Names installed on this machine via scripts/groundwork_inventory.py --installed logic, when that script is present."""
    p = Path(__file__).resolve().parent / "groundwork_inventory.py"
    if not p.exists():
        return None
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("gw_report_inventory", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.installed(config_dir())
    except Exception:
        return None


def architecture_data(inventory_path: Path, tasks_root: Path, audit_path: Path, ev_path: Path, tool_ev_path: Path, ref: dt.date) -> dict:
    inv = load_inventory(inventory_path)
    records, _ = load_events(ev_path)
    tool_records, _ = load_tool_events(tool_ev_path)
    return {
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "inventory": inv, "inventory_found": inv is not None,
        "observed": {
            "gateway": gateway_summary(audit_path),
            "tasks": task_progress(tasks_root),
            "usage": aggregate_tool_calls(tool_records, 30, ref),
            "agents": agent_activity(ev_path),
            "installed": installed_names(),
        },
        "reported": {"validation": declared_vs_observed(records)},
    }


ARCH_CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2430;--muted:#66717f;--line:#e3e7ec;--l1:#5b6b7f;--l2:#2b6cb0;--l3:#c9463d;--l4:#7c5cbf;--l5:#2f8f5b;--l6:#c98a1b}
@media (prefers-color-scheme:dark){:root{--bg:#14181e;--card:#1c222a;--ink:#e6eaef;--muted:#9aa4b1;--line:#2c343e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
header{background:var(--card);border-bottom:1px solid var(--line);padding:12px 20px;display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
header h1{font-size:17px;margin:0 10px 0 0}header .meta{color:var(--muted);font-size:12px;margin-left:auto}
nav{display:flex;flex-wrap:wrap;gap:4px}nav button{font:inherit;font-size:12.5px;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:6px;padding:4px 9px;cursor:pointer}
nav button.on{background:var(--l2);color:#fff;border-color:var(--l2)}
main{padding:16px 20px;max-width:1320px;margin:0 auto}section{display:none}section.on{display:block}
h2{font-size:15px;margin:4px 0 10px}h3{font-size:13.5px;margin:14px 0 6px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:14px;overflow-x:auto}
.layers{display:grid;gap:8px}.layer{border-left:6px solid var(--l2);background:var(--card);border-radius:8px;padding:8px 12px;border-top:1px solid var(--line);border-right:1px solid var(--line);border-bottom:1px solid var(--line)}
.layer b{display:inline-block;min-width:190px}.layer .c{color:var(--muted);font-size:12.5px}
.L1{border-left-color:var(--l1)}.L2{border-left-color:var(--l2)}.L3{border-left-color:var(--l3)}.L4{border-left-color:var(--l4)}.L5{border-left-color:var(--l5)}.L6{border-left-color:var(--l6)}
.cross{border:1px dashed var(--muted);border-radius:8px;padding:6px 12px;color:var(--muted);font-size:12.5px;margin-top:8px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line);vertical-align:top;font-size:13px}th{color:var(--muted);font-weight:600;font-size:12px}
tr.sel{background:rgba(43,108,176,.12)}tbody tr.click{cursor:pointer}tbody tr.click:hover{background:rgba(43,108,176,.07)}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:10px;border:1px solid var(--line);color:var(--muted)}.tag.implemented{color:var(--l5);border-color:var(--l5)}.tag.planned{color:var(--l6);border-color:var(--l6)}
.obs{color:var(--l5);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.03em}.rep{color:var(--l6);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.03em}
.split{display:grid;grid-template-columns:minmax(0,3fr) minmax(280px,2fr);gap:14px}@media (max-width:860px){.split{grid-template-columns:1fr}}
#detail dl{margin:0}#detail dt{color:var(--muted);font-size:12px;margin-top:8px}#detail dd{margin:2px 0 0}
input,select{font:inherit;font-size:13px;padding:4px 6px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--ink)}
.tree ul{list-style:none;padding-left:16px;margin:2px 0}.tree li{margin:2px 0}.tree .d{font-weight:600}.tree a{cursor:pointer;color:var(--ink);text-decoration:none;border-bottom:1px dotted var(--muted)}
.bar{height:10px;background:var(--line);border-radius:5px;overflow:hidden;min-width:120px}.bar i{display:block;height:100%;background:var(--l5)}
.empty{color:var(--muted);padding:10px 0}.note{color:var(--muted);font-size:12px}
code{font-size:12px;background:rgba(127,127,127,.12);padding:0 4px;border-radius:4px}
"""

ARCH_JS = r"""
const A=JSON.parse(document.getElementById("gw-arch").textContent);
const $=s=>document.querySelector(s),esc=s=>String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const INV=A.inventory||{components:[],counts:{},plan:[],layers:{}},C=INV.components,LAY=INV.layers||{};
function kv(o){const e=Object.entries(o||{});return e.length?"<table><tbody>"+e.sort((a,b)=>b[1]-a[1]).map(([k,v])=>`<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")+"</tbody></table>":'<div class="empty">No data</div>'}
function tbl(rows,cols,cls){if(!rows.length)return'<div class="empty">No data</div>';return`<table><thead><tr>${cols.map(c=>`<th>${esc(c[1])}</th>`).join("")}</tr></thead><tbody>${rows.map(r=>`<tr class="${cls||""}" data-id="${esc(r.id||"")}">${cols.map(c=>`<td>${c[2]?c[2](r):esc(r[c[0]])}</td>`).join("")}</tr>`).join("")}</tbody></table>`}
const tag=s=>`<span class="tag ${esc(s)}">${esc(s)}</span>`;
function detail(id){const c=C.find(x=>x.id===id);const el=$("#detail");if(!c){el.innerHTML='<div class="empty">Select a component.</div>';return}
 document.querySelectorAll("tr.sel").forEach(r=>r.classList.remove("sel"));document.querySelectorAll(`tr[data-id="${CSS.escape(id)}"]`).forEach(r=>r.classList.add("sel"));
 const L=a=>a&&a.length?a.map(esc).join("<br>"):'<span class="note">none recorded</span>';
 el.innerHTML=`<h3>${esc(c.name)} ${tag(c.status)}</h3><dl><dt>What it does</dt><dd>${esc(c.purpose)||'<span class="note">no docstring or description</span>'}</dd>
 <dt>Kind / layer</dt><dd>${esc(c.kind)} · ${esc(c.layer)} ${esc(LAY[c.layer]||"")}</dd><dt>Where it lives</dt><dd><code>${esc(c.source)}</code></dd><dt>Installed scope</dt><dd>${esc(c.installed_scope)}</dd>
 <dt>Trigger</dt><dd>${esc(c.trigger)}</dd><dt>Used by workflows</dt><dd>${L(c.consumers)}</dd><dt>Inputs</dt><dd>${L(c.inputs)}</dd><dt>Outputs</dt><dd>${L(c.outputs)}</dd>
 <dt>Dependencies</dt><dd>${L(c.dependencies)}</dd><dt>Permissions</dt><dd>${L(c.permissions)}</dd><dt>Origin</dt><dd>${esc(c.origin)}</dd><dt>Evidence</dt><dd><code>${esc(c.evidence)}</code></dd></dl>`}
function bindRows(scope){scope.querySelectorAll("tr.click").forEach(r=>r.addEventListener("click",()=>{detail(r.dataset.id);show("registry")}))}
function show(id){document.querySelectorAll("section").forEach(s=>s.classList.toggle("on",s.id===id));document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("on",b.dataset.s===id))}
// overview
(function(){const by={};for(const c of C){(by[c.layer]=by[c.layer]||{i:0,p:0})[c.status==="planned"?"p":"i"]++}
 let h='<div class="layers"><div class="layer L1"><b>Engineers</b><span class="c">about 20 CloudOps engineers, each with their own Claude Code and credentials</span></div>';
 for(const l of [1,2,4,5,3]){const b=by[l]||{i:0,p:0};h+=`<div class="layer L${l}"><b>${l} ${esc(LAY[l]||"")}</b><span class="c">${b.i} implemented · ${b.p} planned</span></div>`}
 const o=by[6]||{i:0,p:0};h+=`</div><div class="cross">Across every layer: ${esc(LAY[6]||"Observability")} and audit (telemetry, task ledger, gateway audit log, this report) · ${o.i} implemented · ${o.p} planned</div>`;
 $("#ov-layers").innerHTML=h;
 const cnt=Object.entries(INV.counts||{}).map(([k,v])=>({id:"",kind:k,i:v.implemented||0,p:v.planned||0}));$("#ov-counts").innerHTML=tbl(cnt,[["kind","Kind"],["i","Implemented"],["p","Planned"]]);
 if(!A.inventory_found)$("#ov-layers").insertAdjacentHTML("beforebegin",'<p class="note">docs/inventory.json was not found: run python3 scripts/groundwork_inventory.py.</p>')})();
// repository explorer
(function(){const tree={};for(const c of C){if(!c.source||c.source.startsWith("~")||c.kind==="telemetry_output")continue;const parts=c.source.split("/");let n=tree;parts.forEach((p,i)=>{n[p]=n[p]||{_:[]};if(i===parts.length-1)n[p]._.push(c);n=n[p]})}
 const render=(n)=>"<ul>"+Object.keys(n).filter(k=>k!=="_").sort().map(k=>{const ch=n[k],items=ch._||[],sub=Object.keys(ch).filter(x=>x!=="_").length;
  const links=items.map(c=>` <a data-id="${esc(c.id)}">${esc(c.kind)}${c.status==="planned"?" (planned)":""}</a>`).join("");return`<li><span class="${sub?"d":""}">${esc(k)}</span>${links}${sub?render(ch):""}</li>`}).join("")+"</ul>";
 $("#tree").innerHTML=render(tree);$("#tree").querySelectorAll("a").forEach(a=>a.addEventListener("click",()=>{detail(a.dataset.id);show("registry")}))})();
// registry
(function(){const kinds=[...new Set(C.map(c=>c.kind))].sort();const ks=$("#f-kind");for(const k of kinds){const o=document.createElement("option");o.value=o.textContent=k;ks.appendChild(o)}
 function draw(){const k=$("#f-kind").value,s=$("#f-status").value,q=$("#f-q").value.toLowerCase();
  const rows=C.filter(c=>(k==="all"||c.kind===k)&&(s==="all"||c.status===s)&&(!q||(c.name+" "+c.purpose+" "+c.source).toLowerCase().includes(q)));
  $("#reg").innerHTML=tbl(rows,[["name","Name"],["kind","Kind"],["status","Status",r=>tag(r.status)],["trigger","Trigger"]],"click");$("#reg-n").textContent=`${rows.length} of ${C.length}`;
  $("#reg").querySelectorAll("tr.click").forEach(r=>r.addEventListener("click",()=>detail(r.dataset.id)))}
 for(const id of["#f-kind","#f-status"])$(id).addEventListener("change",draw);$("#f-q").addEventListener("input",draw);draw();detail(null)})();
// workflows
(function(){const wf=C.filter(c=>(c.kind==="command"&&c.source.startsWith("plugins/"))||c.kind==="workflow_definition"||c.kind==="routine");
 $("#wf").innerHTML=tbl(wf,[["name","Workflow"],["kind","Kind"],["status","Status",r=>tag(r.status)],["purpose","What it does"],["uses","Components it uses",r=>C.filter(x=>(x.consumers||[]).includes(r.name)).map(x=>`<a data-id="${esc(x.id)}" style="cursor:pointer;border-bottom:1px dotted">${esc(x.name)}</a>`).join(", ")||'<span class="note">none linked</span>']],"");
 $("#wf").querySelectorAll("a").forEach(a=>a.addEventListener("click",()=>{detail(a.dataset.id);show("registry")}));
 const eng=A.observed.tasks;$("#wf-engine").textContent="Run progress source: "+eng.source})();
// security + gateway
(function(){const g=A.observed.gateway;const ops=C.filter(c=>c.kind==="gateway_operation"),pol=C.filter(c=>c.kind==="policy");
 $("#sec-ops").innerHTML=tbl(ops,[["name","Operation"],["permissions","Decision",r=>esc((r.permissions||[]).join(", "))],["trigger","Tool"],["status","Status",r=>tag(r.status)]],"click");
 $("#sec-pol").innerHTML=tbl(pol,[["name","Policy"],["trigger","Applies to"],["source","Source"]],"click");bindRows($("#security"));
 $("#gw-sum").innerHTML=g.present?`${g.lines} audit lines (${g.malformed} malformed skipped)`:'No gateway audit log on this machine yet (~/.claude/groundwork/telemetry/gateway-audit.jsonl).';
 $("#gw-dec").innerHTML=kv(g.by_decision);$("#gw-op").innerHTML=kv(g.by_operation);$("#gw-ctx").innerHTML=kv(g.by_context);
 $("#gw-recent").innerHTML=tbl(g.recent,[["ts","Time"],["decision","Decision"],["operation","Operation"],["context","Context"],["namespace","Namespace"],["exit_code","Exit"],["task","Task"]])})();
// agents
(function(){const a=A.observed.agents;$("#ag-sum").textContent=`${a.turns} recorded turns · ${a.observed_agent_calls} agent calls observed by the hook`;
 $("#ag-obs").innerHTML=kv(a.observed_types);$("#ag-mode").innerHTML=kv(a.declared_modes);$("#ag-roles").innerHTML=kv(a.declared_roles)})();
// tasks
(function(){const t=A.observed.tasks;$("#tk-src").textContent="Source: "+t.source;$("#tk-state").innerHTML=kv(t.by_state);$("#tk-tier").innerHTML=kv(t.by_tier);
 $("#tk-recent").innerHTML=tbl(t.recent,[["repo","Repository ledger"],["key","Task"],["tier","Tier"],["state","State"],["verifications","Verification runs"],["reviews","Reviews"]]);
 const runs=t.repos.filter(r=>r.runs);$("#tk-runs").innerHTML=runs.length?runs.map(r=>`<h3>${esc(r.repo)}</h3><pre class="note">${esc(JSON.stringify(r.runs,null,1))}</pre>`).join(""):'<div class="empty">No engine run state (the workflow engine is not installed, or no runs exist yet).</div>'})();
// evidence
(function(){const e=A.observed.tasks.evidence,v=A.reported.validation;
 $("#ev-obs").innerHTML=tbl([{k:"Tasks in the ledger",v:e.tasks},{k:"Tasks with a recorded verification run",v:e.with_verification},{k:"Tasks with a recorded review",v:e.with_review},{k:"Tasks with a sensitive operation recorded",v:e.with_operations},{k:"Turns where the hook observed a test run",v:v.observed_tests},{k:"Turns where the hook observed file changes",v:v.observed_implementation}],[["k","Measure"],["v","Count"]]);
 $("#ev-rep").innerHTML=tbl([{k:"Turns recorded",v:v.turns},{k:"Turns where the model declared validation verified",v:v.declared_verified},{k:"…of which a test run was also observed",v:v.declared_verified_with_observed_tests}],[["k","Measure"],["v","Count"]])})();
// usage
(function(){const u=A.observed.usage;$("#us-sum").textContent=`${u.total} tool calls in the last 30 days`+(u.success?` · ${u.success.rate}% succeeded`:"");
 $("#us").innerHTML=tbl(u.by_tool,[["tool","Tool"],["category","Category"],["n","Calls"],["ok","Succeeded"]]);
 const ins=A.observed.installed;$("#us-ins").innerHTML=ins?tbl([{k:"Groundwork version",v:ins.groundwork_version||"not installed"},{k:"Enabled plugins",v:(ins.enabled_plugins||[]).join(", ")},{k:"Installed plugins",v:(ins.installed_plugins||[]).map(p=>p.name+" ("+p.scope+")").join(", ")},{k:"MCP servers in settings",v:(ins.mcp_servers||[]).join(", ")},{k:"Hook events wired",v:Object.entries(ins.hooks||{}).map(([e,h])=>e+": "+h.length).join(", ")}],[["k","Installed on this machine (names only)"],["v",""]]):'<div class="empty">Installed view unavailable (scripts/groundwork_inventory.py not next to this script).</div>'})();
// readiness
(function(){const by={};for(const c of C){const l=c.layer;(by[l]=by[l]||{i:0,p:0})[c.status==="planned"?"p":"i"]++}
 $("#rd-layers").innerHTML=tbl(Object.keys(by).sort().map(l=>({l:l+" "+(LAY[l]||""),i:by[l].i,p:by[l].p,pc:Math.round(100*by[l].i/(by[l].i+by[l].p))})),[["l","Layer"],["i","Implemented"],["p","Planned"],["pc","Built",r=>`<div class="bar"><i style="width:${r.pc}%"></i></div> ${r.pc}%`]]);
 $("#rd-plan").innerHTML=tbl((INV.plan||[]).map(s=>({s:s.section+". "+s.title,d:s.done,t:s.total})),[["s","Plan section"],["d","Ticked"],["t","Items"]])})();
document.querySelectorAll("nav button").forEach(b=>b.addEventListener("click",()=>show(b.dataset.s)));show("overview");
"""

ARCH_SECTIONS = (("overview", "Architecture"), ("explorer", "Repository"), ("registry", "Components"), ("workflows", "Workflows"),
                 ("security", "Security and gateway"), ("agents", "Agents"), ("tasks", "Task progress"), ("evidence", "Evidence"),
                 ("usage", "Usage"), ("readiness", "Readiness"))


def render_architecture_html(data: dict) -> str:
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True).replace("</", "<\\/").replace("<!--", "\\u003c!--")
    nav = "".join(f'<button data-s="{s}">{html.escape(t)}</button>' for s, t in ARCH_SECTIONS)
    obs, rep = '<span class="obs">observed</span>', '<span class="rep">AI-reported</span>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Groundwork platform</title>
<style>{ARCH_CSS}</style></head>
<body>
<header><h1>Groundwork platform</h1><nav>{nav}</nav><span class="meta">generated {html.escape(data["generated"])} · local only · no network</span></header>
<main>
<section id="overview"><h2>Architecture overview</h2><div class="panel"><div id="ov-layers"></div></div>
<div class="panel"><h3>Components by kind (from docs/inventory.json)</h3><div id="ov-counts"></div></div></section>
<section id="explorer"><h2>Repository explorer</h2><div class="panel tree"><p class="note">Source files and folders that the inventory found. Select a kind label to see what the item does.</p><div id="tree"></div></div></section>
<section id="registry"><h2>Component registry</h2><div class="split"><div class="panel">
<label>Kind <select id="f-kind"><option value="all">all</option></select></label> <label>Status <select id="f-status"><option value="all">all</option><option>implemented</option><option>planned</option></select></label>
<input id="f-q" placeholder="search name, purpose, path"> <span class="note" id="reg-n"></span><div id="reg"></div></div>
<div class="panel" id="detail"></div></div></section>
<section id="workflows"><h2>Workflow catalog</h2><div class="panel"><p class="note" id="wf-engine"></p><div id="wf"></div></div></section>
<section id="security"><h2>Security and MCP gateway</h2>
<div class="panel"><h3>Gateway operations (registry)</h3><div id="sec-ops"></div></div>
<div class="panel"><h3>Policy (deny rules and gateway defaults)</h3><div id="sec-pol"></div></div>
<div class="panel"><h3>Gateway decisions {obs}</h3><p class="note" id="gw-sum"></p><div class="split"><div><h3>By decision</h3><div id="gw-dec"></div><h3>By context</h3><div id="gw-ctx"></div></div><div><h3>By operation</h3><div id="gw-op"></div></div></div>
<h3>Most recent calls</h3><div id="gw-recent"></div></div></section>
<section id="agents"><h2>Agent activity</h2><div class="panel"><p class="note" id="ag-sum"></p><div class="split"><div><h3>Agent types {obs}</h3><div id="ag-obs"></div></div>
<div><h3>Execution mode {rep}</h3><div id="ag-mode"></div><h3>Agent roles {rep}</h3><div id="ag-roles"></div></div></div></div></section>
<section id="tasks"><h2>Task progress {obs}</h2><div class="panel"><p class="note" id="tk-src"></p><div class="split"><div><h3>By state</h3><div id="tk-state"></div></div><div><h3>By tier</h3><div id="tk-tier"></div></div></div>
<h3>Workflow runs (engine state)</h3><div id="tk-runs"></div><h3>Most recently updated tasks</h3><div id="tk-recent"></div></div></section>
<section id="evidence"><h2>Evidence and validation</h2><div class="split"><div class="panel"><h3>{obs}</h3><div id="ev-obs"></div></div><div class="panel"><h3>{rep}</h3><div id="ev-rep"></div>
<p class="note">Declared validation is what the model stated in its reply. It is shown next to what the hooks observed and is never counted as proof.</p></div></div></section>
<section id="usage"><h2>Usage {obs}</h2><div class="panel"><p class="note" id="us-sum"></p><div id="us"></div></div><div class="panel"><div id="us-ins"></div></div></section>
<section id="readiness"><h2>Implementation readiness</h2><div class="panel"><h3>Built vs planned by layer (files on disk)</h3><div id="rd-layers"></div></div>
<div class="panel"><h3>OpenSpec plan checkboxes {rep}</h3><p class="note">Ticked items are what the plan records, not independent verification.</p><div id="rd-plan"></div></div></section>
</main>
<footer class="note" style="max-width:1320px;margin:0 auto;padding:6px 20px 24px">Observed = written by a hook, the gateway or the engine from what actually ran. AI-reported = stated by the model and not independently verified. Components come only from docs/inventory.json, generated from repository files. The page embeds no prompts, responses, task titles or secrets, and makes no network requests.</footer>
<script id="gw-arch" type="application/json">{payload}</script>
<script>{ARCH_JS}</script>
</body></html>
"""


def generate_architecture(args) -> str:
    ref = dt.date.fromisoformat(args.now) if getattr(args, "now", None) else dt.date.today()
    inv = Path(os.path.expanduser(args.inventory)) if getattr(args, "inventory", None) else inventory_default_path()
    tasks_dir = Path(os.path.expanduser(args.tasks)) if getattr(args, "tasks", None) else config_dir() / "groundwork" / "tasks"
    audit = Path(os.path.expanduser(args.audit)) if getattr(args, "audit", None) else gateway_audit_path()
    ev = Path(os.path.expanduser(args.events)) if getattr(args, "events", None) else events_path()
    tool_ev = Path(os.path.expanduser(args.tool_events)) if getattr(args, "tool_events", None) else tool_events_path()
    out = Path(os.path.expanduser(args.out)) if getattr(args, "out", None) else reports_dir()
    page = render_architecture_html(architecture_data(inv, tasks_dir, audit, ev, tool_ev, ref))
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = out / "architecture.html.tmp"
    tmp.write_text(page)
    os.chmod(tmp, 0o600)
    os.replace(tmp, out / "architecture.html")
    return str(out / "architecture.html")


# ---------------------------------------------------------------- schedule (macOS launchd)
def launch_agents_dir() -> Path:
    return Path(os.path.expanduser(os.environ.get("GROUNDWORK_LAUNCH_AGENTS_DIR") or "~/Library/LaunchAgents"))


def plist_path() -> Path:
    return launch_agents_dir() / f"{LABEL}.plist"


def calendar(freq: str, hour: int) -> dict:
    return {"daily": {"Hour": hour, "Minute": 0}, "weekly": {"Weekday": 1, "Hour": hour, "Minute": 0},
            "monthly": {"Day": 1, "Hour": hour, "Minute": 0}, "yearly": {"Month": 1, "Day": 1, "Hour": hour, "Minute": 0}}[freq]


def is_macos() -> bool:
    override = os.environ.get("GROUNDWORK_OS")  # test/CI override, mirrors setup.sh's own OS_KIND pattern
    if override:
        return override.strip().lower() == "darwin"
    return sys.platform == "darwin"


def launchctl(*argv) -> int:
    if os.environ.get("GROUNDWORK_NO_LAUNCHCTL"):
        return 0
    try:
        return subprocess.run(["launchctl", *argv], capture_output=True, text=True, timeout=30).returncode
    except Exception:
        return 1


def schedule(freq: str, hour=None) -> dict:
    cfg = load_config()
    if hour is not None:
        cfg["hour"] = min(23, max(0, int(hour)))
    cfg["schedule"] = freq
    save_config(cfg)
    if not is_macos():  # scheduling uses launchd; elsewhere the config is kept and generation stays manual
        return {"schedule": freq, "plist": None, "note": "launchd is macOS-only: run 'generate --snapshot' manually or from cron"}
    domain = f"gui/{os.getuid()}"
    launchctl("bootout", f"{domain}/{LABEL}")  # remove any previous job first: never two jobs
    p = plist_path()
    if freq == "disabled":
        if p.exists():
            p.unlink()
        return {"schedule": "disabled", "plist": None}
    logs = reports_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        env["CLAUDE_CONFIG_DIR"] = os.environ["CLAUDE_CONFIG_DIR"]
    # The interpreter that scheduled the job, not `env python3`: launchd's PATH puts /usr/bin
    # first, which on macOS is Apple's Python 3.9 (below the 3.10 minimum).
    plist = {"Label": LABEL, "ProgramArguments": [sys.executable, str(Path(__file__).resolve()), "generate", "--snapshot"],
             "StartCalendarInterval": calendar(freq, cfg["hour"]), "RunAtLoad": False,
             "StandardOutPath": str(logs / "report.log"), "StandardErrorPath": str(logs / "report.err"),
             "EnvironmentVariables": env, "ProcessType": "Background"}
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        plistlib.dump(plist, f)
    rc = launchctl("bootstrap", domain, str(p))
    if rc != 0:  # older launchctl
        launchctl("load", "-w", str(p))
    return {"schedule": freq, "plist": str(p), "hour": cfg["hour"]}


def status() -> dict:
    cfg = load_config()
    p = plist_path()
    return {"config": cfg, "launchd": is_macos(), "plist_present": p.exists(), "plist": str(p), "events": str(events_path()),
            "reports_dir": str(reports_dir()), "dashboard_present": (reports_dir() / "dashboard.html").exists()}


# ---------------------------------------------------------------- cli
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="groundwork-report", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    g = sub.add_parser("generate", help="write dashboard.html (and dated snapshots with --snapshot)")
    g.add_argument("--window", type=int, help="health window in days (default from report.json, 30)")
    g.add_argument("--snapshot", action="store_true", help="also write YYYY-MM-DD.html and YYYY-MM-DD.md")
    g.add_argument("--events", help="telemetry file (default ~/.claude/groundwork/telemetry/events.jsonl)")
    g.add_argument("--tool-events", help="per-tool-call telemetry file (default ~/.claude/groundwork/telemetry/tool_events.jsonl)")
    g.add_argument("--out", help="output directory (default ~/.claude/groundwork/reports)")
    g.add_argument("--now", help="reference date YYYY-MM-DD (default today)")
    g.add_argument("--architecture-html", action="store_true", help="also write architecture.html (platform view from docs/inventory.json)")
    g.add_argument("--inventory", help="inventory file (default: docs/inventory.json of this checkout)")
    g.add_argument("--tasks", help="task ledger root (default ~/.claude/groundwork/tasks)")
    g.add_argument("--audit", help="gateway audit log (default ~/.claude/groundwork/telemetry/gateway-audit.jsonl)")
    arch = sub.add_parser("architecture", help="write architecture.html only: components, workflows, gateway, tasks, readiness")
    for flag, text in (("--inventory", "inventory file (default: docs/inventory.json of this checkout)"),
                       ("--tasks", "task ledger root (default ~/.claude/groundwork/tasks)"),
                       ("--audit", "gateway audit log (default ~/.claude/groundwork/telemetry/gateway-audit.jsonl)"),
                       ("--events", "telemetry file"), ("--tool-events", "per-tool-call telemetry file"),
                       ("--out", "output directory (default ~/.claude/groundwork/reports)"), ("--now", "reference date YYYY-MM-DD")):
        arch.add_argument(flag, help=text)
    s = sub.add_parser("schedule", help="set the launchd schedule")
    s.add_argument("frequency", choices=FREQS)
    s.add_argument("--hour", type=int, help="hour of day, 0-23 (default 8)")
    sub.add_parser("status")
    args = ap.parse_args(argv)
    if args.cmd == "generate":
        res = generate(args)
        if args.architecture_html:
            res["written"].append(generate_architecture(args))
        for w in res["written"]:
            print(w)
        # tool-call line first: setup.sh shows `generate | tail -1`, which must stay the records= summary line
        print(f"tool_calls={res['tool_calls']} tool_lines={res['tool_stats']['lines']} tool_skipped={res['tool_stats']['malformed']}")
        print(f"records={res['records']} buckets={res['buckets']} skipped={res['stats']['malformed']}")
        return 0
    if args.cmd == "architecture":
        print(generate_architecture(args))
        return 0
    if args.cmd == "schedule":
        print(json.dumps(schedule(args.frequency, args.hour)))
        return 0
    if args.cmd == "status":
        print(json.dumps(status(), indent=2))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # report failures are isolated: print and exit non-zero; nothing else runs here
        print(f"groundwork-report: {e}", file=sys.stderr)
        sys.exit(1)
