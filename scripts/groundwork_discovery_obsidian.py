#!/usr/bin/env python3
"""Obsidian source reader for the discovery projection.

Reads only the folders it is given (from configuration), never a vault root or a vault inside them. A note is a pending task
when its frontmatter has a `status` that is not a finished one. Frontmatter `task_id` shaped like a
Jira key links the note to that issue; GitHub pull request URLs in the body are mentions.

Symbolic links inside a folder are not followed. The number of entries and notes and the size of each
note are bounded; anything left out by a bound or unreadable makes the read partial. Never raises on
malformed input. Standard library only.
"""
from __future__ import annotations

import os
import re
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_discovery as gd  # noqa: E402

FINISHED = {"complete", "completed", "done", "cancelled", "canceled", "archived"}
MAX_ENTRIES = 5000
MAX_FILES = 500
MAX_BYTES = 256 * 1024
JIRA_KEY = re.compile(r"[A-Z][A-Z0-9]{1,9}-\d{1,7}")
PR_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d{1,9})\b")
UNCHECKED = re.compile(r"^[ \t]*[-*] \[ \] +(\S.*)$", re.MULTILINE)


class _Malformed(Exception):
    pass


def _frontmatter(text: str):
    """(top-level scalar fields, body). No frontmatter gives ({}, text)."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    fields = {}
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return fields, "\n".join(lines[index + 1:])
        key, colon, value = line.partition(":")
        if colon and key and not key[0].isspace():
            value = value.split(" #", 1)[0].strip()
            fields[key.strip()] = value.strip("\"'").strip()
    raise _Malformed("frontmatter is not closed")


def _note(path: str, jira_site: str) -> dict | None:
    """The pending record, None for a note that is not pending. Raises _Malformed or OSError."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise _Malformed("not a regular file")
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise _Malformed("too large")
    try:
        fields, body = _frontmatter(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise _Malformed("not UTF-8") from None
    status = fields.get("status", "")
    if not status or status.lower() in FINISHED:
        return None
    task = fields.get("task_id", "")
    step = UNCHECKED.search(body)
    pulls = sorted({gd.pr_id("github.com", repo, number) for repo, number in PR_URL.findall(body)})
    return {"id": gd.note_id(path), "title": Path(path).stem, "state": status,
            "next_action": step[1] if step else "",
            "links": [gd.jira_key(jira_site, task)] if jira_site and JIRA_KEY.fullmatch(task) else [],
            "mentions": pulls[:gd.MAX_LIST]}


def read(folders, jira_site: str = "") -> dict:
    """One refresh() result for the configured folders."""
    records: dict = {}
    problems: list = []
    counts = {"skipped": 0, "entries": 0, "files": 0}
    read_folders, limited = 0, False

    def unreadable(_error) -> None:
        counts["skipped"] += 1

    for folder in folders if isinstance(folders, (list, tuple)) else []:
        try:
            root = Path(folder).expanduser()
            if not root.is_absolute() or not root.is_dir():
                problems.append(f"folder not found: {folder}")
                continue
            root = root.resolve()
            if (root / ".obsidian").exists():
                problems.append(f"folder is a whole vault, not read: {folder}")
                continue
            os.scandir(root).close()
        except (OSError, TypeError, ValueError, RuntimeError):
            problems.append(f"folder could not be read: {folder}")
            continue
        read_folders += 1
        for base, dirs, files in os.walk(root, onerror=unreadable, followlinks=False):
            if ".obsidian" in dirs or ".obsidian" in files:  # the root was checked above
                problems.append(f"folder is a whole vault, not read: {base}")
                dirs[:] = []
                continue
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            counts["entries"] += len(dirs) + len(files)
            if counts["entries"] > MAX_ENTRIES:
                limited = True
                break
            for name in sorted(files):
                path = os.path.join(base, name)
                if name.startswith(".") or not name.lower().endswith(".md") or os.path.islink(path):
                    continue
                if counts["files"] >= MAX_FILES:
                    limited = True
                    break
                counts["files"] += 1
                try:
                    record = _note(path, jira_site)
                except (OSError, ValueError, _Malformed):
                    counts["skipped"] += 1
                    continue
                if record:
                    records[record["id"]] = record
            if limited:
                break

    if not read_folders:
        return {"source": "obsidian", "ok": False, "complete": False,
                "error": "; ".join(problems) or "no folders configured", "records": []}
    if counts["skipped"]:
        problems.append(f"{counts['skipped']} unreadable note(s) or folder(s) skipped")
    if limited:
        problems.append("note limit reached")
    return {"source": "obsidian", "ok": True, "complete": not problems, "error": "; ".join(problems),
            "records": list(records.values())}
