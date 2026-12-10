#!/usr/bin/env python3
"""Stop / PostToolUse / PostToolUseFailure hook — Groundwork's only audit/telemetry mechanism.

Groundwork has no other audit log. This one script now covers two independent records, kept in
two separate files because their shapes and volumes differ (one per turn vs. one per tool call):

1. Per-turn aggregate (Stop event, unchanged since 1.3.x) -> events.jsonl, schema 2.
   See "Per-turn record" below.
2. Per-tool-call record (PostToolUse / PostToolUseFailure, added in this change) ->
   tool_events.jsonl, its own schema (see "Per-tool-call record" below). Added because Claude
   Code's PostToolUse/PostToolUseFailure hooks (code.claude.com/docs/en/hooks-guide, confirmed
   2026-10-01) give per-call success/failure that the per-turn record cannot: it only ever saw
   tool *names used somewhere in the turn*, never whether an individual call succeeded. This was
   recorded as a known gap in CHANGELOG 2.2.0 ("Investigated Integration Usage Telemetry... not
   reliably supported... no PostToolUse hook exists anywhere in Groundwork") and is what this
   change closes — nothing else about that investigation's wider scope (read/write classification,
   CLI-domain attribution) is implemented here; see docs/ARCHITECTURE.md for the limitation this
   still leaves.

Same append-only JSONL, fail-open pattern as require_material_review.py for both: never blocks,
never prints, never raises past main(). The user's task is primary, telemetry is secondary.

## Per-turn record (Stop)

Trigger: the turn was substantive — the response carries harness metadata (the one-line form
output-contract.md asks for, or the older block) OR the current turn used at least one tool. A conversational reply
with no tool use produces no record. When the block is missing, observed facts are still
recorded and `declared.block_present` is false (declared fields stay "unknown").

What is recorded (identifiers and aggregates only — never prompt text, command text, file
paths, secrets, or reasoning):
  - from the metadata block (as the model stated it): playbook, execution mode, agent count and
    roles, evidence source types, validation state, profile, environment;
  - from the current turn of the transcript (deterministic): tool names used, MCP servers used,
    Agent calls (count, subagent_type/name), whether Edit/Write happened and on how many
    distinct files (count only), whether a test-shaped or deploy-shaped Bash command ran
    (matched by a small pattern list; the command itself is not stored);
  - from the response text: outcome (Overall: … / Status line keywords), and a heuristic
    clarification flag (the response ends by asking the user a question);
  - context: session_id, prompt_id, harness version (from ~/.claude/groundwork/VERSION), a
    short hash of cwd (so runs can be grouped by project without storing the path).

Record layout (schema 2): `observed` holds what the hook determined itself (transcript facts,
environment, version); `declared` holds what the model stated (block fields, status sentence).
Reports must not present declared fields as verified.

## Per-tool-call record (PostToolUse / PostToolUseFailure)

Trigger: every PostToolUse and PostToolUseFailure event that carries a `tool_name`. Fires once
per tool call — far higher volume than the per-turn record, which is exactly why it is a
separate file: mixing a few-per-turn aggregate with many-per-call rows into one schema/file
would force every reader (scripts/groundwork_report.py, any future one) to branch on shape, and
the day-bucket/profile/playbook dimensions the per-turn schema aggregates by do not exist for a
single tool call.

What is recorded — deliberately exactly this and nothing more, per the approved scope: this hook
never reads `tool_input`, `tool_response` or `error` (the fields that could carry secrets,
command text, file contents or prompt/response text) — only the event's own `tool_name`,
`session_id`, which event fired, and the boolean `is_interrupt`:
  - `tool`: the tool name Claude Code reports (e.g. "Bash", "Edit", "mcp__github__list_prs"),
    capped to a short length as a defensive bound — the same strings the per-turn record already
    stores in `observed.tools`, so this adds no new exposure;
  - `category`: "builtin" or "mcp", from the same `mcp__<server>__...` prefix test the per-turn
    record already uses to build `observed.mcp_servers`; `mcp_server` carries that server slug
    when `category` is "mcp" (never the full qualified tool name beyond what `tool` already has);
  - `success`: True for PostToolUse, False for PostToolUseFailure;
  - `interrupted`: present, as True, only when a PostToolUseFailure carries `is_interrupt: true`
    (Claude Code's documented flag for a call that ended as an abort rather than as an error the
    tool reported). Such a row still has `success: False`, but it is not a tool failure:
    scripts/groundwork_report.py counts it separately and keeps it out of the success rate;
  - `ts`, `session_id`: same meaning as the per-turn record.
Not recorded, by Claude Code's own design (code.claude.com/docs/en/hooks): a call that is denied
by permissions or rejected before execution (unknown tool, invalid input) fires neither event,
and cancelling a running tool fires no failure event, so such calls leave no failure row. Rows are therefore calls that actually
finished or failed — never a count of everything Claude attempted.
Known limitation (unchanged from the 2.2.0 investigation): a Bash-invoked CLI integration (gh,
kubectl, terraform, …) is not attributable by name here either — doing so would mean parsing
`tool_input.command`, which this hook must never read. Only MCP-mechanism and built-in-tool usage
is classified; CLI-mechanism usage stays invisible to this telemetry, as documented in
docs/ARCHITECTURE.md.

Both files share the owner-only (0600 file / 0700 dir) permission model and the same off-switch.
Disable with GROUNDWORK_TELEMETRY=off. Path overrides: GROUNDWORK_TELEMETRY_PATH (per-turn file),
GROUNDWORK_TOOL_TELEMETRY_PATH (per-tool-call file).
"""
import calendar
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from groundwork_shared import TEST_CMD  # shared with require_material_review.py (Groundwork 2.0)
except Exception:
    # Fail-open: an incomplete/partial install must never crash this hook. A pattern that
    # matches nothing just means test-shaped commands stop being detected — degraded, not broken.
    TEST_CMD = re.compile(r"(?!x)x")

