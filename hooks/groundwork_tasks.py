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
    import groundwork_contract as gc  # task contract parser (openspec/changes/gw-2-8-core-layer-on-2-6/)
except Exception:  # a partial install has no contract: nothing is created and nothing is gated on it
    gc = None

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


# Every git call Groundwork makes: never start a repository's fsmonitor program or its hooks.
SAFE_GIT = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")


def git(cwd, *args, timeout: float = GIT_TIMEOUT):
    try:
        r = subprocess.run(["git", *SAFE_GIT, "-C", str(cwd), *args], capture_output=True, text=True, errors="replace",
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
CHANGE_SAFE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}$")


def task_file(root: str, key: str) -> Path:
    if not KEY_SAFE.match(key or ""):
        raise ValueError(f"not a task key: {key!r}")
    return ledger_dir(root) / f"{key}.json"


def contracts_root() -> Path:
    return claude_dir() / "groundwork" / "contracts"


def contract_path(root: str, key: str) -> Path:
    """The task's contract file: one per task key, beside the ledger's repository key (outside the repository)."""
    if not KEY_SAFE.match(key or ""):
        raise ValueError(f"not a task key: {key!r}")
    return contracts_root() / repo_key(root) / f"{key}.md"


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
def locked(root: str):
    """Serialise read-modify-write of one repository's ledger (parallel tool calls fire hooks in parallel)."""
    d = ledger_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    fh = open(d / ".lock", "a")
    try:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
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


def update_task(root: str, key: str, fn):
    """Locked load -> fn(task) -> save. Returns True, or None when the task does not exist."""
    with locked(root):
        task = load_task(root, key)
        if task is None:
            return None
        fn(task)
        save_task(root, task)
        return True


# ---------------------------------------------------------------------------------------------- session binding

MAX_SESSIONS = 20


def task_sessions(task: dict) -> dict[str, float]:
    """{session id: when it was last bound}. A record written before binding existed counts its creator as bound."""
    raw = task.get("sessions")
    out = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        try:
            out[str(k)] = float(v or 0)
        except (TypeError, ValueError):
            out[str(k)] = 0.0
    creator = str(task.get("session_id") or "")
    if creator and creator not in out:
        out[creator] = float(task.get("created_at") or 0)
    return out


def bind_session(task: dict, session_id: str) -> None:
    """Record that `session_id` created or named the task (newest binding last; at most MAX_SESSIONS kept)."""
    if not session_id:
        return
    sessions = task_sessions(task)
    sessions[session_id] = now()
    task["sessions"] = dict(sorted(sessions.items(), key=lambda kv: kv[1])[-MAX_SESSIONS:])


def bound_tasks(root: str, session_id: str) -> list[dict]:
    """Open tasks bound to the session, most recently bound first."""
    if not session_id:
        return []
    found = [(task_sessions(t)[session_id], t) for t in open_tasks(root) if session_id in task_sessions(t)]
    return [t for _ts, t in sorted(found, key=lambda x: x[0], reverse=True)]


def active_task(root: str, session_id: str) -> dict | None:
    tasks = bound_tasks(root, session_id)
    return tasks[0] if tasks else None


def bind_sessions(root: str, keys: list[str], session_id: str) -> None:
    for key in keys:
        update_task(root, key, lambda t: bind_session(t, session_id))


def session_tasks(session_id: str) -> list[tuple[str, dict]]:
    """[(repository root, task)] for every open task bound to the session, in every repository's ledger, most recently
    bound first. A session working from outside a repository is still bound to its tasks."""
    if not session_id:
        return []
    found = []
    for root in _all_roots():
        for t in open_tasks(root):
            ts = task_sessions(t).get(session_id)
            if ts is not None:
                found.append((ts, root, t))
    found.sort(key=lambda x: x[0], reverse=True)
    return [(root, t) for _ts, root, t in found]


# ---------------------------------------------------------------------------------------------- intake

KEY_RE =re.compile(r"(?<![A-Za-z0-9_-])([A-Z][A-Z0-9]{1,9}-\d{1,7})(?![A-Za-z0-9_-])")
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


EXPLICIT_TASK_RE = re.compile(r"^\s*task\s*:\s*", re.IGNORECASE)


