#!/usr/bin/env python3
"""Spacelift source reader for the discovery projection.

Input is the output of `spacectl stack run list --id <stack> --output json`, per stack, supplied by
the caller; the reader starts nothing and writes nothing. Only linked runs are reported:

  prs     [{"id": pr_id(...), "commits": [full commit hash, ...]}]; a run on one of these commits
          links to that pull request, and a commit shared by several is only a mention
  wanted  run identities to report even without a commit match: the run links of the GitHub
          reader's records (which join by pull request number) and tracked("spacelift")
  stacks  optional: the configured stack ids that outputs must cover

prs or wanted is None when that input is unavailable. The read is partial when an input is
unavailable or malformed, a wanted run is not listed, a stack is missing or failed, or a list is as
long as max_results (spacectl's --max-results, default 10) and so may be cut short. An empty run list
is printed as `null`; a None output means the read failed. Never raises on malformed input. Standard
library only.

spacectl v1.10.0 lists only the stack's `runs` field and has no option for proposed (pull request)
runs; whether that field includes them is unverified.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_discovery as gd  # noqa: E402

SHA = re.compile(r"[0-9a-f]{40}")
NAME = re.compile(r"[\w-]+")
HOST = re.compile(r"[\w.-]+")


def parse_runs(output) -> tuple | None:
    """([{"id", "type", "state", "commit"}], skipped, listed), or None when it is not a run list.
    Shape from spacectl v1.10.0 source (internal/cmd/stack/run_list.go), not checked against real
    output. It prints no `type`; one is kept when present. Keys are matched without regard to case."""
    try:
        if isinstance(output, (str, bytes)):
            output = json.loads(output)
            output = [] if output is None else output
    except (ValueError, RecursionError):
        return None
    if not isinstance(output, list):
        return None

    def lower(item) -> dict:
        return {str(k).lower(): v for k, v in item.items()} if isinstance(item, dict) else {}

    def word(value) -> str:
        return value.strip() if isinstance(value, str) else ""

    runs, skipped = [], 0
    for raw in output:
        item = lower(raw)
        run = {"id": word(item.get("id")), "type": word(item.get("type")).upper(),
               "state": word(item.get("state")).upper(),
               "commit": word(lower(item.get("commit")).get("hash")).lower()}
        if NAME.fullmatch(run["id"]) and run["state"] and SHA.fullmatch(run["commit"]):
            runs.append(run)
        else:
            skipped += 1
    return runs, skipped, len(output)


def _commits(prs) -> tuple:
    """({commit: pull request identities}, whether every entry was read)."""
    if not isinstance(prs, (list, tuple)):
        return {}, False
    found: dict = {}
    whole = True
    for pr in prs:
        if not (isinstance(pr, dict) and isinstance(pr.get("id"), str) and pr["id"].startswith("pr:")
                and isinstance(pr.get("commits"), (list, tuple))):
            whole = False
            continue
        for commit in pr["commits"]:
            if isinstance(commit, str) and SHA.fullmatch(commit.lower()):
                found.setdefault(commit.lower(), set()).add(pr["id"])
            else:
                whole = False
    return found, whole


def _names(values) -> tuple:
    """(the strings, whether `values` is a list of strings)."""
    if not isinstance(values, (list, tuple, set)):
        return set(), False
    found = {v for v in values if isinstance(v, str)}
    return found, all(isinstance(v, str) for v in values)


def read(outputs, prs=(), wanted=(), max_results: int = 10, host: str = "", stacks=()) -> dict:
    """One refresh() result. `outputs` is {stack id: spacectl output, or None when that read failed}."""
    commits, prs_whole = _commits(prs)
    wanted, wanted_whole = _names(wanted)
    expected, stacks_whole = _names(stacks)
    outputs = outputs if isinstance(outputs, dict) else {}
    records: dict = {}
    seen: set = set()
    skipped, failed, cut, done = 0, len(expected - set(outputs)), 0, 0
    for stack, output in outputs.items():
        parsed = parse_runs(output) if isinstance(stack, str) and NAME.fullmatch(stack) else None
        if parsed is None:
            failed += 1
            continue
        done += 1
        runs, bad, listed = parsed
        skipped += bad
        cut += listed >= max_results
        for run in runs:
            identity = gd.run_id(stack, run["id"])
            seen.add(identity)
            matches = sorted(commits.get(run["commit"], ()))
            if not matches and identity not in wanted:
                continue
            url = f"https://{host}/stack/{stack}/run/{run['id']}" if HOST.fullmatch(host) else ""
            kind = f"{run['type'].lower()} " if run["type"] else ""
            records[identity] = {
                "id": identity, "title": f"{stack} {kind}run {run['id']}", "url": url,
                "state": run["state"], "revision": run["commit"],
                "links": matches if len(matches) == 1 else [],
                "mentions": matches[:gd.MAX_LIST] if len(matches) > 1 else []}

    notes = []
    if failed:
        notes.append(f"{failed} stack(s) not read")
    if not done:
        return {"source": "spacelift", "ok": False, "complete": False,
                "error": "; ".join(notes) or "no stack output supplied", "records": []}
    if skipped:
        notes.append(f"{skipped} malformed run(s) skipped")
    if cut:
        notes.append(f"{cut} run list(s) may be cut short")
    if not prs_whole:
        notes.append("pull request input unavailable or malformed")
    if not (wanted_whole and stacks_whole):
        notes.append("wanted run or stack input unavailable or malformed")
    missing = {w for w in wanted if w.startswith("run:")} - seen
    if missing:
        notes.append(f"{len(missing)} wanted run(s) not listed")
    return {"source": "spacelift", "ok": True, "complete": not notes, "error": "; ".join(notes),
            "records": list(records.values())}
