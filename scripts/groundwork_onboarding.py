#!/usr/bin/env python3
"""Groundwork onboarding facts: ordered PRs, their tracked deploy runs and the pending external writes.

This is the offline core. It runs no command, opens no connection and grants no permission: the caller
reads GitHub and Spacelift, passes the output in, and performs any post or writeback itself. It is not a
task ledger and holds no plan approval.

State: $CLAUDE_CONFIG_DIR/groundwork/onboarding/<hash of ticket>.json (versioned; atomic replace under a
lock). A file that is unreadable or has an unknown schema version is refused and left untouched.

  start(path, ticket, steps)                 steps in merge order: {"repo", "stack", "resources": [types]}
  record_pr(path, step, pr)                  pr: `gh pr view --json number,url,state,headRefOid,mergeCommit`
  observe(path, stack, run_list, changes, max_results)
                                             `spacectl stack run list -o json --max-results <max_results>` of one
                                             stack, and `spacectl stack changes` output for each run, by run id
  record_runtime(path, step, run, healthy)   read-only runtime check of one applied run
  claim / confirm / release(path, action)    "create-pr:<step>", "teams:<step>", "jira", "note"
  status(path)

A step is done only when a run of its stack, for its merge commit, finished with no resource change and
its runtime check passed. A drift detection run is never that run. The step stays pending while the run
list is not shorter than max_results (it may be truncated), a run of the merge commit is neither
finished nor failed or has no change list, or one recorded earlier is missing from the list. Missing or
unrecognised data gives pending or blocked.

Every resource change blocks: `spacectl stack changes` gives no action, so a create or update cannot be
told from a replacement. The reasons also name a delete count, a resource type that looks like IAM or
networking (by type name only) and a type outside the step's approved `resources`. Findings stay
recorded for their commit. The PR plan is not read: the run list holds no proposed runs.

claim() returns True once. A claimed action that was never confirmed may or may not have happened: it is
listed under "reconcile" and is not claimable again until release() records that it did not happen.

Output shapes are those of spacectl v1.10.0 source (internal/cmd/stack/run_list.go, run_changes.go),
not yet seen from a real account; parse_spacectl() is the only place that reads them. A run has no type
field. Spacelift's later spacectl describes the same `runs` query as tracked runs only, so run_list must
come from that command and nothing else. Standard library only.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import groundwork_discovery as gd  # noqa: E402

try:
    import fcntl
except ImportError:  # non-POSIX: no lock, atomic replace still holds
    fcntl = None

SCHEMA = 1

SHA = re.compile(r"[0-9a-f]{40}")
IAM_OR_NETWORK = re.compile(
    r"(?:^|_)(?:iam|role|rolebinding|service_account|acl|access|identity|network|subnet|subnetwork|firewall|"
    r"router|route|vpc|peering|nat|security_group)(?:_|$)"
)
FAILED_STATES = {"FAILED", "DISCARDED", "STOPPED", "CANCELED", "CANCELLED", "SKIPPED"}
ACTION = re.compile(r"(?:(create-pr|teams):(0|[1-9][0-9]*))|jira|note")


class StateError(Exception):
    """The stored facts cannot be used, or the request contradicts them. Nothing is written."""


# ------------------------------------------------------------------------------------------- parsing
def _lower(item) -> dict:
    return {str(k).lower(): v for k, v in item.items()} if isinstance(item, dict) else {}


def _word(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _rows(listed) -> list | None:
    """(type, address) of every changed resource, or None when the change list cannot be read."""
    if not isinstance(listed, list):
        return None
    rows = []
    for change in listed:
        resources = _lower(change).get("resources")
        if not isinstance(resources, list):
            return None
        for resource in resources:
            item = _lower(resource)
            rows.append((_word(_lower(item.get("metadata")).get("type")).lower(), _word(item.get("address"))))
    return rows


def _counts(delta) -> tuple | None:
    item = _lower(delta)
    counts = tuple(item.get(k) for k in ("addcount", "changecount", "deletecount"))
    return counts if all(type(n) is int and n >= 0 for n in counts) else None


def parse_spacectl(run_list, changes) -> list | None:
    """Normalise spacectl v1.10.0 JSON; keys are matched without regard to case:

    run_list  [{"id", "state", "createdAt": int, "commit": {"hash"},
                "delta": {"addCount", "changeCount", "deleteCount"} | null, "driftDetection": bool, ...}]
    changes   {run id: [{"Resources": [{"Address", "Metadata": {"Type"}}]}]}; a missing run id is unknown

    Returns [{"id", "state", "created", "commit", "drift", "delta": (add, change, delete) | None,
    "changes": [(type, address)] | None}], or None when any run cannot be read.
    """
    if not isinstance(run_list, list):
        return None
    changes = changes if isinstance(changes, dict) else {}
    runs = []
    for raw in run_list:
        item = _lower(raw)
        run = {
            "id": _word(item.get("id")),
            "state": _word(item.get("state")).upper(),
            "commit": _word(_lower(item.get("commit")).get("hash")).lower(),
            "created": item.get("createdat") if type(item.get("createdat")) is int else None,
            "delta": _counts(item.get("delta")),
            "drift": item.get("driftdetection"),
        }
        if not (run["id"] and run["state"] and SHA.fullmatch(run["commit"]) and isinstance(run["drift"], bool)):
            return None
        run["changes"] = _rows(changes.get(run["id"]))
        runs.append(run)
    return runs if len({r["id"] for r in runs}) == len(runs) else None


def _findings(run: dict, approved: list) -> set:
    found = set()
    delta, rows = run["delta"], run["changes"]
    if delta and delta[2]:
        found.add("the run deletes or replaces resources")
    if delta and any(delta) and rows == []:
        found.add("the run counts changes but its change list is empty")
    for kind, address in rows or []:
        label = gd._text(address or kind or "unnamed resource")
        found.add(f"cannot tell a create or update from a replacement: {label}")
        if not kind:
            found.add(f"change with unknown type: {label}")
        elif IAM_OR_NETWORK.search(kind):
            found.add(f"IAM or network change: {label}")
        elif kind not in approved:
            found.add(f"resource type outside the approved scope: {label}")
    return found


# ------------------------------------------------------------------------------------------- storage
def state_path(ticket: str) -> Path:
    name = hashlib.sha256(ticket.encode()).hexdigest()[:16]
    return gd.state_path().parent.parent / "onboarding" / f"{name}.json"


def _well_formed(data) -> bool:
    try:
        if type(data["schema"]) is not int or data["schema"] != SCHEMA or not data["steps"]:
            return False
        if not isinstance(data["ticket"], str) or not isinstance(data["actions"], dict):
            return False
        for name, action in data["actions"].items():
            if not ACTION.fullmatch(name) or action["state"] not in ("claimed", "done"):
                return False
        for step in data["steps"]:
            if not all(isinstance(step[k], str) for k in ("repo", "stack", "head", "merge")):
                return False
            if not (isinstance(step["resources"], list) and isinstance(step["findings"], dict)):
                return False
            if not (step["number"] is None or type(step["number"]) is int):
                return False
            deploy, runtime = step["deploy"], step["runtime"]
            if deploy is not None and not (deploy["state"] in ("pending", "blocked", "applied")
                                           and isinstance(deploy["reason"], str) and isinstance(deploy["run"], str)):
                return False
            if runtime is not None and not (isinstance(runtime["run"], str) and isinstance(runtime["healthy"], bool)):
                return False
            if not (isinstance(step["seen"], list) and all(isinstance(r, str) for r in step["seen"])):
                return False
            if not isinstance(step["conflict"], bool):
                return False
    except (KeyError, TypeError, AttributeError):
        return False
    return True


def load(path: Path) -> dict:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise StateError(f"{path} is unreadable: {e}") from e
    if not _well_formed(data):
        raise StateError(f"{path} is malformed or has an unknown schema version")
    return data


@contextlib.contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path.with_name(".lock"), "a") as lock:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextlib.contextmanager
def _update(path: Path):
    """Locked read-modify-write; nothing is written if the body raises."""
    path = Path(path)
    with _locked(path):
        data = load(path)
        yield data
        gd._write(path, data)


def _step(data: dict, index: int) -> dict:
    if type(index) is not int or not 0 <= index < len(data["steps"]):
        raise StateError(f"no step {index!r}")
    return data["steps"][index]


# -------------------------------------------------------------------------------------------- facts
def start(path: Path, ticket: str, steps: list) -> bool:
    """Create the record. True when created, False when the same plan already exists."""
    if not (isinstance(ticket, str) and ticket.startswith("jira:")):
        raise StateError("ticket must be a jira identity")
    if not (isinstance(steps, list) and steps):
        raise StateError("at least one step is required")
    plan = []
    for raw in steps:
        item = raw if isinstance(raw, dict) else {}
        repo, stack = _word(item.get("repo")).lower(), _word(item.get("stack"))
        resources = item.get("resources")
        if not (repo.count("/") == 1 and stack and isinstance(resources, list)
                and all(isinstance(r, str) and r for r in resources)):
            raise StateError("each step needs repo 'owner/name', stack and a resources list")
        plan.append({"repo": repo, "stack": stack, "resources": sorted({r.lower() for r in resources})})
    path = Path(path)
    with _locked(path):
        if path.exists() or path.is_symlink():
            data = load(path)
            if data["ticket"] != ticket or [{k: s[k] for k in ("repo", "stack", "resources")}
                                            for s in data["steps"]] != plan:
                raise StateError("a different plan is already recorded for this ticket; it needs a new approval")
            return False
        empty = {"number": None, "head": "", "merge": "", "conflict": False, "findings": {},
                 "deploy": None, "runtime": None, "seen": []}
        gd._write(path, {"schema": SCHEMA, "ticket": ticket, "actions": {},
                         "steps": [dict(s, **json.loads(json.dumps(empty))) for s in plan]})
    return True


def record_pr(path: Path, index: int, pr) -> bool:
    """Record what GitHub says about the step's PR. False when the output cannot be trusted."""
    with _update(path) as data:
        step = _step(data, index)
        if not isinstance(pr, dict):
            return False
        number, url = pr.get("number"), pr.get("url")
        head = _word(pr.get("headRefOid")).lower()
        if not (type(number) is int and number > 0 and isinstance(url, str) and SHA.fullmatch(head)
                and url.lower().endswith(f"/{step['repo']}/pull/{number}")):
            return False
        if step["number"] not in (None, number):
            raise StateError(f"step {index} already has PR #{step['number']}")
        if any(s is not step and (s["repo"], s["number"]) == (step["repo"], number) for s in data["steps"]):
            raise StateError(f"PR #{number} of {step['repo']} already belongs to another step")
        step["number"] = number
        commit = pr.get("mergeCommit")
        merge = _word(commit.get("oid")).lower() if isinstance(commit, dict) else ""
        if pr.get("state") == "MERGED" and SHA.fullmatch(merge):
            if step["merge"] not in ("", merge):
                step["conflict"] = True
            else:
                step["merge"], step["head"] = merge, head
        elif not step["merge"]:
            step["head"] = head
    return True


