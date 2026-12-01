#!/usr/bin/env python3
"""Groundwork 2.1 statusLine — a Claude Code `statusLine` command rendering Groundwork-specific
state. See openspec/changes/add-statusline/ for the full design.

Every displayed field is exactly one of:
  LIVE                 stdin JSON Claude Code supplies on every refresh, or a fast (short-timeout)
                        `git` call scoped to the current working directory.
  LAST-COMPLETED-TURN   read from the existing telemetry log (hooks/groundwork_telemetry.py's
                        events.jsonl), filtered to the CURRENT session's own session_id only —
                        never another session's most recent record. Rendered with a leading `~` so
                        it is never mistaken for the in-progress turn's state.
  CACHED                the capability profile (config.json), the Integration Catalog readiness
                        cache (integrations/cache.json, written only by
                        `groundwork_integrations.py refresh` — NEVER by this script), and the
                        installed Groundwork version (VERSION).
  UNAVAILABLE           review/MUST-FIX state, role/persona, evidence-label counts — no durable
                        source exists anywhere in Groundwork today. Never displayed, never guessed.

This process performs NO integration probes (no `claude mcp list`, no `gh auth status`, no
network call, no cloud/CLI probe) and no unbounded repository scan. Its only subprocess call is
one short-timeout `git status` read. It never raises and never exits non-zero for a rendering
problem — worst case it prints a minimal fallback line.

Usage visibility (feature 2 of openspec/changes/core-evidence-continuity): after rendering, it
appends at most one record per session per minute to telemetry/usage.jsonl — session id,
project folder name, model id, the cumulative cost estimate, context %, and the account-wide 5h/7d
plan-usage % Claude Code passes on stdin (Pro/Max only), or the spend-limit % behind a Claude apps
gateway (typical for a work account). No prompt, reply, path or command text,
and no session name (Claude Code can derive it from the first prompt). Records older than 8 days
are trimmed once the file passes 1 MB.
`groundwork usage [--window 5h|7d]` (this script's `usage` argv) ranks sessions by how much their
cost estimate grew in the window, so you can see which sessions used the plan most. Plan limits are
account-wide (every session plus claude.ai share one bucket), so the report never says one session
"exceeded" a limit. A failed write never affects the render.

Usage (as Claude Code's statusLine command): stdin gets the JSON payload; stdout is the rendered
line(s). Configure via ~/.claude/groundwork/statusline-config.json (compact/detailed, per-section
show/hide, plain-text-vs-Unicode-symbol) — a small file, deliberately separate from config.json
(see design.md Decision 6: groundwork_config.py's `init --force` unconditionally rewrites
config.json on every `--configure`, which would silently discard personalization stored there).
"""
import argparse
import calendar
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
CONFIG_PATH = CLAUDE_DIR / "groundwork" / "config.json"
TELEMETRY_PATH = (
    Path(os.path.expanduser(os.environ.get("GROUNDWORK_TELEMETRY_PATH", "")))
    if os.environ.get("GROUNDWORK_TELEMETRY_PATH")
    else CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
)
INTEGRATIONS_CACHE_PATH = CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
VERSION_PATH = CLAUDE_DIR / "groundwork" / "VERSION"
STATUSLINE_CONFIG_PATH = CLAUDE_DIR / "groundwork" / "statusline-config.json"


def _usage_path() -> Path:
    """Resolved at call time from CLAUDE_DIR (not fixed at import), so anything that redirects the config dir —
    CLAUDE_CONFIG_DIR, or a test that patches CLAUDE_DIR — also redirects usage records. A constant here let the
    statusLine tests write into the real ~/.claude (found after the 2.5 merge)."""
    override = os.environ.get("GROUNDWORK_USAGE_PATH")
    return Path(os.path.expanduser(override)) if override else CLAUDE_DIR / "groundwork" / "telemetry" / "usage.jsonl"


def _usage_state_path() -> Path:
    return _usage_path().with_name("usage-state.json")  # session_id -> last record time (throttle)
USAGE_MIN_INTERVAL_S = 60
USAGE_STATE_KEEP_S = 8 * 86400
USAGE_KEEP_S = 8 * 86400          # usage.jsonl keeps 8 days (the 7d report window plus a baseline day)
USAGE_TRIM_BYTES = 1_000_000      # trim only once the file is this large, so the render path rarely pays for it
USAGE_TRIM_EVERY_S = 3600         # and at most once an hour, so a large file of recent records is not rewritten per render
USAGE_WINDOWS = {"5h": 5 * 3600, "7d": 7 * 86400}
NAME_CAP = 60

GIT_TIMEOUT_S = 2.0  # short and bounded — a hang here must never block the statusLine render
TAIL_INITIAL_BYTES = 65536       # first backward-scan window for events.jsonl
TAIL_MAX_BYTES = 4 * 65536       # hard cap — see design.md Decision 4's documented trade-off
STALE_AFTER_S = 15 * 60          # cached integration readiness older than this is marked stale

