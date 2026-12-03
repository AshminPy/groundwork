#!/usr/bin/env python3
"""groundwork progress — one view of where a task stands, read from persisted state only.

Sources (read-only): the task ledger (hooks/groundwork_tasks.py), the workflow engine's run files
(hooks/groundwork_engine.py) and the task's OpenSpec tasks.md. Nothing here changes state.

Commands
  show   [--json] [--task KEY]     terminal checklist with a progress bar
  line   [--task KEY]              one line for a status line
  html   [--out FILE] [--task KEY] self-contained page, written once
  serve  [--port N] [--task KEY]   live page on 127.0.0.1 that refreshes itself
"""
import argparse
import html as htmlmod
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_tasks as gt  # noqa: E402

# This release ships no workflow engine; its run files are not read (a module of that name is never imported from
# wherever the search path happens to find one). The ledger alone gives OpenSpec progress.
ge = None

GROUP_RE = re.compile(r"^([a-z])\d", re.IGNORECASE)
HEADING_RE = re.compile(r"^##\s+([A-Z0-9])[.)]\s+(.+?)\s*$", re.MULTILINE)
OPEN_STATES = {"PENDING", "READY", "BLOCKED", "INTERRUPTED"}
ICON = {"COMPLETED": "[x]", "RUNNING": "[>]", "VALIDATING": "[>]", "REVIEWING": "[>]", "READY": "[ ]",
        "PENDING": "[ ]", "AWAITING_APPROVAL": "[?]", "FAILED": "[!]", "BLOCKED": "[!]", "INTERRUPTED": "[!]",
        "CANCELLED": "[-]", "TODO": "[ ]"}
RECENT = 10


def _bar(frac: float, width: int = 24) -> str:
    n = max(0, min(width, round(frac * width)))
    return "█" * n + "░" * (width - n)


def _group_names(root: str, task: dict | None, defn: dict) -> dict:
    names = {str(k).upper(): v for k, v in (defn.get("groups") or {}).items()}
    if task and not names:
        try:
            text = (gt.change_dir(root, task) / "tasks.md").read_text(errors="replace")
            names = {m.group(1).upper(): m.group(2) for m in HEADING_RE.finditer(text)}
        except OSError:
            pass
    return names


ITEM_RE = re.compile(r"^- \[([ xX])\] ([0-9A-Z]+\.\d+)\s+(.*)$")
STEP_NUM_RE = re.compile(r"^([a-z])(\d+)-")


def _short(text: str) -> str:
    """An item's title: its text up to the first parenthesised detail or sentence break, at most 90 characters."""
    cut = re.split(r" \(|: |; ", text, maxsplit=1)[0].strip()
    return cut if len(cut) <= 90 else cut[:89] + "…"


def _outline(root: str, task: dict | None, steps: list) -> list:
    """Workstreams (tasks.md headings) → items (tasks.md checkboxes) → the plan steps that carry each item.

    An item shows the engine state of its steps when it has any, else its checkbox. `mismatch` flags an item whose
    checkbox and engine state disagree, so the view never hides a stale record."""
    text = ""
    if task:
        try:
            text = (gt.change_dir(root, task) / "tasks.md").read_text(errors="replace")
        except OSError:
            text = ""
    by_num = {}
    for st in steps:
        m = STEP_NUM_RE.match(st["id"])
        if m:
            by_num.setdefault(f"{m.group(1).upper()}.{m.group(2)}", []).append(st["id"])
    used, sections, cur = set(), [], None
    for line in text.splitlines():
        h = HEADING_RE.match(line)
        if h:
            cur = {"key": h.group(1), "name": h.group(2), "items": []}
            sections.append(cur)
            continue
        m = ITEM_RE.match(line.strip())
        if m and cur is not None:
            num, checked = m.group(2), m.group(1).lower() == "x"
            ids = by_num.get(num, [])
            used.update(ids)
            mine = [st for st in steps if st["id"] in ids]
            if mine:
                order = ["FAILED", "BLOCKED", "INTERRUPTED", "AWAITING_APPROVAL", "RUNNING", "VALIDATING",
                         "REVIEWING", "READY", "PENDING", "COMPLETED", "CANCELLED"]
                state = "COMPLETED" if all(x["state"] == "COMPLETED" for x in mine) else \
                    min((x["state"] for x in mine if x["state"] != "COMPLETED"), key=order.index)
            else:
                state = "COMPLETED" if checked else "TODO"
            mismatch = bool(mine) and checked != (state == "COMPLETED")
            note = re.search(r"status: ([^;)]+)", m.group(3))
            cur["items"].append({"num": num, "title": _short(m.group(3)), "text": m.group(3), "checked": checked,
                                 "note": note.group(1).strip() if note else "",
                                 "state": state, "steps": ids, "in_plan": bool(mine), "mismatch": mismatch})
    rest = [st["id"] for st in steps if st["id"] not in used]
    if rest:
        sections.append({"key": "·", "name": "Other plan steps", "items": [
            {"num": "", "title": st["title"], "text": st["title"], "checked": st["state"] == "COMPLETED", "note": "",
             "state": st["state"], "steps": [st["id"]], "in_plan": True, "mismatch": False}
            for st in steps if st["id"] in rest]})
    for sec in sections:
        sec["total"] = len(sec["items"])
        sec["done"] = sum(i["state"] == "COMPLETED" for i in sec["items"])
    return [sec for sec in sections if sec["items"]]