def observe(path: Path, stack: str, run_list, changes, max_results: int) -> None:
    """Apply one stack's run list. Only a run for a step's merge commit can count as its deploy."""
    if type(max_results) is not int or max_results < 1:
        raise StateError("max_results must be the positive --max-results value used for the run list")
    runs = parse_spacectl(run_list, changes)
    truncated = runs is not None and len(runs) >= max_results
    with _update(path) as data:
        matching = [s for s in data["steps"] if s["stack"] == stack]
        if not matching:
            raise StateError(f"no step uses stack {stack!r}")
        for step in matching:
            for commit in (step["head"], step["merge"]):
                mine = [r for r in runs or [] if commit and r["commit"] == commit]
                found = set()
                for run in mine:
                    found |= _findings(run, step["resources"])
                if found:
                    step["findings"][commit] = sorted(found | set(step["findings"].get(commit, [])))
            listed = {r["id"] for r in runs or [] if step["merge"] and r["commit"] == step["merge"]}
            missing = runs is not None and not set(step["seen"]) <= listed
            step["seen"] = sorted(listed | set(step["seen"]))
            step["deploy"] = _deploy(runs, step["merge"], missing, truncated)


def _deploy(runs: list | None, merge: str, missing: bool, truncated: bool) -> dict:
    def result(state: str, reason: str, run: str = "") -> dict:
        return {"state": state, "reason": reason, "run": run}

    if runs is None:
        return result("pending", "run list unreadable")
    if not merge:
        return result("pending", "not merged")
    mine = [r for r in runs if r["commit"] == merge]
    tracked = [r for r in mine if not r["drift"]]
    if not tracked:
        return result("pending", "no tracked run for the merge commit")
    if len(tracked) > 1:
        stamps = [r["created"] for r in tracked]
        if None in stamps or stamps.count(max(stamps)) > 1:
            return result("blocked", "several tracked runs and the latest cannot be told")
    run = max(tracked, key=lambda r: r["created"] or 0)
    name = gd._text(run["id"])
    if run["state"] in FAILED_STATES:
        return result("blocked", f"tracked run {gd._text(run['state'])}", name)
    for other in [run, *mine]:
        if other["state"] != "FINISHED" and other["state"] not in FAILED_STATES:
            return result("pending", f"tracked run {gd._text(other['state'])}", name)
    if truncated:
        return result("pending", "the run list may be truncated; read it again with a higher max-results", name)
    if missing:
        return result("pending", "a run of the merge commit seen earlier is missing from the list", name)
    if any(r["changes"] is None for r in mine):
        return result("pending", "change list of a tracked run is unavailable", name)
    if run["delta"] is None:
        return result("pending", "change counts of the tracked run are unavailable", name)
    return result("applied", "", name)


