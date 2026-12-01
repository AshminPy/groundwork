#!/usr/bin/env python3
"""Groundwork workflow state engine (openspec/changes/cloudops-platform-mvp/, section 9).

A deterministic layer on top of the task ledger (groundwork_tasks.py). Claude does the work of a step; this module
decides what may happen next:
  - explicit run and step states, and one transition table; a transition outside it is refused, and the refusal
    is written to the transition log like any other attempt
  - workflow definitions are JSON data (workflows/<name>.json), validated against workflows/schema.json
  - persistence: <ledger>/runs/<run_id>.json plus an append-only <ledger>/runs/<run_id>.transitions.jsonl, written
    under the ledger's own lock
  - scheduling: `next` lists every READY step whose needs are COMPLETED; `claim` is atomic, one agent per step; a
    FAILED, CANCELLED or BLOCKED need moves its dependents to BLOCKED
  - gates: validate and review steps complete only on evidence for the current code fingerprint (the ledger's
    evidence_state); approval steps only through `approve`, run by a person outside Claude Code; a code change
    moves completed gate steps back (stale invalidation); every workflow ends with a knowledge-note step that
    completes only on a note in a configured folder that mentions the task key and run id and was updated in the run
  - recovery: expired leases become INTERRUPTED; `resume` makes them READY within the retry policy; replaying the
    same `submit` is a no-op
  - completion: a run is COMPLETED only when every step is COMPLETED and completion_problems() is empty, and then
    the ledger task is completed as well

Standard library only. CLI: python3 groundwork_engine.py --help (also `groundwork workflow ...`).
"""
import argparse
import fnmatch
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_tasks as gt  # noqa: E402

ENGINE_SCHEMA = 1

# ---------------------------------------------------------------------------------------------- states

PENDING, READY, RUNNING, VALIDATING, REVIEWING = "PENDING", "READY", "RUNNING", "VALIDATING", "REVIEWING"
AWAITING_APPROVAL, COMPLETED, FAILED, BLOCKED = "AWAITING_APPROVAL", "COMPLETED", "FAILED", "BLOCKED"
INTERRUPTED, CANCELLED = "INTERRUPTED", "CANCELLED"
RUN_STATES = (PENDING, READY, RUNNING, VALIDATING, REVIEWING, AWAITING_APPROVAL, COMPLETED, FAILED, BLOCKED,
              INTERRUPTED, CANCELLED)
STEP_STATES = RUN_STATES  # AWAITING_APPROVAL is used by approval steps only (see step_allowed)
TERMINAL = frozenset({COMPLETED, FAILED, CANCELLED})
WORKING = frozenset({RUNNING, VALIDATING, REVIEWING})

KINDS = ("work", "validate", "review", "approval")
GATE_KINDS = frozenset({"validate", "review", "approval"})
CLAIM_STATE = {"work": RUNNING, "validate": VALIDATING, "review": REVIEWING}

STEP_TRANSITIONS = {
    PENDING: {READY, AWAITING_APPROVAL, BLOCKED, CANCELLED},
    READY: {RUNNING, VALIDATING, REVIEWING, PENDING, CANCELLED},
    RUNNING: {COMPLETED, FAILED, READY, INTERRUPTED, CANCELLED},
    VALIDATING: {COMPLETED, FAILED, READY, INTERRUPTED, CANCELLED},
    REVIEWING: {COMPLETED, FAILED, READY, INTERRUPTED, CANCELLED},
    AWAITING_APPROVAL: {COMPLETED, PENDING, CANCELLED},
    INTERRUPTED: {READY, FAILED, CANCELLED},
    COMPLETED: {READY, PENDING, AWAITING_APPROVAL},  # stale invalidation of gate steps only
    BLOCKED: {CANCELLED},
    FAILED: set(),
    CANCELLED: set(),
}

_ACTIVE_RUN = {READY, RUNNING, VALIDATING, REVIEWING, AWAITING_APPROVAL, BLOCKED, INTERRUPTED}
RUN_TRANSITIONS = {PENDING: {READY, AWAITING_APPROVAL, CANCELLED}, COMPLETED: set(), FAILED: set(), CANCELLED: set()}
for _s in _ACTIVE_RUN:
    RUN_TRANSITIONS[_s] = (_ACTIVE_RUN - {_s}) | {COMPLETED, FAILED, CANCELLED}


def step_allowed(kind: str, frm: str, to: str) -> bool:
    """The step transition table plus the per-kind rules: a claim enters the kind's own working state, approval
    steps wait in AWAITING_APPROVAL (never READY or a working state), and only gate steps go back from COMPLETED."""
    if kind not in KINDS or to not in STEP_TRANSITIONS.get(frm, set()):
        return False
    if to in WORKING and CLAIM_STATE.get(kind) != to:
        return False
    if kind == "approval" and to in WORKING | {READY, INTERRUPTED}:
        return False
    if to == AWAITING_APPROVAL and kind != "approval":
        return False
    if frm == COMPLETED and kind not in GATE_KINDS:
        return False
    return True


def run_allowed(frm: str | None, to: str) -> bool:
    if frm is None:
        return to == PENDING  # creation
    return to in RUN_TRANSITIONS.get(frm, set())


# ---------------------------------------------------------------------------------------------- definitions


def workflows_dir() -> Path:
    """Definitions: $GROUNDWORK_WORKFLOWS_DIR, else workflows/ next to hooks/ in a clone, else the installed copy."""
    env = os.environ.get("GROUNDWORK_WORKFLOWS_DIR")
    if env:
        return Path(env)
    clone = Path(__file__).resolve().parent.parent / "workflows"
    return clone if clone.is_dir() else gt.claude_dir() / "groundwork" / "workflows"


NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
RUN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{4,100}$")


