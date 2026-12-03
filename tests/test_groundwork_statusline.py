#!/usr/bin/env python3
"""Deterministic checks for scripts/groundwork_statusline.py (Groundwork 2.1) — the statusLine's
LIVE / LAST-COMPLETED-TURN / CACHED / UNAVAILABLE data-source contract, session isolation (never
leaking one session_id's last-turn state into another's render), cache-only Integration Catalog
readiness (never a live probe), fail-safe behavior on malformed/missing state, and rendering.

Run: python3 tests/test_groundwork_statusline.py   (or: python3 -m pytest tests -q)
"""
import importlib.util
import json
import os
import stat
import sys
import tempfile
import time
from io import StringIO
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "groundwork_statusline.py"

_FAILURES: list[str] = []
PASS = FAIL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {detail}")


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


class _FrozenClock:
    """The time module as the status line sees it in these tests, with time() fixed at load: ages printed in whole
    seconds then never differ between two renders that straddle a second boundary ("0s" vs "1s"). Tests that set
    their own clock assign `mod.time.time` on this object, never on the real module."""

    def __init__(self):
        self._frozen = time.time()

    def time(self):
        return self._frozen

    def __getattr__(self, name):
        return getattr(time, name)


def load_module():
    spec = importlib.util.spec_from_file_location("gw_statusline", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.time = _FrozenClock()
    return mod


def _stub_bin(dirpath: Path, name: str, exit_code: int, stdout_text: str = "", sleep_s: float = 0) -> None:
    script = dirpath / name
    body = "#!/bin/sh\n"
    if sleep_s:
        body += f"sleep {sleep_s}\n"
    if stdout_text:
        body += f"cat <<'EOF'\n{stdout_text}\nEOF\n"
    body += f"exit {exit_code}\n"
    script.write_text(body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def _telemetry_record(session_id: str, ts: str, playbook: str, execution_mode: str = "single_agent",
                       tests_run: bool = False) -> dict:
    return {
        "schema": 2, "ts": ts, "session_id": session_id, "prompt_id": "p", "harness": "groundwork",
        "harness_version": "2.1.0", "cwd_hash": "deadbeef0000",
        "observed": {"tools": ["Bash"], "mcp_servers": [], "tests_run": tests_run},
        "declared": {"playbook": playbook, "execution_mode": execution_mode, "validation": "verified"},
    }


STDIN_FIXTURE = {
    "model": {"id": "claude-sonnet-5", "display_name": "Sonnet 5"},
    "session_id": "sess-test-1",
    "workspace": {"current_dir": "/tmp/does-not-matter", "project_dir": "/tmp/does-not-matter"},
    "cost": {"total_cost_usd": 1.23},
    "context_window": {"used_percentage": 42.3, "remaining_percentage": 57.7},
}


# ---------------------------------------------------------------------------------------------
def test_full_smoke_stdin_to_stdout() -> None:
    print("groundwork_statusline.py — full stdin-to-stdout smoke test, no cache/config/telemetry")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        mod.STATUSLINE_CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "statusline-config.json"
        old_stdin, old_stdout = sys.stdin, sys.stdout
        sys.stdin = StringIO(json.dumps(STDIN_FIXTURE))
        sys.stdout = StringIO()
        try:
            rc = mod.main()
            out = sys.stdout.getvalue()
        finally:
            sys.stdin, sys.stdout = old_stdin, old_stdout
        check("exit code is 0", rc == 0, rc)
        check("output starts with GROUNDWORK", out.startswith("GROUNDWORK"), out)
        check("output is non-empty and single-line in compact mode", len(out.strip()) > 0 and "\n" not in out.strip(), out)
        check("the usage record follows the redirected config dir (never the real ~/.claude)",
              (Path(tmpdir) / "groundwork" / "telemetry" / "usage.jsonl").is_file())
    finish()


def test_rendering_compact_and_detailed() -> None:
    print("groundwork_statusline.py — compact is one line, detailed is multi-line, both include context")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        _write_json(mod.CONFIG_PATH, {"profile": "sre-cloudops"})

        compact = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "mode": "compact"})
        detailed = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "mode": "detailed"})
        check("compact renders one line", "\n" not in compact, compact)
        check("detailed renders more than one line", "\n" in detailed, detailed)
        check("compact includes the profile", "sre-cloudops" in compact, compact)
        check("compact includes context percentage", "42%" in compact, compact)
        check("detailed includes context percentage", "42%" in detailed, detailed)
    finish()


def test_plain_text_fallback_has_no_unicode_symbols() -> None:
    print("groundwork_statusline.py — plain_text mode never emits the Unicode symbol set")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        _write_json(mod.INTEGRATIONS_CACHE_PATH, {
            "schema": 1,
            "integrations": {"GitHub": {"available": True, "configured": False, "connected": True,
                                         "used": None, "summary": "CONNECTED",
                                         "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}},
        })
        plain = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "plain_text": True})
        unicode_line = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "plain_text": False})
        forbidden = ["●", "◐", "○", "│", "·", "✓", "✗"]
        check("plain_text output contains no Unicode symbol from the box-drawing/status set",
              not any(ch in plain for ch in forbidden), plain)
        check("Unicode mode (for contrast) does use at least one of those symbols here",
              any(ch in unicode_line for ch in forbidden), unicode_line)
        check("plain_text output is pure ASCII", all(ord(c) < 128 for c in plain), plain)
    finish()