def classify(text: str) -> dict | None:
    """Deterministic intake classification. None: not engineering work (or not intake-eligible input)."""
    raw = (text or "").strip()
    if not raw or raw[0] in "/<!":  # slash command, system envelope (<task-notification>, <wake> …), shell escape
        return None
    explicit = bool(EXPLICIT_TASK_RE.match(raw))  # "task: …" asks for a tracked Task without a ticket key
    head = EXPLICIT_TASK_RE.sub("", raw, count=1)[:4000] if explicit else raw[:4000]
    lower = head.lower()
    keys = find_keys(head)
    question = bool(QUESTION_RE.match(head)) and not explicit
    action = ACTION_RE.search(head) or (re.search(r"\S+", head) if explicit else None)
    categories, signals = [], []
    for cat, phrases in RISK_SIGNALS.items():
        hits = [p for p in phrases if _has(lower, p)]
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
            "level": level, "checklist": checklist, "action": action.group(0).lower() if action else None,
            "explicit": explicit}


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
    current = load_task(root, primary) if primary else None
    # A session is bound to an open task only by a work prompt for it (not a question, and the key heads the prompt
    # or a clause): its keyless follow-ups, gates and context then belong to it. "How did COR-3 do this?" binds nothing.
    bind_sessions(root, [t["key"] for t in existing if is_open(t) and is_task and work_key(text, t["key"])], session_id)
    if is_task and current and is_open(current) and current.get("tier") == STANDARD and cls["tier"] == MATERIAL \
            and cls.get("action"):
        return _escalate(root, current, cls, text, session_id)
    # A closed ticket opens a fresh task only when the prompt names it as the work and asks for work that is not
    # native OpenSpec housekeeping ("archive the COR-1 change" is about the finished task, found in the live run).
    reopen = bool(current) and not is_open(current) and bool(cls and cls.get("action")) and \
        work_key(text, primary) and not housekeeping(text)
    if not is_task or (current and not reopen):
        existing = [load_task(root, t["key"]) or t for t in existing]
        return {"action": "existing", "tasks": existing, "root": root} if existing else None
    if not cls["keys"]:
        # A keyless prompt continues only a task this session created or named (an answer, a revision); another
        # session's open task is never attached. Only an explicit "task:" prompt records a new keyless Task.
        bound = bound_tasks(root, session_id)
        if bound:
            if bound[0].get("tier") == STANDARD and cls["tier"] == MATERIAL and cls.get("action"):
                return _escalate(root, bound[0], cls, text, session_id)
            return {"action": "existing", "tasks": bound[:1], "root": root, "suppressed": True}
        if not cls.get("explicit"):
            return None  # a Request, not a Task: never tracked or gated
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
            "state": OPEN, "created_at": now(), "blockers": [],
            "evidence": {"verifications": [], "reviews": [], "operations": [], "last_op_ts": 0},
        }
        status = None
        task["baseline_files"] = dirty_baseline(root)  # the owner's work in progress before the task began
        if cls["tier"] == MATERIAL:
            task["change"] = _new_change_name(root, key, title)
            status = ensure_openspec_change(root, task["change"])
            task["openspec_intake"] = status
        head = (git(root, "rev-parse", "HEAD") or "").strip()
        task["base_commit"] = head or EMPTY_TREE
        bind_session(task, session_id)
        add_history(task, "intake", f"{task['tier']} task recorded from a prompt")
        save_task(root, task)
    ensure_contract(root, task)
    return {"action": "created", "tasks": [task], "root": root, "openspec": status}


def _new_change_name(root: str, key: str, title: str) -> str:
    changes = changes_root(root)

    def taken(candidate: str) -> bool:  # live, or archived by an earlier task (change_dir would resolve to it)
        return (changes / candidate).exists() or any((changes / "archive").glob(f"????-??-??-{candidate}"))
    name, n = openspec_location(root)[2] + change_name(key, title), 1  # store mode: "<repo key>-" prefix
    while taken(name if n == 1 else f"{name}-{n}"):
        n += 1  # never adopt a directory an earlier (closed) task or another change already owns
    return name if n == 1 else f"{name}-{n}"


def _escalate(root: str, task: dict, cls: dict, text: str, session_id: str = "") -> dict:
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
        bind_session(t, session_id)
        add_history(t, "escalated", "STANDARD -> MATERIAL: the prompt named infrastructure, data, security, production or deployment work")
        save_task(root, t)
    return {"action": "created", "tasks": [t], "root": root, "openspec": status, "escalated": True}


# ---------------------------------------------------------------------------------------------- risk from changes

# What a change touches, not what the prompt says: IAM, security groups, firewall and network resources. One table.
RETIER_PATTERNS = (
    ("AWS IAM resource", re.compile(r"\baws_iam_\w+")),
    ("AWS security group", re.compile(r"\baws_security_group\w*|\bsecurity_group_rule\b")),
    ("Google IAM binding", re.compile(r"\bgoogle_project_iam\w*|\bgoogle_\w*_iam_\w+")),
    ("Google firewall rule", re.compile(r"\bgoogle_compute_firewall\w*")),
    ("AWS network ACL", re.compile(r"\baws_network_acl\w*")),
    ("AWS VPC", re.compile(r"\baws_vpc\w*")),
    ("AWS IAM command", re.compile(r"\baws\s+iam\s")),
    ("gcloud IAM binding", re.compile(r"\bgcloud\b[^\n]*\badd-iam-policy-binding\b")),
    ("Kubernetes role binding", re.compile(r"\bkubectl\b[^\n]*\b(?:role|clusterrole)binding\b", re.IGNORECASE)),
)


