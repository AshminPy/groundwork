#!/usr/bin/env python3
"""Tests for the War Room (warroom/server.py) with a stub `claude` that records its arguments.

Run: python3 tests/test_warroom.py
A temporary git repository and CLAUDE_CONFIG_DIR are used; no real Claude session is started.
"""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "warroom"))
sys.path.insert(0, str(REPO_ROOT / "hooks"))
import server as wr  # noqa: E402

PASS = FAIL = 0

STUB = r'''#!/usr/bin/env python3
import json, os, sys
argv = sys.argv[1:]
prompt = sys.stdin.read()
log = os.environ["STUB_LOG"]
persona = argv[argv.index("--append-system-prompt") + 1]
name = persona.split("You are the ", 1)[1].split(" in a", 1)[0]
sid = argv[argv.index("--resume") + 1] if "--resume" in argv else argv[argv.index("--session-id") + 1]
with open(log, "a") as f:
    f.write(json.dumps({"name": name, "argv": argv, "prompt": prompt}) + "\n")
if name == "SRE" and os.environ.get("STUB_FAIL_SRE"):
    print("boom", file=sys.stderr); sys.exit(1)
text = os.environ.get("STUB_REPLY_" + name.upper(), f"{name} says hi")
if "finalize" in prompt:
    text = "# Decision\n## DECISION\nShip it"
print(json.dumps({"type": "result", "is_error": False, "result": text, "session_id": sid}))
'''


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