def record_runtime(path: Path, index: int, run: str, healthy) -> None:
    with _update(path) as data:
        step = _step(data, index)
        deploy = step["deploy"] or {}
        if deploy.get("state") != "applied" or deploy.get("run") != run:
            raise StateError(f"run {run!r} is not the applied run of step {index}")
        step["runtime"] = {"run": run, "healthy": healthy is True}


# ----------------------------------------------------------------------------------- external writes
def claim(path: Path, action: str) -> bool:
    """True when the caller may perform the write now; the claim is stored before it returns."""
    match = ACTION.fullmatch(action) if isinstance(action, str) else None
    if not match:
        raise StateError(f"unknown action {action!r}")
    with _update(path) as data:
        kind, index = match.group(1), match.group(2)
        step = _step(data, int(index)) if kind else None
        if action in data["actions"]:
            return False
        if kind == "create-pr" and step["number"] is not None:
            return False
        if kind == "teams" and step["number"] is None:
            return False
        if not kind and _view(data)["technical"] != "verified":
            return False
        data["actions"][action] = {"state": "claimed", "receipt": ""}
    return True


def confirm(path: Path, action: str, receipt: str) -> None:
    """Record a write that was read back."""
    receipt = gd._text(receipt)
    with _update(path) as data:
        entry = data["actions"].get(action)
        if not entry or not receipt:
            raise StateError(f"{action!r} is not claimed, or the receipt is empty")
        if entry["state"] == "done" and entry["receipt"] != receipt:
            raise StateError(f"{action!r} already has another receipt")
        entry.update(state="done", receipt=receipt)