def retier_reason(text: str) -> str | None:
    """Why a change with this content or command is high risk, or None."""
    for label, rx in RETIER_PATTERNS:
        m = rx.search(text or "")
        if m:
            return f"{label} ({clip(m.group(0), 60)})"
    return None


def retier(root: str, key: str, reason: str) -> bool:
    """Raise the task to high risk for what it changes; a STANDARD task becomes MATERIAL with an OpenSpec change.
    Returns True when the task changed."""
    changed = []

    def apply(t):
        risk = t.setdefault("risk", {})
        if t.get("tier") == STANDARD:
            t["tier"] = MATERIAL
            t["change"] = t.get("change") or _new_change_name(root, t["key"], t.get("title", ""))
            t["openspec_intake"] = ensure_openspec_change(root, t["change"])
            add_history(t, "escalated", f"STANDARD -> MATERIAL: the change touches {reason}")
            changed.append(True)
        if risk.get("level") != "high":
            risk["level"] = "high"
            if not changed:
                add_history(t, "risk-raised", f"risk high: the change touches {reason}")
            changed.append(True)
        cats = risk.setdefault("categories", [])
        if "security" not in cats:
            cats.append("security")
    task = load_task(root, key)
    if not task or not is_open(task) or (task.get("tier") == MATERIAL and (task.get("risk") or {}).get("level") == "high"):
        return False
    update_task(root, key, apply)
    return bool(changed)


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
    """The task's OpenSpec change directory; after a native `openspec archive` it is the archived copy. A change name
    that is not one safe path segment (a ledger edited to `../../infra`) resolves to a directory that never exists,
    so it can neither exempt repository files from the contract nor point the plan elsewhere."""
    name = task.get("change", "")
    if name and not CHANGE_SAFE.match(str(name)):
        return changes_root(root) / ".invalid-change-name"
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


# ---------------------------------------------------------------------------------------------- contract

# Set by the hooks that import this module (their own process). The GROUNDWORK_* off switches are honoured only
# there: the task CLI ignores them, so Claude cannot lift a gate by setting a variable on a command it runs.
HOOK_PROCESS = False


def piece_on(name: str) -> bool:
    """A core-layer piece is on unless the owner switched it off in settings (GROUNDWORK_<NAME>=off), which only a
    hook process honours."""
    return not (HOOK_PROCESS and os.environ.get(f"GROUNDWORK_{name}", "").lower() == "off")


def contract_gate_on() -> bool:
    return gc is not None and piece_on("CONTRACT")


def has_contract(root: str, task: dict) -> bool:
    """The task is held to a contract: every task recorded since 2.8.0 (`contract_required` in the ledger, so deleting
    the file never turns the gates off; a missing file then reads as "no contract yet"), or any task whose contract
    file exists. Only a task carried over from an earlier release without one is not."""
    if task.get("contract_required"):
        return True
    try:
        return bool(task.get("key")) and contract_path(root, task["key"]).is_file()
    except (OSError, ValueError):
        return False


def ensure_contract(root: str, task: dict) -> Path | None:
    """Create the task's contract from the template when it does not exist (never overwrites one)."""
    if gc is None:
        return None
    path = contract_path(root, task["key"])
    if not task.get("contract_required"):
        task["contract_required"] = True
        update_task(root, task["key"], lambda t: t.__setitem__("contract_required", True))
    try:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            risk = "high" if (task.get("risk") or {}).get("level") == "high" else "low"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(gc.template(task["key"], task.get("title", ""), risk, task_cli()))
    except FileExistsError:
        pass
    except OSError:
        return None
    return path


def read_contract(root: str, key: str) -> str:
    try:
        path = contract_path(root, key)
        return "" if path.is_symlink() or not path.is_file() else path.read_text(errors="replace")
    except (OSError, ValueError):
        return ""


def contract_problems(root: str, task: dict, required_risk: str | None = None) -> list[str]:
    """Why the task's contract does not validate yet ([] when it does, or without the contract module).
    `required_risk="high"` checks it as if the task were already high risk (a change about to raise it)."""
    if gc is None or not task.get("key"):
        return []
    text = read_contract(root, task["key"])
    if not text:
        return [f"no contract yet (create it: {task_cli()} contract {task['key']})"]
    high = (task.get("risk") or {}).get("level") == "high" or required_risk == "high"
    return gc.validate(text, "high" if high else None)


def note_first_change(root: str, key: str) -> None:
    """At the first change, keep the requirements and plan checks as they were, so later edits can be reported."""
    def apply(t):
        if t.get("first_change_at"):
            return
        text = read_contract(root, key)
        t["first_change_at"] = now()
        t["contract_baseline"] = gc.requirements(text) if gc is not None else {}
        t["plan_baseline"] = gc.plan_lines(text) if gc is not None else {}
        add_history(t, "first-change", "contract validated; first change made")
    task = load_task(root, key)
    if task and not task.get("first_change_at"):
        update_task(root, key, apply)


