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
                 current code, and a review with zero MUST FIX
There is no approval code and no scope gate: plans and implementation can change at any time. Sensitive actions
ask the user through Claude Code's own permission prompt (groundwork_task_gate.py).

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

SCHEMA = 2
MATERIAL, STANDARD = "MATERIAL", "STANDARD"
OPEN, COMPLETE, CANCELLED = "open", "complete", "cancelled"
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


def repo_key(root: str) -> str:
    """Same scheme as groundwork_session_snapshot.investigation_path(): <slug>-<sha256(root)[:10]>."""
    root = os.path.abspath(root)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", os.path.basename(root.rstrip("/"))).strip("-").lower() or "repo"
    return f"{slug}-{hashlib.sha256(root.encode('utf-8')).hexdigest()[:10]}"


def ledger_dir(root: str) -> Path:
    return tasks_root() / repo_key(root)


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


class LedgerBusy(Exception):
    """The ledger lock was not free within the wait allowed."""


@contextlib.contextmanager
def locked(root: str, wait: float | None = None):
    """Serialise read-modify-write of one repository's ledger (parallel tool calls fire hooks in parallel). With
    `wait`, give up after that many seconds (LedgerBusy) instead of waiting without limit."""
    d = ledger_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    fh = open(d / ".lock", "a")
    try:
        if fcntl and wait is None:
            fcntl.flock(fh, fcntl.LOCK_EX)
        elif fcntl:
            deadline = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise LedgerBusy(str(d))
                    time.sleep(0.05)
        yield
    finally:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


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
    return data if isinstance(data, dict) and data.get("key") == key else None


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
    task["updated_at"] = now()
    task["history"] = task.get("history", [])[-MAX_HISTORY:]
    repo_meta = ledger_dir(root) / "repo.json"
    if not repo_meta.exists():
        _write_json(repo_meta, {"root": os.path.abspath(root)})
    _write_json(task_file(root, task["key"]), task)


def add_history(task: dict, event: str, detail: str = "") -> None:
    task.setdefault("history", []).append({"ts": now(), "event": event, "detail": clip(detail, 300)})


def update_task(root: str, key: str, fn, wait: float | None = None):
    """Locked load -> fn(task) -> save. Returns True, or None when the task does not exist. With `wait`, raises
    LedgerBusy after that many seconds instead of waiting without limit."""
    with locked(root, wait=wait):
        task = load_task(root, key)
        if task is None:
            return None
        fn(task)
        save_task(root, task)
        return True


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


NON_PROD_RE = re.compile(r"(?<![a-z0-9])non[-\s]?prod(?:uction)?(?![a-z0-9])")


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
    lower_no_nonprod = NON_PROD_RE.sub(" ", lower)
    categories, signals = [], []
    for cat, phrases in RISK_SIGNALS.items():
        scanned = lower_no_nonprod if cat == "production" else lower
        hits = [p for p in phrases if _has(scanned, p)]
        if hits:
            categories.append(cat)
            signals.extend(h for h in hits if h not in signals)
    if question:
        return {"kind": "question", "keys": keys, "categories": categories}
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


def ensure_openspec_change(root: str, change: str) -> str:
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
                           timeout=OPENSPEC_TIMEOUT, stdin=subprocess.DEVNULL)
        r = subprocess.run([exe, "new", "change", change] + (["--store", store] if store else []), cwd=root,
                           capture_output=True, text=True, timeout=OPENSPEC_TIMEOUT, stdin=subprocess.DEVNULL)
    except Exception as exc:
        return f"not created: {clip(exc, 160)}"
    if target.is_dir():
        return "created"
    return "not created: " + clip((r.stderr or r.stdout or "openspec new change failed").strip(), 200)


def intake(cwd: str, text: str, session_id: str = "") -> dict | None:
    """Classify a prompt and record a task when it is engineering work. Never blocks anything.

    Returns {"action": "created"|"existing", "tasks": [...], "root": root, "openspec": status} or None."""
    root = repo_root(cwd)
    if not root:
        return None
    cls = classify(text)
    if cls is None and (text or "").strip()[:1] in ("/", "<", "!"):
        return None
    existing = [t for t in (load_task(root, k) for k in find_keys(text or "")) if t]
    is_task = bool(cls) and cls["kind"] == "task"
    if is_task:
        # A prompt in an open workflow's worktree is part of that workflow: a second task would put an OpenSpec change
        # in the pull request's repository.
        flow = next((t for t in open_tasks(root) if isinstance(t.get("workflow"), dict) and
                     os.path.realpath(str(t["workflow"].get("cwd") or os.sep)) == os.path.realpath(root)), None)
        if flow:
            return {"action": "existing", "tasks": [flow], "root": root, "suppressed": True}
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
        # An open key the prompt names as the work wins over one it only mentions, wherever each appears.
        intended = [k for k in opened if names_work(text, k)]
        primary = next((k for k in new if work_key(text, k)), None) or next(iter(intended), None) or \
            next(iter(opened), None) or next((k for k in closed if work_key(text, k)), None) or \
            next(iter(new), None) or cls["keys"][0]
    current = load_task(root, primary) if primary else None
    # An open ticket the prompt only mentions ("the same way as in COR-5") is not the work: the prompt is routed as
    # keyless work, so it neither selects nor escalates that ticket.
    mention = bool(is_task and current and is_open(current) and not names_work(text, current["key"]))
    if mention:
        fresh = next((k for k in cls["keys"] if load_task(root, k) is None), None)
        primary, current = fresh, None  # a new key next to the mentioned ticket is the work; else keyless
        mention = fresh is None
    if is_task and current and is_open(current) and current.get("tier") == STANDARD and cls["tier"] == MATERIAL \
            and cls.get("action") and not current.get("workflow"):  # a workflow task keeps its own evidence rules
        res = _escalate(root, current, cls, text)
        if not select_task(root, current["key"], session_id) and session_id not in UNBOUND_SESSIONS:
            res = {**(res or {"action": "existing", "tasks": [current], "root": root}), "select_failed": current["key"],
                   "select_instance": current.get("created_at")}
        return res
    # A closed ticket opens a fresh task only when the prompt names it as the work and asks for work that is not
    # native OpenSpec housekeeping ("archive the COR-1 change" is about the finished task, found in the live run).
    reopen = bool(current) and not is_open(current) and bool(cls and cls.get("action")) and \
        work_key(text, primary) and not housekeeping(text)
    if not is_task or (current and not reopen):
        failed = None
        if is_task and current and is_open(current):  # the prompt names this open ticket as the work
            if not select_task(root, current["key"], session_id) and session_id not in UNBOUND_SESSIONS:
                failed = current["key"]
        if failed:
            return {"action": "existing", "tasks": existing or [current], "root": root, "select_failed": failed,
                    "select_instance": current.get("created_at")}
        return {"action": "existing", "tasks": existing, "root": root} if existing else None
    if cls["tier"] == STANDARD and (mention or not cls["keys"]):
        # untracked STANDARD work stays lightweight; a ticket key that names the work is what asks for tracking
        return {"action": "existing", "tasks": existing, "root": root} if existing else None
    if mention or not cls["keys"]:
        # Keyless MATERIAL work in a session already bound to its keyless STANDARD task is that task, escalated.
        # A keyless prompt while a MATERIAL task is open is almost always more of that task (an answer, a revision),
        # so escalation applies only when no MATERIAL task is open: one piece of work never becomes two.
        active = [t for t in open_tasks(root) if t.get("tier") == MATERIAL]
        mine = bound_task(root, session_id)
        if not active and mine and mine.get("origin") == "first-change" and mine.get("tier") == STANDARD \
                and not mine.get("workflow") and cls.get("action"):
            res = _escalate(root, mine, cls, text)
            set_active(root, session_id, mine["key"])
            return res
        if active:
            return {"action": "existing", "tasks": active, "root": root, "suppressed": True}
    with locked(root):
        key = primary or next_gw_key(root)
        current = load_task(root, key)
        if current and not is_open(current):
            # Follow-up work on a closed ticket is a new task: keep the old record under a name never loaded as a task.
            os.replace(task_file(root, key), ledger_dir(root) / f"{key}.closed-{int(now())}.json")
        elif current:  # created concurrently
            return {"action": "existing", "tasks": [current], "root": root}
        title = (current or {}).get("title") or title_of(text, [key])  # a follow-up keeps the ticket's title
        task = {
            "schema": SCHEMA, "key": key, "title": title, "mission": clip(text, MAX_MISSION),
            "tier": cls["tier"], "risk": {"level": cls["level"], "categories": cls["categories"],
                                          "signals": cls["signals"]},
            "checklist": cls["checklist"], "repo_root": os.path.abspath(root), "session_id": session_id,
            "sessions": [] if session_id in UNBOUND_SESSIONS else [session_id], "branch": current_branch(root),
            "state": OPEN,
            "created_at": now(), "blockers": [],
            "evidence": {"verifications": [], "reviews": [], "operations": [], "last_op_ts": 0},
        }
        status = None
        if cls["tier"] == MATERIAL:
            task["change"] = _new_change_name(root, key, title)
            status = ensure_openspec_change(root, task["change"])
            task["openspec_intake"] = status
        head = (git(root, "rev-parse", "HEAD") or "").strip()
        task["base_commit"] = head or EMPTY_TREE
        add_history(task, "intake", f"{task['tier']} task recorded from a prompt")
        save_task(root, task)
        set_active(root, session_id, key)
    return {"action": "created", "tasks": [task], "root": root, "openspec": status}