META_HEADING = re.compile(r"^\s*(?:#+\s*|\*\*)?Harness metadata(?:\*\*)?\s*$", re.MULTILINE | re.IGNORECASE)
# One-line form (default since the compact reply format): "Harness metadata · Groundwork 2.5.0 · PLAN ·
# single agent · evidence: repo, docs · validation: partial", optionally in backticks. The block above stays accepted.
META_LINE = re.compile(r"^[ \t]*`?[ \t]*Harness metadata[ \t]*·[ \t]*([^\n]{1,400}?)[ \t]*`?[ \t]*$", re.MULTILINE | re.IGNORECASE)
SUBAGENTS = re.compile(r"^\d{1,3}\s+subagents?$", re.IGNORECASE)
# Accepts the code-block layout ("Playbook:       IMPLEMENT") and, for tolerance, a bullet or bold key.
META_FIELD = re.compile(r"^\s*(?:[-*]\s*)?\**\s*([A-Za-z ]+?)\s*\**\s*:\s*\**\s*(.+?)\s*$")
# Free text copied from the model's block is stored only if it looks like a short label:
# letters/digits/space/_/- and at most 32 chars. Anything else (a path, an @, a token-shaped
# string, a sentence) is dropped — identifiers and labels only, never raw content.
LABEL = re.compile(r"^[a-z][a-z0-9 _:-]{0,31}$")  # ":" allowed for agent ids like ecc:code-reviewer
TOKEN_SHAPED = re.compile(r"[a-z0-9_-]*\d[a-z0-9_-]*")  # a "word" containing a digit; long ones look like keys
PLAYBOOKS = {"RESEARCH", "EXPLAIN", "DESIGN", "PLAN", "IMPLEMENT", "TROUBLESHOOT", "VALIDATE", "AUDIT", "DEPLOY", "DOCUMENT"}
TAIL_CHUNK = 256 * 1024          # first backward read; doubles each step
TAIL_CAP = 32 * 1024 * 1024      # never read more than this from the end of the transcript
HEADLINE = re.compile(r"^\s*Groundwork\s+\S+\s*[·\-–—|]\s*([A-Za-z]+)\s*$", re.IGNORECASE)  # "Groundwork 1.3.2 · IMPLEMENT"
# Outcome — model-declared, read from the response's own status language (output-contract.md Layer 1
# and the playbooks' Status / Result vocabularies). Precedence inside a sentence: failed > blocked >
# partial > complete; "not done"-style negations count as partial; nothing recognisable -> unknown.
OVERALL = re.compile(r"Overall:\s*\**\s*(COMPLETE|PARTIAL|BLOCKED|PLANNED|FAILED)", re.IGNORECASE)
STATUS_HEAD = re.compile(r"(?:^|\n)[ \t]*(?:#+[ \t]*)?\**[ \t]*(?:Status|Result)[ \t]*\**[ \t]*:?[ \t]*\**[ \t]*(.*)", re.IGNORECASE)
NOTHING_LEFT = re.compile(r"\b(?:next(?: action| step)?|your move|remaining|open items?)\s*\**\s*:\s*\**\s*(?:none|nothing)\b", re.IGNORECASE)
LEAD_HEAD = re.compile(r"(?:^|\n)[ \t]*(?:#+[ \t]*)?\**[ \t]*(?:Answer|Recommendation|Deliverable|Plan|Goal)[ \t]*\**[ \t]*:?", re.IGNORECASE)
BOLD_LEAD = re.compile(r"^\s*\*\*(?:(?:my )?(?:call|finding|verdict|answer|result|status)\s*:\s*)?(.+?)\*\*", re.IGNORECASE)
# A plain opening line that starts with a state word is explicit status language too ("Complete. subtract() added…").
STATE_LEAD = re.compile(r"^\s*(?:complete[d]?|partial(?:ly)?|blocked|failed|fixed|done|deployed|resolved|root cause found|not verified|pass|fail|verified)\b[.:—-]", re.IGNORECASE)
NO_FAIL = re.compile(r"\b(?:no|zero|without|not a single)\s+(?:test\s+)?(?:failures?|failed tests?|failing tests?)\b|\bno longer\s+(?:fails?|failing|failed|blocked)\b|\b(?:0|zero) (?:failed|failures|failing|errors?)\b", re.IGNORECASE)
FAILED_RE = re.compile(r"\b(?:failed|failure|failures|fails)\b|\bfail\b(?!-)", re.IGNORECASE)
BLOCKED_RE = re.compile(r"\bblocked\b|\bcannot proceed\b|\bcan't proceed\b|\bwaiting (?:on|for)\b|\bneeds? (?:your|an?|the) (?:decision|approval|input|answer|credentials|authori[sz]ation)\b", re.IGNORECASE)
NOT_DONE_RE = re.compile(r"\b(?:not|isn't|is not|wasn't|was not|never|cannot be|can't be)\s+(?:yet\s+|fully\s+)?(?:completed?|done|fixed|verified|tested|deployed|merged|finished|resolved|validated|working|live|ready|attempted|run|executed)\b|\bincomplete\b|\bunverified\b", re.IGNORECASE)
PARTIAL_RE = re.compile(r"\bpartial(?:ly)?\b|\broot cause found\b|\bnot yet\b|\bin progress\b|\bstill (?:open|pending|missing)\b", re.IGNORECASE)
COMPLETE_RE = re.compile(r"\b(?:completed?|done|fixed|resolved|implemented|deployed|merged|verified|validated|tested|ready|pass|passed|passes|succeeded|successful|live)\b", re.IGNORECASE)
DEPLOY_CMD = re.compile(r"\b(terraform apply|tofu apply|kubectl apply|kubectl rollout|helm (install|upgrade)|gcloud run deploy|gcloud .* deploy|aws deploy|flux reconcile|argocd app sync|docker compose up|docker push)\b")
EXEC_MODES = {"single agent": "single_agent", "single_agent": "single_agent", "subagents": "subagents",
              "subagent": "subagents", "agent team": "agent_team", "agent_team": "agent_team", "team": "agent_team"}