DEFAULT_STATUSLINE_CONFIG = {
    "mode": "compact",           # "compact" | "detailed"
    "show_integrations": True,
    "show_context": True,
    "show_cost": False,
    "show_plan_usage": True,     # account-wide 5h plan usage ("5h 82%"); shown only when Claude Code sends it
    "show_validation": True,
    "show_progress": True,       # the current task's plan progress ("GW-1 6/41 ██░░ ▸ next-step") from the ledger
    "plain_text": False,         # True: ASCII-only fallback, no Unicode symbols — takes precedence
                                 # over symbol_set/separator below (see _fmt_integrations()/render()):
                                 # plain_text already replaces symbols with words and │ with | entirely,
                                 # so a chosen symbol_set/separator has no effect while it's on
    "symbol_set": "default",     # "default" | "ascii" | "emoji" — which SYMBOL_SETS preset renders the
                                 # integrations row's CONNECTED/CONFIGURED/AVAILABLE glyphs (ignored when
                                 # plain_text is true). Fixed presets only — no arbitrary custom
                                 # symbol strings (display/injection risk; out of scope for this change).
                                 # NOTE: "ascii" changes only these glyphs — the rest of the line still has
                                 # Unicode (the git ✓/✗ marker, the ' · ' joiners), so it is NOT an ASCII-only
                                 # line; plain_text is the only fully ASCII mode.
    "separator": "unicode",      # "unicode" | "ascii" — which SEPARATORS preset renders the field
                                 # separator (ignored when plain_text is true, which always uses "|").
                                 # Two fixed presets only — no arbitrary custom separator string. Alone this
                                 # does not make the line ASCII-only either (see symbol_set's note).
    "max_integrations": 4,       # compact mode only; detailed shows all cached, non-empty entries
    "integrations_min_state": "available",  # "available" | "configured" | "connected" — lowest
                                             # summary state still shown (e.g. "connected" hides
                                             # ○ AVAILABLE-only and ◐ CONFIGURED-but-not-connected
                                             # entries, such as a plugin-installed MCP server never
                                             # actually signed into); default keeps existing behavior
}

SUMMARY_SYMBOL = {"CONNECTED": "●", "CONFIGURED": "◐", "AVAILABLE": "○"}  # ● ◐ ○ — the "default" symbol_set
SUMMARY_PLAIN = {"CONNECTED": "connected", "CONFIGURED": "configured", "AVAILABLE": "available"}
SUMMARY_RANK = {"AVAILABLE": 0, "CONFIGURED": 1, "CONNECTED": 2}  # ordering for integrations_min_state

# Fixed symbol/separator presets for the `symbol_set`/`separator` config keys. Deliberately closed sets —
# not a generic "custom glyph" mechanism — so a config value can only ever select one of these, never
# inject an arbitrary string into the render (see DEFAULT_STATUSLINE_CONFIG's comments above).
SYMBOL_SETS = {
    "default": SUMMARY_SYMBOL,
    "ascii": {"CONNECTED": "+", "CONFIGURED": "~", "AVAILABLE": "-"},
    "emoji": {"CONNECTED": "✅", "CONFIGURED": "🟡", "AVAILABLE": "⚪"},
}
SEPARATORS = {"unicode": "│", "ascii": "|"}
# Same failure mode the KEY_SCHEMA/DEFAULT_STATUSLINE_CONFIG assert below guards against: every
# SYMBOL_SETS preset must define exactly CONNECTED/CONFIGURED/AVAILABLE (SUMMARY_SYMBOL's keys), or
# _fmt_integrations()'s `symbols[summary]` lookup could KeyError on a future preset added with a typo
# or a missing entry — a render-time crash this module's whole design exists to prevent.
assert all(set(preset) == set(SUMMARY_SYMBOL) for preset in SYMBOL_SETS.values()), \
    "every SYMBOL_SETS preset must define exactly SUMMARY_SYMBOL's keys"


def _resolve_symbol_set(cfg: dict) -> dict:
    """Never raises: an unrecognized/malformed symbol_set value (e.g. hand-edited statusline-config.json
    bypassing the `config set` CLI's own choice validation) falls back to the "default" preset rather
    than crashing or corrupting the render."""
    return SYMBOL_SETS.get(str(cfg.get("symbol_set", "default")), SYMBOL_SETS["default"])


def _resolve_separator(cfg: dict) -> str:
    """Same fail-safe contract as _resolve_symbol_set(): unrecognized/malformed falls back to "unicode"."""
    return SEPARATORS.get(str(cfg.get("separator", "unicode")), SEPARATORS["unicode"])