def _run_view(root: str, run: dict, task: dict | None) -> dict:
    defn = run.get("definition") or {}
    titles = {s["id"]: s for s in defn.get("steps", [])}
    names = _group_names(root, task, defn)
    steps, groups = [], {}
    for sid in run.get("order", run.get("steps", {})):
        st = run["steps"][sid]
        spec = titles.get(sid, {})
        m = GROUP_RE.match(sid)
        gkey = m.group(1).upper() if m else "·"
        ex = st.get("execution") or {}
        step = {"id": sid, "title": spec.get("title") or sid, "kind": st.get("kind"), "state": st["state"],
                "role": ex.get("role") or spec.get("role") or st.get("owner"), "mode": ex.get("mode") or spec.get("mode"),
                "agent": st.get("agent"), "attempts": st.get("attempts", 0),
                "evidence": len(st.get("completed_evidence") or []), "since": st.get("state_since"),
                "needs": spec.get("needs", []), "branch": ex.get("branch"), "group": gkey,
                "files": spec.get("files", []), "deliverables": spec.get("deliverables", []),
                "acceptance": [c.get("type") for c in spec.get("acceptance", [])],
                "evidence_items": list(st.get("completed_evidence") or [])[:6],
                "summary": (st.get("submission") or {}).get("summary")}
        steps.append(step)
        g = groups.setdefault(gkey, {"key": gkey, "name": names.get(gkey) or ("General" if gkey == "·"
                                                                             else f"Workstream {gkey}"),
                                     "total": 0, "done": 0, "steps": []})
        g["total"] += 1
        g["done"] += st["state"] == "COMPLETED"
        g["steps"].append(sid)
    states = {s["id"]: s["state"] for s in steps}
    for s in steps:
        s["blocked_by"] = [{"id": n, "state": states.get(n, "UNKNOWN")} for n in s["needs"]
                           if states.get(n) != "COMPLETED"]
    total = len(steps)
    done = sum(s["state"] == "COMPLETED" for s in steps)
    log = ge.read_log(root, run["run_id"]) if ge else []
    recent = [{"ts": e.get("ts"), "step": e.get("step"), "from": e.get("from"), "to": e.get("to"),
               "agent": e.get("agent"), "reason": e.get("reason"), "refused": e.get("refused")}
              for e in log if e.get("entity") == "step"][-RECENT:][::-1]
    by = lambda states: [s for s in steps if s["state"] in states]  # noqa: E731
    return {"run_id": run["run_id"], "workflow": run.get("workflow"), "state": run.get("state"),
            "title": defn.get("title"), "objective": defn.get("objective"), "scope": defn.get("scope") or {},
            "total": total, "done": done, "percent": round(100 * done / total) if total else 0,
            "now": by({"RUNNING", "VALIDATING", "REVIEWING"}),
            "next": [s for s in by({"READY"}) if s["kind"] != "approval"],
            "waiting_for_you": by({"AWAITING_APPROVAL"}),
            "decisions_ahead": [s for s in steps if s["kind"] == "approval" and s["state"] in OPEN_STATES],
            "problems": by({"FAILED", "BLOCKED", "INTERRUPTED"}),
            "groups": sorted(groups.values(), key=lambda g: (g["key"] != "·", g["key"])),
            "outline": _outline(root, task, steps), "steps": steps, "recent": recent,
            "updated_at": run.get("updated_at")}