VALIDATION_STATES = {"not verified": "not_verified", "unverified": "not_verified", "not_verified": "not_verified",
                     "partially verified": "partial", "partial": "partial", "verified": "verified"}


TOOL_EVENTS = ("PostToolUse", "PostToolUseFailure")
TOOL_NAME_CAP = 80          # defensive bound only — these strings are already stored unbounded
MCP_SERVER_CAP = 40         # in the per-turn record's `observed.tools` / `mcp_servers` lists


def default_path() -> Path:
    override = os.environ.get("GROUNDWORK_TELEMETRY_PATH")
    if override:
        return Path(os.path.expanduser(override))
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    return base / "groundwork" / "telemetry" / "events.jsonl"


def default_tool_path() -> Path:
    override = os.environ.get("GROUNDWORK_TOOL_TELEMETRY_PATH")
    if override:
        return Path(os.path.expanduser(override))
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    return base / "groundwork" / "telemetry" / "tool_events.jsonl"


USAGE_TAIL = 256 * 1024        # only the end of usage.jsonl: the newest renders are the ones that matter
CTX_MAX_AGE_S = 15 * 60        # an older reading no longer describes this turn's context


def default_usage_path() -> Path:
    """Same file scripts/groundwork_statusline.py appends to (at most once a minute per session)."""
    override = os.environ.get("GROUNDWORK_USAGE_PATH")
    if override:
        return Path(os.path.expanduser(override))
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    return base / "groundwork" / "telemetry" / "usage.jsonl"


def latest_ctx_pct(session_id: str, now: float = None):
    """Context-window % for this session from the statusLine's latest usage record, or None.
    None when there is no statusLine record (headless runs, statusLine off) or it is too old."""
    if not session_id or session_id == "unknown":
        return None
    now = time.time() if now is None else now
    try:
        path = default_usage_path()
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > USAGE_TAIL:
                f.seek(size - USAGE_TAIL)
                f.readline()  # drop the partial first line
            lines = f.read().splitlines()
    except Exception:
        return None
    for raw in reversed(lines):
        try:
            r = json.loads(raw)
        except Exception:
            continue
        if not isinstance(r, dict) or r.get("session_id") != session_id:
            continue
        pct = r.get("ctx_pct")
        try:
            ts = calendar.timegm(time.strptime(str(r.get("ts")), "%Y-%m-%dT%H:%M:%SZ"))
        except Exception:
            return None
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100 or not 0 <= now - ts <= CTX_MAX_AGE_S:
            return None
        return round(float(pct), 1)
    return None


def harness_version() -> str:
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    try:
        return (base / "groundwork" / "VERSION").read_text().strip() or "unknown"
    except Exception:
        return "unknown"