def test_integrations_section_hidden() -> None:
    print("groundwork_statusline.py — show_integrations: false hides the whole section")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        _write_json(mod.INTEGRATIONS_CACHE_PATH, {
            "schema": 1,
            "integrations": {"GitHub": {"available": True, "configured": False, "connected": True,
                                         "used": None, "summary": "CONNECTED",
                                         "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}},
        })
        shown = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "show_integrations": True})
        hidden = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "show_integrations": False})
        check("shown includes GitHub", "GitHub" in shown, shown)
        check("hidden excludes GitHub entirely", "GitHub" not in hidden, hidden)
    finish()


def test_missing_integrations_cache_shows_nothing_never_infers() -> None:
    print("groundwork_statusline.py — no cache file => no integration readiness shown, never inferred")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"  # never written
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        out = mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))
        check("no crash and no integration name appears when cache is absent",
              "GitHub" not in out and "Jira" not in out, out)
    finish()


def test_fresh_cached_integration_visibly_communicates_age() -> None:
    print("groundwork_statusline.py — even a FRESH cached integration observation visibly shows its "
          "age, so CACHED is never visually mistaken for LIVE")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        # Frozen clock: with a live clock, a second boundary between writing the timestamp and
        # rendering turns the expected "30s" into "31s" (seen on a loaded machine in a full run).
        now = int(time.time())
        fresh_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 30))  # 30s ago, well under STALE_AFTER_S
        _write_json(mod.INTEGRATIONS_CACHE_PATH, {
            "schema": 1,
            "integrations": {"GitHub": {"available": True, "configured": False, "connected": True,
                                         "used": None, "summary": "CONNECTED", "checked_at": fresh_ts}},
        })
        real_time = mod.time.time
        mod.time.time = lambda: float(now)
        try:
            out = mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))
            plain_out = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "plain_text": True})
        finally:
            mod.time.time = real_time
        check("fresh entry's rendering includes an age annotation (not bare 'GitHub ●' with nothing after it)",
              "GitHub" in out and mod._age_label(30) in out, out)
        check("fresh entry's age carries no stale marker ('!')",
              "!" not in out.split("GitHub", 1)[1].split("│")[0], out)
        check("fresh entry in plain-text mode also shows its age",
              "GitHub" in plain_out and mod._age_label(30) in plain_out, plain_out)
    finish()


def test_integrations_min_state_filters_by_connectivity() -> None:
    print("groundwork_statusline.py — integrations_min_state hides entries below the configured "
          "floor (e.g. 'connected' hides AVAILABLE-only and CONFIGURED-but-not-connected entries, "
          "such as a plugin-installed MCP server that was never signed into), default unchanged")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _write_json(mod.INTEGRATIONS_CACHE_PATH, {
            "schema": 1,
            "integrations": {
                "Datadog": {"available": True, "configured": False, "connected": False,
                            "used": None, "summary": "AVAILABLE", "checked_at": now},
                "AWS": {"available": True, "configured": True, "connected": False,
                        "used": None, "summary": "CONFIGURED", "checked_at": now},
                "GitHub": {"available": True, "configured": True, "connected": True,
                           "used": None, "summary": "CONNECTED", "checked_at": now},
            },
        })

        default_out = mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))
        check("default config (unset integrations_min_state) keeps existing behavior: all three shown",
              all(n in default_out for n in ("Datadog", "AWS", "GitHub")), default_out)

        connected_only = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "integrations_min_state": "connected"})
        check("integrations_min_state='connected' hides the AVAILABLE-only entry (Datadog)",
              "Datadog" not in connected_only, connected_only)
        check("integrations_min_state='connected' hides the CONFIGURED-but-not-connected entry (AWS)",
              "AWS" not in connected_only, connected_only)
        check("integrations_min_state='connected' still shows the CONNECTED entry (GitHub)",
              "GitHub" in connected_only, connected_only)

        configured_floor = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "integrations_min_state": "configured"})
        check("integrations_min_state='configured' hides AVAILABLE-only (Datadog) but keeps CONFIGURED+ (AWS, GitHub)",
              "Datadog" not in configured_floor and "AWS" in configured_floor and "GitHub" in configured_floor,
              configured_floor)
    finish()


def _write_three_state_integrations_cache(mod) -> None:
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _write_json(mod.INTEGRATIONS_CACHE_PATH, {
        "schema": 1,
        "integrations": {
            "Datadog": {"available": True, "configured": False, "connected": False,
                        "used": None, "summary": "AVAILABLE", "checked_at": now},
            "AWS": {"available": True, "configured": True, "connected": False,
                    "used": None, "summary": "CONFIGURED", "checked_at": now},
            "GitHub": {"available": True, "configured": True, "connected": True,
                       "used": None, "summary": "CONNECTED", "checked_at": now},
        },
    })