def unconfirmed_requirement_changes(root: str, task: dict) -> list[str]:
    """Requirements and plan steps (CHECK / EXPECT) removed or edited after the first change, not reported yet."""
    if gc is None or not task.get("first_change_at"):
        return []
    text = read_contract(root, task["key"])
    changes = gc.requirement_changes(task.get("contract_baseline") or {}, gc.requirements(text))
    changes += [f"plan {c}" for c in gc.requirement_changes(task.get("plan_baseline") or {}, gc.plan_lines(text))]
    reported = set(task.get("requirement_changes_reported") or [])
    return [c for c in changes if c not in reported]


def mark_requirement_changes_reported(root: str, key: str, changes: list[str]) -> None:
    def apply(t):
        t["requirement_changes_reported"] = (list(t.get("requirement_changes_reported") or []) + changes)[-MAX_EVIDENCE:]
        for c in changes:
            add_history(t, "requirement-changed", c + " (needs owner confirmation)")
    update_task(root, key, apply)


def record_out_of_contract(root: str, key: str, detail: str, paths: list[str] | None = None) -> None:
    """An Out-of-contract change: the repository changed while the contract was incomplete, or during a review. It
    stays pending until a reply reports it, even if the change is undone meanwhile (report_out_of_contract)."""
    def apply(t):
        t["out_of_contract"] = (list(t.get("out_of_contract") or []) + [
            {"at": now(), "detail": clip(detail, 300), "paths": list(paths or [])[:20], "reported": False}
        ])[-MAX_EVIDENCE:]
        add_history(t, "out-of-contract", detail)
    update_task(root, key, apply)


def unreported_out_of_contract(task: dict) -> list[dict]:
    return [e for e in task.get("out_of_contract") or [] if not e.get("reported")]


OOC_MENTION = re.compile(r"\bout[- ]of[- ]contract\b", re.IGNORECASE)
# A report says what happened ("that was an out-of-contract change", "a command wrote … out of contract"); a general
# statement ("Groundwork tracks out-of-contract changes") or an avoidance is not one.
OOC_REPORT = re.compile(r"\b(?:was|were|is|are|made|wrote|written|changed|created|deleted|removed|modified|happened|"
                        r"occurred|caused|added|edited|undid|undone|reverted|restored)\b", re.IGNORECASE)
OOC_NEGATION = re.compile(r"\b(?:no|not|never|none|nothing|without|zero|neither|nor)\b|n't\b", re.IGNORECASE)


def reply_reports(entry: dict, text: str) -> bool:
    """A reply reports an Out-of-contract change when it names a path the change touched, or calls it an
    out-of-contract change in a clause that does not deny it ("there were no out-of-contract changes" is not a
    report)."""
    text = text or ""
    # a changed path counts only as a whole token: `infra/a.tf` is not named by `infra/a.tf.bak` or `xinfra/a.tf`
    if any(p and re.search(r"(?<![\w./-])" + re.escape(p) + r"(?![\w/-]|\.\w)", text) for p in entry.get("paths") or []):
        return True
    for clause in re.split(r"[.!?;:\n]+", text):
        if OOC_MENTION.search(clause) and not OOC_NEGATION.search(clause) and OOC_REPORT.search(clause):
            return True
    return False


def report_out_of_contract(root: str, key: str, text: str) -> list[str]:
    """Marks the pending Out-of-contract changes the reply reports; returns the details of those it does not."""
    missing: list[str] = []

    def apply(t):
        for e in t.get("out_of_contract") or []:
            if e.get("reported"):
                continue
            if reply_reports(e, text):
                e["reported"] = True
            else:
                missing.append(e.get("detail", ""))
    update_task(root, key, apply)
    return missing


def changed_paths(root: str, limit: int = 20) -> list[str]:
    """Paths git status reports now (rename targets included), for matching a reply that reports them."""
    out = git(root, "-c", "core.fsmonitor=false", "status", "--porcelain=v1", "--untracked-files=all") or ""
    return [ln[3:].split(" -> ")[-1].strip('"') for ln in out.splitlines() if len(ln) > 3][:limit]


def plan_checks(root: str, task: dict) -> list[dict]:
    """The contract's plan steps that declare a CHECK command (an untouched template step declares none)."""
    if gc is None or not task.get("key"):
        return []
    return [s for s in gc.plan_steps(read_contract(root, task["key"]))
            if s["check"] and not any(p in s["check"] or p in s["expect"] for p in gc.PLACEHOLDERS)]