# One entry per DEFAULT_STATUSLINE_CONFIG key, used only by the `config` CLI below (get/set/unset/
# list) to validate a value before writing it — the renderer itself never consults this; it stays
# permissive and fails safe on anything malformed (see _load_statusline_config()).
KEY_SCHEMA = {
    "mode": ("choice", ["compact", "detailed"]),
    "show_integrations": ("bool", None),
    "show_context": ("bool", None),
    "show_cost": ("bool", None),
    "show_plan_usage": ("bool", None),
    "show_validation": ("bool", None),
    "show_progress": ("bool", None),
    "plain_text": ("bool", None),
    "symbol_set": ("choice", ["default", "ascii", "emoji"]),
    "separator": ("choice", ["unicode", "ascii"]),
    "max_integrations": ("int", None),
    "integrations_min_state": ("choice", ["available", "configured", "connected"]),
}
# cmd_config_get()/cmd_config_unset() validate a key against DEFAULT_STATUSLINE_CONFIG while
# cmd_config_set() validates against KEY_SCHEMA — two independently maintained dicts that happen to
# list the same keys today. This fails loudly at import time if a future key is ever added to one
# and not the other, rather than letting get/unset and set silently disagree on what's "known".
assert set(KEY_SCHEMA) == set(DEFAULT_STATUSLINE_CONFIG), \
    "KEY_SCHEMA and DEFAULT_STATUSLINE_CONFIG must list exactly the same keys"


# ---------------------------------------------------------------------------------------------
# Readers — every one fails safe to "no data" on any error; none ever raises.
# ---------------------------------------------------------------------------------------------
def _read_stdin_json() -> dict:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_profile() -> Optional[str]:
    try:
        cfg = json.loads(CONFIG_PATH.read_text())
        if isinstance(cfg, dict):
            p = cfg.get("profile")
            if isinstance(p, str) and p:
                return p
    except Exception:
        pass
    return None


def _load_version() -> Optional[str]:
    try:
        v = VERSION_PATH.read_text().strip()
        return v or None
    except Exception:
        return None


def _load_statusline_config() -> dict:
    cfg = dict(DEFAULT_STATUSLINE_CONFIG)
    try:
        data = json.loads(STATUSLINE_CONFIG_PATH.read_text())
        if isinstance(data, dict):
            for key in DEFAULT_STATUSLINE_CONFIG:
                if key in data and isinstance(data[key], type(DEFAULT_STATUSLINE_CONFIG[key])):
                    cfg[key] = data[key]
    except Exception:
        pass  # malformed/missing: documented defaults, never a crash
    return cfg


def _load_integrations_cache() -> dict:
    """Read-only. This is the ONLY way Integration Catalog readiness reaches the statusLine —
    never a live probe (see module docstring and design.md's Performance requirement)."""
    try:
        data = json.loads(INTEGRATIONS_CACHE_PATH.read_text())
        integrations = data.get("integrations") if isinstance(data, dict) else None
        return integrations if isinstance(integrations, dict) else {}
    except Exception:
        return {}


def _cache_age_seconds(checked_at: str) -> Optional[int]:
    try:
        t = time.strptime(checked_at, "%Y-%m-%dT%H:%M:%SZ")
        checked_epoch = calendar.timegm(t)  # `t` is UTC (the "Z" in the format) — timegm, not mktime
        return max(0, int(time.time()) - checked_epoch)
    except Exception:
        return None


