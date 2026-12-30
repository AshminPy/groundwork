#!/usr/bin/env python3
"""GitHub source reader for the discovery projection.

Input is the payload the Herdr collector saves as live.json (parsed, or its JSON text). The reader
calls no provider. Fields used:

  at       time of the last successful read, milliseconds since the epoch
  problem  None, or the collector's words for why the newest read failed
  more     True when the pull request list was cut short
  prs      own open pull requests: repo, number, title, url, draft, updated (ms), and when read
           review, checks, runs: [{"url"}], unread
  reviews  pull requests awaiting the owner's review: repo, number, title, url, draft, updated

A payload with a problem, without a successful read, older than max_age or dated in the future is a
failed read, so known
pull requests are kept. A Spacelift check run URL on a pull request becomes an exact link to that
run; a run shown on more than one pull request is only a mention. Jira keys found in a title or
branch are mentions. Never raises on malformed input. Standard library only.
"""
from __future__ import annotations

import collections
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_discovery as gd  # noqa: E402

HOST = "github.com"
MAX_AGE = 1800  # seconds; twice the collector's slowest pace
CLOCK_SKEW = 60  # seconds a read time may lie in the future
RUN_URL = re.compile(r"https://[\w.-]+/stack/([\w-]+)/run/(\w+)")
JIRA_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,7}\b")
REPO = re.compile(r"[\w.-]+/[\w.-]+")


def _result(records=(), ok=True, complete=True, error="") -> dict:
    return {"source": "github", "ok": ok, "complete": ok and complete, "error": error, "records": list(records)}


def _failed(error: str) -> dict:
    return _result(ok=False, error=error)


def _runs(row: dict) -> list:
    runs = row.get("runs")
    found = []
    for run in runs if isinstance(runs, list) else []:
        url = run.get("url") if isinstance(run, dict) else None
        match = RUN_URL.fullmatch(url) if isinstance(url, str) else None
        if match:
            found.append(gd.run_id(match[1], match[2]))
    return found


def _record(row, review_requested: bool, jira_site: str) -> dict | None:
    if not isinstance(row, dict):
        return None
    repo, number, title = row.get("repo"), row.get("number"), row.get("title")
    if not (isinstance(repo, str) and REPO.fullmatch(repo) and type(number) is int and 0 < number < 10 ** 12
            and isinstance(title, str)):
        return None
    state = ["draft" if row.get("draft") is True else "open"]
    if review_requested:
        state.append("review requested")
    for label, name in (("review", "review"), ("checks", "checks")):
        if isinstance(row.get(name), str) and row[name]:
            state.append(f"{label} {row[name]}")
    updated = row.get("updated")
    text = f"{title} {row['branch']}" if isinstance(row.get("branch"), str) else title
    keys = sorted(set(JIRA_KEY.findall(text)))[:gd.MAX_LIST] if jira_site else []
    url = row.get("url")
    return {"id": gd.pr_id(HOST, repo, number), "title": title, "url": url if isinstance(url, str) else "",
            "state": "; ".join(state), "revision": str(updated) if type(updated) is int else "",
            "links": _runs(row), "mentions": [gd.jira_key(jira_site, k) for k in keys]}


def read(payload, jira_site: str = "", max_age: int = MAX_AGE, now: float | None = None) -> dict:
    """One refresh() result. `now` is seconds since the epoch."""
    try:
        if isinstance(payload, (str, bytes)):
            payload = json.loads(payload)
    except (ValueError, RecursionError):
        return _failed("collector payload is not valid JSON")
    if not isinstance(payload, dict) or "problem" not in payload:
        return _failed("collector payload is missing or not recognised")
    if payload["problem"] is not None:
        return _failed(f"collector read failed: {payload['problem']}")
    at = payload.get("at")
    if type(at) is not int or not 0 < at < 10 ** 15:
        return _failed("collector has no successful read")
    age = (time.time() if now is None else now) - at / 1000
    if age < -CLOCK_SKEW:
        return _failed("collector read time is in the future")
    if age > max_age:
        return _failed(f"collector data is stale: last read {int(age // 60)} minutes ago")
    mine, reviews = payload.get("prs"), payload.get("reviews")
    if not (isinstance(mine, list) and isinstance(reviews, list)):
        return _failed("collector payload has no pull request lists")

    records, skipped, unread = {}, 0, 0
    for rows, review_requested in ((mine, False), (reviews, True)):
        for row in rows:
            record = _record(row, review_requested, jira_site)
            if record is None:
                skipped += 1
                continue
            unread += row.get("unread") is True
            records.setdefault(record["id"], record)

    seen = collections.Counter(link for r in records.values() for link in set(r["links"]))
    for record in records.values():
        shared = [x for x in record["links"] if seen[x] > 1]
        record["links"] = sorted({x for x in record["links"] if seen[x] == 1})[:gd.MAX_LIST]
        record["mentions"] = (record["mentions"] + shared)[:gd.MAX_LIST]

    notes = []
    if skipped:
        notes.append(f"{skipped} malformed pull request(s) skipped")
    if payload.get("more") is not False:
        notes.append("pull request list is not complete")
    complete = not notes
    if unread:
        notes.append(f"checks of {unread} pull request(s) not read")
    return _result(records.values(), complete=complete, error="; ".join(notes))