def _task_view(root: str, task: dict, light: bool) -> dict:
    plan = gt.read_plan(root, task)
    view = {"key": task["key"], "title": task.get("title"), "tier": task.get("tier"),
            "session_id": task.get("session_id"),
            "phase": gt.phase(root, task, plan), "change": task.get("change"),
            "tasks_done": plan["tasks_done"], "tasks_total": plan["tasks_total"],
            "blockers": task.get("blockers") or [],
            "findings": [{"ts": h.get("ts"), "text": h.get("detail")} for h in task.get("history", [])
                         if h.get("event") == "note"][::-1]}
    if not light:
        try:
            ev = gt.evidence_state(root, task, plan)
            verify = ev.get("verify", {})
            view["verify"] = {"passed": sum(v == "passed" for v in verify.values()), "total": len(verify),
                              "failed": [c for c, v in verify.items() if v == "failed"]}
            view["review_problems"] = ev.get("review_problems", [])
        except Exception as exc:  # evidence is informative here, never fatal
            view["verify_error"] = type(exc).__name__
    return view


def snapshot(cwd: str, task_key: str | None = None, light: bool = False) -> dict:
    root = gt.repo_root(cwd)
    out = {"generated_at": gt.now(), "config_dir": str(gt.claude_dir()),
           "config_dir_from_env": bool(os.environ.get("CLAUDE_CONFIG_DIR")), "repo": root, "tasks": [], "runs": []}
    if not root:
        out["error"] = "not inside a git repository"
        return out
    out["ledger"] = str(gt.ledger_dir(root))
    tasks = [t for t in gt.load_tasks(root) if gt.is_open(t) and (not task_key or t["key"] == task_key.upper())]
    by_key = {t["key"]: t for t in tasks}
    out["tasks"] = [_task_view(root, t, light) for t in tasks]
    if ge:
        runs = [r for r in ge.load_runs(root) if r.get("state") not in ("COMPLETED", "CANCELLED")
                and (not task_key or r.get("task_key") == task_key.upper())]
        out["runs"] = [dict(_run_view(root, r, by_key.get(r.get("task_key"))), task_key=r.get("task_key"))
                       for r in runs]
    return out


# ---------------------------------------------------------------------------------------------- text

def _ago(ts) -> str:
    if not ts:
        return ""
    s = int(gt.now() - float(ts))
    return f"{s // 86400}d" if s >= 86400 else f"{s // 3600}h" if s >= 3600 else f"{s // 60}m" if s >= 60 else f"{s}s"