class Box:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gw-warroom-")
        base = Path(self.tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, env={**os.environ, **env})
        self.log = base / "calls.jsonl"
        stub = base / "claude"
        stub.write_text(STUB)
        stub.chmod(0o755)
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "GROUNDWORK_CLAUDE_BIN", "STUB_LOG")}
        os.environ.update(CLAUDE_CONFIG_DIR=str(base / "cfg"), GROUNDWORK_CLAUDE_BIN=str(stub), STUB_LOG=str(self.log))
        self.root = str(self.repo.resolve())

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.is_file() else []

    def close(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        for k in list(os.environ):
            if k.startswith("STUB_"):
                os.environ.pop(k)
        self.tmp.cleanup()


def wait_idle(mod, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        with mod.room.lock:
            idle = not mod.room.busy and not mod.room.queued and mod.jobs.empty()
        if idle:
            time.sleep(0.05)
            with mod.room.lock:
                if not mod.room.busy and not mod.room.queued and mod.jobs.empty():
                    return True
        time.sleep(0.05)
    return False


def test_roles_config():
    print("roles")
    cfg = wr.load_roles(REPO_ROOT / "warroom" / "roles.json")
    modes = {r["id"]: r.get("permission_mode") for r in cfg["roles"]}
    check("brainstorming roles run in plan mode", all(m == "plan" for k, m in modes.items() if k != "qa"), str(modes))
    qa = next(r for r in cfg["roles"] if r["id"] == "qa")
    check("QA may only run the allowed read-only tools", qa["permission_mode"] == "dontAsk" and
          not any(t.split("(")[0] in ("Edit", "Write", "NotebookEdit") for t in qa["allowed_tools"]), str(qa))
    bash = [t[5:-1] for t in qa["allowed_tools"] if t.startswith("Bash(")]
    check("QA Bash rules are exact commands: no wildcard, no interpreter, no output flag",
          all("*" not in c and not c.startswith(("python", "sh ", "bash", "node")) and "--output" not in c for c in bash), str(bash))
    check("every role names its model", all(r.get("model") for r in cfg["roles"]))


def test_conversation():
    print("conversation")
    box = Box()
    try:
        room = wr.Room(box.root, "t1", wr.load_roles(REPO_ROOT / "warroom" / "roles.json"), "Onboarding design")
        mod = wr.Moderator(room)
        mod.owner_says("How do we onboard apps safely?")
        check("the room goes idle", wait_idle(mod))
        names = [c["name"] for c in box.calls()]
        check("no mention asks every role, one after another", names == ["Architect", "Security", "SRE", "Developer",
                                                                          "QA"], str(names))
        first = box.calls()[0]["argv"]
        check("a role's first turn starts its own session with --session-id", "--session-id" in first)
        check("brainstorming runs in plan mode", first[first.index("--permission-mode") + 1] == "plan")
        check("the model comes from the role", first[first.index("--model") + 1] == "opus")
        qa = box.calls()[4]["argv"]
        check("QA gets its allow-list", "--allowedTools" in qa and "Bash(git diff --stat)" in qa, str(qa))
        check("each role sees the replies before it", "Architect says hi" in box.calls()[1]["prompt"])
        check("replies are posted in the room", [m["author"] for m in room.messages] ==
              ["you", "architect", "security", "sre", "developer", "qa"])
        sid = room.state["sessions"]["architect"]
        mod.owner_says("@Architect what about reuse?")
        wait_idle(mod)
        last = box.calls()[-1]
        check("a mention asks only that role", last["name"] == "Architect" and len(box.calls()) == 6)
        check("the next turn resumes the same session", last["argv"][last["argv"].index("--resume") + 1] == sid)
        check("a resumed role gets only what it has not seen", "How do we onboard" not in last["prompt"]
              and "what about reuse" in last["prompt"], last["prompt"][:200])
        os.environ["STUB_REPLY_SECURITY"] = "@Developer please check least privilege"
        os.environ["STUB_REPLY_DEVELOPER"] = "@Security agreed, @Security again"
        mod.owner_says("@Security thoughts?")
        wait_idle(mod)
        tail = [c["name"] for c in box.calls()[6:]]
        check("an agent's mention brings in that agent, within the follow-up budget",
              tail[:2] == ["Security", "Developer"] and len(tail) <= 2 + wr.MAX_FOLLOW_UPS, str(tail))
        os.environ.pop("STUB_REPLY_SECURITY")
        os.environ.pop("STUB_REPLY_DEVELOPER")
        os.environ["STUB_FAIL_SRE"] = "1"
        mod.owner_says("@SRE rollback plan?")
        wait_idle(mod)
        check("a failed agent call is shown as an error in the room", room.messages[-1]["kind"] == "error"
              and "SRE could not reply" in room.messages[-1]["text"], str(room.messages[-1]))
        os.environ.pop("STUB_FAIL_SRE")
        mod.finalize()
        wait_idle(mod)
        check("finalize asks the lead and saves decision.md", (room.dir / "decision.md").read_text().startswith(
            "# Decision") and room.messages[-1]["kind"] == "decision" and box.calls()[-1]["name"] == "Architect")
        again = wr.Room(box.root, "t1", wr.load_roles(REPO_ROOT / "warroom" / "roles.json"))
        check("a restarted room keeps its messages, sessions and decision",
              len(again.messages) == len(room.messages) and again.state["sessions"] == room.state["sessions"]
              and again.decision.startswith("# Decision") and again.state["topic"] == "Onboarding design")
        check("the room lives in the repository's Groundwork ledger", str(room.dir).startswith(
            os.environ["CLAUDE_CONFIG_DIR"]), str(room.dir))
    finally:
        box.close()


def test_http_guards():
    print("http")
    box = Box()
    try:
        room = wr.Room(box.root, "t2", wr.load_roles(REPO_ROOT / "warroom" / "roles.json"))
        mod = wr.Moderator(room)
        port_ref = {"port": 0}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), wr.make_handler(room, mod, "tok", port_ref))
        port = port_ref["port"] = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def req(method, path, body=None, headers=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            h = {"Host": f"127.0.0.1:{port}", **(headers or {})}
            c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
            r = c.getresponse()
            return r.status, r.read().decode()

        good = {"X-Room-Token": "tok", "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
        st, page = req("GET", "/")
        check("the page carries the token", st == 200 and '"tok"' in page)
        check("a POST without the token is refused", req("POST", "/api/message", {"text": "x"},
                                                         {**good, "X-Room-Token": "no"})[0] == 403)
        check("a POST from another origin is refused", req("POST", "/api/message", {"text": "x"},
                                                           {**good, "Origin": "http://evil.example"})[0] == 403)
        check("a request for another host name is refused", req("GET", "/api/room", None,
                                                                {"Host": "evil.example"})[0] == 403)
        st, _ = req("POST", "/api/message", {"text": "@QA run the checks"}, good)
        check("an owner message is accepted", st == 200)
        wait_idle(mod)
        st, body = req("GET", "/api/room?since=0")
        v = json.loads(body)
        check("the room view lists the reply", st == 200 and [m["author"] for m in v["messages"]] == ["you", "qa"])
        check("the server listens on loopback only", srv.server_address[0] == "127.0.0.1")
        srv.shutdown()
    finally:
        box.close()


if __name__ == "__main__":
    for t in (test_roles_config, test_conversation, test_http_guards):
        try:
            t()
        except Exception as exc:  # a crash counts as a failure with its reason
            FAIL += 1
            print(f"  FAIL {t.__name__} crashed: {type(exc).__name__}: {exc}")
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
