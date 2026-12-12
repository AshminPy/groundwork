#!/usr/bin/env python3
"""Groundwork task tracking around native OpenSpec (openspec/changes/add-task-lifecycle-gate/).

Library for hooks/groundwork_task_gate.py and the `groundwork task` CLI. Not registered as a hook.

Native OpenSpec is the development workflow (explore, propose, apply, sync, archive); its change directory is the
plan and the source of truth. Groundwork adds what OpenSpec does not keep:
  - intake():    deterministic classification of a prompt; records the task, and for MATERIAL work creates the
                 OpenSpec change with `openspec new change` (nothing else in the plan is written here)
  - evidence:    verification runs, review results and sensitive operations, tied to a fingerprint of the code
  - continuity:  one JSON record per task under $CLAUDE_CONFIG_DIR/groundwork/tasks/<repo key>/, outside the
                 repository, shown in every new session with phase, progress, evidence and next action
  - complete():  a MATERIAL task completes on evidence: tasks checked, each declared verification passed on the
                 current code, a verified independent review with zero MUST FIX, and a note reference
  - authority:   status changes only through transition() (openspec/changes/m2-authority-state-enforcement-planning/
                 design.md, C04 table); an approval is the owner's answer in Plan mode (or the owner's terminal), bound
                 to the task, session, repository and approved worktree; sessions and subagents are bound to one task
Sensitive actions ask the user through Claude Code's own permission prompt (groundwork_task_gate.py).

Standard library only. Every git/openspec call has a timeout. CLI: python3 groundwork_tasks.py --help
"""
from __future__ import annotations
import argparse
import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from groundwork_shared import openspec_location  # in-repo openspec/, or the configured OpenSpec store
except Exception:  # fail-open: a partial install keeps the in-repo behaviour
    def openspec_location(root: str) -> tuple[Path, str, str]:
        return Path(root), "", ""

try:
    import fcntl  # POSIX; Groundwork supports macOS and Linux only
except ImportError:  # pragma: no cover
    fcntl = None

SCHEMA = 5
KNOWN_SCHEMAS = (1, 2, 3, 4, 5)
ACCEPTANCE_GATE_SCHEMA = 5  # the acceptance completion gate applies to plans approved under this schema or later
MATERIAL, STANDARD = "MATERIAL", "STANDARD"
OPEN, COMPLETE, CANCELLED = "open", "complete", "cancelled"
# Task status (C04). `state` (open/complete/cancelled) is kept in step for schema-2 readers.
PLANNING, APPROVED, EXECUTING, CHECKING = "PLANNING", "APPROVED", "EXECUTING", "CHECKING"
AWAITING_EXTERNAL, VERIFYING, DOCUMENTING = "AWAITING_EXTERNAL", "VERIFYING", "DOCUMENTING"
DONE, BLOCKED, CANCELLED_STATUS = "DONE", "BLOCKED", "CANCELLED"
STATUSES = (PLANNING, APPROVED, EXECUTING, CHECKING, AWAITING_EXTERNAL, VERIFYING, DOCUMENTING, DONE, BLOCKED,
            CANCELLED_STATUS)
PARTIAL = "PARTIAL"
# How a DONE task was completed: every acceptance item proven, some waived by the owner, or no acceptance gate.
VERIFIED_OUTCOME, EXCEPTIONS, UNGATED = "VERIFIED", "EXCEPTIONS", "UNGATED"
# Who a blocker waits on: the owner, someone outside (another team, a service), or Claude itself.
BLOCKER_KINDS = ("owner", "external", "claude")
MAX_AGENTS = 30
MAX_SESSIONS = 20
CLOSED_STATES = (COMPLETE, CANCELLED)  # any other state (including schema-1 states) is open
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's well-known empty tree: base for a repo with no commits
GIT_TIMEOUT = 5
OPENSPEC_TIMEOUT = 30
MAX_MISSION = 2000
MAX_HISTORY = 60
MAX_EVIDENCE = 30

CHECKBOX_ANY = re.compile(r"^[ \t]*-[ \t]*\[[ xX]\]", re.MULTILINE)
CHECKBOX_DONE = re.compile(r"^[ \t]*-[ \t]*\[[xX]\]", re.MULTILINE)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏  ‪-‮⁦-⁩﻿]")


def is_open(task: dict) -> bool:
    return task.get("state") not in CLOSED_STATES


# ---------------------------------------------------------------------------------------------- paths


def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))


def tasks_root() -> Path:
    return claude_dir() / "groundwork" / "tasks"


def task_cli() -> str:
    """How Claude should invoke this CLI: the installed file's absolute path (always resolvable, unlike PATH)."""
    return f"python3 {Path(__file__).resolve()}"


def git(cwd, *args, timeout: float = GIT_TIMEOUT):
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except Exception:
        return None
    return r.stdout if r.returncode == 0 else None


def repo_root(path) -> str | None:
    """Top level of the git work tree containing `path` (file or directory, existing or not), else None."""
    p = Path(os.path.abspath(str(path)))
    while not p.is_dir():
        if p == p.parent:
            return None
        p = p.parent
    out = git(p, "rev-parse", "--show-toplevel")
    out = (out or "").strip()
    return os.path.abspath(out) if out else None


def _path_key(root: str) -> str:
    """Same scheme as groundwork_session_snapshot.investigation_path(): <slug>-<sha256(root)[:10]>."""
    root = os.path.abspath(root)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", os.path.basename(root.rstrip("/"))).strip("-").lower() or "repo"
    return f"{slug}-{hashlib.sha256(root.encode('utf-8')).hexdigest()[:10]}"