def test_symbol_set_presets_render_correct_glyphs() -> None:
    print("groundwork_statusline.py — symbol_set selects one of the fixed SYMBOL_SETS presets "
          "(default/ascii/emoji) for the integrations row's CONNECTED/CONFIGURED/AVAILABLE glyphs, "
          "in both compact and detailed mode")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        _write_three_state_integrations_cache(mod)

        expectations = {
            "default": ("●", "◐", "○"),
            "ascii": ("+", "~", "-"),
            "emoji": ("✅", "🟡", "⚪"),
        }
        for mode in ("compact", "detailed"):
            for symbol_set, (connected, configured, available) in expectations.items():
                out = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG,
                                                  "mode": mode, "symbol_set": symbol_set})
                # the glyph must sit next to the integration that is in that state (GitHub CONNECTED, AWS
                # CONFIGURED, Datadog AVAILABLE) — presence anywhere in the line would not notice a swapped mapping
                check(f"[{mode}] symbol_set={symbol_set}: GitHub (CONNECTED) renders {connected!r}",
                      f"GitHub {connected} " in out, out)
                check(f"[{mode}] symbol_set={symbol_set}: AWS (CONFIGURED) renders {configured!r}",
                      f"AWS {configured} " in out, out)
                check(f"[{mode}] symbol_set={symbol_set}: Datadog (AVAILABLE) renders {available!r}",
                      f"Datadog {available} " in out, out)
                other_glyphs = [g for name, glyphs in expectations.items() if name != symbol_set for g in glyphs]
                check(f"[{mode}] symbol_set={symbol_set} shows none of the other presets' glyphs",
                      not any(g in out for g in other_glyphs), (out, other_glyphs))
    finish()


def test_separator_presets() -> None:
    print("groundwork_statusline.py — separator selects one of the fixed SEPARATORS presets "
          "(unicode '│' / ascii '|') for the field separator, both between top-level sections and "
          "between integrations entries")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        _write_three_state_integrations_cache(mod)

        unicode_out = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "separator": "unicode"})
        ascii_out = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "separator": "ascii"})
        check("separator='unicode' (default) renders the │ field separator",
              "│" in unicode_out, unicode_out)
        check("separator='ascii' renders the | field separator instead of │",
              "|" in ascii_out and "│" not in ascii_out, ascii_out)
        check("separator='unicode' output has no bare | field separator",
              "|" not in unicode_out, unicode_out)
        # the integrations row joins its entries with the same separator (pins the exact default format an
        # existing config renders; the age is time-dependent, hence \d+)
        import re as _re
        row = r"AWS \S+ · \d+s {sep} Datadog \S+ · \d+s {sep} GitHub \S+ · \d+s"
        check("default integrations row joins its entries with ' │ ' (existing-config format unchanged)",
              _re.search(row.format(sep="│"), unicode_out) is not None, unicode_out)
        check("separator='ascii' integrations row joins its entries with ' | '",
              _re.search(row.format(sep=r"\|"), ascii_out) is not None, ascii_out)
    finish()


def test_plain_text_takes_precedence_over_symbol_set_and_separator() -> None:
    print("groundwork_statusline.py — plain_text=true still fully overrides symbol_set/separator: "
          "words and '|' only, never an emoji/ascii glyph or the unicode separator")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        _write_three_state_integrations_cache(mod)

        plain_with_emoji_and_unicode_sep = mod.render(STDIN_FIXTURE, {
            **mod.DEFAULT_STATUSLINE_CONFIG,
            "plain_text": True, "symbol_set": "emoji", "separator": "unicode",
        })
        plain_default = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "plain_text": True})

        check("plain_text ignores symbol_set='emoji': no emoji glyph appears",
              not any(g in plain_with_emoji_and_unicode_sep for g in ("✅", "🟡", "⚪")),
              plain_with_emoji_and_unicode_sep)
        check("plain_text ignores separator='unicode': no │ appears",
              "│" not in plain_with_emoji_and_unicode_sep, plain_with_emoji_and_unicode_sep)
        check("plain_text output is pure ASCII even with symbol_set=emoji/separator=unicode configured",
              all(ord(c) < 128 for c in plain_with_emoji_and_unicode_sep), plain_with_emoji_and_unicode_sep)
        check("plain_text rendering is identical regardless of symbol_set/separator (fully overridden)",
              plain_with_emoji_and_unicode_sep == plain_default,
              (plain_with_emoji_and_unicode_sep, plain_default))
    finish()