def record_plan_check(root: str, key: str, step: str, cmd: str, ok: bool, exit_code: int | None) -> None:
    def apply(t):
        ev = t.setdefault("evidence", {})
        ev["plan_checks"] = (ev.get("plan_checks", []) + [
            {"step": step, "cmd": cmd, "ok": bool(ok), "exit_code": exit_code, "at": now(),
             "fingerprint": fingerprint(root, t)}])[-MAX_EVIDENCE * 2:]
        add_history(t, "plan-check", f"{step} {'passed' if ok else 'FAILED'}: {cmd}")
    update_task(root, key, apply)


def record_test_run(root: str, key: str, cmd: str, ok: bool) -> None:
    """A test runner the session executed, with its result and the fingerprint of the code it ran on: a "tests
    pass" claim needs a passing run on the current code, so a change made after the run (by any tool) shows."""
    def apply(t):
        ev = t.setdefault("evidence", {})
        ev["test_runs"] = (ev.get("test_runs", []) + [
            {"cmd": clip(cmd, 200), "ok": bool(ok), "at": now(), "fingerprint": fingerprint(root, t)}])[-MAX_EVIDENCE:]
    update_task(root, key, apply)


def passing_test_on_current_code(root: str, task: dict, fp: str | None = None) -> bool:
    runs = (task.get("evidence") or {}).get("test_runs", [])
    if not runs:
        return False
    fp = fp or fingerprint(root, task)
    current = [r for r in runs if r.get("fingerprint") == fp]
    return bool(current) and bool(current[-1].get("ok"))


def plan_check_problems(root: str, task: dict, fp: str | None = None) -> list[str]:
    """Plan steps without a passing check on the current code (the latest run of each step on `fp` decides)."""
    steps = plan_checks(root, task)
    if not steps:
        return []
    fp = fp or fingerprint(root, task)
    runs = (task.get("evidence") or {}).get("plan_checks", [])
    problems = []
    for s in steps:
        mine = [r for r in runs if r.get("step") == s["id"] and r.get("cmd") == s["check"]]
        current = [r for r in mine if r.get("fingerprint") == fp]
        if current and current[-1].get("ok"):
            continue
        why = ("its last run on the current code failed" if current else
               "not re-run since the code changed" if mine else "never run")
        problems.append(f"plan step {s['id']} check `{s['check']}` has no passing run on the current code ({why}); "
                        "run it exactly as written")
    return problems


def _blob(root: str, rel: str) -> str:
    p = os.path.join(root, rel)
    if not os.path.lexists(p):
        return "gone"
    if os.path.isdir(p):
        return "dir"
    return (git(root, "hash-object", "--no-filters", "--", rel) or "").strip() or "?"


def dirty_baseline(root: str, limit: int = 500) -> dict:
    """{path: content hash} of the files already changed or untracked when the task began (the owner's work in
    progress), so completion can tell them from the task's own changes."""
    out = git(root, "-c", "core.fsmonitor=false", "status", "--porcelain=v1", "-z", "--untracked-files=all") or ""
    paths = [e[3:] for e in out.split("\0") if len(e) > 3]
    return {rel: _blob(root, rel) for rel in paths[:limit] if _scope_path(rel)}


def changed_files(root: str, task: dict) -> list[str]:
    """Files the task changed, except openspec/, generated caches and documentation-only paths: uncommitted and
    untracked changes against HEAD, plus files in commits made by this repository's git user since the task began
    (from the merge base with the task's base commit, so commits brought in by a pull or checkout do not count).
    Files that were already changed when the task began and still have the same content are the owner's work in
    progress, not the task's."""
    files = set((git(root, "diff", "--name-only", "-z", "HEAD", "--") or "").split("\0"))
    files |= set((git(root, "ls-files", "-z", "--others", "--exclude-standard") or "").split("\0"))
    base = task.get("base_commit") or ""
    if base and base != EMPTY_TREE:
        mb = (git(root, "merge-base", base, "HEAD") or "").strip()
        ident = re.search(r"<([^>]*)>", git(root, "var", "GIT_AUTHOR_IDENT") or "")
        me = (ident.group(1) if ident else "").strip().lower()
        log_out = git(root, "log", "--no-merges", "--format=%x01%ae", "--name-only", "-z", f"{mb}..HEAD") if mb else ""
        for chunk in (log_out or "").split("\x01")[1:]:
            lines = [x for x in chunk.replace("\0", "\n").split("\n") if x.strip()]
            if lines and me and lines[0].strip().lower() == me:
                files |= set(lines[1:])
    baseline = task.get("baseline_files") or {}
    keep = {f for f in files if f and _scope_path(f) and not _docs_only(f)
            and not (f in baseline and _blob(root, f) == baseline[f])}
    return sorted(keep)


def _named_in(rel: str, text: str) -> bool:
    """`rel` or one of its parent directories appears in `text` as a path of its own."""
    candidates = [rel] + ["/".join(rel.split("/")[:i]) for i in range(len(rel.split("/")) - 1, 0, -1)]
    return any(re.search(r"(?<![\w./-])" + re.escape(c) + r"(?:/|(?![\w.-]))", text) for c in candidates)