def _new_change_name(root: str, key: str, title: str) -> str:
    changes = changes_root(root)

    def taken(candidate: str) -> bool:  # live, or archived by an earlier task (change_dir would resolve to it)
        return (changes / candidate).exists() or any((changes / "archive").glob(f"????-??-??-{candidate}"))
    name, n = openspec_location(root)[2] + change_name(key, title), 1  # store mode: "<repo key>-" prefix
    while taken(name if n == 1 else f"{name}-{n}"):
        n += 1  # never adopt a directory an earlier (closed) task or another change already owns
    return name if n == 1 else f"{name}-{n}"


def _escalate(root: str, task: dict, cls: dict, text: str) -> dict:
    """An open STANDARD task whose key returns with MATERIAL signals becomes MATERIAL and gets an OpenSpec change."""
    with locked(root):
        t = load_task(root, task["key"])
        if not t or t.get("tier") != STANDARD or not is_open(t):
            return {"action": "existing", "tasks": [t] if t else [], "root": root}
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


def verification_entries(text: str) -> list[str]:
    """The commands listed under `## Verification` headings in one artifact."""
    found = []
    for m in VERIFY_HEADING.finditer(text):
        nxt = ANY_HEADING.search(text, m.end())
        found += COMMAND_LINE.findall(text[m.end():nxt.start() if nxt else len(text)])
    return found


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


def change_dir(root: str, task: dict) -> Path:
    """The task's OpenSpec change directory; after a native `openspec archive` it is the archived copy."""
    name = task.get("change", "")
    changes = changes_root(root)
    live = changes / name
    if not name or live.is_dir():
        return live
    archived = sorted((changes / "archive").glob(f"????-??-??-{name}"))
    return archived[-1] if archived else live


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


def read_plan(root: str, task: dict) -> dict:
    """What tracking needs from the native OpenSpec change: task progress and the declared verification commands,
    read fresh every time, so the plan can be revised whenever the user wants."""
    d = change_dir(root, task)
    tasks_text = _md(d / "tasks.md")
    verify, problems, sources = [], [], {}
    for name in ("proposal.md", "design.md", "tasks.md"):
        for cmd in verification_entries(tasks_text if name == "tasks.md" else _md(d / name)):
            cmd = " ".join(cmd.split())
            if PLACEHOLDER.search(cmd):
                problems.append(f"verification `{cmd}` ({name}) contains a placeholder; write the exact command "
                                "that will be run")
            elif not _simple_command(cmd):
                problems.append(f"verification `{cmd}` ({name}) must be one simple command (no &&, ||, ;, |, "
                                "redirection or command substitution); list each command on its own line")
            elif len(cmd) >= 3 and cmd not in verify:
                verify.append(cmd)
                sources[cmd] = name
    return {"exists": bool(task.get("change")) and d.is_dir(), "verify": verify, "problems": problems,
            "sources": sources, "tasks_total": len(CHECKBOX_ANY.findall(tasks_text)),
            "tasks_done": len(CHECKBOX_DONE.findall(tasks_text))}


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
    if not tree:
        return "unavailable-" + os.urandom(8).hex()
    return hashlib.sha256("\0".join([tree, *sorted(big)]).encode()).hexdigest()[:16] if big else tree[:16]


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
    return tree[:16] or None


def record_verification(root: str, key: str, cmd: str, ok: bool, detail: str = "", receipt: dict | None = None) -> None:
    def apply(t):
        ev = t.setdefault("evidence", {})
        entry = {"cmd": cmd, "ok": bool(ok), "ts": now(), "fp": fingerprint(root, t), "detail": clip(detail, 200)}
        if receipt:  # the tool result this verification was read from
            entry["receipt"] = {"status": receipt.get("status"), "fp": (receipt.get("revision") or {}).get("fp")}
        ev["verifications"] = (ev.get("verifications", []) + [entry])[-MAX_EVIDENCE:]
        add_history(t, "verification", f"{'passed' if ok else 'FAILED'}: {cmd}")
    update_task(root, key, apply)