def has_metadata(text: str) -> bool:
    """The reply carries harness metadata in either accepted form."""
    return bool(META_HEADING.search(text or "") or META_LINE.search(text or ""))


def parse_metadata_line(body: str) -> dict:
    """Fields of the one-line form: positional playbook and execution, then `key: value` segments."""
    fields = {}
    for seg in body.split("·"):
        seg = seg.strip().strip("`*").strip()
        if not seg or re.match(r"^Groundwork\s+\S+$", seg, re.IGNORECASE):
            continue  # the version is observed by the hook itself
        key, sep, value = seg.partition(":")
        if sep and re.match(r"^[A-Za-z ]{1,20}$", key.strip()):
            fields[key.strip().lower()] = value.strip()
        elif seg.upper() in PLAYBOOKS and "playbook" not in fields:
            fields["playbook"] = seg
        elif (seg.lower() in EXEC_MODES or SUBAGENTS.match(seg)) and "execution" not in fields:
            fields["execution"] = seg
    return fields


def parse_metadata(text: str) -> dict:
    """Fields of the harness metadata (block or one-line form) as the model stated them (lower-cased keys)."""
    m = META_HEADING.search(text)
    if not m:
        line = META_LINE.search(text)
        return parse_metadata_line(line.group(1)) if line else {}
    fields = {}
    for line in text[m.end():].splitlines():
        if not line.strip():
            if fields:
                break
            continue
        hl = HEADLINE.match(line)  # concise form: "Groundwork <version> · <PLAYBOOK>"
        if hl:
            fields["playbook"] = hl.group(1)
            continue
        f = META_FIELD.match(line)
        if not f:
            if fields:
                break
            continue
        fields[f.group(1).strip().lower()] = f.group(2).strip().strip("*")
    return fields


def label(value: str, default: str = "unknown") -> str:
    """A short label or the default — never a path, token or sentence."""
    v = (value or "").strip().strip("*").lower()
    if not LABEL.match(v):
        return default
    if any(len(w) >= 12 for w in TOKEN_SHAPED.findall(v)):  # akia…123, ghp_…, sk-live-… shapes
        return default
    return v


def labels(value: str, limit: int) -> list:
    """Split a 'a + b, c / d (note)' list into labels; parentheticals and non-labels are dropped."""
    value = re.sub(r"\([^)]*\)", " ", value or "")
    out = []
    for part in re.split(r"[+,;]|\s/\s", value):  # "a / b" separates; a bare slash means a path, dropped
        v = label(part, "")
        if v and v not in out:
            out.append(v)
    return out[:limit]


def parse_agents(value: str):
    """'3 — investigator, reviewer, validator' → (3, [...]); '1' → (1, []); 'none' → (0, [])."""
    if not value:
        return None, []
    count = None
    num = re.match(r"\s*(\d+)", value)
    if num:
        count = int(num.group(1))
    elif value.strip().lower() in ("none", "no", "0", "-"):
        count = 0
    roles = []
    tail = re.split(r"—|:|\s-\s", value, maxsplit=1)
    if len(tail) > 1:
        roles = labels(tail[1], 12)
    return count, roles


def is_human_prompt(e: dict) -> bool:
    if e.get("type") != "user" or e.get("isSidechain"):
        return False
    content = (e.get("message") or {}).get("content")
    return not (isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content))


def current_turn(transcript_path: str) -> list:
    """Entries after the last human prompt (a 'user' entry that carries no tool_result).

    Reads the transcript backwards in growing chunks and stops at the first human prompt it
    meets, so cost follows the size of the current turn, not of the whole session. At most
    TAIL_CAP bytes are read; a turn longer than that contributes only its tail (facts are then
    a lower bound, which is acceptable for aggregate reporting)."""
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, "rb") as f:
            pos, buf, step = size, b"", TAIL_CHUNK
            while True:
                take = min(step, pos)
                pos -= take
                f.seek(pos)
                buf = f.read(take) + buf
                step = min(step * 2, TAIL_CAP)
                lines = buf.split(b"\n")
                if pos > 0:
                    lines = lines[1:]  # first piece may be a partial line; it completes next round
                entries = []
                for raw in lines:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        e = json.loads(raw)
                    except Exception:
                        continue
                    if isinstance(e, dict):
                        entries.append(e)
                start = None
                for i in range(len(entries) - 1, -1, -1):
                    if is_human_prompt(entries[i]):
                        start = i
                        break
                if start is not None:
                    return entries[start:]
                if pos == 0 or size - pos >= TAIL_CAP:
                    return entries
    except Exception:
        return []