def _schema_errors(value, schema: dict, root_schema: dict, path: str = "$") -> list[str]:
    """The JSON Schema subset workflows/schema.json uses: $ref (local), type, enum, required, properties,
    additionalProperties false, items, minItems, uniqueItems, minLength, pattern, minimum, maximum."""
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/"):
            return [f"{path}: unsupported $ref {ref}"]
        target = root_schema
        for part in ref[2:].split("/"):
            target = target[part]
        return _schema_errors(value, target, root_schema, path)
    errors = []
    types = {"object": dict, "array": list, "string": str, "boolean": bool}
    t = schema.get("type")
    if t == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            return [f"{path}: expected integer"]
    elif t in types and not isinstance(value, types[t]):
        return [f"{path}: expected {t}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: shorter than {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: {value!r} does not match {schema['pattern']}")
    if isinstance(value, int) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: above {schema['maximum']}")
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}: missing {req}")
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errors += _schema_errors(v, props[k], root_schema, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unknown field {k}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if schema.get("uniqueItems") and len({json.dumps(v, sort_keys=True) for v in value}) != len(value):
            errors.append(f"{path}: items are not unique")
        if "items" in schema:
            for i, v in enumerate(value):
                errors += _schema_errors(v, schema["items"], root_schema, f"{path}[{i}]")
    return errors


def topo_order(steps: list[dict]) -> list[str] | None:
    """Kahn's algorithm in definition order; None when the needs graph has a cycle."""
    needs = {s["id"]: list(s.get("needs", [])) for s in steps}
    order, done = [], set()
    while len(order) < len(needs):
        ready = [sid for sid in needs if sid not in done and all(n in done for n in needs[sid])]
        if not ready:
            return None
        for sid in ready:
            order.append(sid)
            done.add(sid)
    return order


REQUIRED_CRITERIA = {"validate": {"verification", "command"}, "review": {"review"}, "approval": {"approval"}}
KIND_ONLY = {"review": "review", "approval": "approval",  # criterion type -> the only kind that may use it
             "knowledge_note": "work"}


def validate_definition(defn, schema: dict | None = None) -> list[str]:
    """Schema errors plus the rules a schema cannot state: unique ids, known needs, no cycle, each gate kind has its
    gate criterion, review/approval criteria only on their own kind, and simple, exact commands."""
    if schema is None:
        try:
            schema = json.loads((workflows_dir() / "schema.json").read_text())
        except Exception as exc:
            return [f"workflows/schema.json unreadable: {exc}"]
    errors = _schema_errors(defn, schema, schema)
    if errors:
        return errors
    ids = [s["id"] for s in defn["steps"]]
    if len(set(ids)) != len(ids):
        errors.append("step ids are not unique")
    for s in defn["steps"]:
        for n in s["needs"]:
            if n not in ids:
                errors.append(f"step {s['id']}: needs unknown step {n}")
            if n == s["id"]:
                errors.append(f"step {s['id']}: needs itself")
        types = {c["type"] for c in s["acceptance"]}
        if s["kind"] in REQUIRED_CRITERIA and not types & REQUIRED_CRITERIA[s["kind"]]:
            errors.append(f"step {s['id']}: a {s['kind']} step needs a {'/'.join(sorted(REQUIRED_CRITERIA[s['kind']]))} criterion")
        for c in s["acceptance"]:
            if KIND_ONLY.get(c["type"], s["kind"]) != s["kind"]:
                errors.append(f"step {s['id']}: a {c['type']} criterion belongs on a {KIND_ONLY[c['type']]} step")
            if c["type"] == "command":
                cmd = " ".join(str(c.get("run", "")).split())
                if not cmd or gt.PLACEHOLDER.search(cmd) or not gt._simple_command(cmd):
                    errors.append(f"step {s['id']}: command criterion must be one exact, simple command")
            elif "run" in c:
                errors.append(f"step {s['id']}: only a command criterion takes `run`")
    if not errors and topo_order(defn["steps"]) is None:
        errors.append("the needs graph has a cycle")
    if not errors:
        notes = [s["id"] for s in defn["steps"] if any(c["type"] == "knowledge_note" for c in s["acceptance"])]
        if len(notes) != 1:
            errors.append("every workflow ends with exactly one knowledge-note step (a work step with a "
                          f"knowledge_note criterion); found {len(notes)}")
        else:
            needs = {s["id"]: s["needs"] for s in defn["steps"]}
            ancestors, todo = set(), list(needs[notes[0]])
            while todo:
                sid = todo.pop()
                if sid not in ancestors:
                    ancestors.add(sid)
                    todo.extend(needs[sid])
            if ancestors != set(needs) - {notes[0]}:
                errors.append("the knowledge-note step must be last: it must come after every other step")
    if not errors and defn.get("kind") == "plan":
        errors += plan_problems(defn)
    return errors


PLAN_REQUIRED = ("objective", "scope")
ISOLATED_MODES = frozenset({"background", "team"})


def _glob_base(pattern: str) -> str:
    """The literal directory prefix of a path glob: `hooks/**` -> `hooks`, `a/b.py` -> `a/b.py`."""
    parts = []
    for part in pattern.strip().strip("/").split("/"):
        if any(ch in part for ch in "*?["):
            break
        parts.append(part)
    return "/".join(parts)


def globs_overlap(a: str, b: str) -> bool:
    """True when two path globs can name the same file (conservative: a shared literal prefix counts)."""
    a, b = a.strip().strip("/"), b.strip().strip("/")
    if a == b or fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a):
        return True
    ba, bb = _glob_base(a), _glob_base(b)
    if not ba or not bb:
        return True
    wild_a, wild_b = ba != a, bb != b
    return (wild_a and (bb == ba or bb.startswith(ba + "/"))) or (wild_b and (ba == bb or ba.startswith(bb + "/")))


def _within(path_glob: str, scope_glob: str) -> bool:
    p, s = path_glob.strip().strip("/"), scope_glob.strip().strip("/")
    if p == s or fnmatch.fnmatch(p, s):
        return True
    base = _glob_base(s)
    return base != s and (not base or p == base or p.startswith(base + "/"))


def _ancestors(steps: list[dict]) -> dict[str, set[str]]:
    needs = {s["id"]: list(s["needs"]) for s in steps}
    out: dict[str, set[str]] = {}
    for sid in needs:
        seen, todo = set(), list(needs[sid])
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                todo.extend(needs.get(n, []))
        out[sid] = seen
    return out


def plan_problems(defn: dict) -> list[str]:
    """Rules for a project plan beyond a definition's: an objective and scope, isolated steps declare their files,
    every file is inside the scope, and steps that can run at the same time never share a file."""
    errors = [f"a plan needs `{k}`" for k in PLAN_REQUIRED if k not in defn]
    if errors:
        return errors
    scope = defn["scope"]["paths"]
    steps = defn["steps"]
    for k, v in (defn.get("groups") or {}).items():
        if not (isinstance(k, str) and re.fullmatch(r"[A-Za-z]", k) and isinstance(v, str) and 0 < len(v) <= 80):
            errors.append(f"groups: {k!r} must map one letter to a name of 1-80 characters")
    for s in steps:
        if s.get("mode") in ISOLATED_MODES and not s.get("files"):
            errors.append(f"step {s['id']}: a {s['mode']} step must declare the `files` it may change")
        for f in s.get("files", []):
            if not any(_within(f, sc) for sc in scope):
                errors.append(f"step {s['id']}: file {f} is outside the plan scope")
    anc = _ancestors(steps)
    for i, x in enumerate(steps):
        for y in steps[i + 1:]:
            if x["id"] in anc[y["id"]] or y["id"] in anc[x["id"]]:
                continue
            shared = sorted({f"{fa} ~ {fb}" for fa in x.get("files", []) for fb in y.get("files", [])
                             if globs_overlap(fa, fb)})
            if shared:
                errors.append(f"steps {x['id']} and {y['id']} can run concurrently but both own {', '.join(shared)}; "
                              "add a `needs` edge or split the files")
    return errors


def load_plan(path: str) -> dict:
    """A plan file, validated like a definition plus plan rules. Raises ValueError with every problem."""
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise ValueError(f"no plan file {path}")
    try:
        defn = json.loads(p.read_text())
    except Exception as exc:
        raise ValueError(f"plan {path} is not JSON: {exc}") from None
    if not isinstance(defn, dict) or defn.get("kind") != "plan":
        raise ValueError(f"plan {path} must have \"kind\": \"plan\"")
    errors = validate_definition(defn)
    if errors:
        raise ValueError(f"plan {path} is invalid: " + "; ".join(errors))
    return defn


def load_definition(name: str) -> dict:
    if not NAME_RE.match(name or ""):
        raise ValueError(f"not a workflow name: {name!r}")
    path = workflows_dir() / f"{name}.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"no workflow definition {name} in {workflows_dir()}")
    defn = json.loads(path.read_text())
    errors = validate_definition(defn)
    if not errors and defn["name"] != name:
        errors = [f"definition name {defn['name']!r} does not match its file name"]
    if errors:
        raise ValueError(f"workflow {name} is invalid: " + "; ".join(errors))
    return defn


def list_definitions() -> list[dict]:
    out = []
    for p in sorted(workflows_dir().glob("*.json")):
        if p.name == "schema.json":
            continue
        try:
            d = load_definition(p.stem)
            out.append({"name": d["name"], "title": d["title"], "tier": d["tier"], "steps": len(d["steps"]),
                        "valid": True})
        except Exception as exc:
            out.append({"name": p.stem, "valid": False, "error": gt.clip(exc, 300)})
    return out


# ---------------------------------------------------------------------------------------------- persistence


class Actor:
    """Who asks for a transition. Session id and agent are recorded on every log entry."""

    def __init__(self, agent: str = "", session_id: str = ""):
        in_claude = bool(os.environ.get("CLAUDECODE"))
        self.session_id = gt.clip(session_id or os.environ.get("GROUNDWORK_SESSION_ID")
                                  or os.environ.get("CLAUDE_CODE_SESSION_ID") or "terminal", 80)
        default = os.environ.get("GROUNDWORK_AGENT") or (f"claude:{self.session_id[:12]}" if in_claude else _user())
        self.agent = gt.clip(agent or default, 80)

    def owns(self, st: dict) -> bool:
        """A claim belongs to one agent in one session: two sessions using the same agent name are different owners."""
        return st.get("agent") == self.agent and st.get("session_id") == self.session_id


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return "unknown"


def runs_dir(root: str) -> Path:
    return gt.ledger_dir(root) / "runs"