def test_invalid_symbol_set_and_separator_fall_back_safely() -> None:
    print("groundwork_statusline.py — an unrecognized symbol_set/separator value (e.g. a hand-edited "
          "statusline-config.json bypassing the config CLI's own validation) falls back to "
          "default/unicode, never raises, never corrupts the render")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        mod.STATUSLINE_CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "statusline-config.json"
        _write_three_state_integrations_cache(mod)
        # Freeze the clock: each render prints the cache's age in whole seconds, so two renders that straddle a
        # second boundary differed ("0s" vs "1s") and failed this equality check intermittently.
        frozen = time.time()
        real_time = mod.time.time
        mod.time.time = lambda: frozen

        # Direct render() call with an in-memory bogus value.
        try:
            bogus_direct = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG,
                                                        "symbol_set": "glitter", "separator": "tabs"})
            crashed_direct = False
        except Exception as e:
            bogus_direct = str(e)
            crashed_direct = True
        check("render() never raises on an unrecognized symbol_set/separator value", not crashed_direct, bogus_direct)
        default_out = mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))
        check("unrecognized symbol_set/separator falls back to the exact same output as the real defaults",
              not crashed_direct and bogus_direct == default_out, (bogus_direct, default_out))

        # The more realistic path: a hand-edited statusline-config.json on disk with bad choice values
        # (type checks in _load_statusline_config() pass — they're strings — but they're not valid choices).
        _write_json(mod.STATUSLINE_CONFIG_PATH, {"symbol_set": "glitter", "separator": "tabs"})
        try:
            cfg = mod._load_statusline_config()
            on_disk_bogus = mod.render(STDIN_FIXTURE, cfg)
            crashed_on_disk = False
        except Exception as e:
            on_disk_bogus = str(e)
            crashed_on_disk = True
        check("a malformed on-disk symbol_set/separator value never raises via _load_statusline_config()",
              not crashed_on_disk, on_disk_bogus)
        check("a malformed on-disk symbol_set/separator value degrades to the real defaults' rendering",
              not crashed_on_disk and on_disk_bogus == default_out, (on_disk_bogus, default_out))
        mod.time.time = real_time
    finish()


def test_stale_integrations_cache_remains_visibly_distinct_from_fresh() -> None:
    print("groundwork_statusline.py — a stale cached entry stays visually distinguishable from a "
          "merely-fresh one, not just a bigger number")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"

        fresh_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _write_json(mod.INTEGRATIONS_CACHE_PATH, {
            "schema": 1,
            "integrations": {"GitHub": {"available": True, "configured": False, "connected": True,
                                         "used": None, "summary": "CONNECTED", "checked_at": fresh_ts}},
        })
        fresh_out = mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))

        _write_json(mod.INTEGRATIONS_CACHE_PATH, {
            "schema": 1,
            "integrations": {"GitHub": {"available": True, "configured": False, "connected": True,
                                         "used": None, "summary": "CONNECTED", "checked_at": "2020-01-01T00:00:00Z"}},
        })
        stale_out = mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))

        check("stale rendering carries a distinguishing marker ('!') the fresh rendering does not",
              "!" in stale_out and "!" not in fresh_out, (fresh_out, stale_out))
        check("stale age itself is shown (old checked_at yields a multi-day age)",
              "d" in stale_out.split("GitHub", 1)[1], stale_out)

        plain_stale = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "plain_text": True})
        check("plain-text stale rendering is still distinguishable from fresh (marker survives plain_text)",
              "!" in plain_stale, plain_stale)
    finish()


def test_malformed_and_missing_state_fails_safe() -> None:
    print("groundwork_statusline.py — malformed/missing config, cache, and telemetry all fail safe, never crash")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        mod.STATUSLINE_CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "statusline-config.json"

        mod.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        mod.CONFIG_PATH.write_text("{not valid json")
        mod.INTEGRATIONS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        mod.INTEGRATIONS_CACHE_PATH.write_text('{"integrations": "not-a-dict"')
        mod.STATUSLINE_CONFIG_PATH.write_text("[]")  # valid JSON, wrong shape (not an object)
        mod.TELEMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        mod.TELEMETRY_PATH.write_text("not even json\n{also not json\n")

        try:
            cfg = mod._load_statusline_config()
            out = mod.render(STDIN_FIXTURE, cfg)
            crashed = False
        except Exception as e:
            out = str(e)
            crashed = True
        check("malformed config/cache/telemetry/statusline-config never raises", not crashed, out)
        check("degrades to documented defaults (compact mode, GROUNDWORK header present)",
              not crashed and out.startswith("GROUNDWORK"), out)

        old_stdin, old_stdout = sys.stdin, sys.stdout
        sys.stdin = StringIO(json.dumps(STDIN_FIXTURE))
        sys.stdout = StringIO()
        try:
            rc = mod.main()
        finally:
            sys.stdin, sys.stdout = old_stdin, old_stdout
        check("main() still exits 0 with every state file malformed", rc == 0, rc)
    finish()