def stray_change_problems(root: str, task: dict) -> list[str]:
    """Changed files the contract's Plan never names (a path, or a directory that holds it, in a plan step)."""
    if gc is None or not task.get("key"):
        return []
    plan = "\n".join(gc.parse(read_contract(root, task["key"]))["sections"].get("plan", []))
    if not plan.strip():
        return []
    stray = [rel for rel in changed_files(root, task) if not _named_in(rel, plan)]
    if not stray:
        return []
    shown = ", ".join(stray[:20]) + (f" (+{len(stray) - 20} more)" if len(stray) > 20 else "")
    return [f"changed file(s) no contract plan step names: {shown}. Name each in the plan step that changes it (or "
            "its directory), or confirm with the owner"]


def status_entries(root: str) -> dict | None:
    """{path: "status code, size, modification time"} for each path git status lists (untracked included), outside
    openspec/ and generated caches; None when git cannot read the repository. Two snapshots tell which paths a call
    changed, as opposed to files that were already changed before it."""
    out = git(root, "-c", "core.fsmonitor=false", "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if out is None:
        return None
    entries = {}
    items = out.split("\0")
    i = 0
    while i < len(items):
        e = items[i]
        i += 1
        if len(e) < 4:
            continue
        if e[0] in "RC":
            i += 1  # the rename source follows as its own item
        rel = e[3:]
        if not _scope_path(rel):
            continue
        try:
            st = os.lstat(os.path.join(root, rel))
            entries[rel] = f"{e[:2]}\t{st.st_size}\t{st.st_mtime_ns}"
        except OSError:
            entries[rel] = f"{e[:2]}\tgone"
    return entries


def repo_status(root: str) -> str | None:
    """A record of the work tree that the change detection compares before and after a Bash call or a review:
    `git status --porcelain` (untracked files included) plus each listed file's size and modification time, so a
    second change to an already-modified file shows too. None when git cannot read the repository."""
    out = git(root, "-c", "core.fsmonitor=false", "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if out is None:
        return None
    # The checked-out commit and branch: a checkout, reset or commit from a clean tree leaves the status empty.
    parts = [f"HEAD\t{(git(root, 'rev-parse', '-q', '--verify', 'HEAD') or '').strip()}\t"
             f"{(git(root, 'symbolic-ref', '-q', 'HEAD') or '').strip()}"]
    for entry in out.split("\0"):
        # openspec/ (the plan, which hooks create and update) and generated caches are outside the comparison, as
        # they are outside the fingerprint
        if len(entry) < 4 or not _scope_path(entry[3:]):
            continue
        try:
            st = os.lstat(os.path.join(root, entry[3:]))
            parts.append(f"{entry}\t{st.st_size}\t{st.st_mtime_ns}")
        except OSError:
            parts.append(f"{entry}\tgone")
    # What hides a change from `git status`: index flags (assume-unchanged, skip-worktree) with the flagged files'
    # size and time, and the ignore rules that are not in the work tree (info/exclude, core.excludesFile,
    # submodule.*.ignore).
    for rel in flagged_paths(root):
        try:
            st = os.lstat(os.path.join(root, rel))
            parts.append(f"flag\t{rel}\t{st.st_size}\t{st.st_mtime_ns}")
        except OSError:
            parts.append(f"flag\t{rel}\tgone")
    parts.append("ignore\t" + hidden_rules_digest(root))
    # A `.git` entry planted in a tracked directory makes git treat that directory as another repository and stop
    # listing its changes; the entries themselves are part of the state.
    parts += [f"nested-git\t{d}" for d in nested_git_dirs(root)]
    # openspec/ content is outside the comparison, but what each change folder is (a folder, or a link to somewhere
    # else) is part of it: a change folder swapped for a link would point the plan's exemption at other files.
    if os.path.islink(os.path.join(root, "openspec")):
        parts.append(f"link\topenspec\t{os.readlink(os.path.join(root, 'openspec'))}")
    for sub in ("openspec", "openspec/changes", "openspec/changes/archive"):
        try:
            with os.scandir(os.path.join(root, sub)) as it:
                for e in it:
                    if e.is_symlink():
                        parts.append(f"link\t{sub}/{e.name}\t{os.readlink(e.path)}")
        except OSError:
            pass
    return hashlib.sha256("\n".join(parts).encode("utf-8", "replace")).hexdigest() + f":{len(parts)}"


def nested_git_dirs(root: str, limit: int = 5000) -> list[str]:
    """Directories holding tracked files (or the Task's own work) that contain a `.git` entry of their own."""
    dirs = set()
    for f in (git(root, "ls-files", "-z", "--cached") or "").split("\0")[:limit * 4]:
        parts = f.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:i]))
        if len(dirs) > limit:
            break
    return sorted(d for d in dirs if os.path.lexists(os.path.join(root, d, ".git")))