def _age_label(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def _git_status(cwd: Optional[str]):
    """One subprocess call (branch + dirty in a single `git status --porcelain --branch`), short
    timeout, scoped to the stdin JSON's own working directory — inherently session/worktree-safe
    because it is live, not a shared file. Returns (branch, dirty) or None on any failure/timeout."""
    if not cwd:
        return None
    try:
        r = subprocess.run(
            ["git", "-C", cwd, "status", "--porcelain", "--branch"],
            capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
        )
        if r.returncode != 0:
            return None
        lines = r.stdout.splitlines()
        if not lines or not lines[0].startswith("##"):
            return None
        header = lines[0][3:]
        # An unborn/empty repo (no commits yet) prints "## No commits yet on <branch>", not
        # "## <branch>...<upstream>" — naively splitting that would misparse "No" as the branch
        # name (a false LIVE field, live-reproduced during review). Handle it explicitly.
        no_commits_prefix = "No commits yet on "
        if header.startswith(no_commits_prefix):
            branch = header[len(no_commits_prefix):].strip()
        else:
            branch = header.split("...")[0].split(" ")[0].strip()
        if not branch:
            return None
        dirty = len(lines) > 1
        return branch, dirty
    except Exception:
        return None


def _last_turn_for_session(session_id: Optional[str]) -> Optional[dict]:
    """Bounded backward scan of the shared telemetry log for the most recent record whose
    session_id matches the CURRENT session — never the file's last line unfiltered (that could
    belong to a different, more recently-stopped concurrent session). Grows the read window up to
    TAIL_MAX_BYTES; if no match is found within that bound, returns None (UNAVAILABLE for this
    render) rather than paying an unbounded full-file scan — see design.md Decision 4."""
    if not session_id:
        return None
    try:
        if not TELEMETRY_PATH.exists():
            return None
        size = TELEMETRY_PATH.stat().st_size
        if size == 0:
            return None
        read_size = min(size, TAIL_INITIAL_BYTES)
        with TELEMETRY_PATH.open("rb") as f:
            while True:
                f.seek(max(0, size - read_size))
                chunk = f.read()
                lines = chunk.split(b"\n")
                if read_size < size:
                    lines = lines[1:]  # first line may be a partial line — drop unless at file start
                for raw_line in reversed(lines):
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(record, dict) and record.get("session_id") == session_id:
                        return record
                if read_size >= size or read_size >= TAIL_MAX_BYTES:
                    return None
                read_size = min(read_size * 4, TAIL_MAX_BYTES, size)
    except Exception:
        return None


def _last_turn_fields(record: Optional[dict]) -> dict:
    if not isinstance(record, dict):
        return {}
    declared = record.get("declared")
    observed = record.get("observed")
    declared = declared if isinstance(declared, dict) else {}
    observed = observed if isinstance(observed, dict) else {}
    return {
        "playbook": declared.get("playbook"),
        "execution_mode": declared.get("execution_mode"),
        "tests_run": observed.get("tests_run"),
    }


# ---------------------------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------------------------
def _fmt_git(git, plain: bool) -> Optional[str]:
    if git is None:
        return None
    branch, dirty = git
    if plain:
        return f"{branch} (dirty)" if dirty else f"{branch} (clean)"
    return f"{branch}✗" if dirty else f"{branch}✓"  # branch✗ / branch✓


def _fmt_context(stdin: dict) -> Optional[str]:
    cw = stdin.get("context_window")
    if not isinstance(cw, dict):
        return None
    pct = cw.get("used_percentage")
    if not isinstance(pct, (int, float)):
        return None
    return f"ctx {pct:.0f}%"


def _fmt_cost(stdin: dict) -> Optional[str]:
    cost = stdin.get("cost")
    if not isinstance(cost, dict):
        return None
    usd = cost.get("total_cost_usd")
    if not isinstance(usd, (int, float)):
        return None
    return f"${usd:.2f}"


def _pct(stdin: dict, window: str) -> Optional[float]:
    limits = stdin.get("rate_limits")
    bucket = limits.get(window) if isinstance(limits, dict) else None
    pct = bucket.get("used_percentage") if isinstance(bucket, dict) else None
    return float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) else None


def _fmt_plan(stdin: dict) -> Optional[str]:
    pct = _pct(stdin, "five_hour")
    if pct is not None:
        return f"5h {pct:.0f}%"
    spend = _pct(stdin, "spend_limit")  # behind a Claude apps gateway with a spend limit (e.g. a work account)
    return None if spend is None else f"spend {spend:.0f}%"


def _fmt_last_turn(fields: dict, plain: bool, show_validation: bool) -> Optional[str]:
    if not fields:
        return None
    parts = []
    playbook = fields.get("playbook")
    if playbook and playbook != "unknown":
        parts.append(playbook)
    mode = fields.get("execution_mode")
    if mode and mode not in ("single_agent", "unknown"):
        parts.append({"subagents": "subagent", "agent_team": "agent team"}.get(mode, mode))
    if show_validation and fields.get("tests_run") is True:
        parts.append("tests run")
    if not parts:
        return None
    marker = "last: " if plain else "~"
    sep = " - " if plain else " · "  # ' - ' / ' · '
    return marker + sep.join(parts)


def _fmt_progress(cwd: Optional[str]) -> Optional[str]:
    """Plan progress from persisted run files only (no fingerprint, no refresh). Never raises."""
    if not cwd:
        return None
    try:
        import importlib.util
        here = Path(__file__).resolve().parent
        for cand in (here.parent / "hooks" / "groundwork_progress.py", CLAUDE_DIR / "hooks" / "groundwork_progress.py"):
            if cand.is_file():
                spec = importlib.util.spec_from_file_location("groundwork_progress", cand)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod.render_line(mod.snapshot(cwd, light=True)) or None
    except Exception:
        return None
    return None