def test_two_session_ids_never_leak_last_turn_state() -> None:
    print("groundwork_statusline.py — two concurrent session_ids resolve to only their own last-turn record")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.TELEMETRY_PATH = Path(tmpdir) / "events.jsonl"
        records = [
            _telemetry_record("session-A", "2026-09-30T05:00:00Z", "IMPLEMENT"),
            _telemetry_record("session-B", "2026-09-30T05:01:00Z", "TROUBLESHOOT", execution_mode="subagents"),
            _telemetry_record("session-A", "2026-09-30T05:02:00Z", "VALIDATE"),
        ]
        mod.TELEMETRY_PATH.write_text("\n".join(json.dumps(r) for r in records) + "\n")

        rec_a = mod._last_turn_for_session("session-A")
        rec_b = mod._last_turn_for_session("session-B")
        rec_c = mod._last_turn_for_session("session-C-never-appeared")

        check("session-A resolves to its OWN latest record (VALIDATE), not session-B's more recent-by-line entry",
              rec_a is not None and rec_a["declared"]["playbook"] == "VALIDATE", rec_a)
        check("session-B resolves to its own record (TROUBLESHOOT)",
              rec_b is not None and rec_b["declared"]["playbook"] == "TROUBLESHOOT", rec_b)
        check("session-B's record is never session-A's",
              rec_b is not None and rec_b["declared"]["playbook"] != rec_a["declared"]["playbook"], (rec_a, rec_b))
        check("a session_id with no matching record returns None, never another session's data",
              rec_c is None, rec_c)

        fields_a = mod._last_turn_fields(rec_a)
        fields_b = mod._last_turn_fields(rec_b)
        check("session-A's rendered fields reflect only its own execution_mode (single_agent)",
              fields_a.get("execution_mode") == "single_agent", fields_a)
        check("session-B's rendered fields reflect only its own execution_mode (subagents)",
              fields_b.get("execution_mode") == "subagents", fields_b)
    finish()


def test_session_with_no_record_degrades_cleanly() -> None:
    print("groundwork_statusline.py — brand-new session with zero telemetry records renders with no last-turn field")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"  # never created
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        rec = mod._last_turn_for_session("brand-new-session")
        check("no telemetry file at all => None, not a crash", rec is None)
        out = mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))
        check("render still succeeds with no telemetry file", out.startswith("GROUNDWORK"), out)
    finish()


def test_interrupted_session_shows_previous_completed_turn_not_partial_state() -> None:
    print("groundwork_statusline.py — a crashed/interrupted turn (no new record) still shows the prior completed turn")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.TELEMETRY_PATH = Path(tmpdir) / "events.jsonl"
        records = [_telemetry_record("session-X", "2026-09-30T05:00:00Z", "TROUBLESHOOT")]
        mod.TELEMETRY_PATH.write_text("\n".join(json.dumps(r) for r in records) + "\n")
        # simulate a crash mid-turn: nothing new is ever appended for this "next" turn
        rec = mod._last_turn_for_session("session-X")
        check("previous completed turn's record is what's returned (no partial/corrupt entry exists to misread)",
              rec is not None and rec["declared"]["playbook"] == "TROUBLESHOOT", rec)
    finish()


def test_last_turn_never_shows_bare_unknown() -> None:
    print("groundwork_statusline.py — playbook=='unknown' AND execution_mode=='unknown' (the common "
          "case for a tool-using turn with no Harness-metadata footer) never renders as a bare '~unknown'")
    mod = load_module()
    fields = {"playbook": "unknown", "execution_mode": "unknown", "tests_run": False}
    out = mod._fmt_last_turn(fields, plain=False, show_validation=True)
    check("no last-turn text is rendered when both playbook and execution_mode are 'unknown'",
          out is None, out)

    fields_mixed = {"playbook": "IMPLEMENT", "execution_mode": "unknown", "tests_run": False}
    out_mixed = mod._fmt_last_turn(fields_mixed, plain=False, show_validation=True)
    check("a known playbook still renders even when execution_mode is 'unknown'",
          out_mixed is not None and "unknown" not in out_mixed and "IMPLEMENT" in out_mixed, out_mixed)
    finish()


def test_git_status_no_commits_yet_reports_real_branch() -> None:
    print("groundwork_statusline.py — a brand-new repo with zero commits ('## No commits yet on "
          "<branch>') reports the real branch name, never a mis-parsed 'No'")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        import subprocess
        subprocess.run(["git", "init", "-q", "-b", "main", tmpdir], check=True)
        result = mod._git_status(tmpdir)
        check("branch is the real name ('main'), never the mis-parsed word 'No'",
              result is not None and result[0] == "main" and result[0] != "No", result)
    finish()


def test_git_status_clean_and_dirty() -> None:
    print("groundwork_statusline.py — git branch/dirty via a single fast subprocess call")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        import subprocess
        subprocess.run(["git", "init", "-q", tmpdir], check=True)
        subprocess.run(["git", "-C", tmpdir, "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", tmpdir, "config", "user.name", "t"], check=True)
        (Path(tmpdir) / "f.txt").write_text("hello\n")
        subprocess.run(["git", "-C", tmpdir, "add", "f.txt"], check=True)
        subprocess.run(["git", "-C", tmpdir, "commit", "-q", "-m", "init"], check=True)

        clean = mod._git_status(tmpdir)
        check("clean repo => dirty is False", clean is not None and clean[1] is False, clean)

        (Path(tmpdir) / "f.txt").write_text("changed\n")
        dirty = mod._git_status(tmpdir)
        check("modified file => dirty is True", dirty is not None and dirty[1] is True, dirty)
        check("branch name is non-empty in both cases", bool(clean[0]) and bool(dirty[0]), (clean, dirty))
    finish()