def render_text(snap: dict) -> str:
    if snap.get("error"):
        return snap["error"]
    out = [f"repo {snap['repo']}  ·  config {snap['config_dir']}"
           + ("" if snap["config_dir_from_env"] else " (CLAUDE_CONFIG_DIR not set)")]
    if not snap["tasks"] and not snap["runs"]:
        out.append(f"no open tasks or active runs in {snap.get('ledger')}")
    for t in snap["tasks"]:
        tot = t["tasks_total"]
        frac = t["tasks_done"] / tot if tot else 0
        out += ["", f"{t['key']}  {t['title']}", f"  {t['tier']} · {t['phase']}"
                f" · OpenSpec tasks {t['tasks_done']}/{tot}  {_bar(frac, 16)}"]
        if "verify" in t:
            out.append(f"  checks {t['verify']['passed']}/{t['verify']['total']} passed"
                       + (" · review not cleared" if t.get("review_problems") else " · review cleared"))
        for b in t["blockers"]:
            out.append(f"  [!] blocker: {b}")
    for r in snap["runs"]:
        out += ["", f"{r['title'] or r['workflow']}  ({r['task_key']} · run {r['run_id']} · {r['state']})",
                f"  {_bar(r['done'] / r['total'] if r['total'] else 0)}  {r['percent']}%  {r['done']}/{r['total']} steps"]
        if r["objective"]:
            out.append(f"  objective: {r['objective']}")
        for label, items in (("now", r["now"]), ("next", r["next"]), ("needs your approval now", r["waiting_for_you"]),
                             ("waiting on you, after prerequisites", r["decisions_ahead"]), ("problems", r["problems"])):
            if items:
                out.append(f"  {label}: " + ", ".join(f"{s['id']}" + (f" ({s['agent']})" if label == "now" and
                                                                     s.get("agent") else "") for s in items))
        steps = {s["id"]: s for s in r["steps"]}
        for sec in r["outline"]:
            out.append(f"\n  {'' if sec['key'] == '·' else sec['key'] + '  '}{sec['name']}  {sec['done']}/{sec['total']}"
                       f"  {_bar(sec['done'] / sec['total'] if sec['total'] else 0, 10)}")
            for it in sec["items"]:
                flag = "  [!] checklist and engine disagree" if it["mismatch"] else ""
                plan = "" if it["in_plan"] else "  (not a plan step)"
                out.append(f"    {ICON.get(it['state'], '[ ]')} {it['num']} {it['title']}  ({'not started' if it['state'] == 'TODO' else it['state'].lower()}){plan}{flag}")
                if it["note"]:
                    out.append(f"        status: {it['note']}")
                for sid in it["steps"]:
                    s = steps[sid]
                    who = f" · {s['agent']}" if s.get("agent") else ""
                    out.append(f"        {ICON.get(s['state'], '[ ]')} step {sid} ({s['state'].lower()}{who})")
                    for b in s["blocked_by"]:
                        out.append(f"            waits for {b['id']} ({b['state'].lower()})")
    for t in snap["tasks"]:
        if t["findings"]:
            out += ["", f"recorded for later ({t['key']}, not in current scope):"] + \
                   [f"  - {f['text']}" for f in t["findings"][:8]]
    return "\n".join(out)


def render_line(snap: dict) -> str:
    if snap.get("runs"):
        r = snap["runs"][0]
        cur = r["now"] or r["next"]
        tail = f" ▸ {cur[0]['id']}" if cur else ""
        wait = f" · {len(r['waiting_for_you'])} need your approval" if r["waiting_for_you"] else ""
        return f"{r['task_key']} {r['done']}/{r['total']} {_bar(r['done'] / r['total'] if r['total'] else 0, 8)}{tail}{wait}"
    if snap.get("tasks"):
        t = snap["tasks"][0]
        return f"{t['key']} {t['phase']} {t['tasks_done']}/{t['tasks_total']}"
    return ""