def flagged_paths(root: str, env: dict | None = None) -> list[str]:
    """Index entries marked assume-unchanged (lower-case tag) or skip-worktree (`S`) in `git ls-files -v`."""
    out = (_git_in(root, env, "ls-files", "-v", "-z") if env else git(root, "ls-files", "-v", "-z")) or ""
    return [e[2:] for e in out.split("\0") if len(e) > 2 and (e[0].islower() or e[0] == "S")]


def hidden_rules_digest(root: str) -> str:
    """Hash of the ignore rules kept outside the work tree, so a rule added to hide a new file is itself a change."""
    chunks = []
    info = (git(root, "rev-parse", "--git-path", "info/exclude") or "").strip()
    excludes = (git(root, "config", "--path", "--get", "core.excludesFile") or "").strip()
    for p in (os.path.join(root, info) if info else "", os.path.expanduser(excludes) if excludes else ""):
        try:
            with open(p, "rb") as fh:
                chunks.append(hashlib.sha256(fh.read()).hexdigest())
        except OSError:
            chunks.append("-")
    chunks.append(git(root, "config", "--get-regexp", r"^submodule\..*\.ignore$") or "")
    chunks.append(excludes)
    return hashlib.sha256("\0".join(chunks).encode("utf-8", "replace")).hexdigest()[:16]


def status_summary(root: str, limit: int = 8) -> str:
    """The changed paths git reports now, for the owner-facing message."""
    out = git(root, "-c", "core.fsmonitor=false", "status", "--porcelain=v1", "--untracked-files=all") or ""
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return ", ".join(ln[3:] for ln in lines[:limit]) + (f" (+{len(lines) - limit} more)" if len(lines) > limit else "")


# ---------------------------------------------------------------------------------------------- evidence

# Generated caches that running the verification itself creates; never part of the fingerprint.
GENERATED_CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".terraform"}
FINGERPRINT_TIMEOUT = 8  # per git call; keeps a slow tree from stalling a hook in most cases
LARGE_UNTRACKED = 5_000_000  # untracked files above this are fingerprinted by size and mtime, not hashed


def _generated(rel: str) -> bool:
    return any(part in GENERATED_CACHE_DIRS for part in rel.split("/")[:-1])


DOC_SUFFIXES = (".md", ".png", ".jpg", ".jpeg", ".gif", ".svg")


def _docs_only(rel: str) -> bool:
    """A documentation file, by its own path: CHANGELOG.md at the root, any file named README.md, or a Markdown or image
    file under docs/. A file inside a directory that merely has such a name (`README.md/x.py`) is not. Documentation
    edits never change what the code does, so they keep reviews and checks current."""
    if rel == "CHANGELOG.md" or rel.rsplit("/", 1)[-1] == "README.md":
        return True
    return rel.startswith("docs/") and rel.endswith(DOC_SUFFIXES)


def _drop_docs(root: str, env: dict) -> bool:
    """Remove documentation files (_docs_only, decided per file path) from the temporary index; per file, not by glob,
    because a glob such as `**/README.md` also matches a directory of that name. False when git fails."""
    listed = _git_in(root, env, "ls-files", "-z", "--cached")
    if listed is None:
        return False
    docs = [f for f in listed.split("\0") if f and _docs_only(f)]
    if not docs:
        return True
    try:
        r = subprocess.run(["git", *SAFE_GIT, "-C", root, "rm", "-q", "--cached", "--ignore-unmatch",
                            "--pathspec-from-file=-",
                            "--pathspec-file-nul"], input="\0".join(":(literal)" + f for f in docs) + "\0",
                           capture_output=True, text=True, errors="replace", timeout=FINGERPRINT_TIMEOUT,
                           env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", **env})
    except Exception:
        return False
    return r.returncode == 0


def _git_in(root: str, env: dict, *args) -> str | None:
    try:
        r = subprocess.run(["git", *SAFE_GIT, "-C", root, *args], capture_output=True, text=True, errors="replace",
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
        # assume-unchanged and skip-worktree make `git add` skip a changed file; they are cleared in the temporary
        # index, except for skip-worktree files a sparse checkout left off disk.
        sparse = (git(root, "config", "--bool", "--get", "core.sparseCheckout") or "").strip() == "true"
        flagged = [p for p in flagged_paths(root, env) if not sparse or os.path.lexists(os.path.join(root, p))]
        # one flag per call: git update-index applies only the last of several marking options
        if flagged and (_git_in(root, env, "update-index", "--no-assume-unchanged", "--", *flagged) is None or
                        _git_in(root, env, "update-index", "--no-skip-worktree", "--", *flagged) is None):
            return "unavailable-" + os.urandom(8).hex()
        caches = [f":(exclude,glob)**/{d}/**" for d in sorted(GENERATED_CACHE_DIRS)]
        # Large untracked files (provider binaries, downloads) are fingerprinted by size and mtime instead of
        # hashed, so the cost stays bounded (found by independent review: 150 MB untracked took ~9 s).
        big = []
        for rel in (git(root, "ls-files", "-z", "--others", "--exclude-standard") or "").split("\0"):
            if rel and not rel.startswith("openspec/") and not _generated(rel) and not _docs_only(rel):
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
                        *[f":(glob)**/{d}/**" for d in sorted(GENERATED_CACHE_DIRS)]) is not None and \
                _drop_docs(root, env):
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
                *[f":(glob)**/{d}/**" for d in sorted(GENERATED_CACHE_DIRS)]) is None or not _drop_docs(root, env):
            return None
        tree = (_git_in(root, env, "write-tree") or "").strip()
    return tree[:16] or None