def turn_facts(entries: list) -> dict:
    tools, mcp, agents, files = [], [], [], set()
    tests_run = deploy = False
    for e in entries:
        if e.get("type") != "assistant":
            continue
        content = (e.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict) or b.get("type") != "tool_use":
                continue
            name = str(b.get("name", ""))
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            if name and name not in tools:
                tools.append(name)
            if name.startswith("mcp__"):
                server = name[5:].split("__")[0]
                if server and server not in mcp:
                    mcp.append(server)
            if name in ("Agent", "Task"):
                agents.append({"type": str(inp.get("subagent_type") or ""), "name": str(inp.get("name") or "")})
            if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                fp = str(inp.get("file_path") or inp.get("notebook_path") or "")
                if fp:
                    files.add(fp)
            if name == "Bash":
                cmd = str(inp.get("command") or "")
                if TEST_CMD.search(cmd):
                    tests_run = True
                if DEPLOY_CMD.search(cmd):
                    deploy = True
    return {"tools": tools[:40], "mcp_servers": mcp[:20], "agents": agents[:20],
            "files_changed": len(files), "tests_run": tests_run, "deployment_performed": deploy,
            "implementation_performed": bool(files)}


def classify_state(sentence: str):
    """State word of one status sentence, or None when nothing recognisable is present."""
    t = NO_FAIL.sub(" ", sentence or "")
    if FAILED_RE.search(t):
        return "failed"
    if BLOCKED_RE.search(t):
        return "blocked"
    if NOT_DONE_RE.search(t) or PARTIAL_RE.search(t):
        return "partial"
    if COMPLETE_RE.search(t):
        return "complete"
    return None


def status_paragraph(text: str):
    """The paragraph under a Status / Result heading (or the rest of a 'Status: …' line)."""
    m = STATUS_HEAD.search(text)
    if not m:
        return None
    rest = m.group(1).strip().strip("*").strip()
    if rest:
        return rest
    lines = []
    for ln in text[m.end():].splitlines():
        if not ln.strip():
            if lines:
                break
            continue
        lines.append(ln.strip())
        if len(lines) >= 3:
            break
    return " ".join(lines) if lines else None


def outcome_from_text(text: str) -> str:
    """Model-declared outcome, from the response's own status language (never 'complete' merely
    because a response exists)."""
    m = OVERALL.search(text)
    if m:
        return m.group(1).lower()
    para = status_paragraph(text)
    if para:
        # whole paragraph first: a failure or block stated after a leading "Complete." must win
        state = classify_state(para)
        if state:
            return state
    first_line = next((ln for ln in text.splitlines() if ln.strip()), "")
    b = BOLD_LEAD.match(first_line)
    if b:
        state = classify_state(b.group(1))
        if state:
            return state
    if STATE_LEAD.match(first_line):
        state = classify_state(first_line)
        if state:
            return state
    if NOTHING_LEFT.search(text) and not asks_question(text):  # explicit "Next action: none" = the model declares nothing remains
        head = NO_FAIL.sub(" ", text[:800])
        if FAILED_RE.search(head) or BLOCKED_RE.search(head):
            return classify_state(head) or "unknown"
        return "complete"
    if LEAD_HEAD.search(text):  # Answer / Recommendation / Deliverable / Plan: the playbook's result heading is present
        if asks_question(text):
            return "blocked"
        head = text[:600]
        if FAILED_RE.search(NO_FAIL.sub(" ", head)) or BLOCKED_RE.search(head):
            return classify_state(head) or "unknown"
        return "complete"
    return "unknown"


def asks_question(text: str) -> bool:
    tail = [ln.strip() for ln in text.strip().splitlines() if ln.strip()][-4:]
    return any(ln.endswith("?") for ln in tail)


def parse_execution(value: str):
    """'single agent' -> (single_agent, 0); '3 subagents' -> (subagents, 3); 'agent team' -> (agent_team, None)."""
    v = (value or "").lower()
    mode = next((m for k, m in EXEC_MODES.items() if k in v), "unknown")
    if mode == "single_agent":
        return mode, 0
    n = re.search(r"(\d+)", v)
    return mode, (int(n.group(1)) if n else None)


def classify_tool(tool_name: str):
    """(category, mcp_server) — the same mcp__<server>__... prefix test turn_facts() already uses
    to build observed.mcp_servers. "builtin" for everything else (Bash, Edit, Read, Agent, …)."""
    if tool_name.startswith("mcp__"):
        server = tool_name[5:].split("__")[0]
        return "mcp", (server[:MCP_SERVER_CAP] if server else "unknown")
    return "builtin", None


def build_tool_record(data: dict, event: str) -> dict:
    """One record per PostToolUse/PostToolUseFailure call. Reads only tool_name, session_id, the
    event name and the boolean is_interrupt — never tool_input or tool_response/error (where
    secrets, command text or file contents would live). {} when there is nothing usable to record (no tool_name)."""
    tool_name = str(data.get("tool_name") or "").strip()
    if not tool_name:
        return {}
    category, server = classify_tool(tool_name)
    record = {
        "schema": 1,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "session_id": str(data.get("session_id") or "unknown")[:64],
        "tool": tool_name[:TOOL_NAME_CAP],
        "category": category,
        "success": event != "PostToolUseFailure",
    }
    if server:
        record["mcp_server"] = server
    if event == "PostToolUseFailure" and data.get("is_interrupt") is True:
        record["interrupted"] = True   # an abort, not an error the tool reported (hooks docs)
    key = _task_key(data)
    if key:
        record["task"] = key
    record.update(_model_fields(data))
    return record