def main_root(root: str) -> str:
    """The main work tree of the repository containing `root`: linked worktrees share one git common directory, and
    with it one ledger. A bare or unusual layout falls back to `root`."""
    common = (git(root, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip()
    if common and os.path.basename(common.rstrip("/")) == ".git":
        return os.path.abspath(os.path.dirname(common.rstrip("/")))
    return os.path.abspath(root)


def repo_key(root: str) -> str:
    """Ledger key of the repository: the main work tree's path key. It only locates the ledger; authority comes from
    the task bound to a session or agent (design decision 2)."""
    return _path_key(main_root(root))


def ledger_dir(root: str) -> Path:
    return tasks_root() / repo_key(root)


def origin_url(root: str) -> str:
    url = (git(root, "config", "--get", "remote.origin.url") or "").strip()
    return re.sub(r"//[^/@]+@", "//", url)  # never store credentials embedded in a URL


def repo_identity(root: str) -> dict:
    return {"key": repo_key(root), "origin": origin_url(root)}


def repo_name(root: str) -> str:
    return os.path.basename(main_root(root).rstrip("/"))


def origin_slug(root: str) -> str:
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", origin_url(root))
    return m.group(1) if m else ""


def current_branch(root: str) -> str:
    return (git(root, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()


def _merge_worktree_ledger(root: str) -> None:
    """Ledgers created from a linked worktree before M2 were keyed by the worktree path: move their records into the
    repository's ledger (records already there win)."""
    top = os.path.abspath(root)
    if top == main_root(root):
        return
    old = tasks_root() / _path_key(top)
    if not old.is_dir() or old == ledger_dir(root):
        return
    new = ledger_dir(root)
    new.mkdir(parents=True, exist_ok=True)
    for p in old.glob("*.json"):
        if p.name != "repo.json" and not (new / p.name).exists():
            with contextlib.suppress(OSError):
                os.replace(p, new / p.name)


KEY_SAFE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-\d{1,7}$")


def task_file(root: str, key: str) -> Path:
    if not KEY_SAFE.match(key or ""):
        raise ValueError(f"not a task key: {key!r}")
    return ledger_dir(root) / f"{key}.json"


def now() -> float:
    return time.time()


def iso(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return "?"


def clip(text, limit: int) -> str:
    text = " ".join(CONTROL.sub("", str(text)).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------------------------------------- ledger I/O


@contextlib.contextmanager
def _flock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a")
    try:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


@contextlib.contextmanager
def locked(root: str):
    """Serialise changes to one repository's ledger as a whole: task creation, key allocation, worktree merge."""
    d = ledger_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    with _flock(d / ".lock"):
        _merge_worktree_ledger(root)
        yield


@contextlib.contextmanager
def task_locked(root: str, key: str):
    """Serialise read-modify-write of one task record (parallel tool calls fire hooks in parallel)."""
    if not KEY_SAFE.match(key or ""):
        raise ValueError(f"not a task key: {key!r}")
    with _flock(ledger_dir(root) / f"{key}.lock"):
        yield


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        with contextlib.suppress(Exception):
            os.unlink(tmp)
        raise


def load_task(root: str, key: str) -> dict | None:
    try:
        path = task_file(root, key)
        if path.is_symlink() or not path.is_file():
            return None
        data = json.loads(path.read_text())
    except Exception:
        return None
    return normalize(data) if isinstance(data, dict) and data.get("key") == key else None


def ledger_problems(root: str) -> list[str]:
    """Records that cannot be trusted: unreadable, not a task, or written by a newer schema. Gates and completion
    refuse while any is present (design component 1, recovery)."""
    d = ledger_dir(root)
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        if p.name == "repo.json" or not KEY_SAFE.match(p.stem):
            continue
        try:
            data = json.loads(p.read_text())
            ok = isinstance(data, dict) and data.get("key") == p.stem
        except Exception:
            ok, data = False, None
        if not ok:
            out.append(f"{p.name}: unreadable or not a task record")
        elif data.get("schema") not in KNOWN_SCHEMAS:
            out.append(f"{p.name}: schema {data.get('schema')!r} is not known to this Groundwork version")
    return out


def _derived_status(task: dict) -> str:
    """Status of a record written before schema 3."""
    state = task.get("state")
    if state == COMPLETE:
        return DONE
    if state == CANCELLED:
        return CANCELLED_STATUS
    if task.get("tier") == STANDARD:
        return EXECUTING
    return PLANNING  # a MATERIAL plan written before M2 has no recorded approval


def normalize(task: dict) -> dict:
    """Schema-5 defaults for a record of any known schema (in memory; written back on the next save). Schema 4 (M3)
    adds first_pass, prs and pr_readbacks. Schema 5 (rc.2) adds acceptance results to evidence.verifications and the
    schema an approval was recorded under; older fields are unchanged."""
    if task.get("schema") not in KNOWN_SCHEMAS:
        task["_unknown_schema"] = True
        return task
    if task.get("schema", 1) < SCHEMA:
        task["_migrated_from"] = task.get("schema", 1)
    task.setdefault("first_pass", [])
    task.setdefault("prs", [])
    task.setdefault("pr_readbacks", [])
    task.setdefault("status", _derived_status(task))
    task.setdefault("outcome", None)
    task.setdefault("approvals", [])
    task.setdefault("reviews", [])
    task.setdefault("agents", [])
    task.setdefault("routing", [])
    task.setdefault("failures", {})
    task.setdefault("note_ref", None)
    task.setdefault("last_stop_block", None)
    task.setdefault("checkpoints", {})
    task.setdefault("sessions", [task["session_id"]] if task.get("session_id") else [])
    task.setdefault("blockers", [])
    task.setdefault("evidence", {"verifications": [], "reviews": [], "operations": [], "last_op_ts": 0})
    if task.get("tier") == STANDARD and not task["approvals"] and task["status"] not in (DONE, CANCELLED_STATUS):
        task["approvals"].append({"source": "request", "ts": task.get("created_at", 0), "migrated": True})
    return task


def load_tasks(root: str) -> list[dict]:
    d = ledger_dir(root)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        if p.name == "repo.json":
            continue
        t = load_task(root, p.stem)
        if t:
            out.append(t)
    out.sort(key=lambda t: t.get("created_at", 0))
    return out


def open_tasks(root: str) -> list[dict]:
    return [t for t in load_tasks(root) if is_open(t)]


def save_task(root: str, task: dict) -> None:
    if task.get("_unknown_schema"):
        raise ValueError(f"{task.get('key')}: record written by an unknown schema; not overwritten")
    path = task_file(root, task["key"])
    migrated = task.pop("_migrated_from", None)
    if migrated is not None:
        # once per earlier schema: the record as that schema wrote it (restored on rollback to that build)
        bak = path.with_name(path.stem + (".schema2.bak" if migrated < 3 else f".schema{migrated}.bak"))
        if path.is_file() and not bak.exists():
            shutil.copyfile(path, bak)  # once: the record as the previous schema wrote it
    task["schema"] = SCHEMA
    task["state"] = {DONE: COMPLETE, CANCELLED_STATUS: CANCELLED}.get(task.get("status"), OPEN)
    task["updated_at"] = now()
    task["history"] = task.get("history", [])[-MAX_HISTORY:]
    task["agents"] = task.get("agents", [])[-MAX_AGENTS:]
    task["sessions"] = task.get("sessions", [])[-MAX_SESSIONS:]
    task["approvals"] = task.get("approvals", [])[-MAX_EVIDENCE:]
    task["reviews"] = task.get("reviews", [])[-MAX_EVIDENCE:]
    task["routing"] = task.get("routing", [])[-MAX_EVIDENCE:]
    repo_meta = ledger_dir(root) / "repo.json"
    if not repo_meta.exists():
        _write_json(repo_meta, {"root": main_root(root), "origin": origin_url(root)})
    _write_json(path, task)


def add_history(task: dict, event: str, detail: str = "") -> None:
    task.setdefault("history", []).append({"ts": now(), "event": event, "detail": clip(detail, 300)})


def update_task(root: str, key: str, fn):
    """Locked load -> fn(task) -> save. Returns fn's result (True when it returns None), or None when the task does
    not exist or its record cannot be trusted."""
    with task_locked(root, key):
        task = load_task(root, key)
        if task is None or task.get("_unknown_schema"):
            return None
        res = fn(task)
        save_task(root, task)
        return True if res is None else res


# ---------------------------------------------------------------------------------------------- intake

KEY_RE = re.compile(r"(?<![A-Za-z0-9_-])([A-Z][A-Z0-9]{1,9}-\d{1,7})(?![A-Za-z0-9_-])")
NOT_TICKET_PREFIXES = {"UTF", "SHA", "ISO", "RFC", "AES", "HTTP", "TLS", "SSL", "MD", "IPV", "RSA", "ECDSA",
                       "PEP", "CWE", "GPT", "ES", "ECMA", "SMS", "MP", "WCAG"}
QUESTION_RE = re.compile(
    r"^\s*(?:what|what's|whats|why|how|when|where|who|which|explain|describe|tell me|is|are|does|do|did|"
    r"should|compare|summari[sz]e|review|audit|investigate|analy[sz]e|research|find|show|list|look at|check|"
    r"can i|could i|should i|is it|are there)\b", re.IGNORECASE)
ACTION_RE = re.compile(
    r"(?<![a-z])(deploy|provision|create|build|implement|add|change|update|modify|migrate|upgrade|downgrade|"
    r"roll ?back|delete|remove|destroy|configure|refactor|fix|rotate|grant|revoke|scale|install|uninstall|"
    r"set ?up|enable|disable|patch|replace|rename|move|restore|decommission|write|automate|apply|release|"
    r"publish|terminate|drop|truncate|purge|wipe|expose|onboard)(?![a-z])", re.IGNORECASE)
# Open-ended change requests ("Make the calculator better.", "Tighten the IAM policy"): an imperative at the start of
# the prompt whose verb ACTION_RE does not list (S5, R8). Anchored, so prose that merely contains the word is not a task.
OPEN_CHANGE_RE = re.compile(
    r"^\W*(?:(?:please|can you|could you|would you|let'?s)\s+)?(make|improve|enhance|polish|optimi[sz]e|harden|rework|"
    r"rewrite|redesign|tweak|tidy|clean\s*up|speed\s*up|convert|switch|bump|increase|decrease|reduce|raise|lower|"
    r"tighten|loosen|lock\s*down|allow|block|get\s+rid\s+of|sort\s+out|use)(?![a-z])", re.IGNORECASE)

# Risk categories: phrase lists matched on word boundaries in the lower-cased prompt. Tests pin behaviour,
# not these lists (design: "likely to change").
RISK_SIGNALS = {
    "cloud": ("gcp", "gcloud", "google cloud", "aws", "azure", "gke", "eks", "aks", "ec2", "compute engine",
              "cloud run", "cloud sql", "lambda", "s3", "gcs", "oci", "oracle cloud"),
    "infrastructure": ("vm", "vms", "virtual machine", "instance", "instances", "cluster", "node pool", "terraform",
                       "ansible", "helm", "kubernetes", "k8s", "vpc", "subnet", "load balancer", "dns", "bucket",
                       "server", "servers", "infrastructure", "infra", "network"),
    "data": ("database", "databases", "db", "postgres", "postgresql", "mysql", "oracle", "goldengate",
             "replication", "migration", "schema", "backup", "restore", "datastore", "data pipeline"),
    "security": ("iam", "role", "roles", "permission", "permissions", "policy", "secret", "secrets", "credential",
                 "credentials", "password", "token", "service account", "kms", "certificate", "tls", "ssl",
                 "firewall", "public ip", "expose", "ssh key", "api key", "rbac"),
    "production": ("prod", "production", "live", "customer-facing"),
    "deployment": ("deploy", "deployment", "provision", "release", "rollout", "roll out", "upgrade", "migrate",
                   "install"),
    "destructive": ("delete", "destroy", "drop", "remove", "purge", "wipe", "truncate", "decommission",
                    "terminate", "rollback", "roll back"),
    "cost": ("vm", "vms", "gpu", "cluster", "instance", "license", "licence", "licensing", "billing", "goldengate"),
}
MATERIAL_CATEGORIES = {"cloud", "infrastructure", "data", "security", "production", "deployment"}

# What the plan should settle, per category (deterministic intake checklist; the model resolves each in the plan).
CHECKLIST = {
    "ticket": ("Ticket content and acceptance criteria (fetch it if a Jira integration is configured; otherwise ask the owner)",),
    "cloud": ("Target cloud project/account and environment (dev, staging or production)", "Region and zone",
              "Identity used to make the change (short-lived credentials or workload identity; no static keys)",
              "Quota, organisation-policy and budget constraints"),
    "infrastructure": ("Sizing: machine type, CPU/memory, disk type and size, OS image",
                       "Network placement: VPC/subnet, firewall rules, public or private address",
                       "Where the infrastructure code lives and where its state is stored"),
    "data": ("Source and target systems, versions and connectivity", "Data volume and replication/recovery objectives",
             "Backup and data rollback path"),
    "security": ("Least-privilege roles required and who grants them", "Where secrets are stored and how they are read",
                 "Exposure: what becomes reachable, and from where"),
    "production": ("Change window, approver and communication", "Rollback plan and the signal that triggers it",
                   "Monitoring and alerting for the changed component"),
    "deployment": ("Deployment method and rollback method", "How success is verified after deployment"),
    "destructive": ("Exactly what is removed and its blast radius", "Backup or restore path before removal"),
    "cost": ("Expected cost, budget owner and any software licence required",),
}
STOPWORDS = {"a", "an", "the", "in", "on", "for", "to", "of", "and", "with", "into", "at", "by", "from", "please",
             "can", "you", "could", "would", "we", "our", "my", "new"}


def _has(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


def find_keys(text: str) -> list[str]:
    keys = []
    for k in KEY_RE.findall(text or ""):
        if k.split("-")[0] not in NOT_TICKET_PREFIXES and k not in keys:
            keys.append(k)
    return keys


HOUSEKEEPING_RE = re.compile(r"\b(?:archiv\w*|sync\w*)\b", re.IGNORECASE)
OPENSPEC_WORD_RE = re.compile(r"\b(?:openspec|opsx|change|specs?)\b", re.IGNORECASE)


def housekeeping(text: str) -> bool:
    """Native OpenSpec housekeeping on a task's change (archive it, sync its specs), not new work."""
    return bool(HOUSEKEEPING_RE.search(text or "") and OPENSPEC_WORD_RE.search(text or ""))


CONTINUATION_RE = re.compile(
    r"^\W*(?:[A-Z][A-Z0-9]{1,9}-\d{1,7}\W*)?(?:continue|continuing|resume|resuming|finish|finishing|carry on|"
    r"keep going|proceed|pick up|wrap up|check (?:on|for|back|in|whether|if))\b", re.IGNORECASE)


def continuation(text: str, task: dict) -> bool:
    """A delayed reminder, duplicate event or continuation request for an existing task, not new work."""
    norm = " ".join(clip(text, MAX_MISSION).split()).lower()
    return bool(CONTINUATION_RE.match(text or "")) or norm == " ".join((task.get("mission") or "").split()).lower()


def work_key(text: str, key: str) -> bool:
    """True when `key` names the work: it starts the prompt (`COR-1 …`, `[COR-1] …`) or heads a clause (`COR-1:`,
    `COR-1 - …`). A key elsewhere ("after COR-1 is merged", "depends on COR-2") is a reference."""
    k = re.escape(key)
    return bool(re.match(r"^\W*" + k + r"(?![A-Za-z0-9_-])", text or "") or re.search(
        r"(?<![A-Za-z0-9_-])" + k + r"\s*(?:[:–—]|-(?=\s))", text or ""))


def classify(text: str) -> dict | None:
    """Deterministic intake classification. None: not engineering work (or not intake-eligible input)."""
    raw = (text or "").strip()
    if not raw or raw[0] in "/<!":  # slash command, system envelope (<task-notification>, <wake> …), shell escape
        return None
    head = raw[:4000]
    lower = head.lower()
    keys = find_keys(head)
    question = bool(QUESTION_RE.match(head))
    action = ACTION_RE.search(head)
    categories, signals = [], []
    for cat, phrases in RISK_SIGNALS.items():
        hits = [p for p in phrases if _has(lower, p)]
        if hits:
            categories.append(cat)
            signals.extend(h for h in hits if h not in signals)
    if question:
        return {"kind": "question", "keys": keys, "categories": categories}
    action = action or OPEN_CHANGE_RE.match(head)
    if not keys and not action:
        return None
    material = bool(set(categories) & MATERIAL_CATEGORIES)
    tier = MATERIAL if material else STANDARD
    if not material:
        level = "low"
    elif {"production", "security", "destructive"} & set(categories) or len(set(categories) & MATERIAL_CATEGORIES) >= 3:
        level = "high"
    else:
        level = "medium"
    checklist = []
    if keys:
        checklist.extend(CHECKLIST["ticket"])
    for cat in categories:
        if tier == MATERIAL or cat == "destructive":
            checklist.extend(i for i in CHECKLIST.get(cat, ()) if i not in checklist)
    if not action and keys:
        checklist.append("Scope is unknown from the prompt alone: establish what the ticket asks for before planning")
    return {"kind": "task", "keys": keys, "tier": tier, "categories": categories, "signals": signals[:20],
            "level": level, "checklist": checklist, "action": action.group(1).lower() if action else None}


def title_of(text: str, keys: list[str]) -> str:
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    if keys:
        first = re.sub(r"^\s*\[?" + re.escape(keys[0]) + r"\]?\s*[:\-–—]?\s*", "", first)
    return clip(first or (keys[0] if keys else "task"), 120)


def change_name(key: str, title: str) -> str:
    key_parts = key.lower().split("-")
    words = [w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in STOPWORDS and w not in key_parts][:5]
    return "-".join([key.lower()] + words)[:60].rstrip("-")


def next_gw_key(root: str) -> str:
    n = 0
    for t in load_tasks(root):
        m = re.match(r"^GW-(\d+)$", t.get("key", ""))
        if m:
            n = max(n, int(m.group(1)))
    return f"GW-{n + 1}"


def changes_root(root: str) -> Path:
    """Where the repository's OpenSpec changes live: <root>/openspec/changes, or the configured store's."""
    return openspec_location(root)[0] / "openspec" / "changes"


def openspec_cmd(root: str, *args: str) -> str:
    """An `openspec` command line for messages, with --store when the changes live in a store."""
    store = openspec_location(root)[1]
    return " ".join(["openspec", *args] + (["--store", store] if store else []))


def ensure_openspec_change(root: str, change: str, timeout: float = OPENSPEC_TIMEOUT) -> str:
    """Create the task's OpenSpec change with the OpenSpec CLI (never by hand). Returns a short status.
    In store mode the change is created in the store and the repository is never written (no `openspec init`)."""
    base, store, _prefix = openspec_location(root)
    target = base / "openspec" / "changes" / change
    if target.is_dir():
        return "exists"
    exe = shutil.which("openspec")
    if not exe:
        return "not created: the openspec CLI is not on PATH"
    if store and base == Path(root):
        return f"not created: OpenSpec store '{store}' is not registered (openspec store setup {store})"
    try:
        if not store and not (Path(root) / "openspec").is_dir():
            subprocess.run([exe, "init", "--tools", "none"], cwd=root, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        r = subprocess.run([exe, "new", "change", change] + (["--store", store] if store else []), cwd=root,
                           capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except Exception as exc:
        return f"not created: {clip(exc, 160)}"
    if target.is_dir():
        return "created"
    return "not created: " + clip((r.stderr or r.stdout or "openspec new change failed").strip(), 200)


def session_owner(root: str, session_id: str) -> dict | None:
    """The task a session owns: the one open task it is bound to, else the task it last closed.

    Only a task recorded with `session_bound` (rc.2 and later) is owned; a session bound to several open tasks
    before rc.2 owns none and keeps the rc.1 resolution in `bound_task` (newest bound task)."""
    if not session_id:
        return None
    mine = [t for t in load_tasks(root) if session_id in t.get("sessions", [])]
    opened = [t for t in mine if is_open(t)]
    if len(opened) > 1:
        return None
    owner = opened[0] if opened else max(mine, key=lambda t: float(
        t.get("completed_at") or t.get("updated_at") or t.get("created_at") or 0), default=None)
    return owner if owner and owner.get("session_bound") else None


def new_session_reason(root: str, owner: dict, text: str) -> str:
    """The UserPromptSubmit block reason for work that belongs in its own session."""
    request = clip(" ".join((text or "").split()), 300)
    state = "is bound to" if is_open(owner) else "finished"
    return (f"This session {state} {owner['key']} ({clip(owner.get('title'), 80)}): one engineering task per "
            f"session. Start a new session for this request: in a new terminal, cd {shlex.quote(root)} and run "
            f"claude {shlex.quote(request)} - or open a new Desktop session and paste the request. Questions, "
            f"corrections and continuations of {owner['key']} stay here. A separate session or worktree isolates "
            "files and task records only, never credentials or cloud resources.")


PENDING_MAX = 7 * 86400  # an unused classification is forgotten after this


def _pending_file(session_id: str) -> Path:
    return tasks_root() / "_pending" / f"{_digest(session_id)}.json"


def pending_intake(session_id: str) -> dict | None:
    """The MATERIAL request of this session that has changed nothing yet."""
    if not session_id:
        return None
    try:
        p = json.loads(_pending_file(session_id).read_text())
        return p if now() - float(p["ts"]) < PENDING_MAX else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_pending(root: str, session_id: str, text: str) -> None:
    path = _pending_file(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.iterdir():
        with contextlib.suppress(OSError):
            if now() - old.stat().st_mtime > PENDING_MAX:
                old.unlink()
    earlier = pending_intake(session_id)
    mission = clip((earlier["text"] + "\n" if earlier else "") + text, MAX_MISSION)
    tmp = path.with_name(f"{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps({"text": mission, "first": (earlier or {}).get("first") or clip(text, MAX_MISSION),
                               "root": os.path.abspath(root), "ts": now()}))
    os.replace(tmp, path)


def drop_pending(session_id: str) -> None:
    with contextlib.suppress(OSError):
        _pending_file(session_id).unlink()


def session_task(root: str, session_id: str) -> dict | None:
    """The open task this session itself is bound to, here or in another repository."""
    return next((t for t in open_tasks(root) if session_id in t.get("sessions", [])), None) if session_id else None


def register_pending(root: str, session_id: str) -> dict | None:
    """The session's first change: record its MATERIAL request as a task of the repository being changed. Returns the
    intake result, or None when there is nothing to record. The OpenSpec change is created within a hook's time."""
    p = pending_intake(session_id)
    if p is None:
        return None
    if session_task(root, session_id) or session_task_elsewhere(root, session_id):
        drop_pending(session_id)  # the session's work is recorded already
        return None
    cls = classify(p["first"])
    if not cls or cls.get("tier") != MATERIAL:
        cls = {"tier": MATERIAL, "level": "medium", "categories": ["operation"], "signals": [], "checklist": []}
    with locked(root):
        key = next_gw_key(root)
        with task_locked(root, key):
            res = _create(root, key, cls, p["text"], session_id, openspec_timeout=2.5)
    drop_pending(session_id)
    return res


def intake(cwd: str, text: str, session_id: str = "", defer: bool = False) -> dict | None:
    """Classify a prompt and record a task when it is engineering work. Never blocks anything. With `defer`, MATERIAL
    work without a ticket key is remembered for the session and recorded at its first change (register_pending).

    Returns {"action": "created"|"existing"|"pending", "tasks": [...], "root": root, "openspec": status} or None."""
    root = repo_root(cwd)
    if not root:
        return None
    cls = classify(text)
    if cls is None and (text or "").strip()[:1] in ("/", "<", "!"):
        return None
    existing = [t for t in (load_task(root, k) for k in find_keys(text or "")) if t]
    owner = session_owner(root, session_id)
    is_task = bool(cls) and cls["kind"] == "task"
    # Which key the work is for (follow-up tickets name the old ticket too, in any order): a new key that starts the
    # prompt or heads a clause; else an open key; else a closed key that starts the prompt or heads a clause (a fresh
    # task when the prompt asks for work); else any new key ("after COR-1 is merged, deploy COR-2"); else the first
    # key. A new key next to an open one ("depends on COR-122") is a reference.
    primary = None
    if is_task and cls["keys"]:
        known = {k: load_task(root, k) for k in cls["keys"]}
        new = [k for k in cls["keys"] if known[k] is None]
        opened = [k for k in cls["keys"] if known[k] and is_open(known[k])]
        closed = [k for k in cls["keys"] if known[k] and k not in opened]
        primary = next((k for k in new if work_key(text, k)), None) or next(iter(opened), None) or \
            next((k for k in closed if work_key(text, k)), None) or next(iter(new), None) or cls["keys"][0]
    if owner and primary and primary != owner["key"] and owner["key"] in cls["keys"]:
        # Work that names the session's own task: the other keys are references and create nothing.
        return {"action": "existing", "tasks": [owner] + [t for t in existing if t["key"] != owner["key"]],
                "root": root, "owner": owner}
    current = load_task(root, primary) if primary else None
    if current and not is_open(current):
        # Work already continuing a closed ticket under its own key is that open task.
        successor = next((t for t in open_tasks(root) if t.get("follows") == primary), None)
        if successor:
            primary, current = successor["key"], successor
            existing = [successor] + [t for t in existing if t["key"] != successor["key"]]
    if owner and is_task and current and current["key"] != owner["key"] and work_key(text, primary) \
            and cls.get("action") and not housekeeping(text):
        return {"action": "refused", "owner": owner, "root": root, "tasks": [],
                "reason": new_session_reason(root, owner, text)}
    if is_task and current and is_open(current) and current.get("tier") == STANDARD and cls["tier"] == MATERIAL \
            and cls.get("action"):
        return _escalate(root, current, cls, text)
    # A closed task is never reopened or replaced. New work on its ticket is a new task under a new key when the
    # prompt names the ticket as the work and asks for work that is neither native OpenSpec housekeeping ("archive
    # the COR-1 change") nor a reminder, duplicate or continuation of the closed task.
    reopen = bool(current) and not is_open(current) and bool(cls and cls.get("action")) and \
        work_key(text, primary) and not housekeeping(text) and not continuation(text, current)
    if not is_task or (current and not reopen):
        if existing:
            return {"action": "existing", "tasks": existing, "root": root, "owner": owner}
        return None
    if cls["tier"] == STANDARD and not cls["keys"]:
        return None  # untracked STANDARD work stays lightweight; a ticket key is what asks for tracking
    if not cls["keys"]:
        # A keyless prompt while a MATERIAL task is open is almost always more of that task (an answer, a revision):
        # the session's own task when it has one open; none when its task closed (new work then needs a new session).
        if owner:
            active = [owner] if is_open(owner) else []
        else:
            active = [t for t in open_tasks(root) if t.get("tier") == MATERIAL]
        if active:
            return {"action": "existing", "tasks": active, "root": root, "suppressed": True, "owner": owner}
        # Otherwise a keyless reminder, duplicate or continuation of a task this session closed is not new work.
        closed = [t for t in load_tasks(root) if not is_open(t) and session_id and session_id in t.get("sessions", [])
                  and continuation(text, t)]
        if closed:
            return {"action": "existing", "tasks": [closed[-1]], "root": root}
    if owner:
        return {"action": "refused", "owner": owner, "root": root, "tasks": [],
                "reason": new_session_reason(root, owner, text)}
    if defer and session_id and not cls["keys"]:
        save_pending(root, session_id, text)
        return {"action": "pending", "tasks": [], "root": root}
    with locked(root):
        follows = current if current and reopen else None
        key = next_gw_key(root) if follows or not primary else primary
        with task_locked(root, key):
            return _create(root, key, cls, text, session_id, follows)


def _create(root: str, key: str, cls: dict, text: str, session_id: str, follows: dict | None = None,
            openspec_timeout: float = OPENSPEC_TIMEOUT) -> dict:
    current = load_task(root, key)
    if current:  # created concurrently
        return {"action": "existing", "tasks": [current], "root": root}
    title = (follows or {}).get("title") or title_of(text, [key])  # a follow-up keeps the ticket's title
    task = {
        "schema": SCHEMA, "key": key, "title": title, "mission": clip(text, MAX_MISSION),
        "tier": cls["tier"], "risk": {"level": cls["level"], "categories": cls["categories"],
                                      "signals": cls["signals"]},
        "checklist": cls["checklist"], "repo_root": os.path.abspath(root), "session_id": session_id,
        "state": OPEN, "created_at": now(), "blockers": [],
        "evidence": {"verifications": [], "reviews": [], "operations": [], "last_op_ts": 0},
        "status": PLANNING, "repo": repo_identity(root), "sessions": [session_id] if session_id else [],
        "session_bound": bool(session_id), "compactions": [],
    }
    if follows:
        task["follows"] = follows["key"]
    normalize(task)
    if cls["tier"] == STANDARD:
        # D3: the user's explicit request authorizes a bounded small task (re-checked at every covered operation).
        task["approvals"] = [{"source": "request", "ts": now(), "session": session_id,
                              "worktree": os.path.abspath(root), "branch": current_branch(root),
                              "repo": task["repo"]}]
        task["status"] = APPROVED
    status = None
    if cls["tier"] == MATERIAL:
        task["change"] = _new_change_name(root, task.get("follows") or key, title)
        status = ensure_openspec_change(root, task["change"], openspec_timeout)
        task["openspec_intake"] = status
    head = (git(root, "rev-parse", "HEAD") or "").strip()
    task["base_commit"] = head or EMPTY_TREE
    add_history(task, "intake", f"{task['tier']} task recorded from a prompt" +
                (f" (new work on {follows['key']}, which stays {follows.get('status')})" if follows else ""))
    save_task(root, task)
    return {"action": "created", "tasks": [task], "root": root, "openspec": status}


def _new_change_name(root: str, key: str, title: str) -> str:
    changes = changes_root(root)

    def taken(candidate: str) -> bool:  # live, or archived by an earlier task (change_dir would resolve to it)
        return (changes / candidate).exists() or any((changes / "archive").glob(f"????-??-??-{candidate}"))
    name, n = openspec_location(root)[2] + change_name(key, title), 1  # store mode: "<repo key>-" prefix
    while taken(name if n == 1 else f"{name}-{n}"):
        n += 1  # never adopt a directory an earlier (closed) task or another change already owns
    return name if n == 1 else f"{name}-{n}"


def escalate(root: str, key: str, reason: str) -> None:
    """A STANDARD task attempting a MATERIAL operation becomes MATERIAL (D3 anti-bypass): its request authorization
    is void and it returns to PLANNING with an OpenSpec change."""
    t = load_task(root, key)
    if t and t.get("tier") == STANDARD and is_open(t):
        _escalate(root, t, {"level": "medium", "categories": ["operation"], "signals": [], "checklist": []}, reason)


def _escalate(root: str, task: dict, cls: dict, text: str) -> dict:
    """An open STANDARD task whose key returns with MATERIAL signals becomes MATERIAL and gets an OpenSpec change."""
    with locked(root), task_locked(root, task["key"]):
        t = load_task(root, task["key"])
        if not t or t.get("tier") != STANDARD or not is_open(t):
            return {"action": "existing", "tasks": [t] if t else [], "root": root}
        _void_approvals(t, "escalated to MATERIAL: a plan approval is required")
        t["status"] = PLANNING
        t.update({"tier": MATERIAL,
                  "risk": {"level": cls["level"], "categories": cls["categories"], "signals": cls["signals"]},
                  "checklist": [i for i in t.get("checklist", []) if i not in cls["checklist"]] + cls["checklist"]})
        t["mission"] = clip(t.get("mission", "") + "\n" + text, MAX_MISSION)
        t["change"] = _new_change_name(root, t["key"], t.get("title", ""))
        status = ensure_openspec_change(root, t["change"])
        t["openspec_intake"] = status
        add_history(t, "escalated", "STANDARD -> MATERIAL: the prompt named infrastructure, data, security, production or deployment work")
        save_task(root, t)
    return {"action": "created", "tasks": [t], "root": root, "openspec": status, "escalated": True}


# ---------------------------------------------------------------------------------------------- plan (native OpenSpec)

# The one Groundwork convention in the plan: a "## Verification" section (in proposal.md, design.md or tasks.md)
# listing the exact commands that prove the change works. Evidence is matched against them.
# Only an un-numbered `## Verification` heading declares commands, and only lines that start with one backticked
# command (optionally bulleted, optionally followed by ": …", "(…)" or " — …"): a native tasks.md group such as
# `## 2. Verification` with prose like "- [x] 2.1 Check `config.yaml`" is not a list of commands (found by review).
VERIFY_HEADING = re.compile(r"^#{2,3}[ \t]+(?:verification|verification commands|verify|how to verify)[ \t]*#*[ \t]*$",
                            re.MULTILINE | re.IGNORECASE)
ANY_HEADING = re.compile(r"^#{1,3}[ \t]", re.MULTILINE)
COMMAND_LINE = re.compile(r"^[ \t]*(?:[-*+][ \t]+(?:\[[ xX]\][ \t]+)?|\d+[.)][ \t]+)?`([^`\n]+)`(?:[ \t]*$|[ \t]*[:(][^\n]*$|"
                          r"[ \t]+[\u2014\u2013-][ \t][^\n]*$)", re.MULTILINE)
# `<name>` / `{zone}` placeholders: a command containing one can never be run as written, so evidence could never
# match it (found in the live acceptance run).
PLACEHOLDER = re.compile(r"<[A-Za-z_][^<>\s]*>|\{[A-Za-z_][^{}\s]*\}")
SHELL_OPERATOR_CHARS = "();<>|&"


# `## Outcome`: what must be observed before DONE (design decision 5): `pr: merged`, `pr: <owner>/<repo>` (a required
# PR in another repository), `check: <command>` (a deployment or runtime verification, run after the merge).
OUTCOME_HEADING = re.compile(r"^#{2,3}[ \t]+outcomes?[ \t]*#*[ \t]*$", re.MULTILINE | re.IGNORECASE)
OUTCOME_LINE = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?`?(pr|check):[ \t]*`?([^`\n]+?)`?[ \t]*$", re.MULTILINE | re.IGNORECASE)
REPO_SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def outcome_entries(text: str) -> list[tuple[str, str]]:
    found = []
    for m in OUTCOME_HEADING.finditer(text):
        nxt = ANY_HEADING.search(text, m.end())
        found += [(k.lower(), " ".join(v.split())) for k, v in
                  OUTCOME_LINE.findall(text[m.end():nxt.start() if nxt else len(text)])]
    return found


def verification_entries(text: str) -> list[str]:
    """The commands listed under `## Verification` headings in one artifact."""
    return [cmd for cmd, _repo in verification_items(text)]


# `- `cmd` (repo: owner/name)`: the repository whose pull request the command checks. Untagged: the home repository.
REPO_TAG = re.compile(r"\(repo:[ \t]*([^)\s]+)[ \t]*\)", re.IGNORECASE)


# `- `cmd` (paths: a/, b.py) (local)`: the files the command checks, and that it reads only repository files. Read from
# the plan the owner approves, never from a later edit (check_scopes).
PATHS_TAG = re.compile(r"\(paths:[ \t]*([^)]*)\)", re.IGNORECASE)
LOCAL_TAG = re.compile(r"\(local\)", re.IGNORECASE)


def verification_scopes(text: str) -> dict[str, dict]:
    """{command: {"paths": [...], "local": bool}} for the `## Verification` lines that declare either."""
    found: dict[str, dict] = {}
    for m in VERIFY_HEADING.finditer(text):
        nxt = ANY_HEADING.search(text, m.end())
        for line in COMMAND_LINE.finditer(text[m.end():nxt.start() if nxt else len(text)]):
            rest = line.group(0)[line.end(1) - line.start(0):]
            paths = PATHS_TAG.search(rest)
            scope = {"paths": [p.strip().strip("`") for p in (paths.group(1) if paths else "").split(",") if p.strip()],
                     "local": bool(LOCAL_TAG.search(rest))}
            if scope["paths"] or scope["local"]:
                found.setdefault(" ".join(line.group(1).split()), scope)
    return found


def verification_items(text: str) -> list[tuple[str, str]]:
    """(command, repository tag or "") for each command under `## Verification` headings in one artifact."""
    found = []
    for m in VERIFY_HEADING.finditer(text):
        nxt = ANY_HEADING.search(text, m.end())
        for line in COMMAND_LINE.finditer(text[m.end():nxt.start() if nxt else len(text)]):
            tag = REPO_TAG.search(line.group(0)[line.end(1) - line.start(0):])
            found.append((line.group(1), tag.group(1).lower() if tag else ""))
    return found


# `## Acceptance`: what proves the task's workflow works in the real environment (rc.2). Items are not checkboxes:
#   - A<n> <what is proven>
#     - stage: pre | post        pre gates its repository's pull request; post (default) gates DONE
#     - by: owner                only the owner can do it; post only, so all of them fit in one session
#     - repo: owner/name         default: the home repository; must be the home repository or a declared `pr:` repository
#     - env / resource: text     where it was proven (kept with each result)
#     - each: name = v1, v2      expands `<name>` in run: into one literal item per value
#     - run: `command`           one simple command, recorded only through `groundwork task check KEY -- command`
#     - expect: /regex/ | text | exit 0   required for run:; matched against the command's stdout
#     - observe: what to see     recorded with `groundwork task check KEY --observe A<n> --evidence "<source + seen>"`
#     - paths: a, b              files whose merged change invalidates a result (default: the files the task changed)
#     - after: 2026-12-10T02:00Z pending until then
#   - none: <reason>             the task has no runtime behaviour
ACCEPT_HEADING = re.compile(r"^#{2,3}[ \t]+acceptance(?:[ \t]+tests?)?[ \t]*#*[ \t]*$", re.MULTILINE | re.IGNORECASE)
ACCEPT_ITEM = re.compile(r"^[-*+][ \t]+(A\d{1,4})(?![\w\[])[ \t]*[:.·—–-]?[ \t]*(.*?)[ \t]*$")
ACCEPT_NONE = re.compile(r"^[-*+][ \t]+none:[ \t]*(.*?)[ \t]*$", re.IGNORECASE)
ACCEPT_FIELD = re.compile(r"^[ \t]+[-*+][ \t]+([A-Za-z]+):[ \t]*(.*?)[ \t]*$")
ACCEPT_FIELDS = ("req", "stage", "by", "repo", "env", "resource", "needs", "each", "run", "expect", "observe", "paths",
                 "after")
NEEDS_ID = re.compile(r"^A\d{1,4}$")
ACCEPT_COMMENT = re.compile(r"[ \t]{2,}#.*$")
EACH_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*(.+)$")


def acceptance_entries(text: str) -> tuple[list[dict], list[str], list[str]]:
    """(raw items, `none:` reasons, unreadable lines) under `## Acceptance` headings in one artifact. A raw item is
    {id, title, fields, text}; `text` (the item's own lines, whitespace-normalised) is what its digest covers."""
    items, nones, bad = [], [], []
    for m in ACCEPT_HEADING.finditer(text):
        nxt = ANY_HEADING.search(text, m.end())
        current = None
        for line in text[m.end():nxt.start() if nxt else len(text)].splitlines():
            if not line.strip():
                continue
            item, none, field = ACCEPT_ITEM.match(line), ACCEPT_NONE.match(line), ACCEPT_FIELD.match(line)
            if item:
                current = {"id": item.group(1), "title": item.group(2), "fields": {}, "lines": [line.strip()]}
                items.append(current)
            elif none:
                nones.append(none.group(1))
                current = None
            elif field and current is not None:
                name = field.group(1).lower()
                value = field.group(2) if name == "run" else ACCEPT_COMMENT.sub("", field.group(2)).strip()
                if name not in ACCEPT_FIELDS or name in current["fields"]:
                    bad.append(f"{current['id']}: `{name}:` is {'repeated' if name in current['fields'] else 'not a known field'}")
                else:
                    current["fields"][name] = value
                current["lines"].append(" ".join(line.split()))
            elif not line[:1].isspace() and current is None:
                continue  # prose between items
            else:
                bad.append(f"line `{clip(line.strip(), 80)}` is not an item, a field or `- none: <reason>`")
    for it in items:
        it["text"] = "\n".join(it.pop("lines"))
    return items, nones, bad


def _expect_problem(expect: str) -> str | None:
    if not expect:
        return "has no `expect:` (the stdout pattern, or `exit 0` when exit status 0 is the criterion)"
    if expect.startswith("/") and expect.endswith("/") and len(expect) > 2:
        try:
            re.compile(expect[1:-1])
        except re.error as exc:
            return f"`expect: {expect}` is not a valid regular expression ({exc})"
    return None


def expect_matches(expect: str, line: str) -> bool:
    if expect.startswith("/") and expect.endswith("/") and len(expect) > 2:
        return re.search(expect[1:-1], line) is not None
    return expect in line


def _parse_after(value: str) -> float | None:
    v = value.strip().replace("Z", "+00:00")
    for fmt in ("%Y-%m-%dT%H:%M%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(v, fmt)
            return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            continue
    return None


def acceptance_items(raw: list[dict], name: str, home: str, repos: list[str]) -> tuple[list[dict], list[str]]:
    """Validated acceptance items, `each:` expanded into literal items (id `A5[value]`). Returns (items, problems)."""
    items, problems, seen = [], [], set()
    for r in raw:
        f, base = r["fields"], r["id"]
        where = f"acceptance {base} ({name})"
        if base in seen:
            problems.append(f"{where}: the id is used twice")
            continue
        seen.add(base)
        if bool(f.get("run")) == bool(f.get("observe")):
            problems.append(f"{where} needs exactly one of `run:` or `observe:`")
            continue
        if not f.get("req"):
            problems.append(f"{where} has no `req:` (the requirement it proves, such as R2 or AC04)")
            continue
        stage = (f.get("stage") or "post").lower()
        if stage not in ("pre", "post"):
            problems.append(f"{where}: `stage: {f['stage']}` is not pre or post")
            continue
        by = (f.get("by") or "").lower()
        if by not in ("", "owner"):
            problems.append(f"{where}: `by: {f['by']}` is not `owner`; leave it out when Claude can do it")
            continue
        if by and stage == "pre":
            problems.append(f"{where}: an item `by: owner` cannot be `stage: pre`; the owner does all of them in one "
                            "session after the merge")
            continue
        repo = (f.get("repo") or home).lower()
        if f.get("repo") and repo != home and repo not in repos:
            problems.append(f"{where}: `repo: {f['repo']}` is not the home repository or declared in ## Outcome as "
                            f"`pr: {f['repo']}`")
            continue
        after = None
        if f.get("after"):
            after = _parse_after(f["after"])
            if after is None:
                problems.append(f"{where}: `after: {f['after']}` is not a UTC time such as 2026-12-10T02:00Z")
                continue
        common = {"base": base, "title": r["title"], "stage": stage, "by": by, "repo": repo, "env": f.get("env", ""),
                  "resource": f.get("resource", ""), "after": after, "source": name, "req": f["req"],
                  "needs": [n.strip() for n in (f.get("needs") or "").split(",") if n.strip()],
                  "paths": [p.strip() for p in (f.get("paths") or "").split(",") if p.strip()]}
        if f.get("observe"):
            if f.get("each"):
                problems.append(f"{where}: `each:` applies to `run:` items only")
                continue
            items.append({**common, "id": base, "kind": "observe", "observe": f["observe"], "cmd": "", "expect": "",
                          "digest": _digest(r["text"])})
            continue
        cmd = " ".join(f["run"].strip().strip("`").split())
        why = _expect_problem(f.get("expect", ""))
        if why:
            problems.append(f"{where} {why}")
            continue
        values = [("", cmd)]
        if f.get("each"):
            m = EACH_RE.match(f["each"])
            vals = [v.strip() for v in (m.group(2).split(",") if m else []) if v.strip()]
            if not m or not vals:
                problems.append(f"{where}: `each: {f['each']}` is not `name = value, value`")
                continue
            if f"<{m.group(1)}>" not in cmd:
                problems.append(f"{where}: `each:` names <{m.group(1)}>, which the run: command does not contain")
                continue
            values = [(v, cmd.replace(f"<{m.group(1)}>", v)) for v in vals]
        for value, expanded in values:
            if PLACEHOLDER.search(expanded):
                problems.append(f"{where}: `{expanded}` contains a placeholder that no `each:` expands")
            elif not _simple_command(expanded):
                problems.append(f"{where}: `{expanded}` must be one simple command (no &&, ||, ;, |, redirection or "
                                "command substitution)")
            elif any(i.get("cmd") == expanded for i in items):
                problems.append(f"{where}: `{expanded}` is a duplicate of another acceptance command")
            else:
                items.append({**common, "id": f"{base}[{value}]" if value else base, "kind": "run", "cmd": expanded,
                              "expect": f["expect"], "observe": "", "value": value,
                              "digest": _digest(r["text"] + "\0" + value)})
    return items, problems + _needs_problems(items, name)


def _needs_problems(items: list[dict], name: str) -> list[str]:
    """`needs:` names other declared items (base ids), never the item itself, and never forms a cycle."""
    deps = {}
    for it in items:
        deps.setdefault(it["base"], set()).update(it.get("needs", []))
    problems = []
    for base, needs in deps.items():
        for n in sorted(needs):
            if not NEEDS_ID.match(n) or n not in deps:
                problems.append(f"acceptance {base} ({name}): `needs: {n}` is not an acceptance item of this plan")
            elif n == base:
                problems.append(f"acceptance {base} ({name}): `needs:` names the item itself")
    seen, done = set(), set()

    def cyclic(b: str) -> bool:
        if b in done:
            return False
        if b in seen:
            return True
        seen.add(b)
        hit = any(cyclic(n) for n in deps.get(b, ()) if n in deps and n != b)
        done.add(b)
        return hit
    for base in deps:
        seen.clear()
        if base not in done and cyclic(base):
            problems.append(f"acceptance ({name}): `needs:` forms a cycle through {base}")
            break
    return problems


def _simple_command(cmd: str) -> bool:
    """One simple command: no unquoted shell operator (&& || ; | & < > parentheses), no command substitution, no
    comment, balanced quotes. Quoted text such as --format='value(status)' is fine."""
    if "\n" in cmd or "$(" in cmd or "`" in cmd:
        return False
    try:
        lx = shlex.shlex(cmd, posix=True, punctuation_chars=SHELL_OPERATOR_CHARS)
        lx.whitespace_split = True
        lx.commenters = ""
        tokens = list(lx)
    except ValueError:
        return False
    return bool(tokens) and not any(set(t) <= set(SHELL_OPERATOR_CHARS) for t in tokens) and \
        not any(t.startswith("#") for t in tokens)


def _plan_roots(root: str, task: dict) -> list[str]:
    """Where the task's plan is read: its approved worktree, then the worktree it was recorded in, then the caller's.
    A subagent's worktree never supplies a different copy of the approved plan (design decision 2)."""
    out = []
    for r in ((current_approval(task) or {}).get("worktree"), task.get("repo_root"), root):
        if r and os.path.isdir(r) and r not in out:
            out.append(r)
    return out or [root]


def change_dir(root: str, task: dict) -> Path:
    """The task's OpenSpec change directory; after a native `openspec archive` it is the archived copy."""
    name = task.get("change", "")
    if not name:
        return changes_root(root) / name
    for base in _plan_roots(root, task):
        changes = changes_root(base)
        if (changes / name).is_dir():
            return changes / name
        archived = sorted((changes / "archive").glob(f"????-??-??-{name}"))
        if archived:
            return archived[-1]
    return changes_root(root) / name


def is_archived(root: str, task: dict) -> bool:
    return bool(task.get("change")) and change_dir(root, task).parent.name == "archive"


def plan_rel(root: str, task: dict) -> str:
    d = change_dir(root, task)
    try:
        return d.relative_to(root).as_posix()
    except ValueError:  # store mode: the change lives outside the repository
        return d.as_posix()


def _md(path: Path) -> str:
    return path.read_text(errors="replace") if path.is_file() and not path.is_symlink() else ""


def read_plan(root: str, task: dict, inherit: bool = True) -> dict:
    """What tracking needs from the native OpenSpec change: task progress, the declared verification commands (with
    their repository), the declared outcomes and the acceptance items, read fresh every time, so the plan can be
    revised whenever the user wants. A record with no written plan of its own reads the home plan of the same task
    key when that plan declares this repository as `pr: <owner>/<repo>` and its approval is current (`inherited`)."""
    plan = _read_own_plan(root, task)
    if inherit and not _plan_written(plan):
        home = home_plan(root, task)
        if home is not None:
            return home
    return plan


def _plan_written(plan: dict) -> bool:
    out = plan.get("outcomes") or {}
    return plan["exists"] and bool(plan["tasks_total"] or plan["verify"] or plan["problems"] or plan["acceptance"]
                                   or plan["acceptance_declared"] or out.get("pr_merged") or out.get("pr_repos")
                                   or out.get("checks"))


def home_plan(root: str, task: dict) -> dict | None:
    """The plan of the same task key in another repository that declares this checkout's origin repository as a
    required PR and has a current approval there; None otherwise. A matching key alone is never enough."""
    slug, key = origin_slug(root).lower(), task.get("key", "")
    if not slug or not key:
        return None
    here = repo_key(root)
    for other in _all_roots():
        if not os.path.isdir(other) or repo_key(other) == here:
            continue
        t = load_task(other, key)
        if not t or not is_open(t) or t.get("tier") != MATERIAL or not t.get("change"):
            continue
        p = _read_own_plan(other, t)
        if slug in p["outcomes"]["pr_repos"] and approval_problem(other, t, inherit=False) is None \
                and repo_problem(t, root) is None:
            p["inherited"] = {"root": os.path.abspath(other), "key": key,
                              "approval": dict(current_approval(t) or {})}
            return p
    return None


def _read_own_plan(root: str, task: dict) -> dict:
    d = change_dir(root, task)
    tasks_text = _md(d / "tasks.md")
    texts = {name: tasks_text if name == "tasks.md" else _md(d / name) for name in ("proposal.md", "design.md",
                                                                                     "tasks.md")}
    home = origin_slug(task.get("repo_root") or root).lower()
    verify, problems, sources, tags = [], [], {}, {}
    outcomes = {"pr_merged": False, "pr_repos": [], "checks": []}
    for name, text in texts.items():
        for kind, value in outcome_entries(text):
            if kind == "pr" and REPO_SLUG.match(value) and value.lower() not in outcomes["pr_repos"]:
                outcomes["pr_repos"].append(value.lower())
    for name, text in texts.items():
        for cmd, tag in verification_items(text):
            cmd = " ".join(cmd.split())
            if PLACEHOLDER.search(cmd):
                problems.append(f"verification `{cmd}` ({name}) contains a placeholder; write the exact command "
                                "that will be run (a per-item runtime check belongs under `## Acceptance`, with "
                                "`each:` expanding the placeholder)")
            elif not _simple_command(cmd):
                problems.append(f"verification `{cmd}` ({name}) must be one simple command (no &&, ||, ;, |, "
                                "redirection or command substitution); list each command on its own line")
            elif tag and tag != home and tag not in outcomes["pr_repos"]:
                problems.append(f"verification `{cmd}` ({name}) is tagged `repo: {tag}`, which is neither the home "
                                f"repository nor declared in ## Outcome as `pr: {tag}`")
            elif len(cmd) >= 3 and cmd not in verify:
                verify.append(cmd)
                sources[cmd] = name
                tags[cmd] = "" if tag == home else tag
    accept, nones, declared = [], [], False
    for name, text in texts.items():
        raw, none, bad = acceptance_entries(text)
        declared = declared or bool(raw or none)
        problems += [f"acceptance ({name}): {b}" for b in bad]
        nones += none
        items, why = acceptance_items(raw, name, home, outcomes["pr_repos"])
        problems += why
        for it in items:
            if any(i["base"] == it["base"] for i in accept if i["source"] != it["source"]):
                problems.append(f"acceptance {it['base']} is declared in more than one artifact")
            elif it["cmd"] and any(i.get("cmd") == it["cmd"] for i in accept):
                problems.append(f"acceptance {it['id']}: `{it['cmd']}` is a duplicate of another acceptance command")
            else:
                accept.append(it)
    if any(not n for n in nones):
        problems.append("acceptance: `- none:` needs a reason (what makes the task have no runtime behaviour)")
    if nones and accept:
        problems.append("acceptance: `- none: <reason>` cannot be combined with acceptance items")
    for name, text in texts.items():
        for kind, value in outcome_entries(text):
            if kind == "pr" and value.lower() == "merged":
                outcomes["pr_merged"] = True
            elif kind == "pr" and REPO_SLUG.match(value):
                if value.lower() not in outcomes["pr_repos"]:
                    outcomes["pr_repos"].append(value.lower())
            elif kind == "check" and _simple_command(value) and not PLACEHOLDER.search(value):
                if value not in outcomes["checks"]:
                    outcomes["checks"].append(value)
            else:
                problems.append(f"outcome `{kind}: {value}` ({name}) is not `pr: merged`, `pr: <owner>/<repo>` or "
                                "`check: <one simple command>`")
    for it in accept:
        if it["cmd"] and (it["cmd"] in verify or it["cmd"] in outcomes["checks"]):
            problems.append(f"acceptance {it['id']}: `{it['cmd']}` is also declared under ## Verification or as an "
                            "outcome check; declare each command once")
    return {"exists": bool(task.get("change")) and d.is_dir(), "verify": verify, "problems": problems,
            "sources": sources, "tasks_total": len(CHECKBOX_ANY.findall(tasks_text)),
            "tasks_done": len(CHECKBOX_DONE.findall(tasks_text)), "outcomes": outcomes, "home": home,
            "verify_repo": tags, "acceptance": accept, "acceptance_declared": declared,
            "acceptance_none": next((n for n in nones if n), None)}


def scope_repo(root: str) -> str:
    """The repository a checkout acts for: its origin's owner/name, lower case ("" when it has no origin)."""
    return origin_slug(root).lower()


def scoped_verify(plan: dict, repo: str) -> list[str]:
    """The plan's verifications that check `repo`'s pull request. Untagged commands check the home repository; a plan
    with no tags and no inherited home applies every command to the checkout it is read from (single-repo plans)."""
    tags = plan.get("verify_repo") or {}
    if not any(tags.values()) and not plan.get("inherited"):
        return list(plan.get("verify", []))
    home = plan.get("home", "")
    return [c for c in plan.get("verify", []) if (tags.get(c) or home) == repo]


def declared_commands(plan: dict, repo: str | None = None) -> list[str]:
    """Every command the plan declares: verifications (those of `repo` when given), then outcome checks."""
    verify = plan["verify"] if repo is None else scoped_verify(plan, repo)
    return verify + [c for c in (plan.get("outcomes") or {}).get("checks", []) if c not in verify]


def acceptance_commands(plan: dict, repo: str | None = None) -> list[str]:
    """The literal `run:` commands of the plan's acceptance items (those of `repo` when given)."""
    return [i["cmd"] for i in plan.get("acceptance", []) if i["cmd"] and (repo is None or i["repo"] == repo)]


def phase(root: str, task: dict, plan: dict | None = None) -> str:
    """planning -> implementing -> verifying (or archived) -> complete, read from the native OpenSpec artifacts."""
    if not is_open(task):
        return task.get("state", "")
    if task.get("tier") != MATERIAL:
        return "in progress"
    plan = plan or read_plan(root, task)
    if not plan["exists"] or plan["tasks_total"] == 0:
        return "planning"  # as in native OpenSpec, implementation starts from tasks.md
    if plan["tasks_done"] < plan["tasks_total"]:
        return "implementing"
    return "archived" if is_archived(root, task) else "verifying"


# ---------------------------------------------------------------------------------------------- evidence

# Generated caches that running the verification itself creates; never part of the fingerprint.
GENERATED_CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
_LISTINGS: dict[str, dict[str, str]] = {}  # fingerprint -> {path: "mode object"}, for fingerprints computed in this run
FINGERPRINT_TIMEOUT = 8  # per git call; keeps a slow tree from stalling a hook in most cases
LARGE_UNTRACKED = 5_000_000  # untracked files above this are fingerprinted by size and mtime, not hashed


def _generated(rel: str) -> bool:
    return any(part in GENERATED_CACHE_DIRS for part in rel.split("/")[:-1])


def _git_in(root: str, env: dict, *args) -> str | None:
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, errors="replace",
                           timeout=FINGERPRINT_TIMEOUT, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", **env})
    except Exception:
        return None
    return r.stdout if r.returncode == 0 else None


def fingerprint(root: str, task: dict) -> str:
    """Content hash (a git tree id) of every tracked and untracked, non-ignored file, except openspec/ and generated
    caches. Revising the plan, syncing specs, archiving, staging or committing never change it; changing a file does,
    whichever tool made the change (staging made evidence stale in the first build; found by independent review).
    Built in a temporary index and object directory, so the repository itself is never written."""
    def path(name: str) -> str | None:
        rel = (git(root, "rev-parse", "--git-path", name) or "").strip()
        return os.path.join(root, rel) if rel else None
    index, objects = path("index"), path("objects")
    if not objects:
        return "unavailable-" + os.urandom(8).hex()  # never a constant: an unreadable tree must not match old evidence
    with tempfile.TemporaryDirectory(prefix="gw-fp-") as tmp:
        tmp_index = os.path.join(tmp, "index")
        if index and os.path.isfile(index):
            shutil.copyfile(index, tmp_index)  # keeps git's stat cache, so only changed files are hashed
        os.mkdir(os.path.join(tmp, "objects"))
        env = {"GIT_INDEX_FILE": tmp_index, "GIT_OBJECT_DIRECTORY": os.path.join(tmp, "objects"),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.path.abspath(objects)}
        caches = [f":(exclude,glob)**/{d}/**" for d in sorted(GENERATED_CACHE_DIRS)]
        # Large untracked files (provider binaries, downloads) are fingerprinted by size and mtime instead of
        # hashed, so the cost stays bounded (found by independent review: 150 MB untracked took ~9 s).
        big = []
        for rel in (git(root, "ls-files", "-z", "--others", "--exclude-standard") or "").split("\0"):
            if rel and not rel.startswith("openspec/") and not _generated(rel):
                try:
                    st = os.lstat(os.path.join(root, rel))
                except OSError:
                    continue
                if st.st_size > LARGE_UNTRACKED:
                    big.append(f"{rel}\0{st.st_size}\0{st.st_mtime_ns}")
        skip = [":(exclude,literal)" + b.split("\0", 1)[0] for b in big]
        tree = None
        if _git_in(root, env, "add", "-A", "--", ".", ":(exclude)openspec", *caches, *skip) is not None and \
                _git_in(root, env, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", "openspec",
                        *[f":(glob)**/{d}/**" for d in sorted(GENERATED_CACHE_DIRS)]) is not None:
            tree = (_git_in(root, env, "write-tree") or "").strip()
            listing = _git_in(root, env, "ls-files", "-s", "-z")
    if not tree:
        return "unavailable-" + os.urandom(8).hex()
    fp = hashlib.sha256("\0".join([tree, *sorted(big)]).encode()).hexdigest()[:16] if big else tree[:16]
    _keep_listing(fp, listing, big)
    return fp


def _keep_listing(fp: str, listing: str | None, big: list[str] = ()) -> None:
    if listing is None:
        return
    files = {}
    for line in listing.split("\0"):
        meta, tab, path = line.partition("\t")
        if tab:
            files[path] = meta
    files.update(b.split("\0", 1) for b in big)
    _LISTINGS[fp] = files


def check_scopes(task: dict, plan: dict) -> dict[str, dict]:
    """What each declared verification covers, from the approval that is current (the home plan's when inherited)."""
    a = (plan.get("inherited") or {}).get("approval") or current_approval(task) or {}
    scopes = a.get("scopes")
    return scopes if isinstance(scopes, dict) else {}


def scoped_prints(fp: str, scopes: dict[str, dict]) -> dict[str, str]:
    """For each check with usable paths, a hash of the files it covers and of every file no check covers, at `fp`.
    A check is left out, so it covers the whole repository, when its paths match no file or the files are unknown."""
    files = _LISTINGS.get(fp)
    if files is None:
        return {}
    covered = {cmd: {p for p in files if _touches(s["paths"], [p])} for cmd, s in scopes.items() if s.get("paths")}
    covered = {cmd: paths for cmd, paths in covered.items() if paths}
    shared = set(files).difference(*covered.values()) if covered else set()
    declared = json.dumps(sorted((cmd, sorted(scopes[cmd]["paths"])) for cmd in covered))
    return {cmd: hashlib.sha256("\0".join([declared] + [f"{p} {files[p]}" for p in sorted(paths | shared)]).encode(
            "utf-8", "surrogateescape")).hexdigest()[:16] for cmd, paths in covered.items()}


def commit_fingerprint(root: str, rev: str = "HEAD") -> str | None:
    """The fingerprint of a commit's content, computed the same way as fingerprint() (openspec/ and generated caches
    excluded). For a clean working tree it equals fingerprint(), so a review of the working tree matches the commit
    that records it; CI computes it for a pull request head. None when the commit cannot be read.
    Built in a temporary index and object directory, so the repository itself is never written."""
    sha = (git(root, "rev-parse", "--verify", "-q", f"{rev}^{{commit}}") or "").strip()
    objects = (git(root, "rev-parse", "--git-path", "objects") or "").strip()
    if not sha or not objects:
        return None
    with tempfile.TemporaryDirectory(prefix="gw-fp-") as tmp:
        os.mkdir(os.path.join(tmp, "objects"))
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index"), "GIT_OBJECT_DIRECTORY": os.path.join(tmp, "objects"),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.path.abspath(os.path.join(root, objects))}
        if _git_in(root, env, "read-tree", sha) is None or _git_in(
                root, env, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", "openspec",
                *[f":(glob)**/{d}/**" for d in sorted(GENERATED_CACHE_DIRS)]) is None:
            return None
        tree = (_git_in(root, env, "write-tree") or "").strip()
        listing = _git_in(root, env, "ls-files", "-s", "-z")
    if tree:
        _keep_listing(tree[:16], listing)
    return tree[:16] or None


def record_verification(root: str, key: str, cmd: str, ok: bool | None, detail: str = "", source: str = "hook",
                        exit_code: int | None = None) -> int:
    """Record a declared verification run at the current fingerprint. Returns the consecutive failure count of this
    check: a failing run at a new fingerprint is one more failed fix attempt; a pass resets it (decision 16).
    ok None: the run's own result is unknown (inside a compound command without the runner); it is recorded in
    `evidence.unattributed`, never decides the check and is never a first-pass failure. The first failing attributed run after
    approval at each fingerprint is kept in the append-only, uncapped `first_pass` list."""
    fp = fingerprint(root, {})

    def apply(t):
        ev = t.setdefault("evidence", {})
        entry = {"cmd": cmd, "ok": None if ok is None else bool(ok), "ts": now(), "fp": fp,
                 "detail": clip(detail, 200), "source": source, "attributed": ok is not None}
        if exit_code is not None:
            entry["exit"] = exit_code
        scoped = scoped_prints(fp, check_scopes(t, read_plan(root, t) if t.get("change") else {})).get(cmd)
        if scoped:
            entry["scope_fp"] = scoped
        if ok is None:
            ev["unattributed"] = (ev.get("unattributed", []) + [entry])[-MAX_EVIDENCE:]
            add_history(t, "verification", f"unknown (compound command): {cmd}")
            return 0
        ev["verifications"] = cap_runs(ev.get("verifications", []) + [entry])
        fails = t.setdefault("failures", {})
        f = fails.get(cmd, {"count": 0, "fp": ""})
        if ok:
            fails.pop(cmd, None)
        elif f.get("fp") != fp:
            fails[cmd] = {"count": int(f.get("count", 0)) + 1, "fp": fp}
        if not ok and current_approval(t):
            fp_list = t.setdefault("first_pass", [])
            if not any(e.get("kind") == "verification" and e.get("cmd") == cmd and e.get("fp") == fp for e in fp_list):
                fp_list.append({"kind": "verification", "cmd": cmd, "fp": fp, "ts": entry["ts"], "source": source,
                                "detail": entry["detail"]})
        add_history(t, "verification", f"{'passed' if ok else 'FAILED'}: {cmd}")
        return int(fails.get(cmd, {}).get("count", 0)) or 0
    res = update_task(root, key, apply)
    return res if isinstance(res, int) and not isinstance(res, bool) else 0


MAX_ACCEPT_RUNS = 5  # results kept per acceptance item (its latest decides)


def cap_runs(runs: list[dict]) -> list[dict]:
    """Bound evidence.verifications: the latest MAX_EVIDENCE verification runs, and the latest MAX_ACCEPT_RUNS
    results of each acceptance item, so neither kind evicts the other."""
    plain = [r for r in runs if not r.get("accept")]
    keep = {id(r) for r in plain[-MAX_EVIDENCE:]}
    per: dict[str, list] = {}
    for r in runs:
        if r.get("accept"):
            per.setdefault(r["accept"], []).append(r)
    for rs in per.values():
        keep.update(id(r) for r in rs[-MAX_ACCEPT_RUNS:])
    return [r for r in runs if id(r) in keep]


def redact(text: str) -> str:
    """Secret-shaped values replaced by [redacted] (the patterns of _secret_patterns); [redacted] when they cannot be
    loaded, so nothing unchecked is stored."""
    patterns = _secret_patterns()
    if not patterns:
        return "[redacted: secret patterns unavailable]" if text else ""
    for pat in patterns:
        text = pat.sub("[redacted]", text)
    return text


def record_operation(root: str, key: str, cmd: str, external: bool = False) -> None:
    """A sensitive operation ran after the user authorized it: verification must run again after it. One on an external
    system only does not change what a `(local)` check reads."""
    def apply(t):
        ev = t.setdefault("evidence", {})
        ev.setdefault("last_local_op_ts", float(ev.get("last_op_ts") or 0))
        ev["last_op_ts"] = now()
        if not external:
            ev["last_local_op_ts"] = ev["last_op_ts"]
        ev["operations"] = (ev.get("operations", []) + [{"cmd": clip(cmd, 200), "ts": now()}])[-MAX_EVIDENCE:]
        add_history(t, "operation", cmd)
    update_task(root, key, apply)


def evidence_state(root: str, task: dict, plan: dict | None = None, fp: str | None = None,
                   repo: str | None = None) -> dict:
    """Each declared verification of `repo` (default: the checkout's origin repository): passed / failed / stale /
    not run, at fingerprint `fp` (default: the current working tree); and the latest verified review of that
    fingerprint."""
    plan = plan or read_plan(root, task)
    ev = task.get("evidence") or {}
    fp = fp or fingerprint(root, task)
    scopes = check_scopes(task, plan)
    prints = scoped_prints(fp, scopes) if any(s.get("paths") for s in scopes.values()) else {}
    verify = {}
    for cmd in scoped_verify(plan, scope_repo(root) if repo is None else repo):
        runs = [r for r in ev.get("verifications", []) if r.get("cmd") == cmd]
        # The latest run on the current code it covers (after the last operation that can affect it) decides.
        last_op = float(ev.get("last_op_ts") or 0)
        if (scopes.get(cmd) or {}).get("local"):
            last_op = float(ev.get("last_local_op_ts", last_op) or 0)
        current = [r for r in runs if float(r.get("ts", 0)) >= last_op and (
            r.get("fp") == fp or (cmd in prints and r.get("scope_fp") == prints[cmd]))]
        if current:
            verify[cmd] = "passed" if current[-1].get("ok") else "failed"
        else:
            verify[cmd] = "stale" if runs else "not run"
    # The latest verified review of this fingerprint decides (decisions 6, 8). Reviews captured before M2 (no
    # provenance) and invalid ones never count.
    current = [r for r in task.get("reviews", []) if r.get("fp") == fp and r.get("valid")
               and r.get("must_fix") is not None]
    return {"verify": verify, "review": current[-1]["must_fix"] if current else None}


# ---------------------------------------------------------------------------------------------- acceptance (rc.2)

RESOLVED = ("passed", "observed", "waived")
SOURCE_REF = re.compile(r"https?://\S+|`[^`]+`|\b[\w./-]+:\d+\b|\bline[ \t]+\d+\b", re.IGNORECASE)
MIN_OBSERVATION = 20


def _home(root: str, task: dict, plan: dict) -> tuple[str, dict]:
    """(root, record) of the task's home plan: the inherited home, else this record."""
    inh = plan.get("inherited")
    if inh:
        t = load_task(inh["root"], inh["key"])
        if t:
            return inh["root"], t
    return root, task


def plan_revision(task: dict, plan: dict) -> str:
    """The approval revision results are bound to: the home approval's."""
    a = (plan.get("inherited") or {}).get("approval") or current_approval(task) or {}
    return a.get("revision", "")


def acceptance_gated(task: dict, plan: dict) -> bool:
    """The completion gate applies to MATERIAL tasks whose current (home) approval was recorded under schema 5+."""
    a = (plan.get("inherited") or {}).get("approval") or current_approval(task) or {}
    return task.get("tier") == MATERIAL and a.get("source") not in (None, "request") and \
        int(a.get("schema") or 0) >= ACCEPTANCE_GATE_SCHEMA


def _repo_records(home_root: str, home_task: dict, plan: dict) -> dict[str, list[tuple[str, dict]]]:
    """repository -> [(root, record)] holding results for the task key: the home record, and the record of the
    same key in each checkout whose origin is a declared `pr:` repository."""
    out = {plan.get("home", ""): [(home_root, home_task)]}
    wanted = set(plan["outcomes"]["pr_repos"])
    seen = {repo_key(home_root)}
    for other in _all_roots() if wanted else []:
        if not os.path.isdir(other) or repo_key(other) in seen:
            continue
        slug = scope_repo(other)
        if slug in wanted:
            t = load_task(other, home_task.get("key", ""))
            if t:
                seen.add(repo_key(other))
                out.setdefault(slug, []).append((other, t))
    return out


def _merge_state(home_root: str, home_task: dict, plan: dict) -> tuple[bool, dict[str, float]]:
    """(merge pending, repo -> time of the first merged read-back of its PRs) for post items."""
    prs, problems = required_prs(home_root, home_task, plan)
    out = plan["outcomes"]
    pending = bool(problems) or (bool(out["pr_merged"] or out["pr_repos"]) and not prs)
    first: dict[str, float] = {}
    rbs = home_task.get("pr_readbacks", [])
    for pr in prs:
        merged = [r for r in rbs if r.get("repo") == pr["repo"] and r.get("number") == pr["number"]
                  and r.get("merged_at")]
        if not any(r.get("head") == pr.get("head") for r in merged):
            pending = True
            continue
        ts = min(float(r.get("ts", 0)) for r in merged)
        first[pr["repo"]] = max(first.get(pr["repo"], 0.0), ts)
    return pending, first


def _changed(root: str, a: str, b: str) -> list[str] | None:
    out = git(root, "diff", "--name-only", f"{a}..{b}", timeout=15)
    return None if out is None else [p for p in out.splitlines() if p]


def _touches(paths: list[str], changed: list[str]) -> str | None:
    import fnmatch
    for c in changed:
        for p in paths:
            if c == p or c.startswith(p.rstrip("/") + "/") or fnmatch.fnmatch(c, p):
                return c
    return None


def _invalidated(item: dict, entry: dict, records: dict, home_task: dict) -> str | None:
    """Why a newer merged read-back of the item's repository invalidates `entry`, or None: its diff from the recorded
    revision touches the item's paths (default: the files the task changed in that repository)."""
    rev = entry.get("revision") or ""
    newer = [r for r in home_task.get("pr_readbacks", []) if r.get("repo") == item["repo"] and r.get("merged_at")
             and float(r.get("ts", 0)) > float(entry.get("ts", 0)) and r.get("head") and r.get("head") != rev]
    if not newer:
        return None
    root, rec = (records.get(item["repo"]) or [(None, None)])[0]
    if not root or not rev:
        return f"a newer merge of {item['repo']} cannot be compared with the recorded revision"
    paths = item["paths"]
    if not paths:
        base = rec.get("base_commit") or EMPTY_TREE
        paths = _changed(root, base, rev)
        if paths is None:
            return f"the files the task changed in {item['repo']} cannot be read"
    for r in newer:
        changed = _changed(root, rev, r["head"])
        if changed is None:
            return f"merged {r['head'][:12]} cannot be compared with the recorded revision {rev[:12]}"
        hit = _touches(paths, changed)
        if hit:
            return f"merged {r['head'][:12]} changed {hit}"
    return None


def acceptance_state(root: str, task: dict, plan: dict | None = None) -> list[dict]:
    """Each acceptance item with its latest valid state: passed, observed, waived, failed, stale (with why), pending
    (waiting for merge, or until `after:`) or untested. Results are read from the home record and the same key's
    record in each declared repository. Pending and stale results are never failed and never resolved."""
    plan = plan or (read_plan(root, task) if task.get("change") else None)
    if not plan or not plan.get("acceptance"):
        return []
    home_root, home_task = _home(root, task, plan)
    records = _repo_records(home_root, home_task, plan)
    entries = sorted((e for rs in records.values() for _r, t in rs
                      for e in (t.get("evidence") or {}).get("verifications", []) if e.get("accept")),
                     key=lambda e: float(e.get("ts", 0)))
    revision = plan_revision(home_task, plan)
    pending_merge, first_merge = _merge_state(home_root, home_task, plan)
    rows = []
    for it in plan["acceptance"]:
        mine = [e for e in entries if e.get("accept") == it["id"]]
        last = mine[-1] if mine else None
        row = {"id": it["id"], "base": it.get("base", it["id"]), "title": it["title"], "stage": it["stage"],
               "by": it.get("by", ""), "waits": [],
               "repo": it["repo"], "kind": it["kind"], "cmd": it["cmd"], "expect": it["expect"],
               "observe": it["observe"], "env": it["env"], "req": it.get("req", ""), "needs": it.get("needs", []),
               "why": "", "entry": last}
        if it["after"] and now() < it["after"]:
            row.update(state="pending", why=f"waiting until {iso(it['after'])}")
        elif it["stage"] == "post" and pending_merge and not (last and last.get("result") == "waived"):
            row.update(state="pending", why="waiting for merge (every required PR read back as merged)")
        elif last is None:
            row.update(state="untested")
        elif last.get("digest") != it["digest"]:
            row.update(state="stale", why="the item's text changed since it was recorded")
        elif last.get("approval", "") != revision:
            row.update(state="stale", why="the plan was approved again since it was recorded")
        elif last.get("result") == "waived":
            row.update(state="waived", why=last.get("reason", ""))
        elif it["stage"] == "post" and float(last.get("ts", 0)) < first_merge.get(it["repo"], 0.0):
            row.update(state="stale", why="recorded before the merge read-back")
        else:
            gone = _invalidated(it, last, records, home_task)
            row.update(state="stale", why=gone) if gone else row.update(state=last.get("result", "untested"))
        rows.append(row)
    return _apply_needs(rows)


def _apply_needs(rows: list[dict]) -> list[dict]:
    """An item whose `needs:` prerequisites are not all resolved is pending; its result recorded before the last
    prerequisite was resolved is stale. A waiver stands. Repeated until stable, so chains settle."""
    for _ in range(len(rows) + 1):
        changed = False
        for row in rows:
            if not row["needs"] or row["state"] == "waived":
                continue
            pre = [r for r in rows if r["base"] in row["needs"]]
            open_ = sorted({r["base"] for r in pre if r["state"] not in RESOLVED})
            if open_:
                new = ("pending", f"waiting for {', '.join(open_)}")
            else:
                last_pre = max((float((r["entry"] or {}).get("ts", 0)) for r in pre), default=0.0)
                e = row["entry"]
                if e and row["state"] in RESOLVED and float(e.get("ts", 0)) < last_pre:
                    new = ("stale", f"recorded before its prerequisite {', '.join(sorted(row['needs']))} was resolved")
                else:
                    continue
            if (row["state"], row["why"]) != new:
                if row["waits"] or row["state"] != "pending":  # nothing but its prerequisites holds it up
                    row["waits"] = open_
                row["state"], row["why"] = new
                changed = True
        if not changed:
            break
    return rows


def acceptance_summary(rows: list[dict]) -> dict:
    count = {s: sum(1 for r in rows if r["state"] == s) for s in
             ("passed", "observed", "waived", "failed", "stale", "pending", "untested")}
    return {"total": len(rows), "resolved": sum(count[s] for s in RESOLVED), **count}


def owner_items(root: str, task: dict, plan: dict | None = None) -> list[dict]:
    """The open acceptance items only the owner can do."""
    plan = plan or (read_plan(root, task) if task.get("change") else None)
    return [r for r in (acceptance_state(root, task, plan) if plan else []) if r["by"] == "owner"
            and r["state"] not in RESOLVED]


def owner_session(rows: list[dict]) -> list[str]:
    """The ids of the owner's open items that can be done now in one sitting: the ready ones, and those that wait only
    for each other."""
    ready: list[dict] = []
    while True:
        later = {r["base"] for r in rows if r not in ready}
        bases = {r["base"] for r in ready} - later
        more = [r for r in rows if r not in ready
                and (r["state"] != "pending" or (r["waits"] and bases.issuperset(r["waits"])))]
        if not more:
            return [r["id"] for r in rows if r in ready]
        ready += more


def acceptance_hint(task: dict, row: dict) -> str:
    key = task.get("key")
    if row["kind"] == "run":
        return f"run: {task_cli()} check {key} -- {row['cmd']}"
    return f"record: {task_cli()} check {key} --observe {row['id']} --evidence \"<source + what was seen>\""


def acceptance_problems(root: str, task: dict, plan: dict, rows: list[dict] | None = None,
                        stage: str | None = None, repo: str | None = None) -> list[str]:
    """Open acceptance items (of `stage` and `repo` when given), each with what resolves it."""
    rows = acceptance_state(root, task, plan) if rows is None else rows
    out = []
    for r in rows:
        if (stage and r["stage"] != stage) or (repo is not None and r["repo"] != repo) or r["state"] in RESOLVED:
            continue
        why = f": {r['why']}" if r["why"] else ""
        hint = "" if r["state"] == "pending" else f" ({acceptance_hint(task, r)})"
        out.append(f"acceptance {r['id']} ({clip(r['title'], 60)}) is {r['state']}{why}{hint}")
    return out


def _deployed_revision(root: str, task: dict, plan: dict, item: dict) -> str:
    """The revision a result was observed on: for a post item the merged PR head of its repository, else HEAD."""
    if item["stage"] == "post":
        home_root, home_task = _home(root, task, plan)
        prs, _ = required_prs(home_root, home_task, plan)
        heads = {(p["repo"], p["number"]): p.get("head") for p in prs}
        merged = [r for r in home_task.get("pr_readbacks", []) if r.get("repo") == item["repo"] and r.get("merged_at")
                  and heads.get((r["repo"], r.get("number"))) == r.get("head")]
        if merged:
            return merged[-1]["head"]
    return (git(root, "rev-parse", "HEAD") or "").strip()


def record_acceptance(root: str, key: str, item: dict, plan: dict, result: str, evidence: str,
                      source: str, exit_code: int | None = None, extra: dict | None = None) -> None:
    """Append one acceptance result to evidence.verifications: id, item, env, resource, deployed revision, time,
    result, redacted evidence, item digest and approval revision."""
    def apply(t):
        ev = t.setdefault("evidence", {})
        seen = clip(redact(evidence), 300)
        entry = {"accept": item["id"], "kind": "acceptance", "cmd": item["cmd"], "item": clip(item["title"], 120),
                 "stage": item["stage"], "repo": item["repo"], "env": clip(item["env"], 120),
                 "resource": clip(redact(item["resource"]) or (seen if item["kind"] == "run" else ""), 200),
                 "revision": _deployed_revision(root, t, plan, item), "ts": now(), "result": result,
                 "ok": {"passed": True, "observed": True, "failed": False}.get(result), "evidence": seen,
                 "digest": item["digest"], "approval": plan_revision(t, plan), "source": source}
        if exit_code is not None:
            entry["exit"] = exit_code
        entry.update(extra or {})
        ev["verifications"] = cap_runs(ev.get("verifications", []) + [entry])
        add_history(t, "acceptance", f"{item['id']}: {result}")
    update_task(root, key, apply)


def _run_acceptance(root: str, task: dict, plan: dict, item: dict, argv: list[str]) -> int:
    """Run an acceptance command once, without a shell; stdout passes through unchanged and is scanned for the
    expected outcome. PASS needs exit status 0 and the match (or `expect: exit 0`). Only the matched line is kept."""
    expect, matched = item["expect"], ""
    exit_only = expect.strip().lower() == "exit 0"
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE)
        for raw in proc.stdout:
            sys.stdout.buffer.write(raw)
            sys.stdout.buffer.flush()
            if not matched and not exit_only:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if expect_matches(expect, line):
                    matched = line
        rc = proc.wait()
    except FileNotFoundError:
        rc = 127
        print(f"groundwork: command not found: {argv[0]}", file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    ok = rc == 0 and (exit_only or bool(matched))
    evidence = matched or (f"exit {rc}" if exit_only or rc else f"no stdout line matched {expect}")
    record_acceptance(root, task["key"], item, plan, "passed" if ok else "failed", evidence, "runner", rc)
    if rc == 0 and not ok:
        print(f"groundwork: {item['id']}: no line matched `{expect}`; recorded as FAILED", file=sys.stderr)
    advance(root, task["key"])
    return rc if rc else (0 if ok else 1)


def find_items(plan: dict, ident: str) -> list[dict]:
    """Items named by `ident`: the exact id, or every expansion of a base id."""
    exact = [i for i in plan.get("acceptance", []) if i["id"] == ident]
    return exact or [i for i in plan.get("acceptance", []) if i["base"] == ident]


def observe(root: str, key: str, ident: str, evidence: str) -> tuple[bool, str]:
    """`check KEY --observe A<n> --evidence "..."`: record an observation for an observe: item. Runs nothing."""
    t = load_task(root, key)
    if not t:
        return False, f"no task {key} in this repository's ledger"
    plan = read_plan(root, t) if t.get("change") else None
    items = find_items(plan or {}, ident)
    if len(items) != 1:
        return False, f"{ident} is not one acceptance item of {key}"
    item = items[0]
    if item["kind"] != "observe":
        return False, f"{ident} is a run: item; record it with {task_cli()} check {key} -- {item['cmd']}"
    if item["repo"] != scope_repo(root):
        return False, f"{ident} is declared for {item['repo'] or 'the home repository'}; record it from that checkout"
    text = " ".join(str(evidence).split())
    if len(text) < MIN_OBSERVATION or not SOURCE_REF.search(text):
        return False, ("an observation needs its source (a URL, a `log query` or `command`, or a file:line) and what "
                       "was seen, in at least 20 characters; nothing was recorded")
    record_acceptance(root, key, item, plan, "observed", text, "observe")
    advance(root, key)
    return True, f"{key}: {ident} recorded as OBSERVED (manual observation, not a command result)"


def waive(root: str, key: str, ident: str, reason: str) -> tuple[bool, str]:
    """Owner only (the CLI refuses inside Claude Code): record a waiver with its provenance."""
    t = load_task(root, key)
    if not t:
        return False, f"no task {key} in this repository's ledger"
    plan = read_plan(root, t) if t.get("change") else None
    items = find_items(plan or {}, ident)
    if not items:
        return False, f"{ident} is not an acceptance item of {key}"
    reason = clip(reason, 300)
    if len(reason) < 5 or re.fullmatch(r"<.*>", reason):
        return False, "a waiver needs a reason: replace the placeholder with why this is not proven"
    tty = ""
    with contextlib.suppress(OSError):
        tty = os.ttyname(0) if os.isatty(0) else ""
    for item in items:
        record_acceptance(root, key, item, plan, "waived", reason, "owner-cli",
                          extra={"reason": reason, "tty": tty, "session": os.environ.get("TERM_SESSION_ID", "")})
    advance(root, key)
    return True, f"{key}: {', '.join(i['id'] for i in items)} WAIVED by the owner ({reason})"


# ---------------------------------------------------------------------------------------------- authority (M2)

def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def current_approval(task: dict) -> dict | None:
    live = [a for a in task.get("approvals", []) if not a.get("voided")]
    return live[-1] if live else None


def approval_problem(root: str, task: dict, inherit: bool = True) -> str | None:
    """Why the task has no current approval, or None. MATERIAL: an approval recorded for this task in this
    repository (design revision 3: it lasts until cancel, revoke or a newer approval), or, for a record with no plan
    of its own, the current approval of the home plan that declares this repository (read_plan `inherited`).
    STANDARD: the user's request (bounded; re-checked per operation by the gate)."""
    key = task.get("key", "this task")
    a = current_approval(task)
    if not a and inherit and task.get("tier") == MATERIAL and task.get("change") and \
            read_plan(root, task).get("inherited"):
        return None
    if not a:
        return (f"{key} has no plan approval yet (present the plan with ExitPlanMode naming {key} and wait for the "
                "owner's approval in Plan mode)" if task.get("tier") == MATERIAL else
                f"{key} has no recorded authorization")
    if a.get("source") == "request":
        return None if task.get("tier") == STANDARD else f"{key} is MATERIAL and needs a plan approval"
    if (a.get("repo") or {}).get("key") not in (None, repo_key(root)):
        return f"the approval of {key} was given for another repository"
    return None


def _void_approvals(task: dict, why: str) -> None:
    for a in task.get("approvals", []):
        if not a.get("voided"):
            a["voided"] = {"ts": now(), "why": clip(why, 200)}


def _bind_session(task: dict, session_id: str) -> None:
    if session_id and session_id not in task.setdefault("sessions", []):
        task["sessions"].append(session_id)


def bind_session(root: str, key: str, session_id: str) -> None:
    if session_id:
        update_task(root, key, lambda t: _bind_session(t, session_id))


def record_plan_presented(root: str, key: str, tool_use_id: str, session_id: str, plan_text: str) -> None:
    """PreToolUse ExitPlanMode in Plan mode: the plan about to be shown in the owner's approval dialog. This is not
    an approval; record_approval accepts an ExitPlanMode approval only for a plan recorded here."""
    def apply(t):
        t["plan_presented"] = {"tool_use_id": tool_use_id, "session": session_id, "digest": _digest(plan_text),
                               "ts": now()}
    update_task(root, key, apply)


def presented_problem(task: dict, tool_use_id: str, session_id: str, plan_text: str) -> str | None:
    """Why an ExitPlanMode PostToolUse is not proof of the owner's answer, or None: the same tool call must have been
    presented in Plan mode, in the same session, with the same plan text."""
    pres = task.get("plan_presented") or {}
    if not tool_use_id or pres.get("tool_use_id") != tool_use_id:
        return "the plan was not presented in Plan mode in this call"
    if pres.get("session") != session_id:
        return "the plan was presented in another session"
    if pres.get("digest") != _digest(plan_text):
        return "the approved plan text differs from the presented plan"
    return None


def plan_repos(plan_text: str) -> list[str]:
    """The other repositories a presented plan declares (`- pr: owner/name` lines)."""
    return sorted({v.lower() for kind, v in OUTCOME_LINE.findall(plan_text)
                   if kind.lower() == "pr" and REPO_SLUG.match(v)})


def repo_problem(task: dict, root: str) -> str | None:
    """Why the task's approval does not cover the repository at `root`, or None. Approvals recorded before rc.3 hold no
    repositories and cover what they covered then."""
    a = current_approval(task) or {}
    if a.get("repos") is None or repo_key(root) == (a.get("repo") or {}).get("key"):
        return None
    slug = origin_slug(root).lower()
    home = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", str((a.get("repo") or {}).get("origin") or ""))
    if slug and (slug in a["repos"] or (home and slug == home.group(1).lower())):
        return None
    return (f"the approved plan of {task.get('key')} does not declare {slug or root}. Add `- pr: "
            f"{slug or '<owner>/<repository>'}` under ## Outcome in the plan and present it again")


def record_approval(root: str, key: str, source: str, session_id: str = "", permission_mode: str = "",
                    plan_text: str = "") -> tuple[bool, str]:
    """Record the owner's approval of the task's plan; moves the task to APPROVED. The plan digest is kept for audit;
    a newer approval replaces the older one (design revision 3)."""
    def apply(t):
        if not is_open(t) or t.get("status") in (DONE, CANCELLED_STATUS):
            return (False, f"{key} is {t.get('status')}; nothing to approve")
        repos = plan_repos(plan_text) if plan_text else (
            _read_own_plan(root, t)["outcomes"]["pr_repos"] if t.get("change") else [])
        scopes = verification_scopes(plan_text) if plan_text else {
            c: s for n in ("tasks.md", "design.md", "proposal.md") if t.get("change")
            for c, s in verification_scopes(_md(change_dir(root, t) / n)).items()}
        if t.get("tier") != MATERIAL:
            return (False, f"{key} is a STANDARD task: the request authorizes it; no plan approval is recorded")
        ts = now()
        digest = _digest(plan_text) if plan_text else ""
        _void_approvals(t, f"superseded by a {source} approval")
        t["approvals"].append({"source": source, "ts": ts, "session": session_id,
                               "revision": _digest(f"{source}|{ts}|{digest}"), "plan_digest": digest,
                               "worktree": os.path.abspath(root), "branch": current_branch(root),
                               "repo": repo_identity(root), "permission_mode": permission_mode, "schema": SCHEMA,
                               "repos": repos, "scopes": scopes})
        t.pop("plan_presented", None)
        _bind_session(t, session_id)
        if t.get("status") in (PLANNING, APPROVED):
            t["status"] = APPROVED
        add_history(t, "approved", f"{source}; plan {digest or 'n/a'}; mode {permission_mode or 'n/a'}")
        return (True, f"{key}: plan approved ({source}); implementation may start")
    res = update_task(root, key, apply)
    return res if isinstance(res, tuple) else (False, f"no task {key} in this repository's ledger")


def add_exception(root: str, key: str, command: str, cwd: str) -> tuple[bool, str]:
    """Owner only (the CLI refuses inside Claude Code): let this exact command run once in this folder although the
    GCP policy refuses it. Kept on the current approval, so it ends with it."""
    command = command.strip()

    def apply(t):
        a = current_approval(t)
        if not a:
            return (False, f"{key} has no current approval to add an exception to")
        if not command:
            return (False, "give the exact command")
        a.setdefault("exceptions", []).append({"command": command, "cwd": os.path.realpath(cwd), "ts": now(),
                                               "used": None})
        add_history(t, "exception", command)
        return (True, f"{key}: one exception recorded for this exact command in {os.path.realpath(cwd)}: {clip(command, 200)}")
    res = update_task(root, key, apply)
    return res if isinstance(res, tuple) else (False, f"no task {key} in this repository's ledger")


def take_exception(root: str, key: str, command: str, cwd: str) -> bool:
    """Use up an unused exception for exactly this command in this folder."""
    def apply(t):
        for e in (current_approval(t) or {}).get("exceptions", []):
            if not e.get("used") and e.get("command") == command.strip() and e.get("cwd") == os.path.realpath(cwd):
                e["used"] = now()
                add_history(t, "exception-used", command)
                return True
        return False
    return update_task(root, key, apply) is True


def revoke_approval(root: str, key: str, source: str) -> tuple[bool, str]:
    def apply(t):
        if not current_approval(t):
            return (False, f"{key} has no current approval")
        _void_approvals(t, f"revoked ({source})")
        if is_open(t) and t.get("status") not in (BLOCKED,):
            t["status"] = PLANNING
        add_history(t, "approval-revoked", source)
        return (True, f"{key}: approval revoked; the task is back in PLANNING")
    res = update_task(root, key, apply)
    return res if isinstance(res, tuple) else (False, f"no task {key} in this repository's ledger")


# Subagents: bound at SubagentStart to the dispatching session's task (decision 17).

def bind_agent(root: str, key: str, agent_id: str, agent_type: str, session_id: str, cwd: str) -> None:
    def apply(t):
        if any(a.get("agent_id") == agent_id for a in t["agents"]):
            return
        t["agents"].append({"agent_id": agent_id, "agent_type": clip(agent_type, 80), "session": session_id,
                            "cwd": os.path.abspath(cwd) if cwd else "", "ts": now(), "writes": 0})
        add_history(t, "agent-bound", f"{agent_type} {agent_id}")
    update_task(root, key, apply)


def agent_record(task: dict, agent_id: str) -> dict | None:
    return next((a for a in task.get("agents", []) if a.get("agent_id") == agent_id), None)


def note_agent_write(root: str, key: str, agent_id: str) -> None:
    def apply(t):
        a = agent_record(t, agent_id)
        if a is not None:
            a["writes"] = int(a.get("writes", 0)) + 1
    update_task(root, key, apply)


def task_worktrees(task: dict) -> set[str]:
    """Worktrees where the task's authority holds: where it was recorded, the approved worktree, and worktrees its
    own subagents entered (design decision 2)."""
    out = {task.get("repo_root") or "", (current_approval(task) or {}).get("worktree") or ""}
    for a in task.get("agents", []):
        out.update(a.get("worktrees", []))
    return {os.path.realpath(w) for w in out if w}


def session_task_elsewhere(root: str, session_id: str, agent_id: str = "") -> dict | None:
    """The open task bound to this session or agent in another repository's ledger (for the second-repository rule of
    decision 5 and multi-repository scopes). Its `_ledger_root` names where it is recorded."""
    if not session_id and not agent_id:
        return None
    here = repo_key(root) if root else ""
    for other in _all_roots():
        if not os.path.isdir(other) or repo_key(other) == here:
            continue
        for t in open_tasks(other):
            if (agent_id and agent_record(t, agent_id)) or (session_id and session_id in t.get("sessions", [])):
                t["_ledger_root"] = other
                return t
    return None


def note_agent_worktree(root: str, key: str, agent_id: str) -> None:
    wt = os.path.realpath(root)

    def apply(t):
        a = agent_record(t, agent_id)
        if a is not None and wt not in a.setdefault("worktrees", []):
            a["worktrees"] = (a["worktrees"] + [wt])[-5:]
            add_history(t, "agent-worktree", f"{agent_id} {wt}")
    update_task(root, key, apply)


def bound_task(root: str, session_id: str = "", agent_id: str = "") -> dict | None:
    """The open task that authority comes from for this session or agent: the agent's binding, else the session's,
    else the one open MATERIAL task recorded in this worktree (a continuation, as intake treats a keyless prompt).
    Another worktree's task is never inherited by an unbound session (design decision 2)."""
    tasks = open_tasks(root)
    if agent_id:
        for t in tasks:
            if agent_record(t, agent_id):
                return t
    if session_id:
        bound = [t for t in tasks if session_id in t.get("sessions", [])]
        if bound:
            return max(bound, key=lambda t: float(t.get("created_at", 0)))
        if session_owner(root, session_id) is not None:
            return None  # the session's own task is closed: no other task's authority
    local = local_material_tasks(root, tasks)
    return local[0] if len(local) == 1 else None


def local_material_tasks(root: str, tasks: list[dict] | None = None) -> list[dict]:
    """The open MATERIAL tasks recorded in this worktree (their repository root or approved worktree). Tasks of other
    worktrees of the same repository never count."""
    here = os.path.abspath(root)
    return [t for t in (open_tasks(root) if tasks is None else tasks) if t.get("tier") == MATERIAL and here in
            {t.get("repo_root"), (current_approval(t) or {}).get("worktree")}]


# Transitions (C04 table in design.md). Status changes only here.

OPEN_STATUSES = (PLANNING, APPROVED, EXECUTING, CHECKING, AWAITING_EXTERNAL, VERIFYING, DOCUMENTING, BLOCKED)
EDGES = {
    (PLANNING, APPROVED), (APPROVED, EXECUTING), (EXECUTING, CHECKING), (CHECKING, EXECUTING),
    (CHECKING, AWAITING_EXTERNAL), (CHECKING, VERIFYING), (AWAITING_EXTERNAL, VERIFYING), (VERIFYING, EXECUTING),
    (VERIFYING, DOCUMENTING), (DOCUMENTING, DONE), (AWAITING_EXTERNAL, EXECUTING), (DOCUMENTING, EXECUTING),
    (VERIFYING, AWAITING_EXTERNAL), (DOCUMENTING, AWAITING_EXTERNAL),
} | {(s, BLOCKED) for s in OPEN_STATUSES if s != BLOCKED} | {(s, PLANNING) for s in OPEN_STATUSES if s != PLANNING} \
  | {(s, CANCELLED_STATUS) for s in OPEN_STATUSES}


def checks_problems(root: str, task: dict, fp: str | None = None, plan: dict | None = None,
                    repo: str | None = None) -> list[str]:
    """What stands between the task and passed checks for `repo`'s pull request (default: the checkout's origin
    repository) at fingerprint `fp` (default: the working tree): that repository's declared verifications passed, its
    `pre` acceptance items resolved and, for MATERIAL work, a verified review with Must-fix 0. The PR gate, the push
    gate and the state transitions all call this, so they give one verdict."""
    plan = plan if plan is not None else (read_plan(root, task) if task.get("change") else
                                          {"verify": [], "problems": [], "sources": {}, "exists": False})
    repo = scope_repo(root) if repo is None else repo
    state = evidence_state(root, task, plan, fp=fp, repo=repo)
    problems = list(plan.get("problems", []))
    scoped = (any((plan.get("verify_repo") or {}).values()) or plan.get("inherited")) and plan.get("verify")
    if task.get("tier") == MATERIAL and plan.get("exists") and not state["verify"] and not plan["problems"]:
        problems.append(f"no verification declared for {repo or 'this repository'}: tag a `## Verification` command "
                        f"with `(repo: {repo})`" if scoped else
                        "no verification declared: add a `## Verification` section listing each command")
    if plan.get("acceptance"):
        problems += acceptance_problems(root, task, plan, stage="pre", repo=repo)
    for cmd, seen in state["verify"].items():
        if seen != "passed":
            why = {"not run": "never run", "failed": "last run failed",
                   "stale": "not re-run since the code or an operation changed"}[seen]
            problems.append(f"verification `{cmd}` ({plan.get('sources', {}).get(cmd, 'plan')}) has no passing run on "
                            f"the current code ({why})")
    if task.get("tier") == MATERIAL:
        if state["review"] is None:
            problems.append("no verified independent review of the current code (dispatch groundwork:reviewer; its "
                            "REVIEW RESULT must name the current fingerprint)")
        elif state["review"] > 0:
            problems.append(f"the latest verified review reported {state['review']} MUST FIX finding(s); fix them and "
                            "get one fresh review")
    return problems


def _guard(root: str, task: dict, target: str, ctx: dict) -> list[str]:
    status = task.get("status")
    if task.get("_unknown_schema"):
        return ["the record was written by an unknown schema; run `groundwork doctor`"]
    if target == APPROVED:
        why = approval_problem(root, task)
        return [why] if why else []
    if target == EXECUTING and status == APPROVED:
        why = approval_problem(root, task)
        return [why] if why else []
    if target == CHECKING:
        if task.get("tier") != MATERIAL:
            return []
        plan = read_plan(root, task)
        if not plan["exists"] or plan["tasks_total"] == 0 or plan["tasks_done"] < plan["tasks_total"]:
            return [f"tasks.md: {plan['tasks_done']}/{plan['tasks_total']} tasks checked"]
        if not scoped_verify(plan, scope_repo(root)):
            return [f"no verification declared for {scope_repo(root) or 'this repository'}: add a `## Verification` "
                    "section listing each command"]
        return list(plan["problems"])
    if (target in (AWAITING_EXTERNAL, VERIFYING) and status == CHECKING) or (
            target == AWAITING_EXTERNAL and status in (VERIFYING, DOCUMENTING)):
        out = checks_problems(root, task, fp=ctx.get("fp"))
        why = approval_problem(root, task)
        return out + ([why] if why else [])
    if target == VERIFYING and status == AWAITING_EXTERNAL:
        return outcome_state(root, task)[0]
    if target == DOCUMENTING:
        plan = read_plan(root, task) if task.get("change") else {"verify": [], "problems": [], "sources": {}}
        return [f"verification `{c}` is {s}" for c, s in evidence_state(root, task, plan)["verify"].items()
                if s != "passed"] + outcome_state(root, task, plan if task.get("change") else None)[0]
    if target == DONE:
        return completion_problems(root, task)
    if target == BLOCKED:
        return [] if (ctx.get("reason") or "").strip() else ["a blocker needs a reason"]
    return []


def transition(root: str, key: str, target: str, reason: str = "", actor: str = "", **ctx) -> tuple[bool, list[str]]:
    """Move a task to `target` when the edge exists and its guard holds; a refusal is recorded in history and
    changes nothing else. Returns (moved, problems)."""
    if target not in STATUSES:
        return False, [f"unknown status {target}"]
    pre = load_task(root, key)
    if pre is None:
        return False, [f"no task {key} in this repository's ledger"]
    # Guards read the plan and compute fingerprints; they run before the record is locked.
    edge_from = pre.get("status")
    problems = [] if (edge_from, target) in EDGES else [f"{edge_from} → {target} is not an allowed transition"]
    if not problems:
        problems = _guard(root, pre, target, {"reason": reason, **ctx})

    def apply(t):
        if t.get("status") != edge_from:
            return (False, [f"{key} changed concurrently ({edge_from} → {t.get('status')})"])
        if problems:
            add_history(t, "transition-refused", f"{edge_from} → {target}: {'; '.join(problems)[:240]}")
            return (False, problems)
        if target == BLOCKED:
            if ctx.get("partial"):
                t["outcome"] = PARTIAL
            t["blocked_from"] = edge_from
            t.setdefault("blockers", []).append({"ts": now(), "reason": clip(reason, 300),
                                                 "kind": ctx.get("kind") or "claude"})
        if target == CANCELLED_STATUS:
            _void_approvals(t, "task cancelled")
        if target == DONE:
            t["completed_at"] = now()
            t["outcome"] = ctx.get("outcome")
        if target == AWAITING_EXTERNAL and ctx.get("external"):
            t.setdefault("external", []).append({"ts": now(), "ref": clip(ctx["external"], 200)})
        t["status"] = target
        add_history(t, "status", f"{edge_from} → {target}" + (f" ({actor})" if actor else "") +
                    (f": {reason}" if reason else ""))
        return (True, [])
    res = update_task(root, key, apply)
    if isinstance(res, tuple) and res[0] and target in (DONE, CANCELLED_STATUS, BLOCKED):
        record_task_metrics(root, key)
    return res if isinstance(res, tuple) else (False, [f"{key}: record cannot be updated"])


def metrics_path() -> Path:
    return claude_dir() / "groundwork" / "telemetry" / "task_metrics.jsonl"


def task_metrics(task: dict) -> dict:
    """The quality record for a task at a terminal transition (design decision 9). Every value names its source;
    a value Groundwork does not observe is `unknown`, never estimated."""
    def v(value, source="ledger"):
        return {"value": value, "source": source}
    unknown = {"value": None, "source": "unknown"}
    ev = task.get("evidence") or {}
    runs = ev.get("verifications", [])
    fp = task.get("first_pass", [])
    end = float(task.get("completed_at") or now())
    return {"schema": 1, "ts": now(), "key": task.get("key"), "repo": (task.get("repo") or {}).get("key"),
            "tier": task.get("tier"), "status": task.get("status"), "outcome": task.get("outcome"),
            "elapsed_s": v(round(end - float(task.get("created_at") or end))),
            "verifications": {"passed": v(sum(1 for r in runs if r.get("ok") is True)),
                              "failed": v(sum(1 for r in runs if r.get("ok") is False)),
                              "unattributed": v(len(ev.get("unattributed", [])))},
            "review_rounds": v(sum(1 for r in task.get("reviews", []) if r.get("valid"))),
            "first_pass": {"verification": v(sum(1 for e in fp if e.get("kind") == "verification")),
                           "review": v(sum(1 for e in fp if e.get("kind") == "review"))},
            "prs": v(len(task.get("prs", []))),
            "owner_prompts_after_approval": dict(unknown),
            "compactions": v(len(task["compactions"])) if isinstance(task.get("compactions"), list) else dict(unknown),
            "tokens": v(usage, "turn_usage") if (usage := turn_usage_totals(task)) else dict(unknown)}


def record_task_metrics(root: str, key: str) -> None:
    """Append the task's metrics record; a metrics failure never affects the task."""
    try:
        t = load_task(root, key)
        if not t:
            return
        path = metrics_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(task_metrics(t), sort_keys=True) + "\n")
    except Exception:
        pass


def advance(root: str, key: str) -> str | None:
    """Move the task forward (or back) as far as its evidence allows, one allowed edge at a time. Returns the final
    status. A failed or stale check returns CHECKING..DOCUMENTING to EXECUTING (transitions #5, #9)."""
    for _ in range(8):
        t = load_task(root, key)
        if t is None or not is_open(t):
            return t.get("status") if t else None
        st = t.get("status")
        if st == APPROVED and _worked_since_approval(t):
            if transition(root, key, EXECUTING, "evidence recorded after approval", "advance")[0]:
                continue
        if st in (CHECKING, AWAITING_EXTERNAL, VERIFYING, DOCUMENTING):
            plan = read_plan(root, t) if t.get("change") else None
            boxes_open = bool(plan) and t.get("tier") == MATERIAL and plan["tasks_done"] < plan["tasks_total"]
            failed = st != AWAITING_EXTERNAL and plan is not None and any(
                v in ("failed", "stale") for v in evidence_state(root, t, plan)["verify"].values())
            if boxes_open or (failed and st != CHECKING) or (st == CHECKING and _check_failed(root, t, plan)):
                if transition(root, key, EXECUTING, "a check failed or the code changed", "advance")[0]:
                    continue
        if st in (AWAITING_EXTERNAL, VERIFYING, DOCUMENTING):
            failed = outcome_state(root, t)[1]
            if failed:
                transition(root, key, BLOCKED, f"outcome check failed: {', '.join(failed)}", "advance")
                return BLOCKED
        nxt = {EXECUTING: CHECKING if t.get("tier") == MATERIAL else None, CHECKING: VERIFYING,
               AWAITING_EXTERNAL: VERIFYING, VERIFYING: DOCUMENTING}.get(st)
        if not nxt or not transition(root, key, nxt, "evidence", "advance")[0]:
            return st
    return load_task(root, key).get("status")


def _worked_since_approval(task: dict) -> bool:
    """Verification or review evidence recorded after the current approval: work happened outside a gated write."""
    appr = current_approval(task)
    if not appr:
        return False
    ev = task.get("evidence", {})
    stamps = [v.get("ts", 0) for v in ev.get("verifications", [])] + [r.get("ts", 0) for r in task.get("reviews", [])]
    return any(ts >= appr.get("ts", 0) for ts in stamps)


def _check_failed(root: str, task: dict, plan: dict | None) -> bool:
    plan = plan or {"verify": [], "problems": [], "sources": {}}
    state = evidence_state(root, task, plan)
    return any(v == "failed" for v in state["verify"].values()) or bool(state["review"])


def mark_executing(root: str, key: str) -> None:
    """First covered write after approval (transition #3)."""
    t = load_task(root, key)
    if t and t.get("status") == PLANNING and t.get("tier") == MATERIAL and approval_problem(root, t) is None:
        transition(root, key, APPROVED, "home plan approval of the same key", "gate")  # a declared PR repository
        t = load_task(root, key)
    if t and t.get("status") == APPROVED:
        transition(root, key, EXECUTING, "first in-scope write", "gate")


# Reviews (decisions 6-8): captured from native subagent events by agent_id, verified, reused by fingerprint.

DEFAULT_REVIEWERS = ("groundwork:reviewer",)
READ_ONLY_TOOLS = {"Read", "Grep", "Glob"}
REVIEW_TRIES = 2  # rounds of MUST FIX in a row without progress before the owner decides (review_stop)


def reviewer_types() -> tuple[str, ...]:
    extra = [t.strip() for t in os.environ.get("GROUNDWORK_REVIEWERS", "").split(",") if t.strip()]
    return tuple(dict.fromkeys(list(DEFAULT_REVIEWERS) + extra))


def _agent_files(agent_type: str) -> list[Path]:
    plugin, _, name = agent_type.rpartition(":")
    name = name or agent_type
    here = Path(__file__).resolve().parent
    cands = [here.parent / "agents" / f"{name}.md", claude_dir() / "groundwork" / "plugin" / "agents" / f"{name}.md"]
    if not plugin:
        cands.append(claude_dir() / "agents" / f"{name}.md")
    return [c for c in cands if c.is_file() and not c.is_symlink()]


def reviewer_definition_problem(agent_type: str) -> str | None:
    """The allowlisted reviewer's definition must exist and grant read-only tools only (decision 6)."""
    if agent_type not in reviewer_types():
        return f"{agent_type or 'this agent'} is not an allowlisted reviewer ({', '.join(reviewer_types())})"
    files = _agent_files(agent_type)
    if not files:
        return f"no agent definition found for {agent_type}, so its tools cannot be verified as read-only"
    m = re.search(r"^tools:[ \t]*(.+)$", files[0].read_text(errors="replace").split("\n---", 1)[0], re.MULTILINE)
    if not m:
        return f"{agent_type} declares no `tools:` list, so it inherits write tools"
    tools = {x.strip().strip("'\"[]") for x in m.group(1).split(",") if x.strip()}
    extra = tools - READ_ONLY_TOOLS
    return f"{agent_type} may use {', '.join(sorted(extra))} (not read-only)" if extra else None


def record_subagent_review(root: str, key: str, agent_id: str, agent_type: str, text: str, source: str,
                           parse) -> dict | None:
    """Capture a reviewer's report once per agent_id (first complete report wins) and verify it. `parse` is
    require_material_review.parse_review_result. Returns the stored record, or None when nothing was stored."""
    result = parse(text or "")
    if result.get("must_fix") is None and result.get("verdict") != "approve":
        return None  # not a complete report; a later delivery of the same agent may carry it
    fp = fingerprint(root, {})

    def apply(t):
        if any(r.get("agent_id") == agent_id for r in t["reviews"]):
            return None
        agent = agent_record(t, agent_id)
        problems = []
        why = reviewer_definition_problem(agent_type)
        if why:
            problems.append(why)
        if not agent:
            problems.append("no SubagentStart dispatch was recorded for this agent")
        elif int(agent.get("writes", 0)):
            problems.append(f"the reviewer attempted {agent['writes']} write call(s)")
        if result.get("reviewed") != fp:
            problems.append(f"Reviewed: {result.get('reviewed') or 'missing'} does not match the current fingerprint "
                            f"{fp}")
        mf = result.get("must_fix", 0 if result.get("verdict") == "approve" else None)
        a = current_approval(t) or {}
        rec = {"agent_id": agent_id, "agent_type": clip(agent_type, 80), "source": source, "ts": now(), "fp": fp,
               "must_fix": mf, "verdict": result.get("verdict"), "valid": not problems,
               "unresolved": result.get("unresolved"), "findings": clip(redact(result.get("findings", "")), 300),
               "owner_decision": clip(redact(result.get("owner_decision", "")), 160),
               "reason": "; ".join(problems), "revision": a.get("revision", ""), "digest": _digest(text or "")}
        t["reviews"].append(rec)
        if rec["valid"] and (mf or 0) > 0:
            t.setdefault("first_pass", []).append({"kind": "review", "agent_id": agent_id, "fp": fp, "ts": rec["ts"],
                                                   "must_fix": mf})
        add_history(t, "review", f"{agent_type} {agent_id}: must_fix={mf} " +
                    ("valid" if not problems else "INVALID: " + rec["reason"][:160]))
        return rec
    res = update_task(root, key, apply)
    return res if isinstance(res, dict) else None


PR_URL_PARTS = re.compile(r"https://[^\s/]+/([^\s/]+/[^\s/]+)/pull/(\d+)")


def record_pr_opened(root: str, key: str, url: str, head: str, branch: str = "") -> None:
    """A PR this task opened: {repo, number, url, head, branch}; head is the commit the PR gate validated (safeguard
    S3), branch the branch it was opened from."""
    m = PR_URL_PARTS.match(url)
    if not m:
        return
    pr = {"repo": m.group(1).lower(), "number": int(m.group(2)), "url": url, "head": head, "ts": now()}
    if branch and branch != "HEAD":
        pr["branch"] = branch

    def apply(t):
        prs = t.setdefault("prs", [])
        if not any(p.get("repo") == pr["repo"] and p.get("number") == pr["number"] for p in prs):
            prs.append(pr)
            add_history(t, "pr", f"{pr['repo']}#{pr['number']} at {head[:12]}")
    update_task(root, key, apply)


def update_pr_head(root: str, key: str, repo: str, number: int, head: str, branch: str) -> None:
    """A revalidated push moved the PR to `head` (OD-B): DONE now needs the merged read-back of that commit."""
    def apply(t):
        for p in t.get("prs", []):
            if p.get("repo") == repo and p.get("number") == number and p.get("head") != head:
                add_history(t, "pr-head", f"{repo}#{number} {p.get('head', '')[:12]} -> {head[:12]}")
                p["head"], p["branch"] = head, branch
    update_task(root, key, apply)


def required_prs(root: str, task: dict, plan: dict | None) -> tuple[list[dict], list[str]]:
    """The PRs DONE depends on: every PR this task opened, plus, for each `pr: <owner>/<repo>` in the plan that this
    task did not open, the PRs the same task key opened from that repository's own ledger. Returns (prs, problems)."""
    prs = [dict(p) for p in task.get("prs", [])]
    problems = []
    for repo in ((plan or {}).get("outcomes") or {}).get("pr_repos", []):
        if any(p.get("repo") == repo for p in prs):
            continue
        found = []
        for other in _all_roots():
            if os.path.abspath(other) == os.path.abspath(root):
                continue
            t = load_task(other, task.get("key", ""))
            found += [dict(p) for p in (t or {}).get("prs", []) if p.get("repo") == repo]
        if found:
            prs += found
        else:
            problems.append(f"declared PR in {repo}: no PR recorded for {task.get('key')} there (open it from that "
                            f"repository with the task key named, so the PR gate checks and records it)")
    return prs, problems


def record_pr_readback(root: str, key: str, view: dict) -> str | None:
    """`gh pr view N --repo R --json number,state,headRefOid,mergedAt,url` output for a PR the task depends on.
    Returns a note, or None when the output matches no required PR."""
    t = load_task(root, key)
    if not t:
        return None
    try:
        number = int(view.get("number"))
    except (TypeError, ValueError):
        return None
    m = PR_URL_PARTS.match(str(view.get("url") or ""))
    repo = (m.group(1).lower() if m else str(view.get("repo") or "").lower())
    prs, _ = required_prs(root, t, read_plan(root, t) if t.get("change") else None)
    pr = next((p for p in prs if p.get("repo") == repo and p.get("number") == number), None)
    if pr is None or not view.get("headRefOid") or "state" not in view:
        return None
    rb = {"repo": repo, "number": number, "state": str(view.get("state")), "head": str(view.get("headRefOid")),
          "merged_at": view.get("mergedAt") or None, "ts": now()}

    def apply(task):
        task["pr_readbacks"] = (task.get("pr_readbacks", []) + [rb])[-MAX_EVIDENCE:]
        add_history(task, "pr-readback", f"{repo}#{number}: {rb['state']} at {rb['head'][:12]}")
    update_task(root, key, apply)
    return f"{key}: read back {repo}#{number}: {rb['state']}" + (
        "" if rb["head"] == pr.get("head") else f" (head {rb['head'][:12]} is not the validated {pr.get('head', '')[:12]})")


GH_STANDARD_PATHS = ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh")


def _within(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


def trusted_gh(root: str | None = None, standard: tuple[str, ...] | None = None,
               temp_dirs: tuple[str, ...] | None = None) -> tuple[str | None, frozenset, str]:
    """(path to print, program strings accepted for a PR read-back, reason when there is none). The trusted `gh` is
    the absolute `gh` on this process's PATH, else the first existing standard install location; accepted are that
    path and its real path. Refused when either lies inside the project, its main work tree (and git directory) or
    a temporary directory, or when it is not an executable file. Not tamper-proof: whoever can write the trusted
    location can replace it."""
    standard = GH_STANDARD_PATHS if standard is None else standard
    checked = "checked: PATH, " + ", ".join(os.path.dirname(p) for p in standard)
    found = shutil.which("gh")
    if not found or not os.path.isabs(found):
        found = next((p for p in standard if os.path.isfile(p)), None)
    if not found:
        return None, frozenset(), f"no trusted gh found in the hook environment ({checked}); PR read-back cannot be recorded"
    real = os.path.realpath(found)
    if not (os.path.isfile(real) and os.access(real, os.X_OK)):
        return None, frozenset(), f"the gh at {found} is not an executable file; PR read-back cannot be recorded"
    temps = temp_dirs if temp_dirs is not None else ("/tmp", "/private/tmp", tempfile.gettempdir(),
                                                      os.environ.get("TMPDIR", ""))
    bases = {os.path.realpath(d) for d in temps if d}
    if root:
        bases |= {os.path.realpath(root), os.path.realpath(main_root(root))}
    where = {real, os.path.realpath(os.path.dirname(found))}
    if any(_within(p, b) for p in where for b in bases):
        return None, frozenset(), (f"the gh at {found} is inside the project, its git directory or a temporary "
                                   "directory, so it is not trusted; PR read-back cannot be recorded")
    return found, frozenset({found, real}), ""


def readback_cmd(pr: dict, root: str | None = None) -> str:
    gh, _, why = trusted_gh(root)
    if not gh:
        return why
    return f"{shlex.quote(gh)} pr view {pr['number']} --repo {pr['repo']} --json number,state,headRefOid,mergedAt,url"


def outcome_state(root: str, task: dict, plan: dict | None = None) -> tuple[list[str], list[str]]:
    """(problems, failed checks) for the declared outcomes (design decision 5, OD2, safeguard S3). A PR outcome is
    met when every required PR has a read-back with mergedAt set and headRefOid equal to the recorded head; each
    `check:` command must pass after the last merged read-back; until every required PR is read back as merged a
    check is pending, and a run before then never fails the outcome. No outcome applies when the task opened no PR
    and the plan declares none."""
    plan = plan if plan is not None else (read_plan(root, task) if task.get("change") else None)
    out = (plan or {}).get("outcomes") or {"pr_merged": False, "pr_repos": [], "checks": []}
    prs, problems = required_prs(root, task, plan)
    if (out["pr_merged"] or out["pr_repos"]) and not prs and not problems:
        problems.append("the plan declares `pr: merged` but no pull request is recorded for this task")
    if task.get("external") and not task.get("prs"):
        problems.append("an external step was recorded without a validated PR record; open or reopen the PR "
                        "through the PR gate so its head is recorded")
    merged_ts = 0.0
    for pr in prs:
        rbs = [r for r in task.get("pr_readbacks", []) if r.get("repo") == pr["repo"] and r.get("number") == pr["number"]]
        if not rbs:
            problems.append(f"{pr['repo']}#{pr['number']}: no read-back yet (run: {readback_cmd(pr, root)})")
            continue
        rb = rbs[-1]
        if rb.get("head") != pr.get("head"):
            problems.append(f"{pr['repo']}#{pr['number']}: head {rb.get('head', '')[:12]} is not the validated commit "
                            f"{pr.get('head', '')[:12]}")
        elif not rb.get("merged_at"):
            problems.append(f"{pr['repo']}#{pr['number']}: {rb.get('state')}, not merged (read back again after the "
                            f"merge: {readback_cmd(pr, root)})")
        else:
            merged_ts = max(merged_ts, float(rb.get("ts", 0)))
    merge_pending = bool(problems) or (bool(prs or out["pr_merged"] or out["pr_repos"]) and merged_ts == 0.0)
    failed = []
    ev = task.get("evidence") or {}
    for cmd in out["checks"]:
        if merge_pending:
            problems.append(f"outcome check `{cmd}` runs after every required PR is read back as merged")
            continue
        after = [r for r in ev.get("verifications", []) if r.get("cmd") == cmd and float(r.get("ts", 0)) >= merged_ts]
        if not after:
            problems.append(f"outcome check `{cmd}` has not run" + (" after the merge" if prs else "") +
                            f" (run: {task_cli()} check {task.get('key')} -- {cmd})")
        elif not after[-1].get("ok"):
            failed.append(cmd)
            problems.append(f"outcome check `{cmd}` failed")
    return problems, failed


MAX_PACKET_DIFF = 200_000  # characters of diff in a review packet


def write_review_packet(root: str, key: str, agent_id: str, fp: str) -> str | None:
    """The evidence a reviewer checks, as a file in the repository's git directory (inside the repository, never
    tracked, outside the fingerprint): diff from the task's base commit, untracked files, verification runs, PRs,
    first-pass failures and the note path. Returns its path, or None when it cannot be written."""
    t = load_task(root, key)
    gdir = (git(root, "rev-parse", "--absolute-git-dir") or "").strip()
    if not t or not gdir:
        return None
    base = t.get("base_commit") or EMPTY_TREE
    diff = git(root, "diff", base) or ""
    untracked = (git(root, "ls-files", "--others", "--exclude-standard") or "").split("\n")
    ev = t.get("evidence") or {}

    def row(r):
        res = "unknown" if r.get("ok") is None else ("passed" if r.get("ok") else "FAILED")
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(r.get("ts", 0))))
        return f"| `{r.get('cmd')}` | {res} | {r.get('exit', '')} | {r.get('source', 'hook')} | {r.get('fp')} | {when} |"
    lines = [f"# Review packet: {key}", "", f"Fingerprint: {fp}  ", f"Base commit: {base}  ",
             f"Status: {t.get('status')}  ", f"Note: {t.get('note_ref') or 'not recorded'}", "",
             "## Verification runs", "", "| Command | Result | Exit | Source | Fingerprint | Time (UTC) |",
             "|---|---|---|---|---|---|"]
    lines += [row(r) for r in ev.get("verifications", []) + ev.get("unattributed", [])]
    lines += ["", "## Outcome", "", "The plan's `## Outcome` lines (`pr:`, `check:`) are external outcomes that Groundwork "
              "checks after the pull request is opened. They are not met at review time and an unmet one is not a "
              "review finding."]
    lines += ["", "## Earlier reviews", ""] + [
        f"- {iso(r.get('ts'))}, fingerprint {r.get('fp')}: Must-fix {r.get('must_fix')} - {r.get('findings') or 'not named'}"
        for r in t.get("reviews", []) if r.get("valid")]
    lines += ["", "## First-pass failures", ""] + [f"- {json.dumps(e, sort_keys=True)}" for e in t.get("first_pass", [])]
    lines += ["", "## Pull requests", ""] + [f"- {json.dumps(p, sort_keys=True)}" for p in t.get("prs", [])]
    lines += ["", "## PR read-backs", ""] + [f"- {json.dumps(r, sort_keys=True)}" for r in t.get("pr_readbacks", [])]
    lines += ["", "## Untracked files", ""] + [f"- {u}" for u in untracked if u]
    lines += ["", f"## Diff from {base[:12]}", "", "```diff",
              diff[:MAX_PACKET_DIFF] + ("\n[diff truncated]" if len(diff) > MAX_PACKET_DIFF else ""), "```", ""]
    path = Path(gdir) / "groundwork" / f"review-{key}-{re.sub(r'[^A-Za-z0-9_-]', '', agent_id)[:40]}.md"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines))
    except OSError:
        return None
    return str(path)


def is_recorded_reviewer(root: str, target: str) -> bool:
    """Whether `target` (a SendMessage recipient) is an allowlisted reviewer agent recorded on any task here."""
    target = target.strip()
    if not target:
        return False
    names = {target, target.removeprefix("agent-"), "agent-" + target}
    return any(a.get("agent_id") in names and a.get("agent_type") in reviewer_types()
               for t in load_tasks(root) for a in t.get("agents", []))


def review_stop(task: dict) -> str | None:
    """Why the latest MUST FIX review needs the owner, or None while fixing them makes progress. Counted over the
    valid reviews of the approved plan since the last clean one, or the last one that stopped the task. A re-review that
    does not say what is unresolved counts as one that left the same problem."""
    rev = (current_approval(task) or {}).get("revision", "")
    rounds: list[dict] = []
    for r in task.get("reviews", []):
        if not r.get("valid") or r.get("revision", "") != rev or r.get("must_fix") is None:
            continue
        rounds = rounds + [r] if r["must_fix"] > 0 else []
        if r is not task["reviews"][-1] and r.get("stopped"):
            rounds = []
    if not rounds:
        return None
    if rounds[-1].get("owner_decision"):
        return f"the reviewer needs the owner's decision: {rounds[-1]['owner_decision']}"
    again = [i > 0 and r.get("unresolved") != 0 for i, r in enumerate(rounds)]
    if len(rounds) > REVIEW_TRIES and all(again[-REVIEW_TRIES:]):
        return f"the same review problem remains after {REVIEW_TRIES} fix attempts; owner decision needed"
    counts = [r["must_fix"] for r in rounds]
    if len(rounds) > REVIEW_TRIES and min(counts[-REVIEW_TRIES:]) >= min(counts[:-REVIEW_TRIES]):
        return f"{REVIEW_TRIES} more reviews did not lower the MUST FIX count ({counts[-1]}); owner decision needed"
    return None


def stop_reviews(root: str, key: str) -> str | None:
    """Why the task waits for the owner after its latest MUST FIX review, or None. Blocks the task when that review calls
    for it; a task that is already blocked stays so. The count starts again with the review after the owner's decision."""
    task = load_task(root, key)
    held = [b for b in task.get("blockers") or [] if b.get("kind") == "owner"] if task.get("status") == BLOCKED else []
    why = held[-1].get("reason") or "blocked" if held else review_stop(task)
    if why:
        if not held:
            set_blocker(root, key, why, kind="owner")
        update_task(root, key, lambda t: t["reviews"][-1].update(stopped=True))
        return why
    if task.get("status") == BLOCKED:  # blocked for another reason: this review still counts after it is cleared
        return (task.get("blockers") or [{}])[-1].get("reason") or "blocked"
    return None


# Verification failures per check (decision 16): a fix attempt is a failing run at a new fingerprint.

def failure_count(task: dict, cmd: str) -> int:
    return int((task.get("failures") or {}).get(cmd, {}).get("count", 0))


# Note reference (transition #11).

# Task note vaults (design decision 7, OD3, safeguard S4): local configuration in the owner's own Claude Code settings
# `env`, as GROUNDWORK_REVIEWERS is; never in a repository.
#   GROUNDWORK_NOTE_VAULTS     name=path;name=path
#   GROUNDWORK_NOTE_VAULT_MAP  repo-path-prefix=name;...;*=name   (longest prefix wins; * is the default)
NOTE_SECTIONS = ("Outcome", "Evidence", "Decisions", "Limitations")
OBSIDIAN_LINK = re.compile(r"obsidian://[^\s)\]>\"']*?[?&]vault=([^&\s)\]>\"']+)", re.IGNORECASE)


def _entries(value: str) -> tuple[list[tuple[str, str]], list[str]]:
    out, bad = [], []
    for part in (p.strip() for p in value.split(";")):
        if not part:
            continue
        k, eq, v = part.partition("=")
        if not eq or not k.strip() or not v.strip():
            bad.append(part)
        else:
            out.append((k.strip(), v.strip()))
    return out, bad


def note_vaults() -> tuple[dict[str, str], list[tuple[str, str]], list[str]]:
    """(vault name -> real path, [(repo prefix or *, vault name)], configuration problems)."""
    problems = []
    raw_vaults = os.environ.get("GROUNDWORK_NOTE_VAULTS", "").strip()
    raw_map = os.environ.get("GROUNDWORK_NOTE_VAULT_MAP", "").strip()
    if not raw_vaults or not raw_map:
        return {}, [], ["GROUNDWORK_NOTE_VAULTS and GROUNDWORK_NOTE_VAULT_MAP must both be set in your Claude Code "
                        "settings `env` (see `groundwork doctor` for the vaults Obsidian knows)"]
    vaults = {}
    entries, bad = _entries(raw_vaults)
    problems += [f"GROUNDWORK_NOTE_VAULTS entry `{b}` is not name=path" for b in bad]
    for name, path in entries:
        real = os.path.realpath(os.path.expanduser(path))
        if name in vaults:
            problems.append(f"vault `{name}` is configured twice")
        elif not os.path.isdir(real):
            problems.append(f"vault `{name}` path does not exist")
        vaults[name] = real
    mapping, bad = _entries(raw_map)
    problems += [f"GROUNDWORK_NOTE_VAULT_MAP entry `{b}` is not prefix=name" for b in bad]
    problems += [f"GROUNDWORK_NOTE_VAULT_MAP names unknown vault `{n}`" for _, n in mapping if n not in vaults]
    return vaults, mapping, problems


def vault_for(root: str, mapping: list[tuple[str, str]]) -> str | None:
    """The vault name the repository at `root` maps to: the longest matching path prefix, else `*`."""
    real = os.path.realpath(root)
    best, name = -1, None
    for prefix, vault in mapping:
        if prefix == "*":
            if best < 0:
                name = vault
            continue
        p = os.path.realpath(os.path.expanduser(prefix))
        if (real == p or real.startswith(p.rstrip(os.sep) + os.sep)) and len(p) > best:
            best, name = len(p), vault
    return name


def _secret_patterns() -> list:
    """The redaction patterns of scripts/groundwork_copilot.py (token, key and URL-credential shapes), loaded from the
    repository or the installed copy; the free-text `authorization:` pattern is left out (it matches prose)."""
    import importlib.util
    for cand in (Path(__file__).resolve().parent.parent / "scripts" / "groundwork_copilot.py",
                 claude_dir() / "groundwork" / "bin" / "groundwork_copilot.py"):
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("groundwork_copilot_patterns", cand)
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except Exception:
                continue
            return [p for p, _ in mod._SECRET_PATTERNS if "authorization" not in p.pattern] + [mod._KEY_BEGIN]
    return []


def vaults_report() -> list[str]:
    """Configured note vaults, the repository map, and Obsidian's own vault registry (read-only)."""
    vaults, mapping, problems = note_vaults()
    lines = [f"note vault {n}: {p}" for n, p in vaults.items()]
    lines += [f"note vault map: {pre} -> {n}" for pre, n in mapping]
    lines += [f"note vault configuration problem: {p}" for p in problems]
    reg = Path(os.path.expanduser("~/Library/Application Support/obsidian/obsidian.json"))
    if not reg.is_file():
        reg = Path(os.path.expanduser("~/.config/obsidian/obsidian.json"))
    try:
        known = json.loads(reg.read_text()).get("vaults", {})
        lines += [f"obsidian vault: {v.get('path')}" for v in known.values() if isinstance(v, dict)]
    except (OSError, ValueError, AttributeError):
        lines.append("obsidian vault registry: not found")
    return lines


def note_ref_problem(task: dict) -> str | None:
    """Why the task note does not prove completion, or None (decision 7): configured vaults, the repository's
    vault, no other vault's path or link, the task key, the required sections, the final commit or PR, written after
    the last evidence, no secret pattern."""
    key = task.get("key", "this task")
    ref = task.get("note_ref")
    if not ref:
        return f"no note reference recorded ({task_cli()} note-ref {key} <path to the task note>)"
    vaults, mapping, problems = note_vaults()
    if problems:
        return "note vault configuration: " + "; ".join(problems)
    root = task.get("repo_root") or ""
    name = vault_for(root, mapping)
    if not name:
        return "note vault configuration: this repository maps to no vault (add a prefix or `*` entry)"
    p = Path(os.path.expanduser(ref))
    real = os.path.realpath(p)
    if not (real + os.sep).startswith(vaults[name].rstrip(os.sep) + os.sep):
        return f"the note {ref} is not in the `{name}` vault this repository maps to"
    if not p.is_file():
        return f"the note reference {ref} does not exist"
    try:
        text = p.read_text(errors="replace")[:2_000_000]
    except OSError:
        return f"the note reference {ref} cannot be read"
    out = []
    if key not in text and key not in p.name:
        out.append(f"it does not name {key}")
    home = os.path.expanduser("~")
    raw = dict(_entries(os.environ.get("GROUNDWORK_NOTE_VAULTS", ""))[0])
    for other, path in vaults.items():
        if other == name:
            continue
        forms = {path, os.path.expanduser(raw.get(other, path)).rstrip(os.sep)}
        forms |= {f.replace(home, "~", 1) for f in forms if f.startswith(home + os.sep)}
        if any(f in text for f in forms):
            out.append(f"it contains a path in the `{other}` vault")
        if any(v.lower() in (other.lower(), os.path.basename(path).lower())
               for v in (unquote(x) for x in OBSIDIAN_LINK.findall(text))):
            out.append(f"it links to the `{other}` vault")
    missing = [s for s in NOTE_SECTIONS if not re.search(rf"^#{{1,6}}[ \t]+{s}\b", text, re.MULTILINE | re.IGNORECASE)]
    if missing:
        out.append("missing section(s): " + ", ".join(missing))
    head = (git(root, "rev-parse", "HEAD") or "").strip() if root else ""
    refs = [head[:12]] if head else []
    refs += [pr.get("url", "") for pr in task.get("prs", [])] + [e.get("ref", "") for e in task.get("external", [])]
    if not any(r and r in text for r in refs):
        out.append("it names neither the final commit (12-character prefix) nor the PR URL")
    ev = task.get("evidence") or {}
    last = max([float(v.get("ts", 0)) for v in ev.get("verifications", [])] +
               [float(r.get("ts", 0)) for r in task.get("reviews", [])] + [0.0])
    try:
        if p.stat().st_mtime < last:
            out.append("it was last written before the latest evidence")
    except OSError:
        pass
    patterns = _secret_patterns()
    if not patterns:
        out.append("the secret patterns could not be loaded, so the note cannot be checked")
    elif any(pat.search(text) for pat in patterns):
        out.append("it contains a secret-shaped value")
    return f"the note {ref}: " + "; ".join(out) if out else None


def set_note_ref(root: str, key: str, ref: str) -> tuple[bool, str]:
    ref = os.path.abspath(os.path.expanduser(ref))

    def apply(t):
        t["note_ref"] = ref
        add_history(t, "note-ref", ref)
    if update_task(root, key, apply) is None:
        return False, f"no task {key} in this repository's ledger"
    t = load_task(root, key)
    why = note_ref_problem(t)
    return True, f"{key}: note reference recorded ({ref})" + (f"; not usable yet: {why}" if why else "")


# Checkpoints mirrored in the native task list (decision 14).

def checkpoints(root: str, task: dict) -> list[tuple[str, bool]]:
    plan = read_plan(root, task) if task.get("change") else None
    state = evidence_state(root, task, plan) if plan else {"verify": {}, "review": None}
    out = [("plan approved", approval_problem(root, task) is None)]
    if plan:
        out.append(("implementation", plan["exists"] and plan["tasks_total"] > 0
                    and plan["tasks_done"] == plan["tasks_total"]))
    out += [(f"verify {cmd}", seen == "passed") for cmd, seen in state["verify"].items()]
    if task.get("tier") == MATERIAL:
        out.append(("review", state["review"] == 0))
    out.append(("note", note_ref_problem(task) is None))
    return out


def checkpoint_satisfied(root: str, task: dict, name: str) -> bool | None:
    name = name.strip().lower()
    for n, ok in checkpoints(root, task):
        if n.lower() == name or (name.startswith("verify") and n.lower().startswith(name)):
            return ok
    return None


def record_routing(root: str, key: str, skill: str) -> None:
    def apply(t):
        t["routing"].append({"skill": clip(skill, 80), "ts": now()})
    update_task(root, key, apply)


# ---------------------------------------------------------------------------------------------- scope

TODO_RE = re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
MAX_SCOPE_ITEMS = 20
SCAN_LIMIT = 1_000_000  # untracked files above this size are not scanned for TODOs


def add_note(root: str, key: str, text: str) -> bool | None:
    """Record a discovery that is not part of the task (an unrelated bug, a stale TODO) without acting on it."""
    def apply(t):
        t["notes"] = (t.get("notes", []) + [{"ts": now(), "text": clip(text, 300)}])[-MAX_EVIDENCE:]
        add_history(t, "note", text)
    return update_task(root, key, apply)


def _scope_path(rel: str) -> bool:
    return bool(rel) and not rel.startswith("openspec/") and not _generated(rel)


def _plan_text(root: str, task: dict) -> str:
    d = change_dir(root, task) if task.get("change") else None
    parts = [str(task.get("mission") or "")]
    if d and d.is_dir():
        for p in sorted(d.rglob("*.md"))[:200]:
            parts.append(_md(p))
    return "\n".join(parts)


def scope_report(root: str, task: dict) -> dict:
    """Changed files the plan never names, and TODO-style markers added since the task started. Warnings only: a file
    changed to clear a genuine blocker is legitimate once the plan says so, and nothing here ever blocks."""
    base = task.get("base_commit") or EMPTY_TREE
    tracked = [f for f in (git(root, "diff", "--name-only", "-z", base, "--") or "").split("\0") if _scope_path(f)]
    untracked = [f for f in (git(root, "ls-files", "-z", "--others", "--exclude-standard") or "").split("\0")
                 if _scope_path(f)]
    outside = []
    if task.get("change"):
        plan = _plan_text(root, task)
        for rel in sorted(set(tracked + untracked)):
            parent = rel.rsplit("/", 1)[0] + "/" if "/" in rel else None
            # A directory counts only when the plan names it on its own (`tests/fixtures/`), not as part of a path.
            named_dir = bool(parent) and re.search(re.escape(parent) + r"(?![\w.-])", plan) is not None
            if rel not in plan and os.path.basename(rel) not in plan and not named_dir:
                outside.append(rel)
    todos = []
    current, lineno = None, 0
    for ln in (git(root, "diff", "-U0", "--no-color", base, "--", ".", ":(exclude)openspec") or "").splitlines():
        if ln.startswith("+++ "):
            current = ln[6:] if ln.startswith("+++ b/") else None
        elif ln.startswith("@@"):
            m = HUNK_RE.match(ln)
            lineno = int(m.group(1)) if m else 0
        elif ln.startswith("+") and current:
            if TODO_RE.search(ln) and _scope_path(current):
                todos.append(f"{current}:{lineno}")
            lineno += 1
    for rel in untracked:
        p = Path(root, rel)
        try:
            if p.is_symlink() or p.stat().st_size > SCAN_LIMIT:
                continue
            for i, line in enumerate(p.read_text(errors="strict").splitlines(), 1):
                if TODO_RE.search(line):
                    todos.append(f"{rel}:{i}")
        except (OSError, UnicodeDecodeError):
            continue
    return {"outside_plan": outside[:MAX_SCOPE_ITEMS], "outside_total": len(outside),
            "new_todos": todos[:MAX_SCOPE_ITEMS], "todos_total": len(todos)}


def scope_lines(root: str, task: dict, indent: str = "  ") -> list[str]:
    """Scope warnings for status and completion output; empty when nothing drifted or the check cannot run."""
    try:
        found = scope_report(root, task)
    except Exception:
        return []
    lines = []
    if found["outside_total"]:
        extra = found["outside_total"] - len(found["outside_plan"])
        lines.append(f"{indent}scope warning: changed file(s) the plan never names: {', '.join(found['outside_plan'])}"
                     f"{f' (+{extra} more)' if extra else ''}. If a change is needed for this task, say why in the "
                     f"plan; if not, revert it and record it with `{task_cli()} note {task['key']} \"<what you found>\"`")
    if found["todos_total"]:
        extra = found["todos_total"] - len(found["new_todos"])
        lines.append(f"{indent}scope warning: TODO/FIXME added since the task started: {', '.join(found['new_todos'])}"
                     f"{f' (+{extra} more)' if extra else ''}. Finish it, or record it as a note instead of leaving "
                     "it in the code")
    return lines


# ---------------------------------------------------------------------------------------------- transitions


def completion_problems(root: str, task: dict, plan: dict | None = None, state: dict | None = None) -> list[str]:
    """What the task still lacks to be DONE (transition #11). MATERIAL: current approval, every task checked, each
    declared verification passed on the current code after the last sensitive operation, a verified review with
    Must-fix 0, and a note reference that exists and names the task. STANDARD: declared verifications (if any) and
    the note reference."""
    if task.get("_unknown_schema"):
        return ["the record was written by an unknown schema, so it can never be DONE here; run `groundwork doctor`"]
    problems = [f"ledger: {p}" for p in ledger_problems(root)]
    if task.get("tier") != MATERIAL:
        if task.get("change"):
            problems += checks_problems(root, task, plan=plan)
        problems += outcome_state(root, task, plan)[0]
        why = note_ref_problem(task)
        return problems + ([why] if why else [])
    plan = plan or read_plan(root, task)
    problems += outcome_state(root, task, plan)[0]
    why = approval_problem(root, task)
    if why:
        problems.append(why)
    if not plan["exists"]:
        problems.append(f"no OpenSpec change {plan_rel(root, task)}/ (create it: {openspec_cmd(root, 'new', 'change', task.get('change', ''))})")
    elif plan["tasks_total"] == 0 or plan["tasks_done"] < plan["tasks_total"]:
        problems.append(f"tasks.md: {plan['tasks_done']}/{plan['tasks_total']} tasks checked")
    problems += checks_problems(root, task, plan=plan)
    if acceptance_gated(task, plan):
        problems += completion_acceptance_problems(root, task, plan)
    why = note_ref_problem(task)
    if why:
        problems.append(why)
    return problems


def completion_acceptance_problems(root: str, task: dict, plan: dict) -> list[str]:
    """The rc.2 completion gate: a `## Acceptance` section (or `- none: <reason>`), every item passed, observed or
    owner-waived in its latest valid state, and for each other declared repository its Verification passed and a
    valid review at the merged head's fingerprint."""
    if not plan.get("acceptance_declared"):
        return ["no `## Acceptance` section: list the acceptance tests that prove the workflow in the real "
                "environment (tasks.md or design.md), or `- none: <reason>` when the task has no runtime behaviour"]
    out = acceptance_problems(root, task, plan)
    home_root, home_task = _home(root, task, plan)
    records = _repo_records(home_root, home_task, plan)
    rbs = home_task.get("pr_readbacks", [])
    for repo in plan["outcomes"]["pr_repos"]:
        if repo == plan.get("home"):
            continue
        for broot, btask in records.get(repo, []):
            for pr in btask.get("prs", []):
                if pr.get("repo") != repo or not any(r.get("repo") == repo and r.get("number") == pr.get("number")
                                                     and r.get("merged_at") and r.get("head") == pr.get("head")
                                                     for r in rbs):
                    continue  # not merged yet: the outcome reports it
                fp = commit_fingerprint(broot, pr["head"])
                left = checks_problems(broot, btask, fp=fp, plan=plan, repo=repo) if fp else \
                    [f"the merged head {pr['head'][:12]} cannot be read"]
                out += [f"{repo}#{pr.get('number')}: {p}" for p in left]
    return out


OUTCOME_TEXT = {VERIFIED_OUTCOME: " (verified: every acceptance item proven)",
                EXCEPTIONS: " with exceptions (acceptance waived by the owner, not proven)",
                UNGATED: " without an acceptance gate (plan approved before schema 5; acceptance not checked)"}


def completion_outcome(root: str, task: dict) -> tuple[str | None, list[dict]]:
    """How a task that is about to be DONE was completed, and its waived acceptance items. STANDARD: None."""
    if task.get("tier") != MATERIAL:
        return None, []
    plan = read_plan(root, task)
    if not acceptance_gated(task, plan):
        return UNGATED, []
    waived = [r for r in acceptance_state(root, task, plan) if r["state"] == "waived"]
    return (EXCEPTIONS if waived else VERIFIED_OUTCOME), waived


def complete(root: str, key: str) -> tuple[bool, str]:
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is already {task.get('state')}"
    if task.get("status") == BLOCKED:
        return False, f"{key} is BLOCKED ({clip((task.get('blockers') or [{}])[-1].get('reason'), 160)}); clear the blocker first"
    if task.get("tier") == STANDARD and task.get("status") in (APPROVED, EXECUTING):
        if task.get("status") == APPROVED:
            transition(root, key, EXECUTING, "request", "complete")
        transition(root, key, CHECKING, "completion requested", "complete")
    advance(root, key)
    task = load_task(root, key)
    if task.get("status") != DOCUMENTING:
        problems = completion_problems(root, task) or [f"status is {task.get('status')}, not DOCUMENTING"]
        update_task(root, key, lambda t: add_history(t, "completion-refused", f"{len(problems)} unmet condition(s)"))
        return False, f"{key} is not complete yet ({task.get('status')}):\n" + "\n".join(f"  - {p}" for p in problems)
    outcome, waived = completion_outcome(root, task)
    moved, problems = transition(root, key, DONE, "evidence passed", "complete", outcome=outcome)
    if not moved:
        return False, f"{key} is not complete yet:\n" + "\n".join(f"  - {p}" for p in problems)
    lines = [f"{key} is DONE{OUTCOME_TEXT.get(outcome, '')}."]
    lines += [f"  acceptance {r['id']} waived by the owner: {r['why']}" for r in waived]
    lines += scope_lines(root, task)
    if task.get("tier") == MATERIAL:
        plan = read_plan(root, task)
        lines += [f"  verified: `{cmd}` passed on the final code" for cmd in scoped_verify(plan, scope_repo(root))]
        lines += [f"  acceptance {r['id']}: {r['state']}" for r in acceptance_state(root, task, plan)]
        reviews = [r for r in task.get("reviews", []) if r.get("valid")]
        if reviews:
            lines.append(f"  reviewed: {reviews[-1].get('agent_type')} ({reviews[-1].get('agent_id')}), 0 MUST FIX")
        if not is_archived(root, task):
            lines.append(f"  next: archive the change natively when ready ({openspec_cmd(root, 'archive', task.get('change', ''))})")
    lines.append(f"  note: {task.get('note_ref')}")
    return True, "\n".join(lines)


def run_check(root: str, key: str, argv: list[str]) -> int:
    """`groundwork task check KEY -- CMD`: run a command declared in the task's `## Verification` once, without a
    shell, with standard input, output and error unchanged; record its own exit status; exit with that status."""
    t = load_task(root, key)
    if not t:
        print(f"groundwork: no task {key} in {root}; nothing was run", file=sys.stderr)
        return 2
    plan = read_plan(root, t) if t.get("change") else None
    repo = scope_repo(root)
    declared = next((v for v in (declared_commands(plan, repo) if plan else []) if _split(v) == argv), None)
    item = None if declared is not None or not plan else \
        next((i for i in plan.get("acceptance", []) if i["cmd"] and _split(i["cmd"]) == argv), None)
    elsewhere = None if declared or item or not plan else next(
        (v for v in plan["verify"] if _split(v) == argv), None)
    if item is not None and item["repo"] != repo:
        elsewhere, item = item["cmd"], None
    if argv and elsewhere is not None:
        print(f"groundwork: `{elsewhere}` is declared for another repository's pull request, not for this checkout "
              f"({repo or 'no origin'}); run it from that repository's checkout. Nothing was run or recorded",
              file=sys.stderr)
        return 2
    if argv and item is not None:
        return _run_acceptance(root, t, plan, item, argv)
    if not argv or declared is None:
        print(f"groundwork: `{' '.join(argv)}` is not declared in {key}'s ## Verification or ## Acceptance; nothing "
              "was run or recorded", file=sys.stderr)
        return 2
    try:
        rc = subprocess.run(argv).returncode
    except FileNotFoundError:
        rc = 127
        print(f"groundwork: command not found: {argv[0]}", file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    record_verification(root, key, declared, rc == 0, "" if rc == 0 else f"Exit code {rc}", "runner", rc)
    advance(root, key)
    return rc


def _split(cmd: str) -> list[str] | None:
    try:
        return shlex.split(cmd)
    except ValueError:
        return None


def check(root: str, key: str, external_done: bool = False) -> tuple[bool, str]:
    """`groundwork task check`: advance the task as far as its evidence allows (transitions #3-#10)."""
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if task.get("tier") == STANDARD and task.get("status") in (APPROVED, EXECUTING):
        if task.get("status") == APPROVED:
            transition(root, key, EXECUTING, "request", "check")
        transition(root, key, CHECKING, "check requested", "check")
    if external_done and task.get("status") == AWAITING_EXTERNAL:
        transition(root, key, VERIFYING, "external dependency recorded as done", "check")
    st = advance(root, key)
    task = load_task(root, key)
    left = completion_problems(root, task) if st == DOCUMENTING else checks_problems(root, task) if st in (
        CHECKING, VERIFYING) else outcome_state(root, task)[0] if st == AWAITING_EXTERNAL else []
    return True, f"{key}: {st}" + ("".join(f"\n  - {p}" for p in left) if left else "")


def cancel(root: str, key: str) -> tuple[bool, str]:
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is already {task.get('state')}"
    moved, problems = transition(root, key, CANCELLED_STATUS, "cancelled", "cli")
    return (True, f"{key} cancelled; its approvals are void.") if moved else (False, "; ".join(problems))


def set_blocker(root: str, key: str, reason: str | None, partial: bool = False,
                kind: str = "claude") -> tuple[bool, str]:
    """Record a blocker (transition #12; status BLOCKED, last status kept), or clear it (#13: back to the last
    status, or PLANNING when the approval is no longer current). `partial` also records the outcome PARTIAL;
    `kind` says who the blocker waits on (BLOCKER_KINDS)."""
    if kind not in BLOCKER_KINDS:
        return False, f"a blocker waits on one of {', '.join(BLOCKER_KINDS)}, not {kind!r}"
    task = load_task(root, key)
    if task is None:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is {task.get('status')}"
    if reason:
        if task.get("status") == BLOCKED:
            def more(t):
                t.setdefault("blockers", []).append({"ts": now(), "reason": clip(reason, 300), "kind": kind})
                t["outcome"] = PARTIAL if partial else t.get("outcome")
                add_history(t, "blocked", reason)
            update_task(root, key, more)
            return True, f"{key}: blocker recorded (already BLOCKED)"
        moved, problems = transition(root, key, BLOCKED, reason, "cli", partial=partial, kind=kind)
        if not moved:
            return False, "; ".join(problems)
        if partial:
            update_task(root, key, lambda t: t.update(outcome=PARTIAL))
        return True, f"{key}: BLOCKED ({clip(reason, 120)}); last status {task.get('status')} kept" + \
            ("; outcome PARTIAL" if partial else "")
    if task.get("status") != BLOCKED:
        if task.get("blockers"):
            update_task(root, key, lambda t: (t.update(blockers=[]), add_history(t, "unblocked", "")))
        return True, f"{key}: no blocker to clear"
    back = task.get("blocked_from") or PLANNING
    if approval_problem(root, task) and back not in (PLANNING,):
        back = PLANNING

    def apply(t):
        t["blockers"] = []
        t["status"] = back
        add_history(t, "unblocked", f"BLOCKED → {back}")
    update_task(root, key, apply)
    return True, f"{key}: blocker cleared; status {back}"


# ---------------------------------------------------------------------------------------------- status


def next_action(root: str, task: dict, plan: dict | None = None, state: dict | None = None) -> str:
    key = task["key"]
    if not is_open(task):
        return "none"
    if task.get("status") == BLOCKED or task.get("blockers"):
        return f"blocked: {clip((task.get('blockers') or [{}])[-1].get('reason'), 160)}"
    if task.get("tier") != MATERIAL:
        return f"implement and test; record the note ({task_cli()} note-ref {key} <path>); then: {task_cli()} complete {key}"
    plan = plan or read_plan(root, task)
    ph = phase(root, task, plan)
    if ph == "planning" or task.get("status") == PLANNING:
        return (f"plan it with OpenSpec in {plan_rel(root, task)}/ (proposal, design with a ## Verification "
                "section, specs, tasks), then get the plan approved in Plan mode; implementation starts after "
                "approval")
    if task.get("status") == AWAITING_EXTERNAL:
        left = outcome_state(root, task, plan)[0]
        return f"waiting on the declared outcome: {left[0]}" if left else f"run: {task_cli()} check {key}"
    if ph == "implementing":
        return f"implement the next unchecked task in {plan_rel(root, task)}/tasks.md (/opsx:apply)"
    problems = completion_problems(root, task, plan, state)
    return f"run: {task_cli()} complete {key}" if not problems else problems[0]


def evidence_summary(root: str, task: dict, plan: dict | None = None, state: dict | None = None) -> str:
    ev = task.get("evidence") or {}
    if task.get("tier") != MATERIAL or not task.get("change"):
        return f"{len(ev.get('verifications', []))} check run(s), {len(task.get('reviews', []))} review(s)"
    state = state or evidence_state(root, task, plan)
    passed = sum(1 for v in state["verify"].values() if v == "passed")
    review = "none" if state["review"] is None else f"{state['review']} must-fix"
    return f"verify {passed}/{len(state['verify'])} passed, review {review}" + acceptance_part(root, task, plan)


def acceptance_part(root: str, task: dict, plan: dict | None) -> str:
    """`, accept 5/14 (1 observed, 1 waived, 2 pending, 5 left)` for the evidence line; empty when nothing applies."""
    plan = plan or read_plan(root, task)
    if plan.get("acceptance_none"):
        return ", accept none (" + clip(plan["acceptance_none"], 60) + ")"
    rows = acceptance_state(root, task, plan)
    if not rows:
        return ", accept not declared" if acceptance_gated(task, plan) else ""
    s = acceptance_summary(rows)
    parts = [f"{s[k]} {k}" for k in ("observed", "waived", "failed", "stale", "pending") if s[k]]
    parts += [f"{s['untested']} left"] if s["untested"] else []
    return f", accept {s['resolved']}/{s['total']}" + (f" ({', '.join(parts)})" if parts else "")


WAITING_MAX = 24 * 3600  # a prompt recorded longer ago than this was left by a session that ended


def _waiting_file(session_id: str) -> Path:
    return tasks_root() / "_waiting" / f"{_digest(session_id)}.json"


def set_waiting(session_id: str, agent_id: str, what: str) -> None:
    """A permission prompt is on the owner's screen in this session."""
    path = _waiting_file(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps({"agent_id": agent_id, "what": clip(redact(what), 160), "ts": now()}))
    os.replace(tmp, path)


def clear_waiting(session_id: str, agent_id: str = "") -> None:
    """The session's next event: the prompt was answered. Another agent's event says nothing about it."""
    w = waiting(session_id)
    if w is not None and w.get("agent_id", "") == agent_id:
        with contextlib.suppress(OSError):
            _waiting_file(session_id).unlink()


def waiting(session_id: str) -> dict | None:
    try:
        w = json.loads(_waiting_file(session_id).read_text())
        return w if now() - float(w["ts"]) < WAITING_MAX else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def owner_action(root: str, task: dict) -> str:
    """What only the owner can do next for this task, or "none"."""
    for sid in task.get("sessions", []) if is_open(task) else []:
        w = waiting(sid)
        if w:
            return f"answer the permission prompt: {w.get('what')}"
    st = task.get("status")
    if st == PLANNING and task.get("tier") == MATERIAL:
        return "approve the plan when it is presented in Plan mode"
    if st == BLOCKED:
        last = (task.get("blockers") or [{}])[-1]
        return ("resolve the blocker: " + clip(last.get("reason"), 160)) if last.get("kind") == "owner" else "none"
    if st == AWAITING_EXTERNAL and outcome_state(root, task)[0]:
        return "review and merge the pull request(s), or complete the declared deployment"
    if st in (AWAITING_EXTERNAL, VERIFYING, DOCUMENTING) and task.get("change"):
        plan = read_plan(root, task)
        ready = owner_session(owner_items(root, task, plan)) if acceptance_gated(task, plan) else []
        if ready:
            return f"one test session: {', '.join(ready)} (`{task_cli()} show {task.get('key')}` says what to do)"
    return "none"


def status_lines(root: str, task: dict) -> list[str]:
    """The task's outcome evidence for `status KEY` and `show`: owner action, PRs and read-backs, first-pass failures
    and unknown runs (M3 decisions 2, 3, 5)."""
    lines = [f"  owner action: {owner_action(root, task)}"]
    rbs = task.get("pr_readbacks", [])
    for pr in task.get("prs", []):
        rb = [r for r in rbs if r.get("repo") == pr.get("repo") and r.get("number") == pr.get("number")]
        seen = (f"{rb[-1].get('state')} at {str(rb[-1].get('head'))[:12]}" if rb else "not read back")
        lines.append(f"  PR {pr.get('repo')}#{pr.get('number')} (validated {str(pr.get('head'))[:12]}): {seen}")
    for fp in task.get("first_pass", []):
        what = f"`{fp.get('cmd')}` failed" if fp.get("kind") == "verification" else f"review must-fix {fp.get('must_fix')}"
        lines.append(f"  first pass: {what} at {iso(fp.get('ts'))} (fingerprint {fp.get('fp')})")
    unknown = (task.get("evidence") or {}).get("unattributed", [])
    if unknown:
        lines.append(f"  unknown runs: {len(unknown)} declared run(s) inside compound commands, not counted "
                     f"(use {task_cli()} check {task.get('key')} -- <command>)")
    if task.get("tier") == MATERIAL and is_open(task) and task.get("change") and current_approval(task):
        plan = read_plan(root, task)
        mine = owner_items(root, task, plan)
        if mine:
            lines.append(f"  one test session with the owner, after the merge: {', '.join(r['id'] for r in mine)}")
        if not acceptance_gated(task, plan):
            lines.append("  acceptance gate: not active for this task (its plan was approved before schema 5); "
                         "re-approve the plan to enable it")
    return lines


def acceptance_lines(root: str, task: dict, plan: dict) -> list[str]:
    """The acceptance table for `show`: id · stage · result · when (UTC) · source · what."""
    rows = acceptance_state(root, task, plan)
    out = []
    for r in rows:
        e = r["entry"] or {}
        when = iso(e["ts"]) if e.get("ts") else "-"
        src = {"runner": "command", "observe": "observed (manual)", "owner-cli": "waived by owner"}.get(
            e.get("source"), "-")
        why = f" — {r['why']}" if r["why"] else ""
        out.append(f"  accept {r['id']} ({r.get('req') or '-'}) · {r['stage']} · {r['state']} · {when} · {src} · "
                   f"{clip(r['title'], 70)}{why}")
        if r["by"] == "owner" and r["state"] not in RESOLVED:
            out.append(f"    for the owner: {clip(r['observe'] or r['cmd'], 400)}")
    return out


def acceptance_json(root: str, task: dict, plan: dict | None) -> dict:
    plan = plan or (read_plan(root, task) if task.get("change") else None)
    rows = acceptance_state(root, task, plan) if plan else []
    s = acceptance_summary(rows)
    return {**s, "gated": bool(plan) and acceptance_gated(task, plan),
            "declared": bool(plan and plan.get("acceptance_declared")),
            "none": (plan or {}).get("acceptance_none"),
            "items": [{"id": r["id"], "title": r["title"], "req": r.get("req", ""), "needs": r.get("needs", []),
                       "stage": r["stage"], "by": r["by"], "repo": r["repo"], "kind": r["kind"],
                       "state": r["state"], "why": r["why"], "ts": (r["entry"] or {}).get("ts"),
                       "revision": (r["entry"] or {}).get("revision")} for r in rows]}


def acceptance_report(root: str, task: dict) -> Path:
    """Write ~/.claude/groundwork/reports/<KEY>-acceptance-<YYYY-MM-DD>.md: every item's expected outcome, result,
    evidence, environment, revision and time; waivers with their provenance; outstanding items. Every value is
    redacted; full command output is never stored, so it is never reported."""
    plan = read_plan(root, task) if task.get("change") else {"acceptance": [], "outcomes": {"pr_repos": []}}
    rows = acceptance_state(root, task, plan) if task.get("change") else []

    def cell(v) -> str:
        return redact(clip(str(v if v is not None else ""), 300)).replace("|", "\\|") or "-"
    key = task["key"]
    head = (git(root, "rev-parse", "HEAD") or "").strip()
    lines = [f"# Acceptance report: {key}", "", f"Task: {cell(task.get('title'))}  ",
             f"Status: {task.get('status')}" + (f" ({task.get('outcome')})" if task.get("outcome") else "") + "  ",
             f"Change: {task.get('change') or '-'}  ", f"Repository: {plan.get('home') or scope_repo(root) or '-'}  ",
             f"HEAD: {head or '-'}  ", f"Approval revision: {plan_revision(task, plan) or '-'}  ",
             f"Generated: {iso(now())}", "", "## Pull requests", ""]
    rbs = task.get("pr_readbacks", [])
    for pr in task.get("prs", []):
        rb = [r for r in rbs if r.get("repo") == pr.get("repo") and r.get("number") == pr.get("number")]
        lines.append(f"- {pr.get('repo')}#{pr.get('number')} validated {str(pr.get('head'))[:12]}: " +
                     (f"{rb[-1].get('state')} at {str(rb[-1].get('head'))[:12]}" if rb else "not read back"))
    if not task.get("prs"):
        lines.append("- none recorded")
    lines += ["", "## Results", "", "| ID | Requirement | Item | Stage | Repo | Env | Method | Expected | Result | "
              "Evidence | Revision | Time (UTC) |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        e = r["entry"] or {}
        method = f"`{r['cmd']}`" if r["kind"] == "run" else f"observe: {r['observe']}"
        result = r["state"] + (f" ({r['why']})" if r["why"] else "")
        lines.append("| " + " | ".join(cell(v) for v in (
            r["id"], r.get("req"), r["title"], r["stage"], r["repo"] or "home", r["env"], method, r["expect"] or "-", result,
            e.get("evidence"), str(e.get("revision") or "")[:12], iso(e["ts"]) if e.get("ts") else "")) + " |")
    if plan.get("acceptance_none"):
        lines += ["", f"No acceptance tests: {cell(plan['acceptance_none'])}"]
    lines += ["", "## Waivers", ""]
    waived = [r for r in rows if r["state"] == "waived"]
    lines += [f"- {r['id']}: {cell((r['entry'] or {}).get('reason'))} — by {cell((r['entry'] or {}).get('source'))}"
              f", tty {cell((r['entry'] or {}).get('tty'))}, {iso((r['entry'] or {}).get('ts'))}, approval revision "
              f"{cell((r['entry'] or {}).get('approval'))}" for r in waived] or ["- none"]
    lines += ["", "## Outstanding", ""]
    lines += [f"- {r['id']} ({cell(r['title'])}): {r['state']}" + (f" — {cell(r['why'])}" if r["why"] else "")
              for r in rows if r["state"] not in RESOLVED] or ["- none"]
    path = claude_dir() / "groundwork" / "reports" / f"{key}-acceptance-{datetime.now(timezone.utc):%Y-%m-%d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return path



# ---------------------------------------------------------------------------------------------- workflow steps

STATUS_VERSION = 1
STEP_PHASE = re.compile(r"^##[ \t]+(.+?)[ \t]*#*[ \t]*$")
STEP_LINE = re.compile(r"^[ \t]*-[ \t]*\[([ xX])\][ \t]+(?:(\d+(?:\.\d+)+)\.?[ \t]+)?(.*?)[ \t]*$")
STEP_REPO = re.compile(r"\(repo:[ \t]*([^)\s]+)[ \t]*\)", re.IGNORECASE)
STEP_AFTER = re.compile(r"\(after:[ \t]*([^)]*)\)", re.IGNORECASE)
STEP_OWNER = re.compile(r"\(owner\b[^)]*\)", re.IGNORECASE)
STEP_CMD = re.compile(r"`([^`\n]+)`")
NOT_STEP_SECTIONS = ("verification", "acceptance", "acceptance tests", "outcome")
STEP_DONE = ("REPORTED COMPLETE", "VERIFIED")
STEP_ACTIONS = ("start", "done", "block")


def plan_steps(tasks_text: str) -> list[dict]:
    """The approved workflow: `## N. <phase>` headings and `- [ ] N.M <step>` lines of tasks.md, in order. A step may
    end with `(repo: owner/name)`, `(after: N.M, ...)` and `(owner)`; backticked commands link it to declared checks.
    Headings with no steps (and Verification, Acceptance, Outcome) are not phases. Fenced code is skipped."""
    phases, current, fenced = [], None, False
    for line in tasks_text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        h = STEP_PHASE.match(line)
        if h:
            title = h.group(1)
            m = re.match(r"^(\d+)\.?[ \t]+(.*)$", title)
            if title.strip().lower() in NOT_STEP_SECTIONS:
                current = None
                continue
            current = {"id": m.group(1) if m else str(len(phases) + 1), "title": m.group(2) if m else title,
                       "steps": []}
            phases.append(current)
            continue
        s = STEP_LINE.match(line)
        if not s or line[:1].isspace():
            continue
        if current is None:
            current = {"id": str(len(phases) + 1), "title": "Tasks", "steps": []}
            phases.append(current)
        text = s.group(3)
        after = STEP_AFTER.search(text)
        title = " ".join(STEP_OWNER.sub("", STEP_AFTER.sub("", STEP_REPO.sub("", text))).split())
        current["steps"].append({
            "id": s.group(2) or f"{current['id']}.{len(current['steps']) + 1}", "title": title,
            "done": s.group(1) in "xX", "repo": (STEP_REPO.search(text).group(1).lower() if STEP_REPO.search(text)
                                                else ""),
            "after": [a.strip() for a in (after.group(1).split(",") if after else []) if a.strip()],
            "owner": bool(STEP_OWNER.search(text)), "cmds": [" ".join(c.split()) for c in STEP_CMD.findall(text)]})
    return [p for p in phases if p["steps"]]


def step_ids(steps: list[dict]) -> set[str]:
    return {s["id"] for p in steps for s in p["steps"]}


def _step_state(step: dict, cp: dict | None, verify: dict) -> tuple[str, str]:
    """(state, why) of one step, derived from its checkbox, its checkpoint and its linked checks' evidence."""
    linked = [verify[c] for c in step["cmds"] if c in verify]
    reported = step["done"] or (cp or {}).get("state") == "done"
    if reported:
        if "failed" in linked:
            return "FAILED", "a linked check failed at the current code"
        if linked and all(v == "passed" for v in linked):
            return "VERIFIED", "linked check passed at the current code"
        if "stale" in linked:
            return "STALE", "a linked check passed for older code; re-run it"
        return "REPORTED COMPLETE", "ticked" if step["done"] else "reported done"
    if (cp or {}).get("state") == "running":
        return "RUNNING", ""
    if (cp or {}).get("state") == "blocked":
        return "BLOCKED", (cp or {}).get("reason", "")
    if step["owner"]:
        return "WAITING", "owner action"
    return "PENDING", ""


def _phase_state(states: list[str]) -> str:
    for s in ("RUNNING", "FAILED", "BLOCKED", "STALE"):
        if s in states:
            return s
    if all(s == "VERIFIED" for s in states):
        return "VERIFIED"
    if all(s in STEP_DONE for s in states):
        return "REPORTED COMPLETE"
    if all(s == "WAITING" for s in states):
        return "WAITING"
    return "PENDING"


def step_tree(root: str, task: dict, plan: dict | None = None, state: dict | None = None) -> list[dict]:
    """Phases with their steps, each with a derived state (PENDING, RUNNING, REPORTED COMPLETE, VERIFIED, FAILED,
    STALE, BLOCKED, WAITING), its checkpoint times and agent. Nothing here is stored."""
    plan = plan or (read_plan(root, task) if task.get("change") else None)
    if not plan or not plan.get("exists"):
        return []
    steps = plan_steps(_md(change_dir(root, task) / "tasks.md"))
    if not steps:
        return []
    state = state or (evidence_state(root, task, plan) if task.get("tier") == MATERIAL else {"verify": {}})
    cps = task.get("steps") or {}
    tree = []
    for p in steps:
        rows = []
        for s in p["steps"]:
            cp = cps.get(s["id"])
            st, why = _step_state(s, cp, state.get("verify", {}))
            rows.append({"id": s["id"], "title": s["title"], "repo": s["repo"], "after": s["after"],
                         "owner": s["owner"], "checks": s["cmds"], "state": st, "why": why,
                         "started": (cp or {}).get("started"), "ended": (cp or {}).get("ended"),
                         "agent": (cp or {}).get("agent", "")})
        tree.append({"id": p["id"], "title": p["title"], "state": _phase_state([r["state"] for r in rows]),
                     "steps": rows})
    return tree


def record_step(root: str, task: dict, step: str, action: str, reason: str = "", agent: str = "") -> str | None:
    """Record a step checkpoint (start, done, block). Returns the refusal, or None. Only an approved step id of the
    task's tasks.md is accepted; the checkbox stays the plan's record of completion."""
    if action not in STEP_ACTIONS:
        return f"unknown action {action!r}: use start, done or block"
    plan = read_plan(root, task) if task.get("change") else None
    ids = step_ids(plan_steps(_md(change_dir(root, task) / "tasks.md"))) if plan and plan.get("exists") else set()
    if step not in ids:
        return f"{task['key']} has no step {step} in its tasks.md" + (f" (steps: {', '.join(sorted(ids))})" if ids
                                                                       else "")
    if action == "block" and not reason.strip():
        return "a blocked step needs a reason"

    def apply(t):
        cps = t.setdefault("steps", {})
        cp = dict(cps.get(step) or {})
        ts = now()
        if action == "start":
            cp.update(state="running", started=ts, ended=None, reason="", agent=agent or cp.get("agent", ""))
        elif action == "done":
            cp.update(state="done", ended=ts, started=cp.get("started") or ts)
        else:
            cp.update(state="blocked", reason=clip(reason, 200), ended=None)
        if agent:
            cp["agent"] = clip(agent, 80)
        cps[step] = cp
        add_history(t, "step", f"{step} {action}" + (f": {clip(reason, 120)}" if reason else ""))
    update_task(root, task["key"], apply)
    return None


# Subagent handover (C5): the assignment frame, the HANDOVER RESULT block and step assignment.
HANDOVER_FIELDS = ("status", "step", "deliverables", "files", "verification", "risks", "next")
HANDOVER_STATES = ("completed", "partial", "blocked", "failed")
HANDOVER_LINE = re.compile(r"^\s*[-*]?\s*\**\s*([A-Za-z]+)\s*\**\s*:\s*\**\s*(.*?)\s*$")
ASSIGNED_STEP = re.compile(r"(?im)^\s*\**\s*Step\s*\**\s*:\s*(\d{1,3}\.\d{1,3})\b")
FOLLOW_UP = re.compile(r"^\s*Follow-up:\s*\S.{2,}", re.DOTALL)


def parse_handover(text: str) -> dict | None:
    """The last HANDOVER RESULT block of an agent's final message, or None when it has none."""
    i = (text or "").rfind("HANDOVER RESULT")
    if i < 0:
        return None
    out: dict = {}
    for line in text[i + len("HANDOVER RESULT"):].splitlines()[:40]:
        m = HANDOVER_LINE.match(line)
        if m and m.group(1).lower() in HANDOVER_FIELDS:
            out.setdefault(m.group(1).lower(), clip(m.group(2), 400))
    word = ((out.get("status") or "").lower().split() or [""])[0].strip(".,;")
    out["status"] = word if word in HANDOVER_STATES else "unknown"
    m = re.match(r"(\d{1,3}\.\d{1,3})\b", out.get("step") or "")
    out["step"] = m.group(1) if m else ""
    return out


def assignment_frame(task: dict) -> str:
    return (f"[Groundwork] You work on {task['key']} ({clip(task.get('title'), 80)}) for the main session. Do only "
            "the assignment you were given. End your final message with a HANDOVER RESULT block, one field per line: "
            "Status: completed|partial|blocked|failed; Step: N.M (the tasks.md step, if the assignment names one); "
            "Deliverables; Files; Verification (commands run and their results); Risks; Next. Your verification is "
            "a report: the task's declared checks decide.")


def note_handback(root: str, key: str, agent_id: str, text: str) -> None:
    """What an agent handed back through the hand-back tool, for its handover record."""
    i = text.rfind("HANDOVER RESULT")

    def apply(t):
        a = agent_record(t, agent_id)
        if a is not None and i >= 0:
            a["handback"] = clip(redact(text[i:]), 3000)
    update_task(root, key, apply)


def record_handover(root: str, key: str, agent_id: str, agent_type: str, text: str) -> dict:
    """SubagentStop of a bound non-reviewer agent: its handover (or `unknown` without a block), its step checkpoint."""
    parsed = parse_handover(text)
    h = dict(parsed or {"status": "unknown", "step": ""})
    h.update(agent_id=agent_id, agent_type=clip(agent_type, 80), ts=now(), block=parsed is not None)

    def apply(t):
        t.setdefault("handovers", []).append(h)
        a = agent_record(t, agent_id)
        if a is not None:
            a["stopped"] = h["ts"]
        add_history(t, "handover", f"{agent_type} {agent_id}: {h['status']}" + (f" step {h['step']}" if h["step"]
                                                                                 else ""))
    update_task(root, key, apply)
    if h["step"] and h["status"] in ("completed", "blocked"):
        reason = h.get("risks") or h.get("next") or "reported blocked by the agent"
        why = record_step(root, load_task(root, key), h["step"], "done" if h["status"] == "completed" else "block",
                          reason, agent_type)
        if why:
            h["step_error"] = why
    return h


def handover_note(key: str, h: dict) -> str:
    who = f"{h.get('agent_type') or 'agent'} {h.get('agent_id')}"
    if not h.get("block"):
        return (f"[Groundwork] {key}: {who} finished without a HANDOVER RESULT block; its outcome is unknown. Check "
                "its work before relying on it.")
    step = f", step {h['step']}" if h.get("step") else ""
    err = f" ({h['step_error']})" if h.get("step_error") else ""
    return (f"[Groundwork] {key}: {who} handover: {h['status']}{step}{err}. Its verification is a report; the "
            "declared checks decide.")


def stopped_agent(root: str, agent_id: str) -> dict | None:
    """The record of a finished agent of any task in this repository, or None."""
    for t in load_tasks(root):
        a = agent_record(t, agent_id)
        if a and a.get("stopped"):
            return a
    return None


def assign_step(root: str, task: dict, prompt: str, agent_type: str) -> str:
    """PreToolUse Agent: a prompt naming `Step: N.M` starts that step for the agent type. Returns a note for the main
    session (an unknown step, or a duplicate assignment), else ''."""
    m = ASSIGNED_STEP.search(prompt or "")
    if not m:
        return ""
    step = m.group(1)
    cp = (task.get("steps") or {}).get(step) or {}
    dup = ""
    if cp.get("state") in ("running", "done"):
        who = f" by {cp['agent']}" if cp.get("agent") else ""
        dup = (f"step {step} is already {'running' if cp['state'] == 'running' else 'reported complete'}{who}: a "
               "second agent duplicates that work unless this is a deliberate redo.")
    why = record_step(root, task, step, "start", "", agent_type)
    return why or dup


# Model routing (C6): opt-in profile; reviewers, forks and critical agents always keep the session's model.
ROUTING_VERSION = 1
ROUTING_PROFILES = ("baseline", "hybrid")
HYBRID_MODEL = "sonnet"
CRITICAL_AGENT = re.compile(r"review|secur|architect|plan|audit|debug|incident", re.IGNORECASE)
SMALLER_MODEL = re.compile(r"haiku|sonnet", re.IGNORECASE)
ROUTING_FIELDS = ("session", "tool_use_id", "agent_id", "agent_type", "requested", "decided", "actual", "fork")


def routing_profile() -> tuple[str, str]:
    """(profile, source): GROUNDWORK_ROUTING_PROFILE, else <config>/groundwork/routing.json, else baseline."""
    raw, source = os.environ.get("GROUNDWORK_ROUTING_PROFILE", ""), "env GROUNDWORK_ROUTING_PROFILE"
    if not raw:
        source = "groundwork/routing.json"
        try:
            raw = str(json.loads((claude_dir() / "groundwork" / "routing.json").read_text()).get("profile") or "")
        except (OSError, ValueError, AttributeError):
            raw, source = "", "default"
    raw = raw.strip().lower()
    if raw in ROUTING_PROFILES:
        return raw, source
    return "baseline", (f"{source} (invalid {raw!r}: baseline)" if raw else "default")


def routing_decision(profile: str, agent_type: str, fork: bool = False, model: str = "") -> dict:
    """The model a spawned agent gets under the profile: {"model": name or None (unchanged), "reason"}."""
    if profile != "hybrid":
        return {"model": None, "reason": "baseline profile: the session's model"}
    if fork:
        return {"model": None, "reason": "a fork keeps the session's model"}
    if agent_type in reviewer_types() or CRITICAL_AGENT.search(agent_type or ""):
        return {"model": None, "reason": "a critical agent keeps the session's model"}
    if SMALLER_MODEL.search(model or ""):
        return {"model": None, "reason": "already on a smaller model"}
    return {"model": HYBRID_MODEL, "reason": "hybrid profile: routine agent"}


def record_spawn_routing(rec: dict) -> None:
    out = {k: clip(str(rec[k]), 120) for k in ROUTING_FIELDS if rec.get(k) not in (None, "")}
    out.update(ts=now(), profile=routing_profile()[0])
    path = claude_dir() / "groundwork" / "telemetry" / "routing.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(out, sort_keys=True) + "\n")


def routing_main(argv: list) -> int:
    p = argparse.ArgumentParser(prog="groundwork task routing", description="model routing profile (read-only "
                                "unless --record): the profile, a per-spawn decision, or a spawn record")
    p.add_argument("--json", action="store_true")
    p.add_argument("--agent", metavar="TYPE")
    p.add_argument("--model", default="")
    p.add_argument("--fork", action="store_true")
    p.add_argument("--record", metavar="JSON")
    a = p.parse_args(argv)
    profile, source = routing_profile()
    if a.record is not None:
        try:
            rec = json.loads(a.record)
            if not isinstance(rec, dict):
                raise ValueError("not an object")
        except ValueError as exc:
            print(f"routing --record: {exc}", file=sys.stderr)
            return 2
        record_spawn_routing(rec)
        print(json.dumps({"recorded": True}))
        return 0
    if a.agent is not None:
        print(json.dumps({"version": ROUTING_VERSION, "profile": profile,
                          **routing_decision(profile, a.agent, a.fork, a.model)}))
        return 0
    print(json.dumps({"version": ROUTING_VERSION, "profile": profile, "source": source, "hybrid_model": HYBRID_MODEL,
                      "critical": "reviewer types, forks, and agent types matching " + CRITICAL_AGENT.pattern},
                     sort_keys=True))
    return 0


# Usage (C7): per-turn totals written by the Mod through groundwork_telemetry.py; compactions per task.
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
USAGE_TAIL = 8 * 1024 * 1024


def turn_usage_path() -> Path:
    return claude_dir() / "groundwork" / "telemetry" / "turn_usage.jsonl"


def turn_usage_totals(task: dict) -> dict | None:
    """Token totals of the turns of the task's sessions while it was open, each turn id once; None when none were
    recorded (UNKNOWN). Context occupancy is not usage and is never added in."""
    sessions = set(task.get("sessions") or [])
    path = turn_usage_path()
    if not sessions or not path.is_file():
        return None
    start = float(task.get("created_at") or 0)
    end = float(task.get("completed_at") or now()) + 60
    with open(path, "rb") as fh:
        fh.seek(max(0, path.stat().st_size - USAGE_TAIL))
        lines = fh.read().decode("utf-8", "replace").splitlines()
    seen, tot, turns, models = set(), {f: 0 for f in TOKEN_FIELDS}, 0, set()
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or r.get("kind", "turn") != "turn" or r.get("session") not in sessions:
            continue
        if not start <= float(r.get("ts_epoch") or 0) <= end:
            continue
        ident = (r.get("session"), r.get("turn"))
        if r.get("turn") and ident in seen:
            continue
        seen.add(ident)
        turns += 1
        for f in TOKEN_FIELDS:
            tot[f] += int(r.get(f) or 0)
        if r.get("model"):
            models.add(str(r["model"]))
    return {"turns": turns, **tot, "models": sorted(models)} if turns else None


def record_compaction(root: str, key: str, session_id: str, trigger: str) -> None:
    def apply(t):
        t.setdefault("compactions", []).append({"ts": now(), "session": session_id, "trigger": clip(trigger, 20)})
    update_task(root, key, apply)


def status_json(root: str, task: dict) -> dict:
    """The versioned read-only status projection (`status KEY --json`)."""
    plan = read_plan(root, task) if task.get("change") else None
    state = evidence_state(root, task, plan) if plan and task.get("tier") == MATERIAL else None
    tree = step_tree(root, task, plan, state)
    flat = [s for p in tree for s in p["steps"]]
    done = {s["id"] for s in flat if s["state"] in STEP_DONE}
    blockers = [{"reason": clip(b.get("reason"), 200), "kind": b.get("kind") or "unclassified"}
                for b in (task.get("blockers") or [])] if task.get("status") == BLOCKED else []
    stamps = [float(h.get("ts", 0)) for h in task.get("history", [])] + [float(task.get("created_at", 0))]
    verify = (state or {}).get("verify", {})
    return {
        "version": STATUS_VERSION, "key": task["key"], "title": task.get("title"), "tier": task.get("tier"),
        "status": task.get("status"), "outcome": task.get("outcome"), "phase": phase(root, task, plan),
        "sessions": list(task.get("sessions", [])),
        "tasks": {"done": plan["tasks_done"], "total": plan["tasks_total"]} if plan else None,
        "steps": tree, "active": [s["id"] for s in flat if s["state"] == "RUNNING"],
        "ready": [s["id"] for s in flat if s["state"] == "PENDING" and all(a in done for a in s["after"])],
        "counts": {"total": len(flat), "done": len(done), "remaining": len(flat) - len(done)},
        "blockers": blockers, "owner_action": owner_action(root, task),
        "verification": {"passed": sum(1 for v in verify.values() if v == "passed"), "total": len(verify),
                         "commands": verify},
        "review": None if not state or state.get("review") is None else {"must_fix": state["review"]},
        "prs": [{"repo": p.get("repo"), "number": p.get("number"), "head": p.get("head")} for p in task.get("prs", [])],
        "evidence": evidence_summary(root, task, plan, state) if plan else evidence_summary(root, task),
        "next": next_action(root, task, plan, state), "acceptance": acceptance_json(root, task, plan),
        "elapsed_s": round(now() - float(task.get("created_at") or now())), "updated": iso(max(stamps)),
        "eta": None, "usage": task_usage(task),
    }


def task_usage(task: dict) -> dict | None:
    """Turn usage of the task's sessions (None = UNKNOWN)."""
    return turn_usage_totals(task)


def step_lines(tree: list[dict]) -> list[str]:
    """The terminal step tree for `status KEY` (the fallback when no pane is available)."""
    if not tree:
        return []
    flat = [s for p in tree for s in p["steps"]]
    done = sum(1 for s in flat if s["state"] in STEP_DONE)
    out = [f"  steps: {done}/{len(flat)} done"]
    for p in tree:
        out.append(f"  {p['id']}. {clip(p['title'], 70)} · {p['state']}")
        for s in p["steps"]:
            extra = f" — {s['why']}" if s["why"] and s["state"] not in ("REPORTED COMPLETE",) else ""
            repo = f" [{s['repo']}]" if s["repo"] else ""
            out.append(f"    {s['id']} {s['state']}  {clip(s['title'], 70)}{repo}{extra}")
    return out


def render(root: str, task: dict, detail: bool = False) -> str:
    """Task, phase, progress, evidence, next action."""
    plan = read_plan(root, task) if task.get("change") else None
    # One fingerprint per render: it is the expensive part (git hashes changed files).
    state = evidence_state(root, task, plan) if plan and task.get("tier") == MATERIAL else None
    progress = f" · {plan['tasks_done']}/{plan['tasks_total']} tasks" if plan and plan["exists"] else ""
    outcome = f" ({task.get('outcome')})" if task.get("outcome") else ""
    lines = [f"{task['key']}  {task.get('title')}" + (f"  (follows {task['follows']})" if task.get("follows") else ""),
             f"  {task.get('status')}{outcome} · {phase(root, task, plan)}{progress} · evidence: "
             f"{evidence_summary(root, task, plan, state)}",
             f"  next: {next_action(root, task, plan, state)}"]
    if not detail:
        return "\n".join(lines)
    risk = task.get("risk") or {}
    lines.insert(1, f"  {task.get('tier')}, risk {risk.get('level')}" +
                 (f" ({', '.join(risk.get('categories', []))})" if risk.get("categories") else ""))
    a = current_approval(task)
    if a:
        why = approval_problem(root, task)
        lines.append(f"  approval: {a.get('source')} at {iso(a.get('ts'))}" + (f" — {why}" if why else " — current"))
    if task.get("note_ref"):
        lines.append(f"  note: {task['note_ref']}")
    if plan:
        lines.append(f"  plan: {plan_rel(root, task)}/")
        lines += [f"  verify: `{cmd}` — {seen}" for cmd, seen in (state or evidence_state(root, task, plan))["verify"].items()]
        lines += acceptance_lines(root, task, plan)
        lines += [f"  plan problem: {p}" for p in plan["problems"]]
    ev = task.get("evidence") or {}
    if task.get("reviews"):
        r = task["reviews"][-1]
        lines.append(f"  review: {r.get('agent_type')} — must-fix {r.get('must_fix')} at {iso(r.get('ts'))}" +
                     ("" if r.get("valid") else f" — not valid: {r.get('reason')}"))
    if ev.get("operations"):
        op = ev["operations"][-1]
        lines.append(f"  last sensitive operation: {op.get('cmd')} at {iso(op.get('ts'))}")
    lines += status_lines(root, task)
    if is_open(task):
        lines += scope_lines(root, task)
    if task.get("notes"):
        lines.append("  notes (recorded, not acted on):")
        lines += [f"    {iso(n.get('ts'))}  {n.get('text')}" for n in task["notes"][-8:]]
    if task.get("checklist") and is_open(task):
        lines.append("  intake checklist (settle each in the plan):")
        lines += [f"    - {c}" for c in task["checklist"]]
    if task.get("history"):
        lines.append("  history:")
        lines += [f"    {iso(h.get('ts'))}  {h.get('event')}  {h.get('detail', '')}" for h in task["history"][-8:]]
    return "\n".join(lines)


def open_task_lines(cwd: str, limit: int = 700) -> list[str]:
    """Compact lines for the SessionStart snapshot: every open task in this repository's ledger."""
    root = repo_root(cwd)
    if not root:
        return []
    tasks = open_tasks(root)
    if not tasks:
        return []
    tasks.sort(key=lambda t: (t.get("tier") != MATERIAL, -float(t.get("created_at", 0))))
    lines = [f"open tasks (Groundwork task ledger; details: {task_cli()} show <KEY>):"]
    used = len(lines[0])
    for i, t in enumerate(tasks):
        plan = read_plan(root, t) if t.get("change") else None
        state = evidence_state(root, t, plan) if plan and t.get("tier") == MATERIAL else None
        progress = f" {plan['tasks_done']}/{plan['tasks_total']}" if plan and plan["exists"] else ""
        row = (f"  {t['key']} [{phase(root, t, plan)}{progress}] {clip(t.get('title'), 60)} · evidence: "
               f"{evidence_summary(root, t, plan, state)} · next: {clip(next_action(root, t, plan, state), 200)}")
        if used + len(row) > limit:
            lines.append(f"  … {len(tasks) - i} more ({task_cli()} list)")
            break
        lines.append(row)
        used += len(row)
    return lines


# ---------------------------------------------------------------------------------------------- CLI


def _all_roots() -> list[str]:
    roots = []
    if tasks_root().is_dir():
        for d in sorted(tasks_root().iterdir()):
            try:
                roots.append(json.loads((d / "repo.json").read_text())["root"])
            except Exception:
                continue
    return roots


def guard_main(argv: list[str]) -> int:
    """`groundwork task guard prepare KEY -- CMD` and `guard run KEY ID` (groundwork_destructive)."""
    import groundwork_destructive as destructive
    usage = "usage: groundwork task guard prepare KEY -- COMMAND | groundwork task guard run KEY ID"
    root = repo_root(os.getcwd())
    key = argv[1].upper() if len(argv) > 1 else ""
    ok = argv[:1] == ["prepare"] and argv[2:3] == ["--"] and len(argv) > 3 or argv[:1] == ["run"] and len(argv) == 3
    if not ok or not KEY_SAFE.match(key):
        print(usage, file=sys.stderr)
        return 2
    task = load_task(root, key) if root else None
    if not task or not is_open(task):
        print(f"no open task {key} in this repository's ledger", file=sys.stderr)
        return 2
    try:
        if argv[0] == "run":
            rc = destructive.run(tasks_root(), key, argv[2], bool(os.environ.get("CLAUDECODE")))
            update_task(root, key, lambda t: add_history(t, "guard-run", f"{argv[2]} exit {rc}"))
            return rc
        rec = destructive.prepare(tasks_root(), claude_dir(), key, argv[3:], os.getcwd())
    except destructive.Refused as exc:
        print(f"groundwork: refused: {exc}.", file=sys.stderr)
        return 2
    update_task(root, key, lambda t: add_history(t, "guard-prepared", f"{rec['id']}: {' '.join(rec['argv'])}"))
    print(f"Prepared {rec['id']}: {' '.join(rec['argv'])}")
    for name in rec["targets"]:
        print(f"  target: {name}")
    print(f"  backup: {rec['backup']['path']} (checked)" if rec["backup"] else "  backup: not needed, nothing exists only here")
    print(f"Nothing has run yet. To ask the owner and run it: {task_cli()} guard run {key} {rec['id']}")
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["routing"]:
        return routing_main(argv[1:])
    if argv[:1] == ["check"] and "--" in argv:
        head, cmd = argv[:argv.index("--")], argv[argv.index("--") + 1:]
        root = repo_root(os.getcwd())
        if len(head) != 2 or not KEY_SAFE.match(head[1].upper()) or not root:
            print("usage: groundwork task check KEY -- COMMAND (inside the task's repository)", file=sys.stderr)
            return 2
        return run_check(root, head[1].upper(), cmd)
    if argv[:1] == ["guard"]:
        return guard_main(argv[1:])
    p = argparse.ArgumentParser(prog="groundwork task", description="Groundwork task tracking around native "
                                "OpenSpec: intake, status, evidence and evidence-based completion.")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("list", help="open tasks in this repository (--all: every repository, every state)")
    s.add_argument("--all", action="store_true")
    s = sub.add_parser("status", help="open tasks, or one task's status, steps and checkpoints")
    s.add_argument("key", nargs="?")
    s.add_argument("--json", action="store_true", help="the versioned read-only status projection of KEY (without "
                   "KEY: of the task this worktree or --session is bound to)")
    s.add_argument("--session", metavar="ID", help="with --json and no KEY: the open task linked to this session "
                   "(no fallback to this worktree's task)")
    s.add_argument("--cwd", metavar="DIR", help="resolve the repository from DIR instead of the working directory")
    s = sub.add_parser("step", help="record a workflow step checkpoint: start, done or block (with a reason)")
    s.add_argument("key")
    s.add_argument("step")
    s.add_argument("action", choices=STEP_ACTIONS)
    s.add_argument("reason", nargs="*")
    s = sub.add_parser("show", help="one task in full")
    s.add_argument("key")
    s = sub.add_parser("intake", help="record a task from a description (normally done by the prompt hook)")
    s.add_argument("text", nargs="+")
    s = sub.add_parser("complete", help="complete a task (MATERIAL: on evidence)")
    s.add_argument("key")
    s = sub.add_parser("cancel", help="drop a task")
    s.add_argument("key")
    s = sub.add_parser("block", help="record a blocker: status BLOCKED, last status kept (or --clear)")
    s.add_argument("key")
    s.add_argument("reason", nargs="*")
    s.add_argument("--clear", action="store_true")
    s.add_argument("--partial", action="store_true", help="also record the outcome PARTIAL")
    s.add_argument("--on", choices=BLOCKER_KINDS, default="claude",
                   help="who the blocker waits on: owner, external (another team or service) or claude (default)")
    s = sub.add_parser("check", help="advance the task as far as its evidence allows; `check KEY -- CMD` runs a "
                       "declared verification command and records its exit status")
    s.add_argument("key")
    s.add_argument("--external-done", action="store_true", help="the declared external step (PR merge) happened")
    s.add_argument("--observe", metavar="ID", help="record an observation for an `observe:` acceptance item (runs "
                   "nothing); needs --evidence")
    s.add_argument("--evidence", metavar="TEXT", help="the observation's source (URL, log query, command and line) "
                   "and what was seen")
    s = sub.add_parser("waive", help="owner only, from the owner's own terminal: waive an acceptance item with a reason")
    s.add_argument("key")
    s.add_argument("item")
    s.add_argument("reason", nargs="+")
    s = sub.add_parser("acceptance-report", help="write the task's redacted acceptance report under "
                       "groundwork/reports/")
    s.add_argument("key")
    s = sub.add_parser("note-ref", help="record the task note that completion requires")
    s.add_argument("key")
    s.add_argument("path")
    s = sub.add_parser("approve", help="owner only, from the owner's own terminal: approve the task's current plan")
    s.add_argument("key")
    s.add_argument("--revoke", action="store_true")
    s.add_argument("--exception", metavar="COMMAND", help="instead of approving the plan: let this exact command, "
                   "which the GCP policy refuses, run once in this folder (Claude Code still asks)")
    s = sub.add_parser("note", help="record an unrelated discovery against a task without acting on it")
    s.add_argument("key")
    s.add_argument("text", nargs="+")
    sub.add_parser("routing", help="model routing profile: --json, --agent TYPE [--model M] [--fork], --record JSON",
                   add_help=False)
    sub.add_parser("guard", help="destructive command: `guard prepare KEY -- CMD` fixes the targets and backs up, "
                   "`guard run KEY ID` asks and runs it once", add_help=False)
    sub.add_parser("vaults", help="read-only: the configured note vaults and the vaults Obsidian has registered")
    s = sub.add_parser("fingerprint", help="the content fingerprint and HEAD commit a reviewer reports as 'Reviewed:'")
    s.add_argument("--commit", metavar="REV", help="the fingerprint of a commit's content instead of the working tree")
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 0
    if a.cmd == "vaults":
        print("\n".join(vaults_report()))
        return 0
    if a.cmd == "fingerprint":
        root = repo_root(os.getcwd())
        if not root:
            print("not inside a git repository", file=sys.stderr)
            return 2
        if a.commit:
            fp = commit_fingerprint(root, a.commit)
            if not fp:
                print(f"fingerprint unavailable: {a.commit} is not a readable commit", file=sys.stderr)
                return 1
            print(f"fingerprint: {fp}")
            print(f"commit: {(git(root, 'rev-parse', a.commit) or '').strip()}")
            return 0
        fp = fingerprint(root, {})
        if fp.startswith("unavailable-"):
            print("fingerprint unavailable: git could not hash the working tree", file=sys.stderr)
            return 1
        print(f"fingerprint: {fp}")
        print(f"head: {(git(root, 'rev-parse', 'HEAD') or '').strip() or 'none'}")
        print(f"A reviewer ends its result with a REVIEW RESULT block that includes 'Reviewed: {fp}'.")
        return 0
    if a.cmd == "list" and a.all:
        found = False
        for root in _all_roots():
            tasks = load_tasks(root)
            if tasks:
                found = True
                print(f"# {root}")
                for t in tasks:
                    print(f"  {t['key']}  {t.get('tier')}  {t.get('state')}  {t.get('title')}")
        if not found:
            print("no tasks recorded")
        return 0
    if a.cmd == "status" and a.cwd:
        if not os.path.isdir(a.cwd):
            print(f"no directory {a.cwd}", file=sys.stderr)
            return 2
        os.chdir(a.cwd)
    root = repo_root(os.getcwd())
    if not root:
        print("not inside a git repository: tasks are recorded per repository", file=sys.stderr)
        return 2
    if a.cmd == "status" and a.json and not a.key:
        if a.session:
            mine = [x for x in open_tasks(root) if a.session in x.get("sessions", [])]
            t = max(mine, key=lambda x: float(x.get("created_at", 0)), default=None)
        else:
            t = bound_task(root)
        if not t:
            print(f"no task bound to this worktree{' or session' if a.session else ''} in {root}", file=sys.stderr)
            return 1
        print(json.dumps(status_json(root, t), indent=2, sort_keys=True))
        return 0
    if a.cmd == "step":
        key = a.key.upper()
        t = load_task(root, key) if KEY_SAFE.match(key) else None
        if not t:
            print(f"no task {key} in {root}", file=sys.stderr)
            return 1
        why = record_step(root, t, a.step, a.action, " ".join(a.reason))
        if why:
            print(why, file=sys.stderr)
            return 2
        print(f"{key} step {a.step}: {a.action}")
        return 0
    if a.cmd == "status" and a.key:
        key = a.key.upper()
        t = load_task(root, key) if KEY_SAFE.match(key) else None
        if not t:
            print(f"no task {key} in {root}", file=sys.stderr)
            return 1
        if a.json:
            print(json.dumps(status_json(root, t), indent=2, sort_keys=True))
            return 0
        print(render(root, t))
        print("\n".join(status_lines(root, t)))
        tree = step_lines(step_tree(root, t))
        if tree:
            print("\n".join(tree))
        for name, ok in checkpoints(root, t):
            print(f"  [{'x' if ok else ' '}] {key}: {name}")
        return 0
    if a.cmd in ("list", "status"):
        tasks = open_tasks(root)
        print("\n".join(render(root, t) for t in tasks) if tasks else f"no open tasks in {root}")
        return 0
    if a.cmd == "intake":
        res = intake(os.getcwd(), " ".join(a.text), "cli")
        if not res:
            print("not recognised as an engineering task (no ticket key or action verb, or phrased as a question)")
            return 1
        for t in res["tasks"]:
            print(("recorded " if res["action"] == "created" else "already recorded ") + t["key"])
            print(render(root, t, detail=True))
        return 0
    key = a.key.upper()
    if not KEY_SAFE.match(key):
        print(f"not a task key: {key}", file=sys.stderr)
        return 2
    if a.cmd == "show":
        t = load_task(root, key)
        if not t:
            print(f"no task {key} in {root}", file=sys.stderr)
            return 1
        print(render(root, t, detail=True))
        return 0
    if a.cmd == "note":
        ok = add_note(root, key, " ".join(a.text)) is not None
        msg = f"{key}: note recorded (not a task; nothing was changed)" if ok else f"no task {key} in this repository's ledger"
    elif a.cmd == "complete":
        ok, msg = complete(root, key)
    elif a.cmd == "cancel":
        ok, msg = cancel(root, key)
    elif a.cmd == "check" and (a.observe or a.evidence):
        if not (a.observe and a.evidence):
            print("--observe ID and --evidence TEXT go together", file=sys.stderr)
            return 2
        ok, msg = observe(root, key, a.observe, a.evidence)
    elif a.cmd == "check":
        ok, msg = check(root, key, a.external_done)
    elif a.cmd == "acceptance-report":
        t = load_task(root, key)
        if not t:
            print(f"no task {key} in {root}", file=sys.stderr)
            return 1
        ok, msg = True, f"acceptance report written: {acceptance_report(root, t)}"
    elif a.cmd == "waive":
        if os.environ.get("CLAUDECODE"):
            print("waive runs only in the owner's own terminal, not inside a Claude Code session", file=sys.stderr)
            return 2
        ok, msg = waive(root, key, a.item, " ".join(a.reason))
    elif a.cmd == "note-ref":
        ok, msg = set_note_ref(root, key, a.path)
    elif a.cmd == "approve":
        if os.environ.get("CLAUDECODE"):
            print("approve runs only in the owner's own terminal, not inside a Claude Code session", file=sys.stderr)
            return 2
        if a.exception is not None and not a.revoke:
            ok, msg = add_exception(root, key, a.exception, os.getcwd())
        else:
            ok, msg = revoke_approval(root, key, "owner-cli") if a.revoke else record_approval(root, key, "owner-cli")
    else:
        if not a.clear and not a.reason:
            print("give a reason, or --clear", file=sys.stderr)
            return 2
        ok, msg = set_blocker(root, key, None if a.clear else " ".join(a.reason), a.partial, a.on)
    print(msg, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