def release(path: Path, action: str) -> None:
    """Record that a claimed write is verified not to have happened."""
    with _update(path) as data:
        entry = data["actions"].get(action)
        if not entry or entry["state"] != "claimed":
            raise StateError(f"{action!r} is not an open claim")
        del data["actions"][action]


# ------------------------------------------------------------------------------------------- reading
def _step_state(step: dict, earlier_done: bool) -> tuple:
    findings = [f for c in (step["head"], step["merge"]) if c for f in step["findings"].get(c, [])]
    if step["conflict"]:
        return "blocked", "GitHub reported two different merge commits"
    if findings:
        return "blocked", "; ".join(sorted(set(findings)))
    if not step["merge"]:
        if not earlier_done:
            return "pending", "waiting for an earlier PR"
        if step["number"] is None:
            return "pending", "no verified PR"
        return "pending", "awaiting merge authorization; the PR plan is not read here, check it in Spacelift"
    if not earlier_done:
        return "blocked", "merged before an earlier PR was verified"
    deploy = step["deploy"] or {"state": "pending", "reason": "tracked run not read", "run": ""}
    if deploy["state"] != "applied":
        return deploy["state"], deploy["reason"]
    runtime = step["runtime"]
    if not runtime or runtime["run"] != deploy["run"]:
        return "pending", "runtime check not recorded"
    if runtime["healthy"] is not True:
        return "blocked", "runtime check failed"
    return "done", ""


def _view(data: dict) -> dict:
    actions = data["actions"]

    def written(name: str, done: str, waiting: str) -> str:
        return done if actions.get(name, {}).get("state") == "done" else waiting

    steps, earlier_done = [], True
    for index, step in enumerate(data["steps"]):
        state, reason = _step_state(step, earlier_done)
        earlier_done = earlier_done and state == "done"
        steps.append({"repo": step["repo"], "stack": step["stack"], "pr": step["number"], "state": state,
                      "reason": reason, "teams": written(f"teams:{index}", "posted", "pending")})
    states = {s["state"] for s in steps}
    technical = "blocked" if "blocked" in states else "verified" if states == {"done"} else "pending"
    jira = written("jira", "written", "writeback pending")
    note = written("note", "written", "writeback pending")
    return {"ticket": data["ticket"], "steps": steps, "technical": technical, "jira": jira, "note": note,
            "complete": technical == "verified" and jira == note == "written",
            "reconcile": sorted(n for n, a in actions.items() if a["state"] == "claimed")}


def status(path: Path) -> dict:
    return _view(load(path))
