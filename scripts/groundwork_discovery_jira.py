#!/usr/bin/env python3
"""Jira source reader for the discovery projection: parses a normalised saved-filter result.

No network and no connector. Whatever reads Jira writes this shape (parsed, or its JSON text):

  {"site": "tracker.example.test", "ok": true, "error": "",
   "complete": true,          every page of the saved filter was read
   "next_page_token": null,   non-empty means pages remain
   "total": 12,               optional: issues the filter matches
   "issues": [{"id": "1001", "key": "DEMO-1", "summary": "", "status": "", "updated": "", "url": ""}],
   "tracked": [ ...issues read directly because they are tracked, not because the filter matched... ]}

The read is complete only when "error" is empty, "complete" is true, no page token remains and
"issues" holds at least "total" entries; only then is an issue that is not listed marked absent. A writer that could not
re-read a tracked issue reports "complete": false. Never raises on malformed input. Standard library
only.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_discovery as gd  # noqa: E402

SITE = re.compile(r"[\w.-]+")
ISSUE_ID = re.compile(r"\d{1,19}")
ISSUE_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]*-\d{1,9}")


def _failed(error: str) -> dict:
    return {"source": "jira", "ok": False, "complete": False, "error": error, "records": []}


def _record(site: str, raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    issue, key = raw.get("id"), raw.get("key")
    if type(issue) is int and 0 <= issue < 10 ** 19:
        issue = str(issue)
    if not (isinstance(issue, str) and ISSUE_ID.fullmatch(issue)
            and isinstance(key, str) and ISSUE_KEY.fullmatch(key)):
        return None
    text = {name: raw.get(name) for name in ("summary", "status", "updated", "url")}
    if any(v is not None and not isinstance(v, str) for v in text.values()):
        return None
    return {"id": gd.jira_id(site, issue), "title": text["summary"] or key, "state": text["status"] or "",
            "revision": text["updated"] or "", "url": text["url"] or "", "aliases": [gd.jira_key(site, key)]}


def read(payload) -> dict:
    """One refresh() result."""
    try:
        if isinstance(payload, (str, bytes)):
            payload = json.loads(payload)
    except (ValueError, RecursionError):
        return _failed("Jira result is not valid JSON")
    if not isinstance(payload, dict):
        return _failed("Jira result is missing or not recognised")
    error = payload.get("error")
    reported = "" if error in (None, "") else error if isinstance(error, str) else "Jira reported an error"
    if payload.get("ok") is not True:
        return _failed(reported or "Jira read failed")
    site, listed = payload.get("site"), payload.get("issues")
    tracked = payload.get("tracked")
    tracked = [] if tracked is None else tracked
    if not (isinstance(site, str) and SITE.fullmatch(site) and isinstance(listed, list)
            and isinstance(tracked, list)):
        return _failed(reported or "Jira result has no usable site or issue list")

    records, matched, skipped = {}, set(), 0
    for rows, in_filter in ((listed, True), (tracked, False)):
        for raw in rows:
            record = _record(site, raw)
            if record is None:
                skipped += 1
                continue
            records.setdefault(record["id"], record)
            if in_filter:
                matched.add(record["id"])

    notes = [reported] if reported else []
    if skipped:
        notes.append(f"{skipped} malformed issue(s) skipped")
    total = payload.get("total")
    short = total is not None and (type(total) is not int or len(matched) < total)
    if payload.get("complete") is not True or payload.get("next_page_token") or short:
        notes.append("not every page of the filter was read")
    return {"source": "jira", "ok": True, "complete": not notes, "error": "; ".join(notes),
            "records": list(records.values())}
