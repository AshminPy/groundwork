#!/usr/bin/env python3
"""Count owner interruptions in local Claude Code transcripts, by mechanism and Groundwork version. Read-only.

Sources (all under ~/.claude):
  projects/**/*.jsonl          tool results carry `permissionDecision` (source user_temporary / user_permanent /
                               user_reject = the owner was prompted); PreToolUse hook stdout carries Groundwork's
                               "ask" reason; is_error tool results carry hook and native denials;
                               `hook_blocking_error` attachments carry Stop and PostToolUse blocks
  groundwork/telemetry/events.jsonl   maps each session and time to the installed Groundwork version

Usage: measure_interruptions.py [--days N] [--since ISO] [--until ISO] [--version PREFIX]
"""
from __future__ import annotations

import argparse
import bisect
import collections
import glob
import json
import os
import re
import time

HOME = os.path.expanduser("~")
DENY_OWNERS = (  # (substring in the denial text, mechanism)
    ("reply check", "Stop: Groundwork reply check"),
    ("task brief", "Stop: Groundwork brief"),
    ("require_material_review", "Stop: Groundwork review gate"),
    ("git-guard", "PreToolUse deny: git-guard.sh"),
    ("Fact-Forcing Gate", "PreToolUse deny: ECC gateguard"),
    ("block_protected_push", "PreToolUse deny: Groundwork push guard"),
    ("timed out; blocking because onFailure", "PreToolUse deny: hook timeout"),
    ("Groundwork", "PreToolUse deny: Groundwork gate"),
    ("auto mode classifier", "native deny: auto-mode classifier"),
    ("built-in Claude Code safety check", "native deny: safety check"),
    ("Permission to use", "native deny: permission rule"),
)
PROMPT_SOURCES = ("user_temporary", "user_reject")


def load_versions():
    tel = collections.defaultdict(list)
    path = os.path.join(HOME, ".claude/groundwork/telemetry/events.jsonl")
    if os.path.exists(path):
        for line in open(path, errors="replace"):
            try:
                d = json.loads(line)
                tel[d["session_id"]].append((d["ts"][:19], d["harness_version"]))
            except (ValueError, KeyError, TypeError):
                continue
    for v in tel.values():
        v.sort()
    every = sorted(x for v in tel.values() for x in v)

    def version(sid: str, ts: str) -> str:
        s = tel.get(sid) or every
        if not s:
            return "?"
        i = bisect.bisect_right([t for t, _ in s], ts[:19])
        return s[max(i - 1, 0)][1]
    return version


def reason_key(reason: str) -> str:
    reason = reason.split(". Purpose:")[0]
    reason = re.sub(r" inside \S+.*$", " inside <script>", reason)
    return re.sub(r"\((?:[^()]|\([^()]*\))*\)", "(..)", reason).strip()[:110]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--since")
    ap.add_argument("--until", default="9999")
    ap.add_argument("--version", default="", help="only sessions whose Groundwork version starts with this")
    a = ap.parse_args()
    since = a.since or time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - a.days * 86400))
    version = load_versions()
    files = glob.glob(os.path.join(HOME, ".claude/projects/*/*.jsonl")) + \
        glob.glob(os.path.join(HOME, ".claude/projects/*/*/subagents/*.jsonl"))
    calls = collections.Counter()
    prompts = collections.Counter()
    denies = collections.Counter()
    for f in files:
        if os.path.getmtime(f) < time.mktime(time.strptime(since[:19], "%Y-%m-%dT%H:%M:%S")) - 86400:
            continue
        ask_reason: dict[str, str] = {}
        for line in open(f, errors="replace"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            ts = d.get("timestamp") or ""
            if not (since <= ts < a.until):
                continue
            v = version(d.get("sessionId") or "", ts)
            if not v.startswith(a.version):
                continue
            att = d.get("attachment") if isinstance(d.get("attachment"), dict) else {}
            if att.get("type") in ("hook_success", "hook_non_blocking_error") and att.get("hookEvent") == "PreToolUse":
                out = (att.get("stdout") or "").strip()
                if '"ask"' in out:
                    try:
                        r = json.loads(out.splitlines()[-1])["hookSpecificOutput"]["permissionDecisionReason"]
                    except (ValueError, KeyError, IndexError, TypeError):
                        r = "Groundwork: (unreadable reason)"
                    ask_reason[att.get("toolUseID")] = reason_key(r)
            if att.get("type") == "hook_blocking_error":
                be = att.get("blockingError")
                text = (be.get("blockingError") if isinstance(be, dict) else str(be)) or ""
                mech = next((m for s, m in DENY_OWNERS if s in text), "other block: " + str(att.get("hookName")))
                denies[(v, mech)] += 1
            msg = d.get("message") if isinstance(d.get("message"), dict) else {}
            if d.get("type") != "user" or not isinstance(msg.get("content"), list):
                continue
            for b in msg["content"]:
                if not (isinstance(b, dict) and b.get("type") == "tool_result"):
                    continue
                pd = d.get("permissionDecision") or {}
                if pd:
                    calls[v] += 1
                src = pd.get("source")
                if src in PROMPT_SOURCES or (src == "user_permanent" and not pd.get("reasonType")):
                    who = ask_reason.get(b.get("tool_use_id"), "native rule or mode")
                    prompts[(v, who, "rejected" if src == "user_reject" else "approved")] += 1
                if b.get("is_error"):
                    c = b.get("content")
                    text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c if isinstance(x, dict))
                    mech = next((m for s, m in DENY_OWNERS if s in text and not m.startswith("Stop")), None)
                    if mech:
                        denies[(v, mech)] += 1
    print(f"window {since} .. {a.until}  version filter '{a.version or 'all'}'")
    for v in sorted(calls):
        p = sum(n for (vv, _, _), n in prompts.items() if vv == v)
        dn = sum(n for (vv, _), n in denies.items() if vv == v)
        print(f"\n== {v}: {calls[v]} tool calls, {p} owner prompts, {dn} blocks")
        for (vv, who, outcome), n in sorted(prompts.items(), key=lambda x: -x[1]):
            if vv == v:
                print(f"  prompt  {n:4d}  {outcome:8s}  {who}")
        for (vv, mech), n in sorted(denies.items(), key=lambda x: -x[1]):
            if vv == v:
                print(f"  block   {n:4d}  {mech}")


if __name__ == "__main__":
    main()