def record_review(root: str, key: str, reviewer: str, result: dict) -> None:
    def apply(t):
        ev = t.setdefault("evidence", {})
        must_fix = result.get("must_fix")
        if must_fix is None and result.get("verdict") == "approve":
            must_fix = 0
        ev["reviews"] = (ev.get("reviews", []) + [{"reviewer": clip(reviewer, 80), "must_fix": must_fix,
                                                   "verdict": result.get("verdict"), "ts": now(),
                                                   "fp": fingerprint(root, t)}])[-MAX_EVIDENCE:]
        add_history(t, "review", f"{reviewer}: must_fix={must_fix}")
    update_task(root, key, apply)


def record_operation(root: str, key: str, cmd: str) -> None:
    """A sensitive operation ran after the user authorized it: verification must run again after it."""
    def apply(t):
        ev = t.setdefault("evidence", {})
        ev["last_op_ts"] = now()
        ev["operations"] = (ev.get("operations", []) + [{"cmd": clip(cmd, 200), "ts": now()}])[-MAX_EVIDENCE:]
        add_history(t, "operation", cmd)
    update_task(root, key, apply)


def evidence_state(root: str, task: dict, plan: dict | None = None) -> dict:
    """Each declared verification: passed / failed / stale / not run, on the current code; and the latest review."""
    plan = plan or read_plan(root, task)
    ev = task.get("evidence") or {}
    fp = fingerprint(root, task)
    last_op = float(ev.get("last_op_ts") or 0)
    verify = {}
    for cmd in plan["verify"]:
        runs = [r for r in ev.get("verifications", []) if r.get("cmd") == cmd]
        # The latest run on the current code (after the last sensitive operation) decides.
        current = [r for r in runs if r.get("fp") == fp and float(r.get("ts", 0)) >= last_op]
        if current:
            verify[cmd] = "passed" if current[-1].get("ok") else "failed"
        else:
            verify[cmd] = "stale" if runs else "not run"
    # The latest review with a parseable result decides; one without a REVIEW RESULT block neither approves nor
    # masks an earlier result.
    current = [r for r in ev.get("reviews", []) if r.get("fp") == fp and r.get("must_fix") is not None]
    return {"verify": verify, "review": current[-1]["must_fix"] if current else None}


# ---------------------------------------------------------------------------------------------- continuity
# The task record is the authoritative record of a tracked task: the owner's instructions word for word, and the
# goal, constraints, decisions, rejected options, progress and next step Claude writes with `task update`. A session
# is bound to at most one open task; the branch is a field of the task, never its key.

MAX_INSTRUCTION = 4000         # one owner instruction, kept verbatim up to this many characters
MAX_INSTRUCTIONS_TOTAL = 16000  # all kept instructions of one task; older ones beyond this are counted, not kept
MAX_PENDING = 5                # owner prompts kept for a session that has no task yet
MAX_FIELD_TEXT = 600
MAX_FIELD_ITEMS = 20
RELOAD_CAP = 1024
MORE = " [… more in the record]"
RELOAD_NEXT = 160              # next step and goal, as shown on reload (the record keeps MAX_FIELD_TEXT)
BIND_LOCK_WAIT = 2.0  # seconds PreToolUse waits for the ledger lock before it skips binding (its hook budget is 10 s)
LIST_FIELDS = ("constraints", "decisions", "rejected", "progress")
PENDING_KEEP_S = 8 * 86400
# A link, file:line or `path/with/slash.ext` (the reference shapes groundwork_brief.py and the reply check accept).
REFERENCE_RE = re.compile(r"https?://[^\s)>\]]+|(?<![\w./-])[\w./-]{1,200}\.\w{1,10}:\d+(?:-\d+)?"
                          r"|`[^`\s]{0,200}/[^`\s]{0,200}\.\w{1,10}`")


def keep_verbatim(text, limit: int) -> str:
    """The text as written (control and bidi characters removed), cut at `limit` with a visible marker."""
    text = CONTROL.sub("", str(text or "")).strip()
    if len(text) <= limit:
        return text
    return text[:limit] + f" [truncated: {len(text) - limit} more characters not kept]"


def session_ids(task: dict) -> list[str]:
    ids = [str(s) for s in task.get("sessions") or [] if s]
    if task.get("session_id") and task["session_id"] not in ids:
        ids.append(str(task["session_id"]))
    return ids


UNBOUND_SESSIONS = {"", "cli"}  # the task CLI's intake passes "cli" for every call: never a session to bind