def test_git_status_missing_or_timeout_omits_field_never_hangs() -> None:
    print("groundwork_statusline.py — a missing/non-repo cwd or a timed-out git call omits the field, never blocks")
    mod = load_module()
    check("non-existent directory => None, no exception", mod._git_status("/definitely/does/not/exist/at/all") is None)
    check("empty/None cwd => None", mod._git_status(None) is None and mod._git_status("") is None)

    with tempfile.TemporaryDirectory() as tmpdir:
        not_a_repo = Path(tmpdir) / "not-a-repo"
        not_a_repo.mkdir()
        check("a real directory that is not a git repo => None, no exception", mod._git_status(str(not_a_repo)) is None)

    with tempfile.TemporaryDirectory() as bindir:
        _stub_bin(Path(bindir), "git", 0, sleep_s=5)
        old_path = os.environ.get("PATH")
        old_timeout = mod.GIT_TIMEOUT_S
        os.environ["PATH"] = bindir + os.pathsep + (old_path or "")
        mod.GIT_TIMEOUT_S = 0.3
        try:
            start = time.monotonic()
            result = mod._git_status("/tmp")
            elapsed = time.monotonic() - start
            check("a hanging git call times out quickly and returns None, never hangs the render",
                  result is None and elapsed < 3.0, (result, elapsed))
        finally:
            mod.GIT_TIMEOUT_S = old_timeout
            if old_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = old_path
    finish()


def test_unavailable_fields_never_appear() -> None:
    print("groundwork_statusline.py — review/MUST-FIX state, role/persona, and evidence-label counts "
          "never appear anywhere in rendered output (no code path reads or renders them)")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        # Plant a telemetry record with extra, unexpected fields resembling review/role/evidence data,
        # to prove the reader only ever extracts playbook/execution_mode/tests_run — nothing else.
        poisoned = _telemetry_record("sess-test-1", "2026-09-30T05:00:00Z", "IMPLEMENT")
        poisoned["declared"]["must_fix_count"] = 7
        poisoned["declared"]["review_verdict"] = "changes-required"
        poisoned["declared"]["role"] = "Infrastructure Engineer"
        poisoned["declared"]["evidence_verified_count"] = 12
        mod.TELEMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        mod.TELEMETRY_PATH.write_text(json.dumps(poisoned) + "\n")
        out = mod.render(STDIN_FIXTURE, {**mod.DEFAULT_STATUSLINE_CONFIG, "mode": "detailed"})
        for forbidden in ("must_fix", "MUST FIX", "changes-required", "Infrastructure Engineer",
                          "review_verdict", "evidence_verified", "role"):
            check(f"'{forbidden}' never appears in rendered output even when present in the source record",
                  forbidden not in out, out)
    finish()


def test_execution_time_is_fast() -> None:
    print("groundwork_statusline.py — measured end-to-end execution time is small (no expensive operations)")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "config.json"
        mod.TELEMETRY_PATH = mod.CLAUDE_DIR / "groundwork" / "telemetry" / "events.jsonl"
        mod.INTEGRATIONS_CACHE_PATH = mod.CLAUDE_DIR / "groundwork" / "integrations" / "cache.json"
        mod.VERSION_PATH = mod.CLAUDE_DIR / "groundwork" / "VERSION"
        _write_json(mod.CONFIG_PATH, {"profile": "sre-cloudops"})
        # A larger synthetic telemetry file (well within the bounded-scan window) to make sure the
        # tail-scan itself stays fast, not just the happy-path empty case.
        records = [_telemetry_record(f"other-session-{i}", "2026-09-30T05:00:00Z", "IMPLEMENT") for i in range(500)]
        records.append(_telemetry_record("sess-test-1", "2026-09-30T05:00:01Z", "VALIDATE"))
        mod.TELEMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        mod.TELEMETRY_PATH.write_text("\n".join(json.dumps(r) for r in records) + "\n")

        start = time.monotonic()
        for _ in range(20):
            mod.render(STDIN_FIXTURE, dict(mod.DEFAULT_STATUSLINE_CONFIG))
        elapsed_per_call = (time.monotonic() - start) / 20
        check(f"average render() time over 20 calls is well under 1s (got {elapsed_per_call * 1000:.1f}ms)",
              elapsed_per_call < 1.0, elapsed_per_call)
    finish()


def test_no_expensive_subprocess_names_appear_in_source() -> None:
    print("groundwork_statusline.py — source never actually invokes claude mcp list / gh auth status / "
          "network calls (checked as call-shaped patterns, not prose — the docstring names them by design, "
          "to document that they are NOT called)")
    source = SCRIPT.read_text()
    # Call-shaped patterns (as they'd appear in a real subprocess.run([...]) argv list), distinct
    # from this file's own docstring prose that deliberately names these commands as excluded.
    for forbidden in ('"mcp", "list"', '"auth", "status"', "urllib", "requests", "socket.", "http.client"):
        check(f"'{forbidden}' (a real subprocess call shape) does not appear in scripts/groundwork_statusline.py",
              forbidden not in source, forbidden)
    check("the only subprocess.run call in the file is the git status one",
          source.count("subprocess.run(") == 1, source.count("subprocess.run("))
    finish()


