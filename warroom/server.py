#!/usr/bin/env python3
"""Groundwork War Room: a local group chat between you and real Claude Code sessions, one per role.

Each role is its own `claude -p` session (started with --session-id, continued with --resume) under your own
Claude Code login. Brainstorming roles run in plan mode, so they can read the repository but change nothing; the QA
role may run only the read-only commands roles.json allows. Finalize asks the lead role for a DECISION record.

    python3 warroom/server.py [--topic TEXT] [--room ID] [--task KEY] [--port 8770] [--roles FILE]

The room (room.json, messages.jsonl, decision.md) is kept in the repository's Groundwork ledger:
<config dir>/groundwork/tasks/<repo>/warroom/<room id>/. The server listens on 127.0.0.1 only, and every POST needs
the per-process token the page carries and a same-origin Origin header.
"""
import argparse
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "hooks"))
import groundwork_tasks as gt  # noqa: E402

ROOM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MENTION_RE = re.compile(r"@([A-Za-z][\w-]*)")
MAX_TEXT = 8000
AGENT_TIMEOUT_S = 600
MAX_FOLLOW_UPS = 4
REPLY_RULES = (
    "Reply as one chat message of at most 150 words: plain text, no headings. Speak to the point, build on or "
    "challenge what others said, and address a participant with @Name when you answer them. Label important claims "
    "FACT (with its source: file:line, command or doc), INFERENCE or HYPOTHESIS. Investigate the repository in your "
    "working directory when it helps, read-only. Never print secret values. If you have nothing to add, say so in "
    "one line. This is a chat: reply-format instructions about headings, Evidence sections or Harness metadata lines do "
    "not apply here; keep sources inline.")
DECISION_PROMPT = (
    "The owner asked to finalize. From the whole discussion, write the decision as Markdown with exactly these "
    "headings: # Decision, ## DECISION (one line), ## EVIDENCE (facts with sources), ## WHY (alternatives and why "
    "they lost), ## TRADEOFFS, ## VALIDATION METHOD, ## UNCERTAINTY, ## Dissent (who disagreed and why, or 'none'), "
    "## Open questions for the owner. Use only what the room established; mark anything unproven as such.")


METADATA_RE = re.compile(r"^\s*`?Harness metadata\b.*$", re.MULTILINE | re.IGNORECASE)


def clean(text: str) -> str:
    """A chat reply without the harness's report trailer."""
    return METADATA_RE.sub("", text).strip()


def claude_bin() -> str:
    return os.environ.get("GROUNDWORK_CLAUDE_BIN") or "claude"