# ---------------------------------------------------------------------------------------------- html

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Groundwork Progress</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--line:#e3e6ea;--text:#16181d;--muted:#667085;--track:#e9ecef;
--done:#2f9e5b;--run:#e8590c;--ready:#1c7ed6;--wait:#7048e8;--bad:#d6336c;--chip:#f1f3f5}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#181b21;--line:#2a2e36;--text:#eceef2;--muted:#98a2b3;
--track:#2a2e36;--done:#3fb871;--run:#ff8a3d;--ready:#4dabf7;--wait:#9775fa;--bad:#f06595;--chip:#22262e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,
BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
.wrap{max-width:1040px;margin:0 auto;padding:20px 16px 48px}
.top{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap;color:var(--muted);font-size:13px}
.live{display:inline-flex;align-items:center;gap:6px}.dot{width:8px;height:8px;border-radius:50%;background:var(--done)}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-top:14px}
h1{font-size:20px;margin:0}h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:0 0 10px}
.pct{font-size:44px;font-weight:700;color:var(--done);line-height:1.1;margin-top:8px}
.track{height:10px;background:var(--track);border-radius:99px;overflow:hidden;margin:10px 0 4px}
.fill{height:100%;background:var(--done);border-radius:99px;transition:width .4s}
.sub{color:var(--muted);font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
.grid .card{margin-top:0}
.item{display:flex;gap:10px;align-items:flex-start;padding:6px 0}
.ic{width:18px;height:18px;flex:none;margin-top:2px;border-radius:50%;display:grid;place-items:center;font-size:11px;color:#fff}
.COMPLETED .ic{background:var(--done)}.RUNNING .ic,.VALIDATING .ic,.REVIEWING .ic{background:var(--run);animation:p 1.4s infinite}
.READY .ic{border:2px solid var(--ready)}.PENDING .ic,.TODO .ic{background:var(--track)}.AWAITING_APPROVAL .ic{background:var(--wait)}
.FAILED .ic,.BLOCKED .ic,.INTERRUPTED .ic{background:var(--bad)}.CANCELLED .ic{background:var(--muted)}
@keyframes p{50%{opacity:.45}}
.row{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:7px 0;border-top:1px solid var(--line)}
.row:first-of-type{border-top:0}.row .t{display:flex;gap:10px;align-items:center;min-width:0}
.row .t span{overflow:hidden;text-overflow:ellipsis}
.st{font-size:12px;color:var(--muted);white-space:nowrap}
.st.RUNNING,.st.VALIDATING,.st.REVIEWING{color:var(--run)}.st.READY{color:var(--ready)}.st.COMPLETED{color:var(--done)}
.st.AWAITING_APPROVAL{color:var(--wait)}.st.FAILED,.st.BLOCKED,.st.INTERRUPTED{color:var(--bad)}
details{border-top:1px solid var(--line);padding:4px 0}details:first-of-type{border-top:0}
summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;align-items:center;padding:8px 0;gap:12px}
summary::-webkit-details-marker{display:none}.gname{font-weight:600}
.mini{width:120px;height:6px;background:var(--track);border-radius:99px;overflow:hidden;flex:none}
.mini div{height:100%;background:var(--done)}
.chip{display:inline-block;padding:2px 8px;border-radius:99px;background:var(--chip);font-size:12px;color:var(--muted);margin:2px 4px 2px 0}
.empty{color:var(--muted);font-size:13px}.k{color:var(--muted);font-size:12px}
.log{font-size:13px}.log div{padding:3px 0;color:var(--muted)}.log b{color:var(--text);font-weight:500}
.warn{border-color:var(--bad)}
</style></head><body><div class="wrap" id="app"></div>
<script>
const LIVE=/*__LIVE__*/false;let DATA=/*__DATA__*/null;
const E=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const LBL={COMPLETED:"Completed",RUNNING:"Running",VALIDATING:"Validating",REVIEWING:"In review",READY:"Ready",
PENDING:"Waiting on others",AWAITING_APPROVAL:"Needs your approval",FAILED:"Failed",BLOCKED:"Blocked",
INTERRUPTED:"Interrupted",CANCELLED:"Cancelled",TODO:"Not started"};
const ICO={COMPLETED:"✓",FAILED:"!",BLOCKED:"!",INTERRUPTED:"!",AWAITING_APPROVAL:"?"};
const ago=t=>{if(!t)return"";const s=Math.max(0,Date.now()/1000-t);return s<60?Math.round(s)+"s ago":s<3600?Math.round(s/60)+"m ago":s<86400?Math.round(s/3600)+"h ago":Math.round(s/86400)+"d ago"};
const ic=s=>`<span class="ic">${ICO[s]||""}</span>`;
const list=(items,empty,f)=>items.length?items.map(f).join(""):`<div class="empty">${empty}</div>`;
function stepItem(s,extra){return `<div class="item ${E(s.state)}">${ic(s.state)}<div><div>${E(s.title)}</div>
<div class="k">${E(s.id)}${s.role?" · "+E(s.role):""}${s.mode?" · "+E(s.mode):""}${extra||""}</div></div></div>`}
function run(r,t){
 const scope=r.scope||{};const sts=Object.fromEntries(r.steps.map(s=>[s.id,s]));
 return `<div class="card"><h1>${E(r.title||r.workflow)}</h1><div class="sub">${E(r.task_key)} · run ${E(r.run_id)} · ${E(r.state)}</div>
 <div class="pct">${r.percent}%</div><div class="track"><div class="fill" style="width:${r.percent}%"></div></div>
 <div class="sub">${r.done} of ${r.total} steps complete${r.updated_at?" · updated "+ago(r.updated_at):""}</div></div>
 <div class="grid">
 <div class="card"><h2>Working on now</h2>${list(r.now,"Nothing running right now",s=>stepItem(s,s.agent?" · "+E(s.agent)+(s.since?" · started "+ago(s.since):""):""))}</div>
 <div class="card"><h2>Next up</h2>${list(r.next.slice(0,6),"Nothing ready yet",s=>stepItem(s))}${r.next.length>6?`<div class="k">+${r.next.length-6} more ready</div>`:""}</div>
 <div class="card ${r.waiting_for_you.length?"warn":""}"><h2>Needs your approval</h2>${list(r.waiting_for_you,"Nothing right now",s=>stepItem(s))}
 ${r.decisions_ahead.length?`<h2 style="margin-top:12px">Waiting on you · after prerequisites</h2>${r.decisions_ahead.map(s=>stepItem(s)).join("")}`:""}</div>
 ${r.problems.length?`<div class="card warn"><h2>Problems</h2>${list(r.problems,"",s=>stepItem(s," · attempts "+s.attempts))}</div>`:""}
 </div>
 <div class="card"><h2>Objective</h2><div>${E(r.objective||"Not stated")}</div>
 ${(scope.out_of_scope||[]).length?`<h2 style="margin-top:14px">Out of scope</h2>${scope.out_of_scope.map(x=>`<span class="chip">${E(x)}</span>`).join("")}`:""}
 ${t&&t.findings.length?`<h2 style="margin-top:14px">Recorded for later — not expanding this task</h2>${t.findings.slice(0,8).map(f=>`<div class="item"><span class="k">•</span><div>${E(f.text)}</div></div>`).join("")}`:""}</div>
 <div class="card"><h2>Workstreams · items → plan steps → what they wait for</h2>${(r.outline||[]).map(g=>{const p=g.total?Math.round(100*g.done/g.total):0;
  const open=g.items.some(i=>!["COMPLETED","PENDING"].includes(i.state));
  return `<details ${open?"open":""}><summary><span class="gname">${g.key==="·"?"":E(g.key)+" · "}${E(g.name)}</span>
  <span style="display:flex;gap:10px;align-items:center"><span class="k">${g.done}/${g.total}</span><span class="mini"><div style="width:${p}%"></div></span></span></summary>
  ${g.items.map(i=>`<div class="row ${E(i.state)}"><div class="t">${ic(i.state)}<span>${E(i.num)} ${E(i.title)}</span></div>
  <span class="st ${E(i.state)}">${LBL[i.state]||E(i.state)}${i.in_plan?"":" · not a plan step"}</span></div>
  ${i.mismatch?`<div class="k" style="color:var(--bad);padding-left:28px">checklist and engine disagree</div>`:""}
  ${i.note?`<div class="k" style="color:var(--wait);padding-left:28px">status: ${E(i.note)}</div>`:""}
  ${i.state==="COMPLETED"?"":i.steps.map(id=>{const s=sts[id];if(!s)return"";return `<div class="k" style="padding-left:28px">${E(s.id)} · ${LBL[s.state]||E(s.state)}${s.agent?" · "+E(s.agent):""}${s.role?" · "+E(s.role):""}</div>`+
   (s.blocked_by||[]).map(b=>`<div class="k" style="padding-left:44px;color:var(--run)">waits for ${E(b.id)} (${LBL[b.state]||E(b.state)})</div>`).join("")}).join("")}`).join("")}</details>`}).join("")}</div>
 <div class="card"><h2>Recent activity</h2><div class="log">${list(r.recent,"No activity yet",e=>`<div><b>${E(e.step)}</b> ${E(e.from)} → ${E(e.to)}${e.refused?" (refused)":""} · ${E(e.reason)} · ${ago(e.ts)}</div>`)}</div></div>`}
function task(t){const pc=t.tasks_total?Math.round(100*t.tasks_done/t.tasks_total):0;
 return `<div class="card"><h2>${E(t.key)} · ${E(t.tier)} · ${E(t.phase)}</h2><div>${E(t.title)}</div>
 <div class="track"><div class="fill" style="width:${pc}%"></div></div>
 <div class="sub">OpenSpec tasks ${t.tasks_done}/${t.tasks_total}${t.verify?` · checks ${t.verify.passed}/${t.verify.total} passed`:""}
 ${t.review_problems?(t.review_problems.length?" · review: not cleared":" · review cleared"):""}</div>
 ${t.blockers.map(b=>`<div class="item FAILED">${ic("FAILED")}<div>${E(b)}</div></div>`).join("")}</div>`}
function draw(){const d=DATA,app=document.getElementById("app");if(!d){app.textContent="No data";return}
 const runKeys=new Set(d.runs.map(r=>r.task_key));const tasks=Object.fromEntries(d.tasks.map(t=>[t.key,t]));
 app.innerHTML=`<div class="top"><span>${E(d.repo||"")} · config ${E(d.config_dir)}${d.config_dir_from_env?"":" (default)"}</span>
 <span class="live">${LIVE?'<span class="dot"></span>live · ':""}refreshed ${new Date(d.generated_at*1000).toLocaleTimeString()}</span></div>
 ${d.error?`<div class="card warn">${E(d.error)}</div>`:""}
 ${d.runs.map(r=>run(r,tasks[r.task_key])).join("")}
 ${d.tasks.map(task).join("")}
 ${!d.runs.length&&!d.tasks.length&&!d.error?`<div class="card empty">No open tasks or active runs in ${E(d.ledger)}</div>`:""}`;
 const opened=[...document.querySelectorAll("details")];opened.forEach((x,i)=>{const k="gw-open-"+i;try{const v=sessionStorage.getItem(k);if(v!==null)x.open=v==="1";x.addEventListener("toggle",()=>sessionStorage.setItem(k,x.open?"1":"0"))}catch(e){}})}
draw();
if(LIVE)setInterval(()=>fetch("/api/progress",{cache:"no-store"}).then(r=>r.json()).then(j=>{DATA=j;draw()}).catch(()=>{}),3000);
</script></body></html>
"""


def render_html(snap: dict, live: bool) -> str:
    page = PAGE
    data = json.dumps(snap).replace("</", "<\\/")
    return page.replace("/*__DATA__*/null", data).replace("/*__LIVE__*/false", "true" if live else "false")


def make_handler(cwd: str, task_key: str | None, port_ref: dict):
    """Request handler for `serve`. Only Host 127.0.0.1:<port> or localhost:<port> is answered, so a page on
    another site cannot read the ledger through DNS rebinding."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            port = port_ref["port"]
            if self.headers.get("Host", "") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                self.send_error(403)
                return
            if self.path.startswith("/api/progress"):
                body, ctype = json.dumps(snapshot(cwd, task_key)).encode(), "application/json"
            elif self.path in ("/", "/index.html"):
                body, ctype = render_html(snapshot(cwd, task_key), True).encode(), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def serve(cwd: str, port: int, task_key: str | None) -> int:
    port_ref = {"port": port}
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(cwd, task_key, port_ref))
    port_ref["port"] = srv.server_address[1]
    print(f"Groundwork progress: http://127.0.0.1:{srv.server_address[1]}/  (Ctrl-C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="groundwork progress", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd")
    for name in ("show", "line", "html", "serve"):
        s = sub.add_parser(name)
        s.add_argument("--task")
        if name == "show":
            s.add_argument("--json", action="store_true")
            s.add_argument("--light", action="store_true", help="skip the code fingerprint and check evidence")
        if name == "html":
            s.add_argument("--out")
        if name == "serve":
            s.add_argument("--port", type=int, default=8765)
    a = p.parse_args(argv)
    cmd = a.cmd or "show"
    task = getattr(a, "task", None)
    cwd = os.getcwd()
    if cmd == "serve":
        return serve(cwd, a.port, task)
    snap = snapshot(cwd, task, light=cmd == "line" or getattr(a, "light", False))
    if cmd == "line":
        print(render_line(snap))
    elif cmd == "html":
        out = Path(a.out) if a.out else gt.claude_dir() / "groundwork" / "reports" / "progress.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_html(snap, False))
        print(out)
    elif getattr(a, "json", False):
        print(json.dumps(snap, indent=2))
    else:
        print(render_text(snap))
    return 1 if snap.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