def build_record(data: dict, text: str) -> dict:
    """One record: `observed` = facts the hook determined itself (transcript, environment, files);
    `declared` = what the model stated in its block and status sentence — recorded, not verified,
    except that agent count / mode / roles are reconciled against observed Agent calls (authoritative)."""
    meta = parse_metadata(text)
    facts = turn_facts(current_turn(data.get("transcript_path", "")))
    if not meta and not facts["tools"]:
        return {}  # conversational reply, no tool use: nothing to record
    execution, exec_count = parse_execution(meta.get("execution", ""))
    count, roles = parse_agents(meta.get("agents", ""))
    if count is None:
        count = exec_count
    # Reconcile with what the hook observed: Agent calls in the transcript are authoritative for the
    # count and the mode; declared roles are kept only when they match that count.
    observed_calls = len(facts["agents"])
    observed_types = labels(", ".join(a["name"] or a["type"] for a in facts["agents"]), 12)
    if observed_calls:
        if count != observed_calls or not roles:
            count = observed_calls
            roles = observed_types
        if execution in ("single_agent", "unknown"):
            execution = "subagents"
    elif execution == "single_agent":
        count, roles = 0, []
    validation_raw = meta.get("validation", "").lower()
    validation = next((v for k, v in VALIDATION_STATES.items() if k in validation_raw), "unknown")
    playbook_raw = (meta.get("playbook") or "").strip("* ").upper().split()
    playbook = playbook_raw[0] if playbook_raw and playbook_raw[0] in PLAYBOOKS else "unknown"
    cwd = data.get("cwd") or os.getcwd()
    observed_extra = {}
    ctx = latest_ctx_pct(str(data.get("session_id") or ""))
    if ctx is not None:
        observed_extra["ctx_pct"] = ctx  # absent (not 0) when unknown, so reports can tell the two apart
    return {
        "schema": 2,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "session_id": data.get("session_id") or "unknown",
        "prompt_id": data.get("prompt_id") or "unknown",
        **({"task": key} if (key := _task_key(data)) else {}),
        **_model_fields(data),
        "harness": "Groundwork",
        "harness_version": harness_version(),
        "cwd_hash": hashlib.sha256(cwd.encode()).hexdigest()[:12],
        "observed": {
            "profile": label(os.environ.get("GROUNDWORK_PROFILE") or ""),
            "tools": facts["tools"],
            "mcp_servers": facts["mcp_servers"],
            "agent_calls": len(facts["agents"]),
            "agent_types": observed_types,
            "files_changed": facts["files_changed"],
            "tests_run": facts["tests_run"],
            "implementation_performed": facts["implementation_performed"],
            "deployment_performed": facts["deployment_performed"],
            **observed_extra,
        },
        "declared": {
            "block_present": bool(meta),
            "playbook": playbook,
            "execution_mode": execution,
            "agent_count": count,
            "agent_roles": roles[:12],
            "evidence_sources": labels(meta.get("evidence", ""), 8),
            "validation": validation,
            "environment": label(meta.get("environment") or ""),
            "outcome": outcome_from_text(text),
            "clarification_required": asks_question(text),
        },
    }


def _task_key(data: dict):
    """The key of the task bound to this session or agent in the call's repository, or None."""
    try:
        import groundwork_tasks as gt
        root = gt.repo_root(str(data.get("cwd") or os.getcwd()))
        t = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or "")) if root else None
        return t["key"] if t else None
    except Exception:
        return None


def _model_fields(data: dict) -> dict:
    """model and effort, only when the hook payload carries them (otherwise UNKNOWN: absent)."""
    out = {}
    m = data.get("model")
    m = m.get("id") or m.get("display_name") if isinstance(m, dict) else m
    if isinstance(m, str) and m.strip():
        out["model"] = m.strip()[:80]
    eff = data.get("effort")
    eff = eff.get("level") if isinstance(eff, dict) else eff
    if isinstance(eff, str) and eff.strip():
        out["effort"] = eff.strip()[:20]
    return out


def default_turn_usage_path() -> Path:
    return default_path().parent / "turn_usage.jsonl"


USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def record_turn_usage(raw: str) -> int:
    """`turn-usage JSON` (the Mod, at turn.complete): one record per turn id. Step usage is refused: turn totals
    already include it."""
    try:
        p = json.loads(raw)
        if not isinstance(p, dict):
            raise ValueError("not an object")
    except ValueError as exc:
        print(f"turn-usage: {exc}", file=sys.stderr)
        return 2
    if p.get("kind", "turn") != "turn":
        print("turn-usage: only turn totals are recorded (step usage would be counted twice)", file=sys.stderr)
        return 2
    counts = {}
    for f in USAGE_FIELDS:
        v = p.get(f, 0)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            print(f"turn-usage: {f} must be a non-negative integer", file=sys.stderr)
            return 2
        counts[f] = v
    session, turn = str(p.get("session") or "unknown")[:64], str(p.get("turn") or "")[:80]
    path = default_turn_usage_path()
    if turn and path.is_file():
        with open(path, "rb") as fh:
            fh.seek(max(0, path.stat().st_size - 256 * 1024))
            for line in fh.read().decode("utf-8", "replace").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("session") == session and r.get("turn") == turn:
                    print("duplicate turn: not recorded")
                    return 0
    rec = {"schema": 1, "kind": "turn", "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "ts_epoch": round(time.time(), 3), "session": session, "turn": turn, **counts}
    if p.get("agent"):
        rec["agent"] = str(p["agent"])[:64]
    if isinstance(p.get("model"), str) and p["model"]:
        rec["model"] = p["model"][:80]
    if isinstance(p.get("duration_ms"), int) and p["duration_ms"] >= 0:
        rec["duration_ms"] = p["duration_ms"]
    key = _task_key({"cwd": p.get("cwd") or "", "session_id": session})
    if key:
        rec["task"] = key
    _append_record(path, rec)
    print("recorded")
    return 0


def _config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))


def compaction_window() -> dict:
    """Where the auto-compaction window comes from: the environment, then settings.json modelSettings, else the
    client default (value unknown here)."""
    env = os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW")
    if env:
        return {"value": env, "source": "env CLAUDE_CODE_AUTO_COMPACT_WINDOW"}
    try:
        settings = json.loads((_config_dir() / "settings.json").read_text())
    except (OSError, ValueError):
        settings = {}
    found = [(m, (s or {}).get("autoCompactWindow")) for m, s in ((settings or {}).get("modelSettings") or {}).items()
             if isinstance(s, dict) and s.get("autoCompactWindow") is not None]
    if found:
        return {"value": found[0][1], "source": "; ".join(f"settings.json modelSettings.{m}.autoCompactWindow"
                                                          for m, _ in found)}
    return {"value": None, "source": "client default (not set; the client decides the window)"}