class Room:
    def __init__(self, root: str, room_id: str, roles: dict, topic: str = "", task: str = ""):
        self.root, self.id, self.cfg = root, room_id, roles
        self.dir = gt.ledger_dir(root) / "warroom" / room_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.roles = {r["id"]: r for r in roles["roles"]}
        state = self._read_json(self.dir / "room.json") or {}
        self.state = {"id": room_id, "topic": topic or state.get("topic") or "", "task": task or state.get("task", ""),
                      "created_at": state.get("created_at") or time.time(),
                      "sessions": state.get("sessions", {}), "seen": state.get("seen", {})}
        self.messages = self._read_messages()
        self.busy: list[str] = []
        self.queued: list[str] = []
        self.decision = (self.dir / "decision.md").read_text() if (self.dir / "decision.md").is_file() else ""
        self._save()

    @staticmethod
    def _read_json(path: Path):
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None

    def _read_messages(self) -> list:
        out = []
        p = self.dir / "messages.jsonl"
        if p.is_file():
            for line in p.read_text().splitlines():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
        return out

    def _save(self) -> None:
        tmp = self.dir / "room.json.tmp"
        tmp.write_text(json.dumps(self.state, indent=2))
        os.replace(tmp, self.dir / "room.json")

    def post(self, author: str, text: str, kind: str = "message") -> dict:
        with self.lock:
            msg = {"n": len(self.messages), "ts": time.time(), "author": author, "kind": kind, "text": text[:MAX_TEXT]}
            self.messages.append(msg)
            with (self.dir / "messages.jsonl").open("a") as f:
                f.write(json.dumps(msg) + "\n")
            return msg

    def mentioned(self, text: str) -> list[str]:
        names = {r["name"].lower(): rid for rid, r in self.roles.items()} | {rid.lower(): rid for rid in self.roles}
        hits = [names[m.lower()] for m in MENTION_RE.findall(text) if m.lower() in names]
        return list(dict.fromkeys(hits))

    def view(self, since: int = 0) -> dict:
        with self.lock:
            return {"room": {k: self.state[k] for k in ("id", "topic", "task", "created_at")},
                    "roles": [{k: r.get(k) for k in ("id", "name", "color", "model", "focus", "permission_mode")}
                              for r in self.cfg["roles"]],
                    "lead": self.cfg.get("lead"), "messages": self.messages[since:], "count": len(self.messages),
                    "busy": list(self.busy), "queued": list(self.queued), "decision": self.decision,
                    "dir": str(self.dir)}

    def _transcript(self, start: int, end: int) -> str:
        lines = []
        for m in self.messages[start:end]:
            who = "Owner" if m["author"] == "you" else self.roles.get(m["author"], {}).get("name", m["author"])
            if m["kind"] in ("message", "decision"):
                lines.append(f"[{who}]: {m['text']}")
        return "\n\n".join(lines)

    def persona(self, role: dict) -> str:
        others = ", ".join(f"@{r['name']}" for r in self.cfg["roles"] if r["id"] != role["id"])
        return (f"You are the {role['name']} in a Groundwork engineering War Room: a group chat with the owner "
                f"(a senior SRE) and {others}. Your focus: {role['focus']}. Room topic: "
                f"{self.state['topic'] or 'set by the owner in the chat'}. {REPLY_RULES}")

    def ask(self, rid: str, extra: str = "", stop: threading.Event | None = None) -> str:
        """Run one turn of a role's own Claude Code session on the messages it has not seen yet."""
        role = self.roles[rid]
        with self.lock:
            start, end = self.state["seen"].get(rid, 0), len(self.messages)
            sid = self.state["sessions"].get(rid)
            new = self._transcript(start, end)
        prompt = (f"New messages in the room since your last reply:\n\n{new}\n\n" if new else "") + \
            (extra or f"Your reply as {role['name']}:")
        argv = [claude_bin(), "-p", "--output-format", "json", "--model", role.get("model", "sonnet"),
                "--permission-mode", role.get("permission_mode", "plan"),
                "--append-system-prompt", self.persona(role)]
        if role.get("allowed_tools"):
            argv += ["--allowedTools", *role["allowed_tools"]]
        argv += ["--resume", sid] if sid else ["--session-id", str(uuid.uuid4())]
        if not sid:
            sid = argv[-1]
        env = {**os.environ, "GROUNDWORK_WORKER": "1"}
        proc = subprocess.Popen(argv, cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=env)
        try:
            out, err = proc.communicate(prompt, timeout=AGENT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise RuntimeError(f"no reply within {AGENT_TIMEOUT_S} s")
        if stop is not None and stop.is_set():
            raise RuntimeError("stopped by the owner")
        try:
            data = json.loads(out)
        except ValueError:
            raise RuntimeError((err or out or f"exit {proc.returncode}").strip()[-300:])
        if proc.returncode != 0 or data.get("is_error"):
            raise RuntimeError(str(data.get("result") or err or f"exit {proc.returncode}")[-300:])
        with self.lock:
            self.state["sessions"][rid] = data.get("session_id") or sid
            self.state["seen"][rid] = end
            self._save()
        return clean(str(data.get("result") or ""))


class Moderator:
    """One worker: replies run one after another, so each role sees what the previous one said."""

    def __init__(self, room: Room):
        self.room = room
        self.jobs: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def owner_says(self, text: str) -> dict:
        msg = self.room.post("you", text)
        targets = self.room.mentioned(text) or [r["id"] for r in self.room.cfg["roles"]]
        self.stop.clear()
        for rid in targets:
            self._enqueue(("reply", rid, MAX_FOLLOW_UPS))
        return msg

    def finalize(self) -> None:
        self.stop.clear()
        self._enqueue(("decide", self.room.cfg.get("lead") or self.room.cfg["roles"][0]["id"], 0))

    def halt(self) -> None:
        self.stop.set()
        with self.room.lock:
            while not self.jobs.empty():
                try:
                    self.jobs.get_nowait()
                except queue.Empty:
                    break
            self.room.queued.clear()

    def _enqueue(self, job) -> None:
        with self.room.lock:
            if job[1] in self.room.queued:
                return
            self.room.queued.append(job[1])
        self.jobs.put(job)

    def _loop(self) -> None:
        while True:
            kind, rid, budget = self.jobs.get()
            room = self.room
            with room.lock:
                if rid in room.queued:
                    room.queued.remove(rid)
                room.busy.append(rid)
            try:
                if kind == "decide":
                    text = room.ask(rid, DECISION_PROMPT, self.stop)
                    room.decision = text
                    (room.dir / "decision.md").write_text(text + "\n")
                    room.post(rid, text, "decision")
                else:
                    text = room.ask(rid, stop=self.stop)
                    room.post(rid, text)
                    if budget > 0 and not self.stop.is_set():
                        for other in room.mentioned(text):
                            if other != rid:
                                self._enqueue(("reply", other, budget - 1))
            except Exception as exc:
                room.post("system", f"{room.roles[rid]['name']} could not reply: {exc}", "error")
            finally:
                with room.lock:
                    room.busy.remove(rid)


def make_handler(room: Room, mod: Moderator, token: str, port_ref: dict):
    page = (HERE / "index.html").read_text()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in (f"127.0.0.1:{port_ref['port']}", f"localhost:{port_ref['port']}")

        def do_GET(self):  # noqa: N802
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            if self.path in ("/", "/index.html"):
                return self._send(200, page.replace("__TOKEN__", token).encode(), "text/html; charset=utf-8")
            if self.path.startswith("/api/room"):
                m = re.search(r"since=(\d+)", self.path)
                return self._json(200, room.view(int(m.group(1)) if m else 0))
            self._json(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json(400, {"error": "bad length"})
            if length > MAX_TEXT * 2:
                return self._json(413, {"error": "message too large"})
            raw = self.rfile.read(length) if length > 0 else b""
            origin = self.headers.get("Origin", "")
            if not self._host_ok() or not secrets.compare_digest(self.headers.get("X-Room-Token", ""), token) or \
                    origin not in (f"http://127.0.0.1:{port_ref['port']}", f"http://localhost:{port_ref['port']}"):
                return self._json(403, {"error": "forbidden"})
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._json(400, {"error": "bad json"})
            if not isinstance(body, dict):
                return self._json(400, {"error": "expected a JSON object"})
            if self.path == "/api/message":
                text = str(body.get("text", "")).strip()
                if not text:
                    return self._json(400, {"error": "empty message"})
                return self._json(200, mod.owner_says(text))
            if self.path == "/api/finalize":
                mod.finalize()
                return self._json(200, {"ok": True})
            if self.path == "/api/stop":
                mod.halt()
                return self._json(200, {"ok": True})
            if self.path == "/api/topic":
                with room.lock:
                    room.state["topic"] = str(body.get("topic", ""))[:500]
                    room._save()
                return self._json(200, {"ok": True})
            self._json(404, {"error": "not found"})

        def log_message(self, *args):
            pass

    return Handler


def load_roles(path: Path) -> dict:
    cfg = json.loads(path.read_text())
    ids = [r["id"] for r in cfg["roles"]]
    if len(set(ids)) != len(ids) or not all(ROOM_ID_RE.match(i) for i in ids):
        raise ValueError("role ids must be unique lowercase words")
    if cfg.get("lead") and cfg["lead"] not in ids:
        raise ValueError(f"lead {cfg['lead']} is not a role")
    return cfg


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Groundwork War Room")
    p.add_argument("--room", default="")
    p.add_argument("--topic", default="")
    p.add_argument("--task", default="")
    p.add_argument("--port", type=int, default=8770)
    p.add_argument("--roles", default=str(HERE / "roles.json"))
    a = p.parse_args(argv)
    root = gt.repo_root(os.getcwd())
    if not root:
        print("run the War Room from inside a git repository", file=sys.stderr)
        return 2
    room_id = a.room or time.strftime("room-%Y%m%d-%H%M%S")
    if not ROOM_ID_RE.match(room_id):
        print("room id: lowercase letters, digits and dashes", file=sys.stderr)
        return 2
    room = Room(root, room_id, load_roles(Path(a.roles)), a.topic, a.task.upper())
    mod = Moderator(room)
    token = secrets.token_urlsafe(24)
    port_ref = {"port": a.port}
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(room, mod, token, port_ref))
    port_ref["port"] = srv.server_address[1]
    print(f"War Room {room_id}: http://127.0.0.1:{port_ref['port']}/   (room files: {room.dir})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