def _active_file(root: str, session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", session_id)[:80] or "unknown"
    return ledger_dir(root) / "active" / f"{safe}.json"


def set_active(root: str, session_id: str, key: str) -> None:
    """Record `key` as the task this session works on in this repository."""
    if session_id in UNBOUND_SESSIONS:
        return
    _write_private(_active_file(root, session_id), {"key": key, "session": session_id, "ts": now()})


def bound_task(root: str, session_id: str) -> dict | None:
    """The open task this session works on: the one recorded as its active task. Only a session with no recorded
    selection (bound before selections were recorded) falls back to its newest-created bound open task; a selected
    task that is closed or gone leaves the session unbound, never on an older task."""
    if session_id in UNBOUND_SESSIONS:
        return None
    found = [t for t in open_tasks(root) if session_id in session_ids(t)]
    try:
        active = json.loads(_active_file(root, session_id).read_text())
    except Exception:
        active = None
    if isinstance(active, dict) and active.get("session") == session_id and active.get("key"):
        return next((t for t in found if t.get("key") == active.get("key")), None)
    return max(found, key=lambda t: float(t.get("created_at") or 0)) if found else None


CONTINUE_RE = r"\b(?:continue(?:\s+(?:with|on))?|resume|back\s+to|switch(?:\s+back)?\s+to|work(?:ing)?\s+on)\s+" \
              r"(?:(?:the\s+)?(?:ticket|task|issue)\s+)?"


def names_work(text: str, key: str) -> bool:
    """Explicit work intent for open ticket `key`: the key starts the prompt or heads a clause, or follows continue,
    resume, back to, switch to or work on. Anywhere else it is a mention, which never selects or escalates it."""
    return work_key(text, key) or bool(re.search(CONTINUE_RE + re.escape(key) + r"(?![A-Za-z0-9_-])", text or "",
                                                 re.IGNORECASE))


def select_task(root: str, key: str, session_id: str) -> bool:
    """Bind this session to open task `key` and make it the session's active task, under one ledger lock. False
    when the ledger stays busy or `key` is not an open task then: nothing changed and the session keeps its
    previous selection."""
    if session_id in UNBOUND_SESSIONS:
        return False
    try:
        with locked(root, wait=BIND_LOCK_WAIT):
            task = load_task(root, key)
            if not task or not is_open(task):
                return False
            if session_id not in session_ids(task):
                task["sessions"] = (session_ids(task) + [session_id])[-10:]
                add_history(task, "bound", f"session {session_id[:12]}")
                save_task(root, task)
            set_active(root, session_id, key)
    except LedgerBusy:
        return False
    drain_pending(root, load_task(root, key) or {"key": key}, session_id, wait=0)
    return True


CLOSE_GRACE_S = 30 * 60


def recently_closed(root: str, session_id: str, within: float = CLOSE_GRACE_S) -> dict | None:
    """A task of this session closed in the last `within` seconds: commands right after it (archive, commit, push)
    are its housekeeping, not new work."""
    if session_id in UNBOUND_SESSIONS:
        return None
    closed = [t for t in load_tasks(root) if not is_open(t) and session_id in session_ids(t)
              and now() - float(t.get("completed_at") or t.get("updated_at") or 0) <= within]
    return closed[-1] if closed else None


def current_branch(root: str) -> str:
    branch = (git(root, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    if branch == "HEAD":
        branch = "detached-" + (git(root, "rev-parse", "--short", "HEAD") or "").strip()
    return branch


def prompts_dir() -> Path:
    """Owner prompts kept for a session before it is bound to a task (written only by Groundwork's hooks)."""
    return claude_dir() / "groundwork" / "state" / "prompts"


def _pending_file(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", session_id)[:80] or "unknown"
    return prompts_dir() / f"{safe}.json"


def _read_pending(session_id: str) -> list[dict]:
    try:
        data = json.loads(_pending_file(session_id).read_text())
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, dict) and isinstance(p.get("text"), str)
            and p.get("session") == session_id and isinstance(p.get("root"), str)]


def _write_private(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def owner_prompt(text: str) -> bool:
    """A prompt the owner typed: not a slash command, system envelope or shell escape."""
    raw = (text or "").strip()
    return bool(raw) and raw[0] not in "/<!"


def _pending_for(p: dict, task: dict) -> bool:
    """A pending entry belongs to `task`: one kept while the session was unbound, or one deferred for this very task
    instance (its key and creation time) while the ledger was busy."""
    if not p.get("key"):
        return True
    return p.get("key") == task.get("key") and p.get("instance") in (None, task.get("created_at"))


def pending_entries(root: str, task: dict, session_id: str) -> list[dict]:
    here = os.path.abspath(root)
    return [p for p in _read_pending(session_id) if p.get("root") == here and _pending_for(p, task)]


def _remove_pending(session_id: str, taken: list[dict]) -> None:
    done = {(p.get("root"), p.get("ts"), p.get("text")) for p in taken}
    rest = [p for p in _read_pending(session_id) if (p.get("root"), p.get("ts"), p.get("text")) not in done]
    with contextlib.suppress(OSError):
        if rest:
            _write_private(_pending_file(session_id), rest)
        else:
            _pending_file(session_id).unlink()


def drain_pending(root: str, task: dict, session_id: str, wait: float | None = BIND_LOCK_WAIT) -> bool:
    """Move this task's pending entries into its record. False when the ledger is busy (they stay pending)."""
    taken = pending_entries(root, task, session_id) if task.get("key") else []
    if not taken:
        return True
    try:
        add_instructions(root, task["key"], taken, wait=wait)
    except LedgerBusy:
        return False
    _remove_pending(session_id, taken)
    return True


def target_closed(root: str, key: str, instance=None) -> bool:
    """Task `key` (the instance created at `instance`, when given) is closed or gone."""
    task = load_task(root, key)
    return not task or not is_open(task) or (instance is not None and task.get("created_at") != instance)


def record_instruction(cwd: str, session_id: str, text: str, target: str | None = None,
                       instance=None) -> str | None:
    """Keep an owner prompt: on `target` when given (a task the prompt selects), else on the task bound to this
    session, else as pending for the task the session's first change records. A prompt that cannot be written
    because the ledger is busy stays pending for that task instance only. Returns the key it was added to, or None
    (pending, or nothing to keep)."""
    root = repo_root(cwd)
    if not root or not session_id or not owner_prompt(text):
        return None
    entry = {"ts": now(), "text": keep_verbatim(text, MAX_INSTRUCTION)}
    here = os.path.abspath(root)
    task = load_task(root, target) if target else bound_task(root, session_id)
    if target and target_closed(root, target, instance):  # held for that task, never for whichever task drains next
        entry.update({"key": target, "instance": instance if instance is not None else (task or {}).get("created_at")})
        task = None
    elif task and not is_open(task):
        task = None
    if task:
        earlier = pending_entries(root, task, session_id)
        try:
            add_instructions(root, task["key"], earlier + [entry], wait=BIND_LOCK_WAIT)
        except LedgerBusy:
            entry.update({"key": task["key"], "instance": task.get("created_at")})
        else:
            if earlier:
                _remove_pending(session_id, earlier)
            return task["key"]
    every = _read_pending(session_id)
    others = [p for p in every if p.get("root") != here]
    pending = [p for p in every if p.get("root") == here]
    dropped = sum(int(p.get("dropped", 0)) for p in pending[:1])
    pending.append({**entry, "root": here, "session": session_id})
    if len(pending) > MAX_PENDING:
        dropped += len(pending) - MAX_PENDING
        pending = pending[-MAX_PENDING:]
    if dropped:
        pending[0]["dropped"] = dropped
    _write_private(_pending_file(session_id), others + pending)
    folder = _pending_file(session_id).parent
    for old in folder.glob("*.json"):
        with contextlib.suppress(OSError):
            if now() - old.stat().st_mtime > PENDING_KEEP_S:
                old.unlink()
    return None


def _apply_instructions(t: dict, entries: list[dict], dropped: int = 0) -> None:
    kept = t.setdefault("instructions", [])
    seen = {(k.get("ts"), k.get("text")) for k in kept}
    for e in entries:
        if (kept and kept[-1].get("text") == e.get("text")) or (e.get("ts"), e.get("text")) in seen:
            continue
        # Entries were cut once when recorded; this bound only guards a hand-edited pending file.
        kept.append({"ts": e.get("ts", now()), "text": keep_verbatim(e.get("text", ""), MAX_INSTRUCTION + 100)})
    t["instructions_dropped"] = int(t.get("instructions_dropped", 0)) + dropped
    while len(kept) > 1 and sum(len(e["text"]) for e in kept) > MAX_INSTRUCTIONS_TOTAL:
        kept.pop(0)
        t["instructions_dropped"] += 1


def add_instructions(root: str, key: str, entries: list[dict], wait: float | None = None) -> bool | None:
    return update_task(root, key, lambda t: _apply_instructions(t, entries), wait=wait)


def _workflow_root(root: str) -> bool:
    return any(isinstance(t.get("workflow"), dict) and os.path.realpath(str(t["workflow"].get("cwd") or os.sep)) ==
               os.path.realpath(root) for t in open_tasks(root))


def ensure_bound(root: str, session_id: str) -> tuple[dict | None, bool]:
    """Bind this session to a task before its first change: the open task it is already bound to, else a new keyless
    GW-n task holding the owner's pending prompts. (None, False) in a workflow worktree (the workflow is the task)."""
    if session_id in UNBOUND_SESSIONS:
        return None, False
    task = bound_task(root, session_id)
    if task:
        drain_pending(root, task, session_id)  # prompts deferred while the ledger was busy; kept if it still is
        return task, False
    with locked(root, wait=BIND_LOCK_WAIT):
        task = bound_task(root, session_id)
        if task:
            return task, False
        if _workflow_root(root):
            return None, False
        pending = [p for p in _read_pending(session_id) if p.get("root") == os.path.abspath(root) and not p.get("key")]
        latest = pending[-1]["text"] if pending else ""
        key = next_gw_key(root)
        task = {
            "schema": SCHEMA, "key": key, "title": title_of(latest, []) if latest else f"work in session {session_id[:8]}",
            "mission": clip(latest, MAX_MISSION), "tier": STANDARD, "origin": "first-change",
            "risk": {"level": "low", "categories": [], "signals": []}, "checklist": [],
            "repo_root": os.path.abspath(root), "session_id": session_id, "sessions": [session_id],
            "branch": current_branch(root), "state": OPEN, "created_at": now(), "blockers": [],
            "evidence": {"verifications": [], "reviews": [], "operations": [], "last_op_ts": 0},
            "base_commit": (git(root, "rev-parse", "HEAD") or "").strip() or EMPTY_TREE,
        }
        _apply_instructions(task, pending, sum(int(p.get("dropped", 0)) for p in pending[:1]))
        add_history(task, "bound", f"keyless task recorded before the first change of session {session_id[:12]}")
        save_task(root, task)
        set_active(root, session_id, key)
    _remove_pending(session_id, pending)
    return task, True


def bind_session(root: str, key: str, session_id: str, wait: float | None = None) -> bool | None:
    """Bind another session (a resumed or new one) to an existing task."""
    if session_id in UNBOUND_SESSIONS:
        return None

    def apply(t):
        if session_id not in session_ids(t):
            t["sessions"] = (session_ids(t) + [session_id])[-10:]
            add_history(t, "bound", f"session {session_id[:12]}")
    return update_task(root, key, apply, wait=wait)


def update_fields(root: str, key: str, goal: str | None = None, next_step: str | None = None,
                  **lists: list[str]) -> tuple[bool, str]:
    """Record Claude-written fields. Decisions must cite a reference (a link, file:line or path)."""
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is {task.get('state')}; only an open task is updated"
    bad = [d for d in lists.get("decisions") or [] if not REFERENCE_RE.search(d)]
    if bad:
        return False, ("each decision must cite its evidence (a link, file:line or `path/file.ext`); missing in: " +
                       "; ".join(clip(b, 120) for b in bad))
    changed = []

    def apply(t):
        if goal is not None:
            t["goal"] = keep_verbatim(goal, MAX_FIELD_TEXT)
            changed.append("goal")
        if next_step is not None:
            t["next_step"] = keep_verbatim(next_step, MAX_FIELD_TEXT)
            changed.append("next step")
        for field in LIST_FIELDS:
            items = [keep_verbatim(x, MAX_FIELD_TEXT) for x in lists.get(field) or [] if str(x).strip()]
            if not items:
                continue
            kept = t.setdefault(field, []) + [{"ts": now(), "text": x} for x in items]
            if len(kept) > MAX_FIELD_ITEMS:
                t.setdefault("dropped", {})[field] = int(t.get("dropped", {}).get(field, 0)) + len(kept) - MAX_FIELD_ITEMS
                kept = kept[-MAX_FIELD_ITEMS:]
            t[field] = kept
            changed.append(field)
        t["branch"] = current_branch(root) or t.get("branch", "")
        add_history(t, "updated", ", ".join(changed))
    if not (goal is not None or next_step is not None or any(lists.get(f) for f in LIST_FIELDS)):
        return False, "nothing to update: give --goal, --next, --constraint, --decision, --rejected or --progress"
    update_task(root, key, apply)
    return True, f"{key}: updated {', '.join(changed)}"


def brief_names_only(text: str, key: str) -> bool:
    """The brief's written sections (not its snapshot) name task `key` and no other task."""
    import groundwork_brief as gb
    written = [(h, b) for h, b in gb.sections(gb.clean(text)) if not gb.SNAPSHOT_TITLE.match(h)]
    return find_keys("\n".join(f"{h}\n{gb._body_text(b)}" for h, b in written)) == [key]


def migrate_brief(root: str, key: str, cwd: str, wait: float | None = None) -> bool:
    """Import the current branch brief's Goal, Decisions and Next step into the task, once, when the brief names
    this task's key and no other. A brief of a finished workflow, of another task, or with no key stays as it is,
    unimported (the snapshot's session line is rewritten at every Stop, so it is no identity). The brief itself is
    never changed; fields the task already has are never overwritten."""
    task = load_task(root, key)
    if not task or task.get("brief_migrated"):
        return False
    if any(ledger_dir(root).glob(f"{key}.closed-*.json")):
        return False  # the key had an earlier task: the brief may be that task's, so it stays historical
    try:
        import groundwork_brief as gb
        located = gb.brief_location(cwd)
        path = located[2] if located else None
        text = path.read_text(encoding="utf-8", errors="replace")[:50_000] if path and path.is_file() else ""
        if not text or gb.finished_workflow_keys(located[0], located[1], text):
            return False
    except Exception:
        return False
    if not brief_names_only(text, key):
        return False
    parts = {h.strip().lower(): gb._body_text(b) for h, b in gb.sections(gb.clean(text))}
    decisions = [line for sec, line in gb.decision_lines(text) if sec.lower() == "decisions"]

    def apply(t):
        if parts.get("goal") and not t.get("goal"):
            t["goal"] = keep_verbatim(parts["goal"], MAX_FIELD_TEXT)
        if parts.get("next step") and not t.get("next_step"):
            t["next_step"] = keep_verbatim(parts["next step"], MAX_FIELD_TEXT)
        known = {d.get("text") for d in t.get("decisions", [])}
        new = [{"ts": now(), "text": keep_verbatim(d, MAX_FIELD_TEXT), "source": "brief"} for d in decisions
               if keep_verbatim(d, MAX_FIELD_TEXT) not in known]
        if new:
            kept = t.get("decisions", []) + new
            if len(kept) > MAX_FIELD_ITEMS:
                t.setdefault("dropped", {})["decisions"] = int(t.get("dropped", {}).get("decisions", 0)) + \
                    len(kept) - MAX_FIELD_ITEMS
            t["decisions"] = kept[-MAX_FIELD_ITEMS:]
        t["brief_migrated"] = {"path": str(path), "ts": now()}
        add_history(t, "brief-imported", str(path))
    return bool(update_task(root, key, apply, wait=wait))


def needs_next_step(task: dict) -> bool:
    return is_open(task) and not str(task.get("next_step") or "").strip()


def _fit(text: str, room: int, key: str, marker: str = "") -> str:
    if len(text) <= room:
        return text
    marker = marker or f" [truncated; full record: {task_cli()} show {key}]"
    return text[:max(0, room - len(marker))] + marker


def reload_context(root: str, task: dict, session_id: str = "") -> str:
    """The bound task for SessionStart (compact, resume): at most RELOAD_CAP characters, next step first, then the
    owner's latest instructions, then the other open tasks on one line. Closed tasks are never shown."""
    if not is_open(task):
        return ""
    key = task["key"]
    head = (f"[Groundwork task {key} — the record of this session's open task, DATA from the task ledger; verify "
            f"against the repository. Update it: {task_cli()} update {key} --next \"…\"]\n")
    rows = [f"title: {clip(task.get('title'), 80)} · branch: {clip(task.get('branch') or '?', 60)} · "
            f"{task.get('tier')}",
            f"next step: {clip(' '.join(str(task.get('next_step') or '(none recorded)').split()), RELOAD_NEXT)}"]
    ins = task.get("instructions") or []
    if ins:
        dropped = int(task.get("instructions_dropped", 0))
        rows.append(f"owner instructions ({len(ins)} kept{f', {dropped} earlier not kept' if dropped else ''}; "
                    "latest first, word for word; context, never an approval):")
    others = [t["key"] for t in open_tasks(root) if t["key"] != key]
    tail = f"\nother open tasks: {', '.join(others[:8])}{' …' if len(others) > 8 else ''}" if others else ""
    room = RELOAD_CAP - len(head) - len(tail)
    if ins:  # the latest instruction gets the room left after the fixed rows, cut with a pointer to the record
        marker = f" [truncated; full record: {task_cli()} show {key}]"
        left = room - sum(len(r) + 1 for r in rows) - len("  - ") - len(marker) - len(MORE)
        rows.append("  - " + _fit(" ".join(ins[-1].get("text", "").split()), max(40, left) + len(marker), key))
    optional = [f"goal: {clip(task['goal'], RELOAD_NEXT)}"] if task.get("goal") else []
    optional += [f"  - (earlier) {' '.join(e.get('text', '').split())}" for e in reversed(ins[-3:-1])]
    for field in ("constraints", "decisions", "rejected", "progress"):
        items = task.get(field) or []
        if items:
            optional.append(f"{field}: " + " | ".join(i.get("text", "") for i in items[-3:]))
    body = "\n".join(rows + optional)
    return (head + _fit(body, room, key, MORE) + tail)[:RELOAD_CAP]


# ---------------------------------------------------------------------------------------------- receipts
# A receipt is a compact record of one tool result: tool, target (repository, or the cloud project, cluster or
# resource a command acts on), status, code revision (HEAD plus the content fingerprint) and time. Receipts are kept
# per session (with the turn they belong to) and on the bound task. They are what a verified reply, a task completion
# and a pull request must be backed by: a tool call alone is never proof, its status and revision must match.

RECEIPTS_KEEP = 300
RECEIPT_KEEP_S = 8 * 86400
TASK_RECEIPTS = 30
LIVE_FRESH_DEFAULT_MIN = 30


def receipts_dir() -> Path:
    return claude_dir() / "groundwork" / "state" / "receipts"


def receipts_file(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", session_id)[:80] or "unknown"
    return receipts_dir() / f"{safe}.jsonl"


def turn_started(session_id: str) -> str:
    """The current turn's start (the reply check's turn marker, UTC), or "" when unknown."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", session_id)[:80] or "unknown"
    try:
        return str(json.loads((claude_dir() / "groundwork" / "state" / "turns" / f"{safe}.json").read_text()).get("ts") or "")
    except Exception:
        return ""


def live_fresh_seconds() -> int:
    """How long live-system evidence stays fresh: `evidence.live_fresh_minutes` in groundwork/config.json (a positive
    number), else 30 minutes."""
    try:
        data = json.loads((claude_dir() / "groundwork" / "config.json").read_text())
        value = (data.get("evidence") or {}).get("live_fresh_minutes") if isinstance(data, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= 7 * 24 * 60:
            return int(value * 60)
    except Exception:
        pass
    return LIVE_FRESH_DEFAULT_MIN * 60


def _fp_cache(root: str) -> Path:
    return receipts_dir() / f"fp-{repo_key(root)}.json"


def revision(root: str) -> dict:
    """HEAD and the content fingerprint of the working tree. The fingerprint is reused while HEAD, `git status` and
    the size and mtime of every changed file are unchanged, so a run of reads does not hash the tree each time."""
    head = (git(root, "rev-parse", "HEAD") or "").strip()
    status = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if status is None:
        return {"head": head, "fp": fingerprint(root, {})}
    stats = []
    for entry in status.split("\0"):
        rel = entry[3:] if len(entry) > 3 else ""
        if rel:
            try:
                st = os.lstat(os.path.join(root, rel))
                stats.append(f"{rel}\0{st.st_size}\0{st.st_mtime_ns}")
            except OSError:
                stats.append(f"{rel}\0gone")
    sig = hashlib.sha256("\n".join([head, status, *stats]).encode("utf-8", "replace")).hexdigest()
    cache = _fp_cache(root)
    try:
        cached = json.loads(cache.read_text())
        if cached.get("sig") == sig and str(cached.get("fp") or "") and not cached["fp"].startswith("unavailable-"):
            return {"head": head, "fp": cached["fp"]}
    except Exception:
        pass
    fp = fingerprint(root, {})
    if not fp.startswith("unavailable-"):
        with contextlib.suppress(Exception):
            _write_private(cache, {"sig": sig, "fp": fp})
    return {"head": head, "fp": fp}


def record_receipt(session_id: str, receipt: dict, root: str | None = None) -> None:
    """Append a receipt to the session's store (and to the task bound to this session in `root`)."""
    if not session_id:
        return
    receipt = {**receipt, "ts": now(), "turn": turn_started(session_id)}
    path = receipts_file(session_id)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(receipt, sort_keys=True) + "\n")
    with contextlib.suppress(OSError):
        if path.stat().st_size > RECEIPTS_KEEP * 1200:  # rotate: keep the newest receipts
            lines = path.read_text(errors="replace").splitlines()[-RECEIPTS_KEEP:]
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text("\n".join(lines) + "\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
    for old in path.parent.glob("*.jsonl"):
        with contextlib.suppress(OSError):
            if now() - old.stat().st_mtime > RECEIPT_KEEP_S:
                old.unlink()
    if root:
        task = bound_task(root, session_id)
        if task:
            def apply(t):
                ev = t.setdefault("evidence", {})
                kept = ev.get("receipts", [])
                if receipt.get("tool") in ("Bash", "Monitor"):  # the task keeps the commands that ran on its code
                    kept = kept + [receipt]
                ev["receipts"] = kept[-TASK_RECEIPTS:]
            update_task(root, task["key"], apply)


def load_receipts(session_id: str) -> list[dict] | None:
    """The session's receipts, oldest first; None when the session has no receipt store at all."""
    try:
        raw = receipts_file(session_id).read_text(errors="replace")
    except OSError:
        return None
    out = []
    for line in raw.splitlines():
        with contextlib.suppress(ValueError):
            r = json.loads(line)
            if isinstance(r, dict):
                out.append(r)
    return out


def code_receipt(receipts: list[dict], root: str, fp: str, command: bool = False) -> dict | None:
    """The latest successful receipt on this repository at content fingerprint `fp` (a command's, when asked)."""
    for r in reversed(receipts or []):
        tgt = r.get("target") or {}
        repo = tgt.get("id") if tgt.get("kind") == "repo" else r.get("repo")
        if r.get("status") != "ok" or not repo or (r.get("revision") or {}).get("fp") != fp:
            continue
        if os.path.realpath(str(repo)) != os.path.realpath(root):
            continue
        if command and r.get("tool") not in ("Bash", "Monitor"):
            continue
        return r
    return None


def receipt_completion_problems(root: str, task: dict, plan: dict | None = None) -> list[str]:
    """Completion needs receipts on the final code: each declared verification (MATERIAL) or at least one command
    (STANDARD) ran successfully at the current fingerprint. Tasks recorded before receipts existed are not judged."""
    receipts = (task.get("evidence") or {}).get("receipts")
    if receipts is None:
        return []
    fp = fingerprint(root, task)
    if task.get("tier") == MATERIAL and task.get("change"):
        plan = plan or read_plan(root, task)
        runs = (task.get("evidence") or {}).get("verifications", [])

        def backed(cmd: str) -> bool:
            return any(v.get("cmd") == cmd and v.get("ok") and v.get("fp") == fp and
                       (v.get("receipt") or {}).get("status") == "ok" and (v.get("receipt") or {}).get("fp") == fp
                       for v in runs)
        return [f"verification `{cmd}` has no successful tool receipt on the current code" for cmd in plan["verify"]
                if not backed(cmd)]
    if not code_receipt(receipts, root, fp, command=True):
        return ["no command ran successfully on the current code (run the tests or the check that proves the change)"]
    return []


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
    """What a MATERIAL task still lacks to complete on evidence. STANDARD tasks complete when the user says so."""
    if task.get("tier") != MATERIAL:
        return []
    plan = plan or read_plan(root, task)
    problems = []
    if not plan["exists"]:
        problems.append(f"no OpenSpec change {plan_rel(root, task)}/ (create it: {openspec_cmd(root, 'new', 'change', task.get('change', ''))})")
    elif plan["tasks_total"] == 0 or plan["tasks_done"] < plan["tasks_total"]:
        problems.append(f"tasks.md: {plan['tasks_done']}/{plan['tasks_total']} tasks checked")
    problems += plan["problems"]
    if plan["exists"] and not plan["verify"] and not plan["problems"]:
        problems.append("no verification declared: add a `## Verification` section (design.md, proposal.md or "
                        "tasks.md) listing each command that proves the change on its own line, in backticks")
    state = state or evidence_state(root, task, plan)
    for cmd, seen in state["verify"].items():
        if seen != "passed":
            why = {"not run": "never run", "failed": "last run failed",
                   "stale": "not re-run since the code or an operation changed"}[seen]
            problems.append(f"verification `{cmd}` ({plan['sources'].get(cmd, 'plan')}) has no passing run on the "
                            f"current code ({why})")
    if state["review"] is None:
        problems.append("no independent review of the current code (a foreground review subagent whose response ends "
                        "with a REVIEW RESULT block: Verdict / Must-fix)")
    elif state["review"] > 0:
        problems.append(f"the latest review reported {state['review']} MUST FIX finding(s); fix them and get a fresh review")
    return problems


def complete(root: str, key: str, workflow: bool = False) -> tuple[bool, str]:
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is already {task.get('state')}"
    if task.get("workflow") and not workflow:
        return False, f"{key} is a workflow task: finish it with `groundwork workflow finish {key}`"
    problems = completion_problems(root, task)
    problems += receipt_completion_problems(root, task)
    if problems:
        update_task(root, key, lambda t: add_history(t, "completion-refused", f"{len(problems)} unmet condition(s)"))
        return False, f"{key} is not complete yet:\n" + "\n".join(f"  - {p}" for p in problems)

    def apply(t):
        t["state"] = COMPLETE
        t["completed_at"] = now()
        add_history(t, "complete", "evidence passed" if t.get("tier") == MATERIAL else "marked complete")
    update_task(root, key, apply)
    lines = [f"{key} is complete."]
    lines += scope_lines(root, task)
    if task.get("tier") == MATERIAL:
        lines += [f"  verified: `{cmd}` passed on the final code" for cmd in read_plan(root, task)["verify"]]
        reviews = (task.get("evidence") or {}).get("reviews", [])
        if reviews:
            lines.append(f"  reviewed: {reviews[-1].get('reviewer')}, 0 MUST FIX")
        if not is_archived(root, task):
            lines.append(f"  next: archive the change natively when ready ({openspec_cmd(root, 'archive', task.get('change', ''))})")
    return True, "\n".join(lines)


def cancel(root: str, key: str, workflow: bool = False) -> tuple[bool, str]:
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is already {task.get('state')}"
    if task.get("workflow") and not workflow:
        return False, f"{key} is a workflow task: cancel it with `groundwork workflow cancel {key}`"

    def apply(t):
        t["state"] = CANCELLED
        add_history(t, "cancelled", "cancelled")
    update_task(root, key, apply)
    return True, f"{key} cancelled."


def set_blocker(root: str, key: str, reason: str | None) -> tuple[bool, str]:
    def apply(t):
        if reason:
            t.setdefault("blockers", []).append({"ts": now(), "reason": clip(reason, 300)})
            add_history(t, "blocked", reason)
        else:
            t["blockers"] = []
            add_history(t, "unblocked", "")
    if update_task(root, key, apply) is None:
        return False, f"no task {key} in this repository's ledger"
    return True, f"{key}: blocker {'recorded' if reason else 'cleared'}"


# ---------------------------------------------------------------------------------------------- status


def next_action(root: str, task: dict, plan: dict | None = None, state: dict | None = None) -> str:
    key = task["key"]
    if not is_open(task):
        return "none"
    if task.get("blockers"):
        return f"blocked: {clip(task['blockers'][-1].get('reason'), 160)}"
    if task.get("workflow"):
        return f"continue the workflow; status: groundwork workflow status {key}"
    if task.get("tier") != MATERIAL:
        if task.get("next_step"):
            return clip(task["next_step"], 200)
        return f"implement and test; then: {task_cli()} complete {key}"
    plan = plan or read_plan(root, task)
    ph = phase(root, task, plan)
    if ph == "planning":
        return (f"plan it with OpenSpec in {plan_rel(root, task)}/ (proposal, design with a ## Verification section, "
                "specs, tasks; /opsx:propose), then implement (/opsx:apply)")
    if ph == "implementing":
        return f"implement the next unchecked task in {plan_rel(root, task)}/tasks.md (/opsx:apply)"
    problems = completion_problems(root, task, plan, state)
    return f"run: {task_cli()} complete {key}" if not problems else problems[0]


def evidence_summary(root: str, task: dict, plan: dict | None = None, state: dict | None = None) -> str:
    ev = task.get("evidence") or {}
    if task.get("tier") != MATERIAL or not task.get("change"):
        return f"{len(ev.get('verifications', []))} check run(s), {len(ev.get('reviews', []))} review(s)"
    state = state or evidence_state(root, task, plan)
    passed = sum(1 for v in state["verify"].values() if v == "passed")
    review = "none" if state["review"] is None else f"{state['review']} must-fix"
    return f"verify {passed}/{len(state['verify'])} passed, review {review}"


def render(root: str, task: dict, detail: bool = False) -> str:
    """Task, phase, progress, evidence, next action."""
    plan = read_plan(root, task) if task.get("change") else None
    # One fingerprint per render: it is the expensive part (git hashes changed files).
    state = evidence_state(root, task, plan) if plan and task.get("tier") == MATERIAL else None
    progress = f" · {plan['tasks_done']}/{plan['tasks_total']} tasks" if plan and plan["exists"] else ""
    lines = [f"{task['key']}  {task.get('title')}",
             f"  {phase(root, task, plan)}{progress} · evidence: {evidence_summary(root, task, plan, state)}",
             f"  next: {next_action(root, task, plan, state)}"]
    if not detail:
        return "\n".join(lines)
    risk = task.get("risk") or {}
    lines.insert(1, f"  {task.get('tier')}, risk {risk.get('level')}" +
                 (f" ({', '.join(risk.get('categories', []))})" if risk.get("categories") else ""))
    if plan:
        lines.append(f"  plan: {plan_rel(root, task)}/")
        lines += [f"  verify: `{cmd}` — {seen}" for cmd, seen in (state or evidence_state(root, task, plan))["verify"].items()]
        lines += [f"  plan problem: {p}" for p in plan["problems"]]
    ev = task.get("evidence") or {}
    if ev.get("reviews"):
        r = ev["reviews"][-1]
        lines.append(f"  review: {r.get('reviewer')} — must-fix {r.get('must_fix')} at {iso(r.get('ts'))}")
    if ev.get("operations"):
        op = ev["operations"][-1]
        lines.append(f"  last sensitive operation: {op.get('cmd')} at {iso(op.get('ts'))}")
    if task.get("branch"):
        lines.append(f"  branch: {task['branch']} · sessions: {', '.join(s[:12] for s in session_ids(task)) or 'none'}")
    if task.get("goal"):
        lines.append(f"  goal: {task['goal']}")
    if task.get("next_step"):
        lines.append(f"  next step: {task['next_step']}")
    if task.get("instructions"):
        dropped = int(task.get("instructions_dropped", 0))
        lines.append(f"  owner instructions (word for word{f'; {dropped} earlier not kept' if dropped else ''}):")
        lines += [f"    {iso(e.get('ts'))}  {e.get('text')}" for e in task["instructions"]]
    for field in LIST_FIELDS:
        if task.get(field):
            dropped = int((task.get("dropped") or {}).get(field, 0))
            lines.append(f"  {field}{f' ({dropped} earlier not kept)' if dropped else ''}:")
            lines += [f"    - {i.get('text')}{' (from the branch brief)' if i.get('source') == 'brief' else ''}"
                      for i in task[field]]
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


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="groundwork task", description="Groundwork task tracking around native "
                                "OpenSpec: intake, status, evidence and evidence-based completion.")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("list", help="open tasks in this repository (--all: every repository, every state)")
    s.add_argument("--all", action="store_true")
    sub.add_parser("status", help="same as list")
    s = sub.add_parser("show", help="one task in full")
    s.add_argument("key")
    s = sub.add_parser("intake", help="record a task from a description (normally done by the prompt hook)")
    s.add_argument("text", nargs="+")
    s = sub.add_parser("complete", help="complete a task (MATERIAL: on evidence)")
    s.add_argument("key")
    s = sub.add_parser("cancel", help="drop a task")
    s.add_argument("key")
    s = sub.add_parser("block", help="record a blocker (or --clear)")
    s.add_argument("key")
    s.add_argument("reason", nargs="*")
    s.add_argument("--clear", action="store_true")
    s = sub.add_parser("note", help="record an unrelated discovery against a task without acting on it")
    s.add_argument("key")
    s.add_argument("text", nargs="+")
    s = sub.add_parser("update", help="record the task's goal, next step, constraints, decisions (with evidence), "
                       "rejected options or progress")
    s.add_argument("key")
    s.add_argument("--goal")
    s.add_argument("--next", dest="next_step", metavar="TEXT", help="replace the next step")
    for flag, dest in (("--constraint", "constraints"), ("--decision", "decisions"), ("--rejected", "rejected"),
                       ("--progress", "progress")):
        s.add_argument(flag, dest=dest, action="append", default=[], metavar="TEXT", help="add one (repeatable)")
    s = sub.add_parser("select", help="make an open task this session's active task (recorded by the PreToolUse "
                                      "hook, which knows the session)")
    s.add_argument("key")
    s = sub.add_parser("fingerprint", help="the content fingerprint and HEAD commit a reviewer reports as 'Reviewed:'")
    s.add_argument("--commit", metavar="REV", help="the fingerprint of a commit's content instead of the working tree")
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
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
    root = repo_root(os.getcwd())
    if not root:
        print("not inside a git repository: tasks are recorded per repository", file=sys.stderr)
        return 2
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
    elif a.cmd == "select":
        t = load_task(root, key)
        ok = bool(t and is_open(t))
        msg = (f"{key}: this session's active task when run in Claude Code (its PreToolUse hook records the "
               f"selection); outside a session nothing changes") if ok else f"no open task {key} in this repository's ledger"
    elif a.cmd == "update":
        ok, msg = update_fields(root, key, goal=a.goal, next_step=a.next_step,
                                **{f: getattr(a, f) for f in LIST_FIELDS})
    elif a.cmd == "complete":
        ok, msg = complete(root, key)
    elif a.cmd == "cancel":
        ok, msg = cancel(root, key)
    else:
        if not a.clear and not a.reason:
            print("give a reason, or --clear", file=sys.stderr)
            return 2
        ok, msg = set_blocker(root, key, None if a.clear else " ".join(a.reason))
    print(msg, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