def _fmt_integrations(cache: dict, cfg: dict, plain: bool) -> Optional[str]:
    if not cache:
        return None
    min_state = cfg.get("integrations_min_state", "available")
    min_rank = SUMMARY_RANK.get(str(min_state).upper(), 0)  # unrecognized value falls back to "available"
    symbols = _resolve_symbol_set(cfg)  # ignored entirely when plain is True (plain_text precedence)
    field_sep = " | " if plain else f" {_resolve_separator(cfg)} "  # same precedence as above
    entries = []
    for name, obs in sorted(cache.items()):
        if not isinstance(obs, dict):
            continue
        summary = obs.get("summary")
        if summary not in SUMMARY_SYMBOL:  # NOT CONFIGURED entries add noise, not signal — skip
            continue
        if SUMMARY_RANK[summary] < min_rank:  # below the configured floor (e.g. "connected") — skip
            continue
        checked_at = obs.get("checked_at")
        age_s = _cache_age_seconds(checked_at) if isinstance(checked_at, str) else None
        label = SUMMARY_PLAIN[summary] if plain else symbols[summary]
        text = f"{name} {label}"
        # Every cached observation shows its age — even fresh — so CACHED is never visually
        # mistaken for LIVE (a fresh cache entry is still "connected as of a moment ago", not
        # "connected right now"). A stale entry (>= STALE_AFTER_S) additionally gets a leading
        # "!" on the age itself, so it stays distinguishable from a merely-fresh one at a glance,
        # without a verbose "CACHED:"/"stale:" label.
        if age_s is not None:
            age_label = _age_label(age_s)
            if age_s >= STALE_AFTER_S:
                age_label = "!" + age_label
            sep = " - " if plain else " · "
            text += f"{sep}{age_label}"
        entries.append(text)
    if not entries:
        return None
    if cfg.get("mode") != "detailed":
        entries = entries[: max(1, int(cfg.get("max_integrations", 4)))]
    return field_sep.join(entries)


def render(stdin: dict, cfg: dict) -> str:
    plain = bool(cfg.get("plain_text"))
    # plain_text takes precedence over separator: plain always uses the word-friendly " | ", never
    # consulting the symbol_set/separator presets (see DEFAULT_STATUSLINE_CONFIG's comments).
    sep = " | " if plain else f" {_resolve_separator(cfg)} "  # ' | ' / ' │ ' (or ' | ' again for ascii)

    profile = _load_profile()
    version = _load_version()
    session_id = stdin.get("session_id")
    workspace = stdin.get("workspace")
    cwd = workspace.get("current_dir") if isinstance(workspace, dict) else stdin.get("cwd")

    git = _git_status(cwd)
    last_turn = _last_turn_fields(_last_turn_for_session(session_id))
    integrations_cache = _load_integrations_cache() if cfg.get("show_integrations", True) else {}

    head = "GROUNDWORK"
    if profile:
        head += f" - {profile}" if plain else f" · {profile}"
    if cfg.get("mode") == "detailed" and version:
        head += f" (v{version})" if plain else f" · v{version}"

    line2_parts = []
    git_s = _fmt_git(git, plain)
    if git_s:
        line2_parts.append(git_s)
    if cfg.get("show_context", True):
        ctx_s = _fmt_context(stdin)
        if ctx_s:
            line2_parts.append(ctx_s)
    if cfg.get("show_cost", False):
        cost_s = _fmt_cost(stdin)
        if cost_s:
            line2_parts.append(cost_s)
    if cfg.get("show_plan_usage", True):
        plan_s = _fmt_plan(stdin)
        if plan_s:
            line2_parts.append(plan_s)
    if cfg.get("show_progress", True):
        prog_s = _fmt_progress(cwd)
        if prog_s:
            line2_parts.append(prog_s)
    lt_s = _fmt_last_turn(last_turn, plain, cfg.get("show_validation", True))
    if lt_s:
        line2_parts.append(lt_s)

    if cfg.get("mode") == "detailed":
        lines = [head]
        if line2_parts:
            lines.append(sep.join(line2_parts))
        integ_s = _fmt_integrations(integrations_cache, cfg, plain) if cfg.get("show_integrations", True) else None
        if integ_s:
            lines.append(integ_s)
        return "\n".join(lines)

    # compact: everything on one line
    compact_parts = [head] + line2_parts
    integ_s = _fmt_integrations(integrations_cache, cfg, plain) if cfg.get("show_integrations", True) else None
    if integ_s:
        compact_parts.append(integ_s)
    return sep.join(compact_parts)


def main() -> int:
    stdin = _read_stdin_json()
    try:
        cfg = _load_statusline_config()
        print(render(stdin, cfg))
    except Exception:
        print("GROUNDWORK")  # last-resort fallback — never blank, never a traceback, never non-zero
    sys.stdout.flush()
    try:
        record_usage(stdin)
    except Exception:
        pass  # usage recording is secondary; the render already happened
    return 0


# ---------------------------------------------------------------------------------------------
# Usage visibility — the throttled record and `groundwork usage`
# ---------------------------------------------------------------------------------------------
def _short(value, cap: int = NAME_CAP) -> str:
    return str(value).replace("\n", " ").strip()[:cap] if isinstance(value, str) else ""


