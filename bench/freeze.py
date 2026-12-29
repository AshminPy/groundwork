"""Freeze the evaluation set before any scored run.

    python3 -m bench.freeze            print the current fingerprints
    python3 -m bench.freeze --write    record them in FROZEN.json (--refreeze to replace; earlier results are then stale)

Recorded: hashes of the cases and fixtures, of the graders, of the run protocol and of the release rule
(bench/release_rule.md, written by the owner after calibration), the model, effort, trials and both case sets.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import arms, graders

BENCH = graders.BENCH
FROZEN = BENCH / "FROZEN.json"
RELEASE_RULE = BENCH / "release_rule.md"
TRIALS = {"calibration": 1, "scored": 3}
GRADER_FILES = ("graders.py", "grader_sandbox.py")
PROTOCOL_FILES = ("_adapter.py", "arms.py", "budget.py", "canary.py", "prepare_arms.py", "run.py", "report.py", "freeze.py")


def _hash(files: list[Path]) -> str:
    h = hashlib.sha256()
    for p in files:
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(BENCH)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def current() -> dict:
    return {"dataset_sha256": _hash([*sorted(graders.CASES.rglob("*")), *sorted(graders.FIXTURES.rglob("*"))]),
            "grader_sha256": _hash([BENCH / f for f in GRADER_FILES]),
            "protocol_sha256": _hash([BENCH / f for f in PROTOCOL_FILES]),
            "release_rule_sha256": _hash([RELEASE_RULE]) if RELEASE_RULE.exists() else None,
            "model": arms.MODEL, "effort": arms.EFFORT, "trials": TRIALS,
            "sets": {s: graders.cases(s) for s in TRIALS}}


def load() -> dict:
    return json.loads(FROZEN.read_text()) if FROZEN.exists() else {}


def verify() -> tuple[bool, str]:
    frozen, now = load(), current()
    if not frozen:
        return False, "nothing is frozen: run `python3 -m bench.freeze --write` first"
    changed = [k for k in now if frozen.get(k) != now[k]]
    if changed:
        return False, f"FROZEN.json does not match the current files ({', '.join(changed)}): re-freeze"
    return True, "frozen state matches"


def main(argv: list[str]) -> int:
    now = current()
    if "--write" in argv:
        if load() and "--refreeze" not in argv:
            print("refusing: FROZEN.json exists (pass --refreeze)", file=sys.stderr)
            return 2
        FROZEN.write_text(json.dumps({**now, "frozen_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                                     indent=1) + "\n")
    print(json.dumps(now, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