def _capture_cmd_config(mod, argv: list[str]) -> tuple[int, str, str]:
    old_stdout, old_stderr = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = StringIO(), StringIO()
    try:
        rc = mod.cmd_config(argv)
        return rc, sys.stdout.getvalue(), sys.stderr.getvalue()
    finally:
        sys.stdout, sys.stderr = old_stdout, old_stderr


def test_config_cli_get_set_unset_list() -> None:
    print("groundwork_statusline.py — 'config get/set/unset/list' CLI: validates by key schema, "
          "writes/reads statusline-config.json directly, never touches config.json, defaults vs. "
          "custom are classified correctly")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.STATUSLINE_CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "statusline-config.json"

        rc, out, _ = _capture_cmd_config(mod, ["list"])
        check("list exits 0 before any file exists", rc == 0, out)
        check("list shows every default key as (default) before any customization",
              all(f"{k} " in out and "(default)" in out.split(k, 1)[1].split("\n", 1)[0]
                  for k in mod.DEFAULT_STATUSLINE_CONFIG), out)
        check("statusline-config.json is not created just by listing (read-only operation)",
              not mod.STATUSLINE_CONFIG_PATH.exists(), "file exists after a read-only 'list'")

        rc, out, _ = _capture_cmd_config(mod, ["set", "integrations_min_state", "connected"])
        check("set a valid choice value exits 0", rc == 0, out)
        check("statusline-config.json now exists and holds only the one key set",
              json.loads(mod.STATUSLINE_CONFIG_PATH.read_text()) == {"integrations_min_state": "connected"},
              mod.STATUSLINE_CONFIG_PATH.read_text())

        rc, out, _ = _capture_cmd_config(mod, ["get", "integrations_min_state"])
        check("get after set returns the custom value, not the default",
              rc == 0 and out.strip() == '"connected"', out)

        rc, out, _ = _capture_cmd_config(mod, ["set", "max_integrations", "2"])
        check("set a valid int value exits 0 and is stored as a real int, not a string",
              rc == 0 and json.loads(mod.STATUSLINE_CONFIG_PATH.read_text())["max_integrations"] == 2,
              mod.STATUSLINE_CONFIG_PATH.read_text())

        rc, out, _ = _capture_cmd_config(mod, ["set", "show_cost", "true"])
        check("set a valid bool value exits 0 and is stored as a real bool, not the string 'true'",
              rc == 0 and json.loads(mod.STATUSLINE_CONFIG_PATH.read_text())["show_cost"] is True,
              mod.STATUSLINE_CONFIG_PATH.read_text())

        for bad_argv, expect_in_stderr in (
            (["set", "integrations_min_state", "bogus"], "not one of"),
            (["set", "show_cost", "maybe"], "not a valid boolean"),
            (["set", "max_integrations", "not-a-number"], "not a valid integer"),
            (["set", "max_integrations", "0"], "at least 1"),
            (["set", "not_a_real_key", "x"], "unknown key"),
            (["get", "not_a_real_key"], "unknown key"),
            (["unset", "not_a_real_key"], "unknown key"),
        ):
            rc, _, err = _capture_cmd_config(mod, bad_argv)
            check(f"{' '.join(bad_argv)} rejects cleanly (non-zero, '{expect_in_stderr}' in stderr)",
                  rc != 0 and expect_in_stderr in err, err)

        rc, out, _ = _capture_cmd_config(mod, ["list"])
        list_lines = {line.split()[0]: line for line in out.splitlines() if line.strip()}
        check("list after several sets marks the customized keys (custom)",
              all("(custom)" in list_lines[k] for k in ("integrations_min_state", "max_integrations", "show_cost")),
              out)
        check("list after several sets still marks never-touched keys (default)",
              all("(default)" in list_lines[k] for k in ("mode", "show_integrations", "show_context", "plain_text")),
              out)

        rc, out, _ = _capture_cmd_config(mod, ["unset", "integrations_min_state"])
        check("unset a customized key exits 0 and reports the default it reverted to",
              rc == 0 and "available" in out, out)
        check("unset removes only that key from the file, leaving the other custom keys intact",
              json.loads(mod.STATUSLINE_CONFIG_PATH.read_text()) == {"max_integrations": 2, "show_cost": True},
              mod.STATUSLINE_CONFIG_PATH.read_text())

        rc, out, _ = _capture_cmd_config(mod, ["unset", "mode"])
        check("unset a key that was never customized is a harmless no-op, still exits 0",
              rc == 0, out)

        rc, out, err = _capture_cmd_config(mod, ["get", "integrations_min_state"])
        check("get after unset falls back to the real default, not a stale cached value",
              rc == 0 and out.strip() == '"available"', out)
    finish()