def _number(value) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _reset_value(stdin: dict, window: str):
    limits = stdin.get("rate_limits")
    bucket = limits.get(window) if isinstance(limits, dict) else None
    value = bucket.get("resets_at") if isinstance(bucket, dict) else None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return _short(value, 40) or None


def usage_record(stdin: dict, now: float) -> Optional[dict]:
    """The record for one render, or None when there is no session id. Identifiers and numbers only."""
    sid = _short(stdin.get("session_id"), 80)
    if not sid:
        return None
    workspace = stdin.get("workspace") if isinstance(stdin.get("workspace"), dict) else {}
    folder = workspace.get("project_dir") or workspace.get("current_dir") or stdin.get("cwd") or ""
    model = stdin.get("model") if isinstance(stdin.get("model"), dict) else {}
    cost = stdin.get("cost") if isinstance(stdin.get("cost"), dict) else {}
    ctx = stdin.get("context_window") if isinstance(stdin.get("context_window"), dict) else {}
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "session_id": sid,
        "project": _short(Path(folder).name if isinstance(folder, str) else ""),
        "model": _short(model.get("id"), 80),
        "cost_usd": _number(cost.get("total_cost_usd")),
        "ctx_pct": _number(ctx.get("used_percentage")),
        "five_hour_pct": _pct(stdin, "five_hour"),
        "five_hour_resets_at": _reset_value(stdin, "five_hour"),
        "seven_day_pct": _pct(stdin, "seven_day"),
        "seven_day_resets_at": _reset_value(stdin, "seven_day"),
        "spend_limit_pct": _pct(stdin, "spend_limit"),
        "spend_limit_resets_at": _reset_value(stdin, "spend_limit"),
    }
    return {k: v for k, v in rec.items() if v not in (None, "")}


