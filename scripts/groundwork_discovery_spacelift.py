#!/usr/bin/env python3
"""Spacelift source reader for the discovery projection.

Input is the output of `spacectl stack run list --id <stack> --output json`, per stack, supplied by
the caller; the reader starts nothing and writes nothing. Only linked runs are reported:

  prs     [{"id": pr_id(...), "commits": [full commit hash, ...]}]; a run on one of these commits
          links to that pull request, and a commit shared by several is only a mention
  wanted  run identities to report even without a commit match: the run links of the GitHub
          reader's records (which join by pull request number) and tracked("spacelift")

A list as long as max_results (spacectl's --max-results, default 10) may be cut short, and a stack
that failed was not read; either makes the read partial. Never raises on malformed input. Standard
library only.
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
    ASSUMED shape, unverified against real output; keys are matched without regard to case."""
    try:
        if isinstance(output, (str, bytes)):
            output = json.loads(output)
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
        if NAME.fullmatch(run["id"]) and run["type"] and run["state"] and SHA.fullmatch(run["commit"]):
            runs.append(run)
        else:
            skipped += 1
    return runs, skipped, len(output)


def _commits(prs) -> dict:
    """{commit: pull request identities}. Entries that cannot be read are ignored."""
    found: dict = {}
    for pr in prs if isinstance(prs, (list, tuple)) else []:
        if not (isinstance(pr, dict) and isinstance(pr.get("id"), str) and pr["id"].startswith("pr:")
                and isinstance(pr.get("commits"), (list, tuple))):
            continue
        for commit in pr["commits"]:
            if isinstance(commit, str) and SHA.fullmatch(commit.lower()):
                found.setdefault(commit.lower(), set()).add(pr["id"])
    return found


def read(outputs, prs=(), wanted=(), max_results: int = 10, host: str = "") -> dict:
    """One refresh() result. `outputs` is {stack id: spacectl output, or None when that read failed}."""
    commits = _commits(prs)
    wanted = {w for w in wanted if isinstance(w, str)} if isinstance(wanted, (list, tuple, set)) else set()
    records: dict = {}
    skipped, failed, cut, done = 0, 0, 0, 0
    for stack, output in (outputs.items() if isinstance(outputs, dict) else ()):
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
            matches = sorted(commits.get(run["commit"], ()))
            if not matches and identity not in wanted:
                continue
            url = f"https://{host}/stack/{stack}/run/{run['id']}" if HOST.fullmatch(host) else ""
            records[identity] = {
                "id": identity, "title": f"{stack} {run['type'].lower()} run {run['id']}", "url": url,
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
    return {"source": "spacelift", "ok": True, "complete": not notes, "error": "; ".join(notes),
            "records": list(records.values())}