def test_config_cli_symbol_set_and_separator_round_trip() -> None:
    print("groundwork_statusline.py — 'config get/set/unset/list' round-trip for the new symbol_set/"
          "separator keys, mirroring test_config_cli_get_set_unset_list's pattern")
    mod = load_module()
    with tempfile.TemporaryDirectory() as tmpdir:
        mod.CLAUDE_DIR = Path(tmpdir)
        mod.STATUSLINE_CONFIG_PATH = mod.CLAUDE_DIR / "groundwork" / "statusline-config.json"

        rc, out, _ = _capture_cmd_config(mod, ["get", "symbol_set"])
        check("get symbol_set before any customization returns the default 'default'",
              rc == 0 and out.strip() == '"default"', out)
        rc, out, _ = _capture_cmd_config(mod, ["get", "separator"])
        check("get separator before any customization returns the default 'unicode'",
              rc == 0 and out.strip() == '"unicode"', out)

        rc, out, _ = _capture_cmd_config(mod, ["set", "symbol_set", "emoji"])
        check("set symbol_set to a valid choice exits 0", rc == 0, out)
        rc, out, _ = _capture_cmd_config(mod, ["set", "separator", "ascii"])
        check("set separator to a valid choice exits 0", rc == 0, out)
        check("statusline-config.json holds both custom values as real strings",
              json.loads(mod.STATUSLINE_CONFIG_PATH.read_text()) == {"symbol_set": "emoji", "separator": "ascii"},
              mod.STATUSLINE_CONFIG_PATH.read_text())

        rc, out, _ = _capture_cmd_config(mod, ["get", "symbol_set"])
        check("get after set returns the custom value", rc == 0 and out.strip() == '"emoji"', out)
        rc, out, _ = _capture_cmd_config(mod, ["get", "separator"])
        check("get after set returns the custom value", rc == 0 and out.strip() == '"ascii"', out)

        for bad_argv, expect_in_stderr in (
            (["set", "symbol_set", "glitter"], "not one of"),
            (["set", "separator", "tabs"], "not one of"),
        ):
            rc, _, err = _capture_cmd_config(mod, bad_argv)
            check(f"{' '.join(bad_argv)} rejects cleanly (non-zero, '{expect_in_stderr}' in stderr)",
                  rc != 0 and expect_in_stderr in err, err)
        check("a rejected set never touched the previously-stored valid values",
              json.loads(mod.STATUSLINE_CONFIG_PATH.read_text()) == {"symbol_set": "emoji", "separator": "ascii"},
              mod.STATUSLINE_CONFIG_PATH.read_text())

        rc, out, _ = _capture_cmd_config(mod, ["list"])
        list_lines = {line.split()[0]: line for line in out.splitlines() if line.strip()}
        check("list marks symbol_set/separator as (custom) after set",
              "(custom)" in list_lines["symbol_set"] and "(custom)" in list_lines["separator"], out)

        rc, out, _ = _capture_cmd_config(mod, ["unset", "symbol_set"])
        check("unset symbol_set exits 0 and reports the default it reverted to",
              rc == 0 and "default" in out, out)
        rc, out, _ = _capture_cmd_config(mod, ["unset", "separator"])
        check("unset separator exits 0 and reports the default it reverted to",
              rc == 0 and "unicode" in out, out)
        check("unsetting both leaves an empty custom file (no keys left)",
              json.loads(mod.STATUSLINE_CONFIG_PATH.read_text()) == {},
              mod.STATUSLINE_CONFIG_PATH.read_text())

        rc, out, _ = _capture_cmd_config(mod, ["get", "symbol_set"])
        check("get after unset falls back to the real default, not a stale custom value",
              rc == 0 and out.strip() == '"default"', out)
    finish()


if __name__ == "__main__":
    for fn in (
        test_full_smoke_stdin_to_stdout, test_rendering_compact_and_detailed,
        test_plain_text_fallback_has_no_unicode_symbols, test_integrations_section_hidden,
        test_missing_integrations_cache_shows_nothing_never_infers,
        test_fresh_cached_integration_visibly_communicates_age,
        test_integrations_min_state_filters_by_connectivity,
        test_symbol_set_presets_render_correct_glyphs, test_separator_presets,
        test_plain_text_takes_precedence_over_symbol_set_and_separator,
        test_invalid_symbol_set_and_separator_fall_back_safely,
        test_stale_integrations_cache_remains_visibly_distinct_from_fresh,
        test_malformed_and_missing_state_fails_safe,
        test_two_session_ids_never_leak_last_turn_state,
        test_session_with_no_record_degrades_cleanly,
        test_interrupted_session_shows_previous_completed_turn_not_partial_state,
        test_last_turn_never_shows_bare_unknown, test_git_status_no_commits_yet_reports_real_branch,
        test_git_status_clean_and_dirty, test_git_status_missing_or_timeout_omits_field_never_hangs,
        test_unavailable_fields_never_appear, test_execution_time_is_fast,
        test_no_expensive_subprocess_names_appear_in_source,
        test_config_cli_get_set_unset_list,
        test_config_cli_symbol_set_and_separator_round_trip,
    ):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