def _legacy_runs_dir(root: str) -> Path | None:
    legacy = gt.legacy_ledger_dir(root)
    return legacy / "runs" if legacy is not None else None


def _run_dir_of(root: str, run_id: str) -> Path:
    """The project runs folder, or the pre-project per-worktree one when the run only exists there."""
    legacy = _legacy_runs_dir(root)
    if legacy is not None and not (runs_dir(root) / f"{run_id}.json").exists() and (legacy / f"{run_id}.json").is_file():
        return legacy
    return runs_dir(root)


def _run_path(root: str, run_id: str) -> Path:
    if not RUN_ID_RE.match(run_id or ""):
        raise ValueError(f"not a run id: {run_id!r}")
    return _run_dir_of(root, run_id) / f"{run_id}.json"


def log_path(root: str, run_id: str) -> Path:
    return _run_dir_of(root, run_id) / f"{run_id}.transitions.jsonl"


def where(root: str) -> str:
    """Where runs are read from, so a 'not found' names the ledger and the config directory it came from."""
    hint = "" if os.environ.get("CLAUDE_CONFIG_DIR") else "; CLAUDE_CONFIG_DIR is not set"
    return f"looked in {runs_dir(root)}{hint}"


def load_run(root: str, run_id: str) -> dict | None:
    try:
        p = _run_path(root, run_id)
        if p.is_symlink() or not p.is_file():
            return None
        data = json.loads(p.read_text())
    except Exception:
        return None
    return data if isinstance(data, dict) and data.get("run_id") == run_id else None


def load_runs(root: str) -> list[dict]:
    ids = []
    for d in (runs_dir(root), _legacy_runs_dir(root)):
        if d is not None and d.is_dir():
            ids += [p.stem for p in sorted(d.glob("*.json")) if p.stem not in ids]
    runs = [r for r in (load_run(root, rid) for rid in ids) if r]
    runs.sort(key=lambda r: r.get("created_at", 0))
    return runs


def _save_run(root: str, run: dict) -> None:
    run["updated_at"] = gt.now()
    gt._write_json(_run_path(root, run["run_id"]), run)