def record_usage(stdin: dict, now: Optional[float] = None) -> bool:
    """Append one usage record unless this session already wrote one in the last minute."""
    now = time.time() if now is None else now
    rec = usage_record(stdin, now)
    if rec is None:
        return False
    try:
        state = json.loads(_usage_state_path().read_text())
        state = state if isinstance(state, dict) else {}
    except Exception:
        state = {}
    last = state.get(rec["session_id"])
    if isinstance(last, (int, float)) and now - last < USAGE_MIN_INTERVAL_S:
        return False
    _usage_path().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # State first: if it cannot be written, nothing is appended, so a broken throttle can never turn
    # every render (about every 300 ms) into a record. The worst case is one lost record.
    state = {k: v for k, v in state.items() if isinstance(v, (int, float)) and now - v < USAGE_STATE_KEEP_S}
    state[rec["session_id"]] = now
    _write_private(_usage_state_path(), json.dumps(state))
    fd = os.open(_usage_path(), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if now - (state.get("_last_trim") or 0) >= USAGE_TRIM_EVERY_S and _usage_path().stat().st_size >= USAGE_TRIM_BYTES:
        # Races between sessions (no lock on the state file; a trim's replace can drop a record appended
        # meanwhile) lose at most a record, which only lowers the report's lower-bound estimate.
        state["_last_trim"] = now
        _write_private(_usage_state_path(), json.dumps(state))
        trim_usage(now, min_bytes=0)
    return True


def _write_private(path: Path, text: str) -> None:
    """Owner-only atomic write; the temp name is per process so concurrent sessions never share it."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def trim_usage(now: float, min_bytes: int = USAGE_TRIM_BYTES) -> None:
    """Drop records older than USAGE_KEEP_S once usage.jsonl reaches min_bytes."""
    try:
        if _usage_path().stat().st_size < min_bytes:
            return
        keep = []
        with _usage_path().open(encoding="utf-8") as f:
            for line in f:
                try:
                    t = _epoch(json.loads(line).get("ts"))
                except Exception:
                    continue
                if t is not None and now - t < USAGE_KEEP_S:
                    keep.append(line if line.endswith("\n") else line + "\n")
        _write_private(_usage_path(), "".join(keep))
    except Exception:
        pass


def _epoch(ts) -> Optional[float]:
    try:
        return float(calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")))
    except Exception:
        return None


def _read_usage() -> list:
    out = []
    try:
        with _usage_path().open(encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                t = _epoch(rec.get("ts")) if isinstance(rec, dict) else None
                if t is not None and isinstance(rec.get("session_id"), str):
                    rec["_t"] = t
                    out.append(rec)
    except Exception:
        return []
    out.sort(key=lambda r: r["_t"])
    return out


def usage_ranking(records: list, window_s: int, now: float) -> list:
    """Per session: cost growth inside the window, as a lower bound. Growth is summed between
    consecutive records; the last record before the window is the baseline; a drop (the counter
    was reset, e.g. by /clear) is skipped rather than guessed."""
    start = now - window_s
    sessions: dict = {}
    for rec in records:
        s = sessions.setdefault(rec["session_id"], {"prev": None, "inc": 0.0, "seen": False, "last": None})
        cost = _number(rec.get("cost_usd"))
        if rec["_t"] >= start:
            prev = _number((s["prev"] or {}).get("cost_usd"))
            if cost is not None and prev is not None and cost > prev:
                s["inc"] += cost - prev
            s["seen"] = True
            s["last"] = rec
        if cost is not None:
            s["prev"] = rec
    rows = [(sid, s["inc"], s["last"]) for sid, s in sessions.items() if s["seen"]]
    rows.sort(key=lambda row: row[1], reverse=True)
    return rows


def _fmt_reset(value) -> str:
    if isinstance(value, (int, float)):
        return time.strftime(" (resets %a %H:%M)", time.localtime(value))
    return ""


def cmd_usage(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="groundwork usage",
        description="Rank Claude Code sessions by how much they used in a window. Reads the usage "
                    "records the Groundwork statusline writes; makes no network call.")
    parser.add_argument("--window", choices=sorted(USAGE_WINDOWS), default="5h",
                        help="how far back to look (default 5h, the plan's short limit window)")
    args = parser.parse_args(argv)
    now = time.time()
    records = _read_usage()
    rows = usage_ranking(records, USAGE_WINDOWS[args.window], now)
    if not rows:
        print(f"No usage records in the last {args.window}. Records are written by the Groundwork "
              "statusline while Claude Code sessions run.")
        return 0
    total = sum(inc for _sid, inc, _last in rows)
    print(f"Sessions by usage, last {args.window} (cost growth, a lower-bound estimate)")
    latest = next((r for r in reversed(records) if _number(r.get("five_hour_pct")) is not None), None)
    reset = _number((latest or {}).get("five_hour_resets_at"))
    if latest and reset is not None and reset < now:
        latest = None  # that 5h window already reset; the old figure would mislead
    spend = next((r for r in reversed(records) if _number(r.get("spend_limit_pct")) is not None), None)
    if spend and (_number(spend.get("spend_limit_resets_at")) or now) >= now:
        seen = time.strftime("%a %H:%M", time.localtime(spend["_t"]))
        print(f"Gateway spend limit as of {seen}: spend limit {spend['spend_limit_pct']:.0f}%"
              f"{_fmt_reset(spend.get('spend_limit_resets_at'))}")
    if latest:
        plan = f"5h {latest['five_hour_pct']:.0f}%{_fmt_reset(latest.get('five_hour_resets_at'))}"
        if _number(latest.get("seven_day_pct")) is not None:
            plan += f" · 7d {latest['seven_day_pct']:.0f}%{_fmt_reset(latest.get('seven_day_resets_at'))}"
        seen = time.strftime("%a %H:%M", time.localtime(latest["_t"]))
        print(f"Plan usage as of {seen} (account-wide): {plan}")
    print(f"{'#':<3} {'session':<40} {'project':<18} {'growth':>9} {'share':>6}  last seen")
    for i, (sid, inc, last) in enumerate(rows, 1):
        label = sid[:40]
        share = f"{100 * inc / total:.0f}%" if total > 0 else "-"
        seen = time.strftime("%a %H:%M", time.localtime(last["_t"]))
        growth = "+$" + format(inc, ".2f")
        print(f"{i:<3} {label[:40]:<40} {str(last.get('project') or '')[:18]:<18} {growth:>9} {share:>6}  {seen}")
    print("\nNote: plan limits are shared by every session and claude.ai chat, so this shows which "
          "sessions used the most, not which one caused a limit. Cost is Claude Code's client-side "
          "estimate; it is used here only to compare sessions.")
    return 0


# ---------------------------------------------------------------------------------------------
# `groundwork statusline config` — reachable only via explicit argv (never how Claude Code invokes
# this script, which always runs it with zero arguments and JSON on stdin — see main() above).
# Reads/writes statusline-config.json directly; never touches config.json, consistent with this
# file's whole design (see the module docstring's statusline-config.json note).

def _parse_value(key: str, raw: str):
    kind, choices = KEY_SCHEMA[key]
    if kind == "bool":
        low = raw.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"'{raw}' is not a valid boolean — use true/false")
    if kind == "int":
        try:
            value = int(raw)
        except ValueError:
            raise ValueError(f"'{raw}' is not a valid integer")
        if value < 1:
            raise ValueError("must be at least 1")
        return value
    if kind == "choice":
        if raw not in choices:
            raise ValueError(f"'{raw}' is not one of: {', '.join(choices)}")
        return raw
    raise AssertionError(key)  # unreachable — every KEY_SCHEMA entry has a handled kind


def _read_custom_statusline_config() -> dict:
    """The raw on-disk override file only, never merged with defaults — distinct from
    _load_statusline_config(), which returns the full effective (default+override) config the
    renderer actually uses. Used by the config CLI to know what's actually been customized."""
    try:
        data = json.loads(STATUSLINE_CONFIG_PATH.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_custom_statusline_config(data: dict) -> None:
    # Same temp-file + os.replace pattern as the project's other local JSON config/cache writers
    # (merge_settings.py's write_atomic(), reused in groundwork_report.py, reimplemented inline in
    # groundwork_integrations.py for the Integration Catalog cache next to this file) — a write
    # interrupted mid-flight leaves the temp file corrupt, never this file, so a concurrent read or
    # a later `config set`/`unset` never sees a truncated statusline-config.json.
    STATUSLINE_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATUSLINE_CONFIG_PATH.with_name(STATUSLINE_CONFIG_PATH.name + ".groundwork.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, STATUSLINE_CONFIG_PATH)


def cmd_config_list(_args) -> int:
    custom = _read_custom_statusline_config()
    effective = _load_statusline_config()
    for key in DEFAULT_STATUSLINE_CONFIG:
        is_custom = key in custom and isinstance(custom[key], type(DEFAULT_STATUSLINE_CONFIG[key]))
        source = "custom" if is_custom else "default"
        print(f"{key:<24} {json.dumps(effective[key]):<10} ({source})")
    return 0


def cmd_config_get(args) -> int:
    if args.key not in DEFAULT_STATUSLINE_CONFIG:
        print(f"config get: unknown key '{args.key}' — run 'groundwork statusline config list' for valid keys",
              file=sys.stderr)
        return 1
    effective = _load_statusline_config()
    print(json.dumps(effective[args.key]))
    return 0


def cmd_config_set(args) -> int:
    if args.key not in KEY_SCHEMA:
        print(f"config set: unknown key '{args.key}' — run 'groundwork statusline config list' for valid keys",
              file=sys.stderr)
        return 1
    try:
        value = _parse_value(args.key, args.value)
    except ValueError as e:
        print(f"config set: {e}", file=sys.stderr)
        return 1
    custom = _read_custom_statusline_config()
    custom[args.key] = value
    _write_custom_statusline_config(custom)
    print(f"{args.key} = {json.dumps(value)}")
    return 0


def cmd_config_unset(args) -> int:
    if args.key not in DEFAULT_STATUSLINE_CONFIG:
        print(f"config unset: unknown key '{args.key}' — run 'groundwork statusline config list' for valid keys",
              file=sys.stderr)
        return 1
    custom = _read_custom_statusline_config()
    if args.key in custom:
        del custom[args.key]
        _write_custom_statusline_config(custom)
    print(f"{args.key} reverted to default ({json.dumps(DEFAULT_STATUSLINE_CONFIG[args.key])})")
    return 0


def cmd_config(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="groundwork statusline config",
        description="View or change statusline display settings (statusline-config.json). "
                     "Never touches config.json and is never overwritten by install.sh/--configure.",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    p_list = sub.add_parser("list", help="show every setting, its current value, and whether it's default or custom")
    p_list.set_defaults(func=cmd_config_list)
    p_get = sub.add_parser("get", help="print one setting's current effective value")
    p_get.add_argument("key")
    p_get.set_defaults(func=cmd_config_get)
    p_set = sub.add_parser("set", help="set a setting")
    p_set.add_argument("key")
    p_set.add_argument("value")
    p_set.set_defaults(func=cmd_config_set)
    p_unset = sub.add_parser("unset", help="remove a setting, reverting it to its default")
    p_unset.add_argument("key")
    p_unset.set_defaults(func=cmd_config_unset)
    args = parser.parse_args(argv)
    return args.func(args)


def _print_statusline_cli_usage() -> None:
    print("usage: groundwork statusline config {list,get,set,unset} ...\n"
          "  config list              show every statusline setting, value, and whether it's default or custom\n"
          "  config get KEY           print one setting's current effective value\n"
          "  config set KEY VALUE     set a setting (persists in statusline-config.json)\n"
          "  config unset KEY         remove a setting, reverting it to its default",
          file=sys.stderr)


if __name__ == "__main__":
    # Claude Code's statusLine mechanism always invokes this script with zero arguments and JSON
    # on stdin (see main() above) — argv dispatch here is reachable only from an explicit CLI call
    # ("groundwork statusline config ..."), never from a real statusLine render, so it can never
    # collide with or slow down the render path.
    if len(sys.argv) > 1:
        if sys.argv[1] == "config":
            sys.exit(cmd_config(sys.argv[2:]))
        if sys.argv[1] == "usage":
            sys.exit(cmd_usage(sys.argv[2:]))
        _print_statusline_cli_usage()
        sys.exit(0 if sys.argv[1] in ("-h", "--help") else 1)
    sys.exit(main())