def record_verification(root: str, key: str, cmd: str, ok: bool, detail: str = "") -> None:
    def apply(t):
        ev = t.setdefault("evidence", {})
        ev["verifications"] = (ev.get("verifications", []) + [
            {"cmd": cmd, "ok": bool(ok), "ts": now(), "fp": fingerprint(root, t), "detail": clip(detail, 200)}])[-MAX_EVIDENCE:]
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
    """What a task still lacks to complete on evidence: when it has a contract, a valid contract, every plan check
    passing on the current code and no changed file outside the plan (any tier); for MATERIAL tasks also the OpenSpec
    tasks, declared verifications and review."""
    contract = []
    if gc is not None and has_contract(root, task):
        contract = [f"task contract: {p}" for p in contract_problems(root, task)]
        contract += stray_change_problems(root, task) + plan_check_problems(root, task)
        if contract and not piece_on("DONE"):
            try:
                import groundwork_core_state as gcs
                gcs.log("done rules not required (GROUNDWORK_DONE=off)", f"{task['key']}: " + "; ".join(contract))
            except Exception:
                pass
            contract = []
    if task.get("tier") != MATERIAL:
        return contract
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
    return problems + contract


def complete(root: str, key: str) -> tuple[bool, str]:
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is already {task.get('state')}"
    problems = completion_problems(root, task)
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


def cancel(root: str, key: str) -> tuple[bool, str]:
    task = load_task(root, key)
    if not task:
        return False, f"no task {key} in this repository's ledger"
    if not is_open(task):
        return False, f"{key} is already {task.get('state')}"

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
    if not task.get("first_change_at") and contract_gate_on() and has_contract(root, task):
        missing = contract_problems(root, task)
        if missing:
            return (f"fill the task contract ({len(missing)} item(s) missing; `{task_cli()} contract {key}` prints "
                    "its path and what is missing): no file change is allowed before it validates")
    if task.get("tier") != MATERIAL:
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


def open_task_lines(cwd: str, limit: int = 700, session_id: str = "") -> list[str]:
    """Compact lines for the SessionStart snapshot: the open tasks bound to this session in full, every other open
    task of the repository as a count only (another session's task is not this session's work)."""
    root = repo_root(cwd)
    if not root:
        return []
    every = open_tasks(root)
    if not every:
        return []
    tasks = bound_tasks(root, session_id) if piece_on("SESSION_CONTEXT") else every
    if not piece_on("SESSION_CONTEXT") and len(every) > len(bound_tasks(root, session_id)):
        try:
            import groundwork_core_state as gcs
            gcs.log("other sessions' tasks shown (GROUNDWORK_SESSION_CONTEXT=off)",
                    f"{len(every)} open task(s) listed for session {str(session_id)[:12]}")
        except Exception:
            pass
    others = len(every) - len(tasks)
    other_line = (f"other open tasks in this repository (not bound to this session): {others} ({task_cli()} list; "
                  "naming a key in a work prompt binds that task to the session)") if others else ""
    if not tasks:
        return [other_line]
    lines = [f"this session's open tasks (Groundwork task ledger; details: {task_cli()} show <KEY>):"]
    used = len(lines[0]) + len(other_line)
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
    return lines + ([other_line] if other_line else [])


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
    s = sub.add_parser("contract", help="the task's contract file (created from the template when missing) and "
                                        "what it still lacks")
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
    if a.cmd == "contract":
        t = load_task(root, key)
        if not t:
            print(f"no task {key} in {root}", file=sys.stderr)
            return 1
        path = ensure_contract(root, t)
        if path is None:
            print("the contract module is not installed", file=sys.stderr)
            return 1
        print(f"contract: {path}")
        problems = contract_problems(root, t)
        if not problems:
            print("valid: file changes for this task are allowed")
            return 0
        print(f"not valid yet ({len(problems)}):")
        print("\n".join(f"  - {p}" for p in problems))
        return 1
    if a.cmd == "note":
        ok = add_note(root, key, " ".join(a.text)) is not None
        msg = f"{key}: note recorded (not a task; nothing was changed)" if ok else f"no task {key} in this repository's ledger"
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