def _append(root: str, run: dict, entry: dict) -> None:
    """Append-only log; the caller holds the ledger lock."""
    p = log_path(root, run["run_id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_log(root: str, run_id: str) -> list[dict]:
    try:
        return [json.loads(line) for line in log_path(root, run_id).read_text().splitlines() if line.strip()]
    except Exception:
        return []


class Ctx:
    """One locked operation on one run: the actor, the task, and the fingerprint computed once."""

    def __init__(self, root: str, run: dict, actor: Actor, op: str):
        self.root, self.run, self.actor, self.op = root, run, actor, op
        self.task = gt.load_task(root, run["task_key"]) or {}
        self.fp = gt.fingerprint(root, self.task)
        self._plan = self._state = None

    @property
    def plan(self) -> dict:
        if self._plan is None:
            self._plan = gt.read_plan(self.root, self.task) if self.task else {
                "exists": False, "verify": [], "problems": [], "sources": {}, "tasks_total": 0, "tasks_done": 0}
        return self._plan

    @property
    def evidence(self) -> dict:
        if self._state is None:
            self._state = gt.evidence_state(self.root, self.task, self.plan) if self.task else \
                {"verify": {}, "review": None}
        return self._state

    def log(self, entity: str, step: str, frm, to: str, reason: str, evidence=(), refused: bool = False) -> None:
        _append(self.root, self.run, {
            "ts": gt.now(), "run_id": self.run["run_id"], "task_key": self.run["task_key"], "entity": entity,
            "step": step, "from": frm, "to": to, "session_id": self.actor.session_id, "agent": self.actor.agent,
            "op": self.op, "op_id": os.urandom(8).hex(), "reason": gt.clip(reason, 500), "evidence": [gt.clip(e, 200) for e in evidence][:20],
            "fingerprint": self.fp, "refused": refused})
        if refused:
            self.run["refusals"] = int(self.run.get("refusals", 0)) + 1

    def move_step(self, sid: str, to: str, reason: str, evidence=()) -> bool:
        st = self.run["steps"][sid]
        frm = st["state"]
        if not step_allowed(st["kind"], frm, to):
            self.log("step", sid, frm, to, f"refused: {frm} -> {to} is not allowed for a {st['kind']} step"
                     + (f" ({reason})" if reason else ""), evidence, refused=True)
            return False
        st["state"] = to
        st["state_since"] = gt.now()
        if to not in WORKING:
            st.pop("lease_until", None)
        self.log("step", sid, frm, to, reason, evidence)
        return True

    def refuse_step(self, sid: str, to: str, reason: str, evidence=()) -> None:
        frm = self.run["steps"][sid]["state"] if sid in self.run["steps"] else None
        self.log("step", sid, frm, to, "refused: " + reason, evidence, refused=True)

    def move_run(self, to: str, reason: str, evidence=()) -> bool:
        frm = self.run["state"]
        if frm == to and frm not in TERMINAL:
            return True
        if not run_allowed(frm, to):
            self.log("run", "", frm, to, f"refused: run {frm} -> {to} is not allowed" + (f" ({reason})" if reason else ""),
                     evidence, refused=True)
            return False
        self.run["state"] = to
        self.run["reason"] = gt.clip(reason, 500)
        self.log("run", "", frm, to, reason, evidence)
        return True


# ---------------------------------------------------------------------------------------------- gates


def _criterion_problems(ctx: Ctx, sid: str, c: dict) -> tuple[list[str], list[str]]:
    """(problems, evidence refs) for one acceptance criterion, on the current fingerprint."""
    st = ctx.run["steps"][sid]
    kind = c["type"]
    if kind == "submission":
        sub = st.get("submission") or {}
        return ([] if sub.get("summary") else ["no submission with a summary"]), \
            [f"submission: {r}" for r in sub.get("evidence", [])]
    if kind == "openspec_tasks":
        p = ctx.plan
        if not p["exists"]:
            return [f"no OpenSpec change for {ctx.run['task_key']}"], []
        if p["tasks_total"] == 0 or p["tasks_done"] < p["tasks_total"]:
            return [f"tasks.md: {p['tasks_done']}/{p['tasks_total']} tasks checked"], []
        return [], [f"tasks.md {p['tasks_done']}/{p['tasks_total']} checked"]
    if kind == "verification":
        p, ev = ctx.plan, ctx.evidence
        if p["problems"]:
            return list(p["problems"]), []
        if not ev["verify"]:
            return ["no verification declared in the plan's `## Verification` section"], []
        bad = [f"verification `{cmd}` is {seen} on the current code" for cmd, seen in ev["verify"].items()
               if seen != "passed"]
        return bad, [f"verification passed: {cmd} @ {ctx.fp}" for cmd, seen in ev["verify"].items() if seen == "passed"]
    if kind == "command":
        cmd = " ".join(c["run"].split())
        evd = ctx.task.get("evidence") or {}
        last_op = float(evd.get("last_op_ts") or 0)
        runs = [r for r in evd.get("verifications", []) if r.get("cmd") == cmd]
        current = [r for r in runs if r.get("fp") == ctx.fp and float(r.get("ts", 0)) >= last_op]
        if current and current[-1].get("ok"):
            return [], [f"command passed: {cmd} @ {ctx.fp}"]
        why = "last run failed" if current else ("stale: not re-run since the code changed" if runs else
                                                 "never run (it must also be listed in the plan's `## Verification`)")
        return [f"command `{cmd}` has no passing run on the current code ({why})"], []
    if kind == "review":
        problems = ctx.evidence.get("review_problems", [])
        if problems:
            return list(problems), []
        reviews = [r for r in (ctx.task.get("evidence") or {}).get("reviews", []) if r.get("fp") == ctx.fp]
        return [], [f"review: {reviews[-1].get('reviewer')} Must-fix 0 @ {ctx.fp}"] if reviews else []
    if kind == "approval":
        ap = st.get("approval") or {}
        if not ap:
            return ["not approved (a person runs `groundwork workflow approve` in their own terminal)"], []
        if ap.get("fp") != ctx.fp:
            return [f"approval by {ap.get('by')} was for code {ap.get('fp')}; the code is now {ctx.fp}"], []
        return [], [f"approval: {ap.get('by')} @ {ctx.fp}"]
    if kind == "knowledge_note":
        return _note_problems(ctx, st)
    return [f"unknown criterion {kind}"], []


NOTE_READ_LIMIT = 1024 * 1024  # bytes of a note read while the ledger lock is held


def knowledge_note_roots() -> list[Path]:
    """Folders a knowledge note may live in: $GROUNDWORK_KNOWLEDGE_NOTE_ROOTS (os.pathsep-separated), else
    `knowledge_notes.roots` in ~/.claude/groundwork/config.json. Only absolute, existing folders count."""
    env = os.environ.get("GROUNDWORK_KNOWLEDGE_NOTE_ROOTS")
    if env is not None:
        raw = env.split(os.pathsep)
    else:
        try:
            cfg = json.loads((gt.claude_dir() / "groundwork" / "config.json").read_text())
            raw = (cfg.get("knowledge_notes") or {}).get("roots") or []
        except Exception:
            raw = []
    roots = []
    for r in raw if isinstance(raw, list) else []:
        p = Path(os.path.expanduser(str(r))) if r else None
        if p is not None and p.is_absolute() and p.is_dir():
            roots.append(p.resolve())
    return roots


def _note_problems(ctx: Ctx, st: dict) -> tuple[list[str], list[str]]:
    """A note under a configured folder, named in the submission evidence, that mentions the task key and the
    run id and was written or updated after the run started."""
    roots = knowledge_note_roots()
    if not roots:
        return ["no knowledge-note folder configured (knowledge_notes.roots in ~/.claude/groundwork/config.json, "
                "or GROUNDWORK_KNOWLEDGE_NOTE_ROOTS)"], []
    refs = [r for r in (st.get("submission") or {}).get("evidence", []) if str(r).endswith(".md")]
    if not refs:
        return ["no note path in the submission evidence (--evidence /absolute/path/to/note.md)"], []
    problems = []
    key, rid = ctx.run["task_key"], ctx.run["run_id"]
    for raw in refs:
        p = Path(os.path.expanduser(raw))
        if not p.is_absolute():
            problems.append(f"{raw}: the note path must be absolute")
            continue
        try:
            p = p.resolve()
            if not any(p.is_relative_to(r) for r in roots):
                problems.append(f"{raw}: not inside a configured knowledge-note folder")
                continue
            if not p.is_file():
                problems.append(f"{raw}: no such note")
                continue
            mtime = p.stat().st_mtime
            with open(p, "rb") as fh:
                text = fh.read(NOTE_READ_LIMIT).decode("utf-8", errors="replace")
        except OSError as exc:
            problems.append(f"{raw}: cannot read note ({exc.strerror or exc})")
            continue
        missing = [x for x in (key, rid) if x not in text]
        if missing:
            problems.append(f"{raw}: does not mention {' and '.join(missing)} in its first {NOTE_READ_LIMIT // 1024 // 1024} MB")
            continue
        if mtime < float(ctx.run.get("created_at") or 0):
            problems.append(f"{raw}: not written or updated during this run")
            continue
        return [], [f"knowledge note: {p}"]
    return problems, []


def gate_problems(ctx: Ctx, sid: str) -> tuple[list[str], list[str]]:
    problems, refs = [], []
    for c in ctx.run["definition"]["steps"][_index(ctx.run, sid)]["acceptance"]:
        p, r = _criterion_problems(ctx, sid, c)
        problems += p
        refs += r
    return problems, refs


def _index(run: dict, sid: str) -> int:
    return next(i for i, s in enumerate(run["definition"]["steps"]) if s["id"] == sid)


def _needs(run: dict, sid: str) -> list[str]:
    return run["definition"]["steps"][_index(run, sid)]["needs"]


def _waiting_state(run: dict, sid: str) -> str:
    return AWAITING_APPROVAL if run["steps"][sid]["kind"] == "approval" else READY


# ---------------------------------------------------------------------------------------------- evaluation


def _refresh(ctx: Ctx) -> None:
    """Deterministic re-evaluation, in dependency order: expired leases, stale gates, dependency propagation, then
    the run state derived from the step states."""
    run = ctx.run
    if run["state"] in TERMINAL:
        return
    t = gt.now()
    for sid in run["order"]:
        st = run["steps"][sid]
        if st["state"] in WORKING and float(st.get("lease_until") or 0) < t:
            ctx.move_step(sid, INTERRUPTED, f"lease of {st.get('agent')} expired (session {st.get('session_id')})")
    for sid in run["order"]:
        st = run["steps"][sid]
        needs = _needs(run, sid)
        states = [run["steps"][n]["state"] for n in needs]
        if st["state"] == COMPLETED and st["kind"] in GATE_KINDS:
            problems, _ = gate_problems(ctx, sid)
            if problems:
                to = _waiting_state(run, sid) if all(s == COMPLETED for s in states) else PENDING
                ctx.move_step(sid, to, "stale: " + "; ".join(problems))
        elif st["state"] == PENDING:
            dead = [n for n in needs if run["steps"][n]["state"] in (FAILED, CANCELLED, BLOCKED)]
            if dead:
                ctx.move_step(sid, BLOCKED, "; ".join(f"needs {n}, which is {run['steps'][n]['state']}" for n in dead))
            elif all(s == COMPLETED for s in states):
                ctx.move_step(sid, _waiting_state(run, sid), "needs completed" if needs else "no needs")
        elif st["state"] in (READY, AWAITING_APPROVAL) and not all(s == COMPLETED for s in states):
            ctx.move_step(sid, PENDING, "a needed step is no longer completed: " +
                          ", ".join(n for n in needs if run["steps"][n]["state"] != COMPLETED))
    derived = _derive(run)
    if derived:
        ctx.move_run(derived, _run_reason(run, derived))


def _derive(run: dict) -> str | None:
    states = [s["state"] for s in run["steps"].values()]
    if all(s == COMPLETED for s in states):
        return None  # completion is decided by _finalize, against the ledger
    for s in (REVIEWING, VALIDATING, RUNNING, INTERRUPTED, READY, AWAITING_APPROVAL):
        if s in states:
            return s
    return FAILED if FAILED in states else BLOCKED


def _run_reason(run: dict, state: str) -> str:
    by = {}
    for sid in run["order"]:
        by.setdefault(run["steps"][sid]["state"], []).append(sid)
    return f"steps {state}: " + ", ".join(by.get(state, [])) if by.get(state) else \
        "steps: " + "; ".join(f"{k} {', '.join(v)}" for k, v in by.items())


def _operate(root: str, run_id: str, actor: Actor, op: str, fn=None) -> tuple[bool, str, dict | None]:
    """Locked: load, refresh, fn(ctx) -> (ok, msg), refresh, save. Then completion is tried outside the lock
    (the ledger's complete() takes the same lock)."""
    with gt.locked(root):
        run = load_run(root, run_id)
        if run is None:
            return False, f"no workflow run {run_id} in this repository ({where(root)})", None
        ctx = Ctx(root, run, actor, op)
        _refresh(ctx)
        ok, msg = fn(ctx) if fn else (True, "")
        _refresh(ctx)
        _save_run(root, run)
    run = _finalize(root, run_id, actor) or run
    return ok, msg, run


def _finalize(root: str, run_id: str, actor: Actor) -> dict | None:
    with gt.locked(root):
        run = load_run(root, run_id)
        if not run or run["state"] in TERMINAL or not all(s["state"] == COMPLETED for s in run["steps"].values()):
            return run
        ctx = Ctx(root, run, actor, "complete")
        _refresh(ctx)  # the code may have changed since the operation's own refresh
        if not all(s["state"] == COMPLETED for s in run["steps"].values()):
            _save_run(root, run)
            return run
        task = ctx.task
        if not task:
            problems = [f"no task {run['task_key']} in the ledger"]
        else:
            problems = gt.completion_problems(root, task, ctx.plan, ctx.evidence) if gt.is_open(task) else (
                [] if task.get("state") == gt.COMPLETE else [f"task {run['task_key']} is {task.get('state')}"])
        if problems:
            if run.get("completion_refused") != problems:
                ctx.log("run", "", run["state"], COMPLETED, "refused: completion conditions unmet: " +
                        "; ".join(problems), refused=True)
                run["completion_refused"] = problems
            ctx.move_run(BLOCKED, "every step is COMPLETED, but the task cannot complete: " + "; ".join(problems))
            _save_run(root, run)
            return run
        need_complete = gt.is_open(task)
    if need_complete:
        done, msg = gt.complete(root, run["task_key"])
        if not done:
            with gt.locked(root):
                run = load_run(root, run_id)
                ctx = Ctx(root, run, actor, "complete")
                ctx.log("run", "", run["state"], COMPLETED, "refused by the ledger: " + msg, refused=True)
                ctx.move_run(BLOCKED, "the ledger refused completion")
                _save_run(root, run)
            return run
    with gt.locked(root):
        run = load_run(root, run_id)
        if run and run["state"] not in TERMINAL and all(s["state"] == COMPLETED for s in run["steps"].values()):
            ctx = Ctx(root, run, actor, "complete")
            refs = [f"step {sid}: {', '.join(run['steps'][sid].get('completed_evidence', [])) or 'completed'}"
                    for sid in run["order"]]
            ctx.move_run(COMPLETED, f"every step COMPLETED and task {run['task_key']} completed on evidence", refs)
            run.pop("completion_refused", None)
            run["completed_at"] = gt.now()
            _save_run(root, run)
    return run


# ---------------------------------------------------------------------------------------------- operations


def _new_run_id(defn: str, key: str) -> str:
    return f"{defn}-{key.lower()}-{time.strftime('%Y%m%d%H%M%S', time.gmtime())}-{os.urandom(2).hex()}"


def plans_dir(root: str) -> Path:
    return gt.ledger_dir(root) / "plans"


def start(root: str, name: str, key: str, actor: Actor, title: str = "", plan: str = ""
          ) -> tuple[bool, str, dict | None]:
    """Start a run of a predefined definition `name`, or of the plan file `plan` (its own name is used)."""
    try:
        defn = load_plan(plan) if plan else load_definition(name)
        name = defn["name"]
        gt.task_file(root, key)
    except ValueError as exc:
        return False, str(exc), None
    task = gt.load_task(root, key)
    if task and not gt.is_open(task):
        return False, f"task {key} is {task.get('state')}; start the workflow for an open task", None
    if not task:
        task = gt.create_task(root, key, title or f"{key}: {defn['title']}", defn["tier"], actor.session_id,
                              f"workflow {name}")
    with gt.locked(root):
        for r in load_runs(root):
            if r["task_key"] == key and r["workflow"] == name and r["state"] not in TERMINAL:
                return True, f"run {r['run_id']} is already active for {key} (no new run started)", r
        digest = hashlib.sha256(json.dumps(defn, sort_keys=True).encode()).hexdigest()[:16]
        run = {"schema": ENGINE_SCHEMA, "run_id": _new_run_id(name, key), "workflow": name, "task_key": key,
               "definition": defn, "definition_digest": digest, "order": topo_order(defn["steps"]), "state": None,
               "created_at": gt.now(), "refusals": 0, "kind": defn.get("kind", "workflow"),
               "base_commit": defn.get("base_commit") or (gt.git(root, "rev-parse", "HEAD") or "").strip() or None,
               "steps": {s["id"]: {"state": PENDING, "kind": s["kind"], "owner": s["owner"], "attempts": 0}
                         for s in defn["steps"]}}
        ctx = Ctx(root, run, actor, "start")
        run["state"] = PENDING
        if plan:
            gt._write_json(plans_dir(root) / f"{name}-{digest}.json", defn)
        ctx.log("run", "", None, PENDING, f"started {'plan' if plan else 'workflow'} {name} v{defn['version']} "
                f"({digest}) for {key}")
        _refresh(ctx)
        _save_run(root, run)
    return True, f"started {run['run_id']}", run


def _pick(ctx: Ctx, sid: str | None, want) -> str | None:
    if sid:
        return sid if sid in ctx.run["steps"] else None
    return next((s for s in ctx.run["order"] if want(ctx.run["steps"][s])), None)


EXEC_FIELDS = ("role", "mode", "worktree", "branch", "base_sha", "native_session")
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")


def _exec_problems(execution: dict) -> list[str]:
    bad = [f"unknown execution field {k}" for k in execution if k not in EXEC_FIELDS]
    if execution.get("base_sha") and not SHA_RE.match(execution["base_sha"]):
        bad.append(f"base_sha {execution['base_sha']!r} is not a commit SHA")
    if execution.get("mode") and execution["mode"] not in ("main", "subagent", "background", "team"):
        bad.append(f"mode {execution['mode']!r} is not main, subagent, background or team")
    if execution.get("worktree") and not os.path.isabs(execution["worktree"]):
        bad.append("worktree must be an absolute path")
    return bad


def claim(root: str, run_id: str, sid: str | None, actor: Actor, execution: dict | None = None
          ) -> tuple[bool, str, dict | None]:
    """Claim a READY step. `execution` records where it runs: role, mode, worktree, branch, base_sha and the native
    session id (all optional; unset fields default from the plan step)."""
    execution = {k: gt.clip(v, 300) for k, v in (execution or {}).items() if v}
    bad = _exec_problems(execution)
    if bad:
        return False, "; ".join(bad), None

    def fn(ctx: Ctx):
        step = _pick(ctx, sid, lambda s: s["state"] == READY)
        if step is None:
            return False, f"no step {sid} in {run_id}" if sid else f"no READY step in {run_id}"
        st = ctx.run["steps"][step]
        if st["kind"] == "approval":
            ctx.refuse_step(step, RUNNING, "approval steps are not claimed; a person approves them")
            return False, f"{step} is an approval step: a person runs `groundwork workflow approve {run_id} {step}`"
        defn = ctx.run["definition"]["steps"][_index(ctx.run, step)]
        if st["state"] in WORKING:
            if ctx.actor.owns(st):
                st["lease_until"] = gt.now() + defn["timeout_s"]
                return True, f"{step}: lease renewed for {ctx.actor.agent}"
            ctx.refuse_step(step, st["state"], f"already claimed by {st.get('agent')} (session {st.get('session_id')})")
            return False, f"{step} is already claimed by {st.get('agent')} (session {st.get('session_id')})"
        if not ctx.move_step(step, CLAIM_STATE[st["kind"]], f"claimed by {ctx.actor.agent}"):
            return False, f"{step} is {st['state']}; only a READY step can be claimed"
        st.update({"agent": ctx.actor.agent, "session_id": ctx.actor.session_id, "claimed_at": gt.now(),
                   "lease_until": gt.now() + defn["timeout_s"], "attempts": int(st.get("attempts", 0)) + 1})
        st["execution"] = {**{k: defn[k] for k in ("role", "mode") if defn.get(k)}, **execution}
        return True, f"claimed {step} ({st['kind']}) for {ctx.actor.agent}, attempt {st['attempts']}"
    return _operate(root, run_id, actor, "claim", fn)


def _digest(step: str, summary: str, evidence: list[str]) -> str:
    return hashlib.sha256(json.dumps([step, summary, sorted(evidence)]).encode()).hexdigest()[:16]


def submit(root: str, run_id: str, sid: str, actor: Actor, summary: str, evidence: list[str] | None = None
           ) -> tuple[bool, str, dict | None]:
    evidence = [gt.clip(e, 200) for e in (evidence or []) if str(e).strip()][:20]
    summary = gt.clip(summary or "", 1000)

    def fn(ctx: Ctx):
        if sid not in ctx.run["steps"]:
            return False, f"no step {sid} in {run_id}"
        st = ctx.run["steps"][sid]
        digest = _digest(sid, summary, evidence)
        if st["state"] == COMPLETED and (st.get("submission") or {}).get("digest") == digest:
            return True, f"{sid}: already submitted with the same content (no-op)"
        if st["kind"] == "approval":
            ctx.refuse_step(sid, COMPLETED, "approval steps complete only through `approve`")
            return False, f"{sid} is an approval step; it completes only when a person approves it"
        if st["state"] not in WORKING:
            ctx.move_step(sid, COMPLETED, f"submit by {ctx.actor.agent}")  # refused and recorded by the table
            return False, f"{sid} is {st['state']}; claim it before submitting"
        if not ctx.actor.owns(st):
            ctx.refuse_step(sid, COMPLETED, f"{ctx.actor.agent} ({ctx.actor.session_id}) submitted a step claimed by "
                            f"{st.get('agent')} ({st.get('session_id')})")
            return False, f"{sid} is claimed by {st.get('agent')} (session {st.get('session_id')})"
        st["submission"] = {"summary": summary, "evidence": evidence, "digest": digest, "ts": gt.now(),
                            "fp": ctx.fp, "agent": ctx.actor.agent}
        problems, refs = gate_problems(ctx, sid)
        if problems:
            ctx.refuse_step(sid, COMPLETED, "acceptance not met: " + "; ".join(problems), evidence)
            return False, f"{sid} cannot complete yet:\n" + "\n".join(f"  - {p}" for p in problems)
        st["completed_evidence"] = refs
        st["completed_fp"] = ctx.fp
        ctx.move_step(sid, COMPLETED, f"acceptance met; submitted by {ctx.actor.agent}", refs)
        return True, f"{sid} COMPLETED"
    return _operate(root, run_id, actor, "submit", fn)


def fail(root: str, run_id: str, sid: str, actor: Actor, reason: str) -> tuple[bool, str, dict | None]:
    reason = gt.clip(reason or "no reason given", 300)

    def fn(ctx: Ctx):
        if sid not in ctx.run["steps"]:
            return False, f"no step {sid} in {run_id}"
        st = ctx.run["steps"][sid]
        if st["state"] not in WORKING:
            ctx.move_step(sid, FAILED, reason)  # refused and recorded by the table
            return False, f"{sid} is {st['state']}; only a claimed step can fail"
        if not ctx.actor.owns(st):
            ctx.refuse_step(sid, FAILED, f"{ctx.actor.agent} ({ctx.actor.session_id}) reported failure of a step "
                            f"claimed by {st.get('agent')} ({st.get('session_id')})")
            return False, f"{sid} is claimed by {st.get('agent')} (session {st.get('session_id')})"
        retry = ctx.run["definition"]["steps"][_index(ctx.run, sid)]["retry"]
        attempts = int(st.get("attempts", 0))
        st["last_error"] = reason
        if retry["idempotent"] and attempts <= retry["max"]:
            ctx.move_step(sid, READY, f"retry {attempts}/{retry['max']} after failure: {reason}")
            return True, f"{sid} failed (attempt {attempts}); READY for retry {attempts} of {retry['max']}"
        why = "retry limit reached" if retry["idempotent"] else "not idempotent, so it is not retried automatically"
        ctx.move_step(sid, FAILED, f"{reason} ({why})")
        return True, f"{sid} FAILED: {reason} ({why})"
    return _operate(root, run_id, actor, "fail", fn)


CLAUDE_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PID")


def _is_claude(command: str) -> bool:
    """A Claude Code process: the native `claude` binary (also inside the desktop app's claude-code/ directory),
    or node running the @anthropic-ai/claude-code package. Judged by the executable, not by ordinary arguments."""
    exe, _, args = command.partition(" ")
    name = os.path.basename(exe).lower()
    if name == "claude" or "/claude-code/" in exe.lower():
        return True
    # ps does not quote paths with spaces ("…/Application Support/Claude/claude-code/<v>/…/MacOS/claude")
    if re.search(r"/claude-code/\S*/claude(?:\s|$)|/claude\.app/contents/macos/claude(?:\s|$)", command.lower()):
        return True
    return name.startswith("node") and "@anthropic-ai/claude-code" in args.split(" ", 1)[0]


def _ps_parent(pid: int) -> tuple[int, str] | None:
    """(parent pid, command line) of a process, from ps (macOS and Linux)."""
    try:
        out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True, text=True,
                             timeout=5, stdin=subprocess.DEVNULL).stdout.strip()
        ppid, _, command = out.partition(" ")
        return int(ppid), command.strip()
    except Exception:
        return None


def claude_ancestor(pid: int | None = None, parent=_ps_parent) -> str | None:
    """The command line of a Claude Code process among this process's ancestors, or None. It survives `script`,
    `env -i` and `unset`, which change the environment and the tty but not the parent chain. It does not survive a
    process that detaches itself (double fork or setsid, reparented to pid 1): such a chain ends at pid 1 and reads
    as None. 'unverifiable' when ps cannot be read."""
    pid = os.getpid() if pid is None else pid
    info = parent(pid)
    for _ in range(64):
        if info is None:
            return "unverifiable"
        ppid, _command = info
        if ppid <= 1 or ppid == pid:
            return None
        pid, info = ppid, parent(ppid)
        if info is not None and _is_claude(info[1]):
            return info[1]
    return "unverifiable"


def human_check() -> str | None:
    """Why the caller is not a person in their own terminal, or None. Three checks: Claude Code's environment markers,
    a Claude Code process among the ancestors (survives `env -i`, `unset` and `script`), and an interactive
    terminal. The task-gate hook also denies the approve command on Claude's command tools. A local deterrent, not a
    guarantee: a program Claude starts (for example a Python file, which the hook does not read) can detach from the
    process tree, clear its environment and open its own pseudo-terminal, and then passes all three checks. Only a
    factor Claude cannot supply, such as an OS authentication prompt, closes that (design.md, ENGINE DECISION)."""
    present = [m for m in CLAUDE_MARKERS if m in os.environ]
    if present:
        return f"approve runs only in a person's own terminal, not from Claude Code ({present[0]} is set)"
    ancestor = claude_ancestor()
    if ancestor == "unverifiable":
        return "approve could not verify that it runs outside Claude Code (the process list is unreadable)"
    if ancestor:
        return f"approve runs only in a person's own terminal, not under Claude Code ({gt.clip(ancestor, 80)})"
    if not sys.stdin.isatty():
        return "approve needs an interactive terminal"
    return None


def approve(root: str, run_id: str, sid: str | None, actor: Actor, note: str = "") -> tuple[bool, str, dict | None]:
    why_not = human_check()

    def fn(ctx: Ctx):
        step = _pick(ctx, sid, lambda s: s["state"] == AWAITING_APPROVAL)
        if step is None:
            if why_not:
                ctx.log("step", sid or "", None, COMPLETED, "refused: " + why_not, refused=True)
            return False, f"no step {sid} in {run_id}" if sid else f"no step awaiting approval in {run_id}"
        st = ctx.run["steps"][step]
        if why_not:
            ctx.refuse_step(step, COMPLETED, why_not)
            return False, why_not
        if st["kind"] != "approval":
            ctx.refuse_step(step, COMPLETED, f"{step} is a {st['kind']} step, not an approval step")
            return False, f"{step} is not an approval step"
        if st["state"] != AWAITING_APPROVAL:
            ctx.move_step(step, COMPLETED, "approve")  # refused and recorded by the table
            return False, f"{step} is {st['state']}; it can be approved once its needs are COMPLETED"
        st["approval"] = {"by": _user(), "ts": gt.now(), "fp": ctx.fp, "note": gt.clip(note, 300),
                          "session_id": ctx.actor.session_id}
        problems, refs = gate_problems(ctx, step)
        if problems:
            ctx.refuse_step(step, COMPLETED, "; ".join(problems))
            return False, "; ".join(problems)
        st["completed_evidence"] = refs
        st["completed_fp"] = ctx.fp
        ctx.move_step(step, COMPLETED, f"approved by {_user()}", refs)
        return True, f"{step} approved by {_user()} for code {ctx.fp}"
    return _operate(root, run_id, actor, "approve", fn)


def resume(root: str, run_id: str, actor: Actor, force: bool = False) -> tuple[bool, str, dict | None]:
    def fn(ctx: Ctx):
        msgs = []
        if force:
            for sid in ctx.run["order"]:
                if ctx.run["steps"][sid]["state"] in WORKING:
                    ctx.move_step(sid, INTERRUPTED, f"{ctx.actor.agent} declared the session of "
                                  f"{ctx.run['steps'][sid].get('agent')} gone")
        for sid in ctx.run["order"]:
            st = ctx.run["steps"][sid]
            if st["state"] != INTERRUPTED:
                continue
            retry = ctx.run["definition"]["steps"][_index(ctx.run, sid)]["retry"]
            if int(st.get("attempts", 0)) > retry["max"]:
                ctx.move_step(sid, FAILED, f"interrupted and the retry limit ({retry['max']}) is reached")
                msgs.append(f"{sid}: FAILED (retry limit)")
            elif not retry["idempotent"] and not force:
                msgs.append(f"{sid}: stays INTERRUPTED; it is not idempotent, check its effect, then resume --force")
            else:
                ctx.move_step(sid, READY, f"resumed by {ctx.actor.agent}")
                msgs.append(f"{sid}: READY")
        return True, "; ".join(msgs) or "nothing was interrupted"
    return _operate(root, run_id, actor, "resume", fn)


def cancel(root: str, run_id: str, actor: Actor, reason: str = "") -> tuple[bool, str, dict | None]:
    reason = gt.clip(reason or f"cancelled by {actor.agent}", 300)

    def fn(ctx: Ctx):
        if ctx.run["state"] in TERMINAL:
            ctx.move_run(CANCELLED, reason)  # refused and recorded
            return False, f"{run_id} is already {ctx.run['state']}"
        for sid in ctx.run["order"]:
            if ctx.run["steps"][sid]["state"] not in TERMINAL:
                ctx.move_step(sid, CANCELLED, reason)
        ctx.move_run(CANCELLED, reason)
        return True, f"{run_id} CANCELLED"
    return _operate(root, run_id, actor, "cancel", fn)


def status(root: str, run_id: str, actor: Actor) -> tuple[bool, str, dict | None]:
    return _operate(root, run_id, actor, "status")


def next_steps(root: str, actor: Actor, run_id: str | None = None) -> list[dict]:
    """Every step that can start now, across the active runs: READY steps (claimable, in parallel) and steps
    awaiting a person's approval. State is refreshed first, so the answer reflects the current code."""
    ids = [run_id] if run_id else [r["run_id"] for r in load_runs(root) if r["state"] not in TERMINAL]
    out = []
    for rid in ids:
        ok, _msg, run = status(root, rid, actor)
        if not ok or not run:
            continue
        for sid in run["order"]:
            st = run["steps"][sid]
            if st["state"] in (READY, AWAITING_APPROVAL):
                d = run["definition"]["steps"][_index(run, sid)]
                out.append({"run_id": rid, "task_key": run["task_key"], "step": sid, "kind": st["kind"],
                            "state": st["state"], "owner": d["owner"], "title": d["title"],
                            "acceptance": d["acceptance"], "human": st["kind"] == "approval"})
    return out


# ---------------------------------------------------------------------------------------------- dashboard


def runs_summary(root: str | None) -> dict:
    """Plain dict for the dashboard, read only from persisted run files (no refresh, no git). root=None: every
    repository with a ledger."""
    roots = [root] if root else gt._all_roots()
    runs, by_state = [], {}
    for r in roots:
        for run in load_runs(r):
            steps = run.get("steps", {})
            counts = {}
            for st in steps.values():
                counts[st["state"]] = counts.get(st["state"], 0) + 1
            total, done = len(steps), counts.get(COMPLETED, 0)
            by_state[run["state"]] = by_state.get(run["state"], 0) + 1
            runs.append({
                "root": r, "run_id": run["run_id"], "workflow": run["workflow"], "task_key": run["task_key"],
                "state": run["state"], "reason": run.get("reason", ""), "created_at": run.get("created_at"),
                "updated_at": run.get("updated_at"), "completed_at": run.get("completed_at"),
                "steps_total": total, "steps_completed": done,
                "progress": round(done / total, 3) if total else 0.0, "step_counts": counts,
                "steps": [{"id": sid, "kind": steps[sid]["kind"], "state": steps[sid]["state"],
                           "owner": steps[sid].get("owner"), "agent": steps[sid].get("agent"),
                           "attempts": steps[sid].get("attempts", 0)} for sid in run.get("order", steps)],
                "active": [sid for sid in run.get("order", steps) if steps[sid]["state"] in WORKING],
                "awaiting_approval": [sid for sid in run.get("order", steps)
                                      if steps[sid]["state"] == AWAITING_APPROVAL],
                "refusals": run.get("refusals", 0)})
    return {"schema": ENGINE_SCHEMA, "source": "persisted run state (<ledger>/runs/*.json)",
            "generated_at": gt.now(), "runs": runs, "totals": {"runs": len(runs), "by_state": by_state}}


# ---------------------------------------------------------------------------------------------- diagram

STATE_STYLE = {
    COMPLETED: "fill:#d4edda,stroke:#1e7e34,color:#000", READY: "fill:#cce5ff,stroke:#004085,color:#000",
    RUNNING: "fill:#fff3cd,stroke:#856404,color:#000", VALIDATING: "fill:#fff3cd,stroke:#856404,color:#000",
    REVIEWING: "fill:#fff3cd,stroke:#856404,color:#000", AWAITING_APPROVAL: "fill:#e2d9f3,stroke:#4b2a85,color:#000",
    FAILED: "fill:#f8d7da,stroke:#721c24,color:#000", BLOCKED: "fill:#f8d7da,stroke:#721c24,color:#000",
    INTERRUPTED: "fill:#ffe5b4,stroke:#8a4b00,color:#000", CANCELLED: "fill:#e2e3e5,stroke:#383d41,color:#000",
    PENDING: "fill:#ffffff,stroke:#6c757d,color:#000",
}


def _node(sid: str) -> str:
    return "s_" + re.sub(r"[^A-Za-z0-9_]", "_", sid)


def diagram(defn: dict, run: dict | None = None) -> str:
    """Mermaid: the step state machine (from STEP_TRANSITIONS) and the dependency graph (from the definition), with
    each step coloured by its state when a run is given."""
    lines = ["```mermaid", "stateDiagram-v2", "    [*] --> PENDING"]
    for frm in STEP_STATES:
        for to in sorted(STEP_TRANSITIONS[frm], key=STEP_STATES.index):
            lines.append(f"    {frm} --> {to}")
    lines += [f"    {s} --> [*]" for s in (COMPLETED, FAILED, CANCELLED)]
    if run:
        occupied = sorted({st["state"] for st in run["steps"].values()}, key=STEP_STATES.index)
        for s in occupied:
            lines.append(f"    classDef st_{s} {STATE_STYLE[s]}")
            lines.append(f"    class {s} st_{s}")
    lines += ["```", "", "```mermaid", "flowchart LR"]
    for s in defn["steps"]:
        state = f"<br/>{run['steps'][s['id']]['state']}" if run else ""
        lines.append(f"    {_node(s['id'])}[\"{s['id']}<br/>{s['kind']} · {s['owner']}{state}\"]")
    for s in defn["steps"]:
        for n in s["needs"]:
            lines.append(f"    {_node(n)} --> {_node(s['id'])}")
    if run:
        used = sorted({st["state"] for st in run["steps"].values()}, key=STEP_STATES.index)
        for s in used:
            lines.append(f"    classDef {s} {STATE_STYLE[s]}")
        for s in defn["steps"]:
            lines.append(f"    class {_node(s['id'])} {run['steps'][s['id']]['state']}")
    lines.append("```")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- CLI


def render(run: dict) -> str:
    lines = [f"{run['run_id']}  {run['workflow']}  {run['task_key']}  {run['state']}"
             + (f"  ({run.get('reason')})" if run.get("reason") else "")]
    for sid in run["order"]:
        st = run["steps"][sid]
        who = f"  agent={st['agent']}" if st.get("agent") else ""
        lines.append(f"  {sid:<16} {st['kind']:<9} {st['state']:<18} attempts={st.get('attempts', 0)}{who}")
    return "\n".join(lines)


def _emit(as_json: bool, ok: bool, msg: str, run: dict | None = None, extra=None) -> int:
    if as_json:
        print(json.dumps({"ok": ok, "message": msg, "run": run, **(extra or {})}, indent=2, sort_keys=True))
    else:
        if msg:
            print(msg, file=sys.stdout if ok else sys.stderr)
        if run:
            print(render(run))
    return 0 if ok else 1


def main(argv=None) -> int:
    common = argparse.ArgumentParser(add_help=False)  # accepted before or after the subcommand
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    common.add_argument("--agent", default=argparse.SUPPRESS,
                        help="who acts (default: $GROUNDWORK_AGENT, else claude or $USER)")
    common.add_argument("--session", default=argparse.SUPPRESS, help="session id (default: $CLAUDE_CODE_SESSION_ID)")
    p = argparse.ArgumentParser(prog="groundwork workflow", parents=[common], description="Deterministic workflow "
                                "state engine on the Groundwork task ledger: runs, steps, gates, approvals, recovery.")
    sub = p.add_subparsers(dest="cmd")
    _add = sub.add_parser
    sub.add_parser = lambda *args, **kw: _add(*args, parents=[common], **kw)
    sub.add_parser("list", help="workflow definitions and the runs in this repository")
    s = sub.add_parser("start", help="start a run of a definition (or of a plan file, --plan) for a task")
    s.add_argument("definition", nargs="?", default="")
    s.add_argument("--plan", default="", help="a project plan file (kind: plan) instead of a predefined definition")
    s.add_argument("--task", required=True)
    s.add_argument("--title", default="")
    s = sub.add_parser("plan", help="validate a project plan file (kind: plan) without starting it")
    s.add_argument("action", choices=["validate"])
    s.add_argument("file")
    s = sub.add_parser("status", help="one run, or every run in this repository")
    s.add_argument("run", nargs="?")
    s = sub.add_parser("next", help="steps that can start now (READY, or awaiting approval)")
    s.add_argument("run", nargs="?")
    s = sub.add_parser("claim", help="claim a READY step atomically (default: the first READY step)")
    s.add_argument("run")
    s.add_argument("step", nargs="?")
    for f in EXEC_FIELDS:
        s.add_argument("--" + f.replace("_", "-"), dest=f, default="", help=f"execution record: {f}")
    s = sub.add_parser("submit", help="submit a claimed step; it completes only when its acceptance is met")
    s.add_argument("run")
    s.add_argument("step")
    s.add_argument("--summary", required=True)
    s.add_argument("--evidence", action="append", default=[])
    s = sub.add_parser("fail", help="report a claimed step as failed (retried within its retry policy)")
    s.add_argument("run")
    s.add_argument("step")
    s.add_argument("--reason", required=True)
    s = sub.add_parser("approve", help="approve a step (a person, in their own terminal)")
    s.add_argument("run")
    s.add_argument("step", nargs="?")
    s.add_argument("--note", default="")
    s = sub.add_parser("resume", help="interrupted steps back to READY (--force: treat running steps as gone)")
    s.add_argument("run")
    s.add_argument("--force", action="store_true")
    s = sub.add_parser("cancel", help="cancel a run")
    s.add_argument("run")
    s.add_argument("--reason", default="")
    s = sub.add_parser("diagram", help="Mermaid state machine and dependency graph for a definition or a run")
    s.add_argument("target")
    s = sub.add_parser("log", help="the append-only transition log of a run")
    s.add_argument("run")
    sub.add_parser("validate", help="validate every definition against workflows/schema.json")
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 0
    a.json = getattr(a, "json", False)
    actor = Actor(getattr(a, "agent", ""), getattr(a, "session", ""))
    if a.cmd == "validate":
        defs = list_definitions()
        ok = bool(defs) and all(d["valid"] for d in defs)
        if a.json:
            print(json.dumps({"ok": ok, "definitions": defs}, indent=2))
        else:
            for d in defs:
                print(f"{d['name']}: " + ("valid" if d["valid"] else f"INVALID: {d['error']}"))
        return 0 if ok else 1
    if a.cmd == "plan":
        try:
            defn = load_plan(a.file)
        except ValueError as exc:
            if a.json:
                print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
            else:
                print(str(exc), file=sys.stderr)
            return 1
        msg = f"plan {defn['name']} is valid: {len(defn['steps'])} steps, order {' -> '.join(topo_order(defn['steps']))}"
        print(json.dumps({"ok": True, "name": defn["name"], "steps": len(defn["steps"])}) if a.json else msg)
        return 0
    root = gt.repo_root(os.getcwd())
    if a.cmd == "diagram" and NAME_RE.match(a.target) and not (root and load_run(root, a.target)):
        try:
            print(diagram(load_definition(a.target)))
            return 0
        except ValueError as exc:
            print(f"{exc}, and no run of that name" + (f" ({where(root)})" if root else ""), file=sys.stderr)
            return 1
    if not root:
        print("not inside a git repository: workflow runs are recorded per repository", file=sys.stderr)
        return 2
    try:
        if a.cmd == "list":
            data = {"definitions": list_definitions(), "runs": runs_summary(root)["runs"]}
            if a.json:
                print(json.dumps(data, indent=2))
            else:
                for d in data["definitions"]:
                    print(f"{d['name']:<16} " + (f"{d['tier']:<9} {d['steps']} steps  {d['title']}" if d["valid"]
                                                 else f"INVALID: {d['error']}"))
                for r in data["runs"]:
                    print(f"  run {r['run_id']}  {r['task_key']}  {r['state']}  {r['steps_completed']}/{r['steps_total']}")
            return 0
        if a.cmd == "start":
            if bool(a.definition) == bool(a.plan):
                print("give either a definition name or --plan <file>", file=sys.stderr)
                return 2
            ok, msg, run = start(root, a.definition, a.task.upper(), actor, a.title,
                                 os.path.abspath(a.plan) if a.plan else "")
        elif a.cmd == "status":
            if not a.run:
                summary = [status(root, r["run_id"], actor)[2] for r in load_runs(root)]
                if a.json:
                    print(json.dumps({"ok": True, "runs": summary}, indent=2, sort_keys=True))
                else:
                    print("\n".join(render(r) for r in summary if r) or f"no workflow runs in {root}")
                return 0
            ok, msg, run = status(root, a.run, actor)
        elif a.cmd == "next":
            steps = next_steps(root, actor, a.run)
            if a.json:
                print(json.dumps({"ok": True, "steps": steps}, indent=2))
            else:
                for s in steps:
                    print(f"{s['run_id']}  {s['step']}  {s['kind']}  {s['state']}  owner={s['owner']}"
                          + ("  (a person approves)" if s["human"] else ""))
                if not steps:
                    print("no step can start now")
            return 0
        elif a.cmd == "claim":
            ok, msg, run = claim(root, a.run, a.step, actor, {f: getattr(a, f) for f in EXEC_FIELDS})
        elif a.cmd == "submit":
            ok, msg, run = submit(root, a.run, a.step, actor, a.summary, a.evidence)
        elif a.cmd == "fail":
            ok, msg, run = fail(root, a.run, a.step, actor, a.reason)
        elif a.cmd == "approve":
            ok, msg, run = approve(root, a.run, a.step, actor, a.note)
        elif a.cmd == "resume":
            ok, msg, run = resume(root, a.run, actor, a.force)
        elif a.cmd == "cancel":
            ok, msg, run = cancel(root, a.run, actor, a.reason)
        elif a.cmd == "diagram":
            run = load_run(root, a.target)
            if not run:
                print(f"no definition or run {a.target} ({where(root)})", file=sys.stderr)
                return 1
            print(diagram(run["definition"], run))
            return 0
        else:  # log
            entries = read_log(root, a.run)
            if a.json:
                print(json.dumps(entries, indent=2))
            else:
                for e in entries:
                    print(f"{gt.iso(e['ts'])}  {e['entity']:<4} {e['step'] or '-':<14} {e['from']} -> {e['to']}"
                          f"{'  REFUSED' if e['refused'] else ''}  {e['agent']}  {e['reason']}")
            if not entries:
                print(f"no transitions for run {a.run} ({where(root)})", file=sys.stderr)
            return 0 if entries else 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return _emit(a.json, ok, msg, run)


if __name__ == "__main__":
    sys.exit(main())