def _settings(cfg: Path) -> dict:
    try:
        d = json.loads((cfg / "settings.json").read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _plugins(cfg: Path) -> list:
    """Enabled plugins (settings.json enabledPlugins) with the skills and agents their cached copy ships."""
    out = []
    for name, on in sorted((_settings(cfg).get("enabledPlugins") or {}).items()):
        if not on:
            continue
        plugin, _, market = str(name).partition("@")
        base = cfg / "plugins" / "cache" / market / plugin
        vers = sorted((d for d in base.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime) if base.is_dir() else []
        top = vers[-1] if vers else None
        out.append({"name": name, "skills": len(list(top.rglob("SKILL.md"))) if top else None,
                    "agents": len(list((top / "agents").glob("*.md"))) if top and (top / "agents").is_dir() else 0})
    return out


def _mcp_servers(cfg: Path, root: str) -> list:
    """MCP server names only (never their configuration): settings.json, the user config file and the project."""
    servers = _settings(cfg).get("mcpServers")
    names = set(servers.keys()) if isinstance(servers, dict) else set()
    user = cfg / ".claude.json" if (cfg / ".claude.json").is_file() else Path.home() / ".claude.json"
    if cfg == Path.home() / ".claude" or user.parent == cfg:
        try:
            d = json.loads(user.read_text())
            names |= set((d.get("mcpServers") or {}).keys())
            names |= set((((d.get("projects") or {}).get(root) or {}).get("mcpServers") or {}).keys()) if root else set()
        except (OSError, ValueError, AttributeError):
            pass
    if root:
        try:
            names |= set((json.loads((Path(root) / ".mcp.json").read_text()).get("mcpServers") or {}).keys())
        except (OSError, ValueError, AttributeError):
            pass
    return sorted(str(n) for n in names)


def inventory(cwd: str) -> dict:
    """Read-only inventory of what loads into context and what telemetry holds."""
    cfg = _config_dir()
    files = []

    def add(p: Path, kind: str):
        if p.is_file():
            files.append({"path": str(p), "kind": kind, "bytes": p.stat().st_size})
    add(cfg / "CLAUDE.md", "global instructions")
    for p in sorted((cfg / "rules").rglob("*.md")) if (cfg / "rules").is_dir() else []:
        add(p, "rule")
    try:
        root = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        root = ""
    if root:
        add(Path(root) / "CLAUDE.md", "project instructions")
        add(Path(root) / ".claude" / "CLAUDE.md", "project instructions")
    skills = [p for base in (cfg / "skills", cfg / "groundwork" / "plugin" / "skills") if base.is_dir()
              for p in base.rglob("SKILL.md")]
    tele = [{"name": p.name, "bytes": p.stat().st_size} for p in sorted(default_path().parent.glob("*.jsonl"))]
    if root:
        mem = cfg / "projects" / root.replace("/", "-").replace(".", "-") / "memory"
        for p in sorted(mem.glob("*.md")) if mem.is_dir() else []:
            add(p, "memory")
    total = sum(f["bytes"] for f in files)
    return {"version": 1, "config_dir": str(cfg), "files": files, "skills": len(skills),
            "plugins": _plugins(cfg), "agents": len(list((cfg / "agents").glob("*.md"))) if (cfg / "agents").is_dir()
            else 0, "mcp_servers": _mcp_servers(cfg, root),
            "instruction_bytes": total, "instruction_tokens_estimate": total // 4,
            "token_estimate_method": "estimate: bytes / 4 (not a tokenizer count)",
            "compaction_window": compaction_window(), "telemetry_files": tele}


def inventory_markdown(inv: dict) -> str:
    cw = inv["compaction_window"]
    lines = [f"# Context inventory ({time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())})", "",
             f"Config: `{inv['config_dir']}`", "", "## Instruction and memory files", "",
             "| Bytes | Kind | Path |", "|---:|---|---|"]
    lines += [f"| {f['bytes']} | {f['kind']} | `{f['path']}` |" for f in inv["files"]]
    lines += ["", f"Total {inv['instruction_bytes']} B, about {inv['instruction_tokens_estimate']} tokens "
              f"({inv['token_estimate_method']}).", "", "## Plugins", "", "| Plugin | Skills | Agents |", "|---|---:|---:|"]
    lines += [f"| {p['name']} | {p['skills'] if p['skills'] is not None else 'unknown'} | {p['agents']} |"
              for p in inv["plugins"]]
    lines += ["", f"User skills: {inv['skills']} · user agents: {inv['agents']}", "", "## MCP servers", ""]
    lines += [f"- {n}" for n in inv["mcp_servers"]] or ["- none found"]
    lines += ["", "## Compaction window", "",
              f"{cw['value'] if cw['value'] is not None else 'unknown'} (source: {cw['source']})", "",
              "## Telemetry files", ""]
    lines += [f"- {t['name']}: {t['bytes']} B" for t in inv["telemetry_files"]] or ["- none"]
    return "\n".join(lines) + "\n"


def inventory_main(argv: list) -> int:
    inv = inventory(os.getcwd())
    if "--json" in argv:
        print(json.dumps(inv, indent=2))
        return 0
    out = _config_dir() / "groundwork" / "reports" / f"context-inventory-{time.strftime('%Y%m%d-%H%M%S')}.md"
    out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(inventory_markdown(inv))
    print(f"Groundwork context inventory ({inv['config_dir']})")
    for f in inv["files"]:
        print(f"  {f['bytes']:>8} B  {f['kind']:<20} {f['path']}")
    print(f"  instructions: {inv['instruction_bytes']} B, about {inv['instruction_tokens_estimate']} tokens "
          f"({inv['token_estimate_method']}); skills: {inv['skills']}")
    cw = inv["compaction_window"]
    print(f"  compaction window: {cw['value'] if cw['value'] is not None else 'unknown'} (source: {cw['source']})")
    for t in inv["telemetry_files"]:
        print(f"  telemetry {t['name']}: {t['bytes']} B")
    print(f"  plugins: {len(inv['plugins'])}; MCP servers: {len(inv['mcp_servers'])}")
    print(f"report: {out}")
    return 0


def _append_record(path: Path, record: dict) -> None:
    """Shared owner-only append used by both the per-turn and per-tool-call records — one
    permission model, one place that can get it wrong."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)  # owner-only records
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> None:
    if sys.argv[1:2] == ["inventory"]:
        sys.exit(inventory_main(sys.argv[2:]))
    if os.environ.get("GROUNDWORK_TELEMETRY", "").lower() == "off":
        sys.exit(0)
    if sys.argv[1:2] == ["turn-usage"]:
        sys.exit(record_turn_usage(sys.argv[2] if len(sys.argv) > 2 else ""))
    try:
        data = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)  # unreadable input: nothing to act on
    try:
        if not isinstance(data, dict):
            sys.exit(0)
        event = str(data.get("hook_event_name") or "")
        if event in TOOL_EVENTS:
            record = build_tool_record(data, event)
            if record:
                _append_record(default_tool_path(), record)
            sys.exit(0)
        text = str(data.get("last_assistant_message") or "")
        record = build_record(data, text)
        if not record:
            sys.exit(0)
        _append_record(default_path(), record)
    except SystemExit:
        raise
    except Exception as exc:
        # Advisory: never blocks, but a failure is reported (exit 1 shows a hook-failed notice) rather than hidden.
        print(f"Groundwork telemetry failed ({type(exc).__name__}: {exc})", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
