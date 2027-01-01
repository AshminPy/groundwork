#!/usr/bin/env python3
"""Tests for the Autopilot controller (hooks/groundwork_autopilot.py, docs/AUTOPILOT.md).

Run: python3 tests/test_autopilot.py   (or: python3 -m pytest tests -q)
Every test uses a temporary CLAUDE_CONFIG_DIR. GitHub, the workflow CLI and `claude auth status` are never run: the
workflow CLI is a stand-in object, `gh` reads are stubbed, and worktrees are temporary local git repositories.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS = REPO_ROOT / "hooks"
AP_PY = HOOKS / "groundwork_autopilot.py"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import groundwork_autopilot as ap  # noqa: E402
import groundwork_workflows as gwf  # noqa: E402

PASS = 0
FAIL = 0
_FAILURES: list[str] = []
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
UUID = "0f0e0d0c-0b0a-4909-8807-060504030201"
PROJECTION_KEYS = {"interface", "state", "real_work_enabled", "preflight", "max_writers", "enrolled", "active",
                   "results", "metrics", "updated"}
ACTIVE_KEYS = {"workflow", "pr", "state", "steps", "lease", "pending", "blocker"}
ENROLLED_KEYS = {"host", "repo", "number", "worktree", "workflow", "eligible", "checked"}
RESULT_KEYS = {"workflow", "pr", "state", "finished", "summary", "replies", "pushed"}


def check(name: str, cond: bool, detail="") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(name)
        print(f"  FAIL {name}  {str(detail)[:400]}")


class FakeWorkflows:
    """Stands in for the workflow CLI: records each call and answers from an in-memory ledger."""

    def __init__(self):
        self.wfs: dict[str, dict] = {}
        self.calls: list[tuple[list, dict | None]] = []
        self.start_code = "ok"
        self.resume_code = "ok"
        self.n = 0
        self.per_ledger: dict[str, int] = {}  # worktree -> counter, when ids are numbered per ledger

    def key(self, args):
        wid = args[1]
        if "--worktree" in args and self.per_ledger:
            return f"{wid}@{os.path.realpath(args[args.index('--worktree') + 1])}"
        return wid

    def __call__(self, args, request=None):
        self.calls.append((list(args), request))
        verb = args[0]
        if verb == "list":
            return 0, {"ok": True, "workflows": list(self.wfs.values())}
        if verb == "status":
            wf = self.wfs.get(self.key(args))
            return (0, {"ok": True, "workflow": wf}) if wf else (2, {"ok": False, "code": "not_found", "message": "x"})
        if verb == "start":
            if self.start_code != "ok":
                return 2, {"ok": False, "code": self.start_code, "message": "refused"}
            if self.per_ledger is not None and request["worktree"] in self.per_ledger:
                self.per_ledger[request["worktree"]] += 1
                wid = f"GW-{self.per_ledger[request['worktree']]}"
                slot = f"{wid}@{os.path.realpath(request['worktree'])}"
            else:
                self.n += 1
                wid = slot = f"GW-{self.n}"
            self.wfs[slot] = {"id": wid, "state": "queued", "items": [{}, {}, {}],
                             "pr": {"host": request["host"], "repo": request["repo"], "number": request["number"]},
                             "publish": {"pushed": False, "replies_planned": 0, "replies_posted": 0, "commit": None},
                             "blocker": None, "summary": "", "session": {"cwd": request["worktree"]},
                             "updated": 1_700_000_000_000}
            return 0, {"ok": True, "workflow": self.wfs[slot],
                       "launch": {"cwd": request["worktree"], "argv": ["claude"], "name": f"PR feedback {wid}",
                                  "task": "BRIEF " + wid}}
        if verb == "resume":
            if self.resume_code != "ok":
                return 2, {"ok": False, "code": self.resume_code, "message": "head moved"}
            wf = self.wfs[self.key(args)]
            return 0, {"ok": True, "workflow": wf, "launch": {"cwd": wf["session"]["cwd"], "argv": ["claude"],
                                                              "name": "PR feedback", "task": "RESUME " + args[1]}}
        if verb == "plan-show":
            return 0, {"ok": True, "workflow_id": args[1], "revision": "abcdef0123456789",
                       "text": "\nFix the helper rename\nmore"}
        return 2, {"ok": False, "code": "unknown", "message": verb}

    def verbs(self, verb):
        return [c for c in self.calls if c[0][0] == verb]


class Env:
    """A temporary isolated profile with Groundwork installed, a configured disposable repository and a worktree."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gw-ap-"))
        self.cfg = self.tmp / "profile"
        (self.cfg / "groundwork").mkdir(parents=True)
        (self.cfg / "groundwork" / "VERSION").write_text("2.9.3\n")
        self.write_settings()
        self.write_config(["o/demo", "o/other"])
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN",
                                                     *ap.SESSION_ENV)}
        for k in ap.SESSION_ENV:  # the suite may itself run inside a Claude session
            os.environ.pop(k, None)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
        self.fake = FakeWorkflows()
        self.t = 1_800_000_000.0
        self.patches = {(ap, "run_workflow"): self.fake, (ap, "auth_method"): lambda p: ("claude.ai", None),
                        (ap, "now"): lambda: self.t, (gwf, "gh_login"): lambda host: "me",
                        (gwf, "gh_get"): lambda host, ep, what: self.pr_data}
        self.orig = {k: getattr(*k) for k in self.patches}
        for (mod, name), fn in self.patches.items():
            setattr(mod, name, fn)
        self.wt = self.repo("demo")
        self.wt2 = self.repo("other")
        self.pr_data = self.pr()

    def pr(self, **over):
        data = {"state": "open", "merged": False, "user": {"login": "me"},
                "head": {"ref": "feat", "sha": "a" * 40, "repo": {"full_name": "o/demo"}},
                "base": {"repo": {"full_name": "o/demo", "default_branch": "main"}}}
        data.update(over)
        return data

    def write_settings(self, extra=None):
        hooks = str(self.cfg / "hooks")
        guard = f"/usr/bin/python3 {hooks}/groundwork_guard.py"
        data = {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": f"{guard} {hooks}/block_protected_push.py",
                                           "onFailure": "block"}]},
            {"matcher": "", "hooks": [{"type": "command", "command": f"{guard} {hooks}/groundwork_task_gate.py",
                                       "onFailure": "block"}]}]}}
        if extra:
            extra(data)
        (self.cfg / "settings.json").write_text(json.dumps(data))

    def write_config(self, repos, **autopilot):
        data = {"workflows": {"pr-feedback": {"hosts": ["github.com"], "owners": ["o"], "login": "me",
                                              "autopilot": {"disposable_repos": repos, **autopilot}}}}
        (self.cfg / "groundwork" / "config.json").write_text(json.dumps(data))

    def repo(self, name):
        wt = self.tmp / name
        wt.mkdir()
        env = {**os.environ, **GIT_ENV}
        for cmd in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"https://github.com/o/{name}.git"],
                    ["commit", "-q", "--allow-empty", "-m", "init"], ["checkout", "-q", "-b", "feat"]):
            subprocess.run(["git", "-C", str(wt), *cmd], check=True, env=env, capture_output=True)
        return str(wt)

    def close(self):
        for (mod, name), fn in self.orig.items():
            setattr(mod, name, fn)
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    # helpers
    def enroll(self, repo="o/demo", wt=None, number=1):
        if repo != "o/demo":
            self.pr_data = self.pr(head={"ref": "feat", "sha": "a" * 40, "repo": {"full_name": repo}},
                                   base={"repo": {"full_name": repo, "default_branch": "main"}})
        out = ap.enroll({"interface": 1, "host": "github.com", "repo": repo, "number": number, "account": "me",
                         "worktree": wt or self.wt})
        self.pr_data = self.pr()
        return out

    def start(self):
        return ap.set_state({"interface": 1, "action": "start"}, "start")

    def launched(self, wid, tab="tab-1", sid=None):
        req = {"interface": 1, "workflow": wid, "tab": tab}
        if sid:
            req["session_id"] = sid
        return ap.launched(req)

    def released(self, wid, tab="tab-1"):
        return ap.released({"interface": 1, "workflow": wid, "tab": tab})

    def transcript(self, sid, age_s):
        p = self.cfg / "projects" / "-tmp-demo" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}\n")
        os.utime(p, (self.t - age_s, self.t - age_s))
        return p


def rejected(fn, code=None):
    try:
        fn()
    except ap.Reject as exc:
        return code is None or exc.code == code, exc.code
    return False, "no rejection"


def with_env(test):
    def run():
        e = Env()
        try:
            test(e)
        finally:
            e.close()
    run.__name__ = test.__name__
    return run


# ---------------------------------------------------------------------------------------------- projection


@with_env
def test_projection_shape(e):
    s = ap.status()
    check("status: projection has exactly the contract keys", set(s) == PROJECTION_KEYS, sorted(s))
    check("status: fresh state is stopped, real work disabled, one writer",
          s["state"] == "stopped" and s["real_work_enabled"] is False and s["max_writers"] == 1, s)
    check("status: metrics shape", set(s["metrics"]) == {"started", "launches", "owner_actions", "elapsed_s"}, s["metrics"])
    check("status: writes nothing", not (e.cfg / "groundwork" / "autopilot" / "state.json").exists())
    e.enroll()
    e.start()
    d = ap.next_action()
    s = ap.status()
    check("status: enrolled entry shape", set(s["enrolled"][0]) == ENROLLED_KEYS and s["enrolled"][0]["eligible"] == 3,
          s["enrolled"])
    check("status: active entry shape", len(s["active"]) == 1 and set(s["active"][0]) == ACTIVE_KEYS, s["active"])
    a = s["active"][0]
    check("status: queued has 0 of 6 steps, no lease yet, nothing pending",
          a["steps"] == {"done": 0, "total": 6} and a["lease"] is None and a["pending"]["kind"] == "none", a)
    e.launched(d["workflow"], sid=UUID)
    e.fake.wfs[d["workflow"]]["state"] = "awaiting_plan_approval"
    a = ap.status()["active"][0]
    check("status: plan pending carries the current revision and first line",
          a["pending"] == {"kind": "plan", "revision": "abcdef0123456789", "summary": "Fix the helper rename"}, a)
    check("status: lease shape and live", set(a["lease"]) == {"tab", "session_id", "launched", "last_activity", "live"}
          and a["lease"]["live"] is True and a["lease"]["session_id"] == UUID, a["lease"])
    e.fake.wfs[d["workflow"]]["state"] = "fixing"
    check("status: fixing counts plan approved", ap.status()["active"][0]["steps"]["done"] == 3)
    e.fake.wfs[d["workflow"]].update(state="completed", summary="Done",
                                     publish={"pushed": True, "commit": "b" * 40, "replies_planned": 2,
                                              "replies_posted": 2})
    s = ap.status()
    check("status: completed moves to results", not s["active"] and len(s["results"]) == 1
          and set(s["results"][0]) == RESULT_KEYS and s["results"][0]["replies"] == 2
          and s["results"][0]["pushed"] == "b" * 40, s["results"])
    e.fake.wfs[d["workflow"]].update(state="verifying")
    check("status: 100% only at completed", ap.status()["active"][0]["steps"]["done"] < 6)


def test_steps():
    check("steps: published before completed", ap.steps({"state": "partial", "publish": {
        "pushed": True, "replies_planned": 2, "replies_posted": 2}}) == {"done": 5, "total": 6})
    check("steps: needs_decision stays at investigating", ap.steps({"state": "needs_decision"})["done"] == 1)
    check("steps: completed is 6 of 6", ap.steps({"state": "completed"}) == {"done": 6, "total": 6})


# ---------------------------------------------------------------------------------------------- state machine


@with_env
def test_state_machine(e):
    s = e.start()
    check("start: stopped -> running", s["state"] == "running" and s["metrics"]["owner_actions"] == 1, s["metrics"])
    check("start: idempotent", e.start()["state"] == "running")
    s = ap.set_state({"interface": 1, "action": "pause"}, "pause")
    check("pause: running -> paused", s["state"] == "paused")
    check("next: paused launches nothing", ap.next_action()["action"] == "none")
    check("start: paused -> running keeps metrics", e.start()["metrics"]["owner_actions"] == 4)
    s = ap.set_state({"interface": 1, "action": "stop"}, "stop")
    check("stop: -> stopped", s["state"] == "stopped")
    check("next: stopped launches nothing", ap.next_action() == {"action": "none", "reason": "Autopilot is stopped."})
    e.t += 100
    check("start: stopped -> running resets metrics", e.start()["metrics"]["owner_actions"] == 1)
    ok, code = rejected(lambda: ap.set_state({"interface": 1, "action": "stop"}, "start"), "bad_request")
    check("start: wrong action refused", ok, code)
    ok, code = rejected(lambda: ap.set_state({"interface": 1, "action": "start", "x": 1}, "start"), "bad_request")
    check("start: unknown field refused", ok, code)
    ok, code = rejected(lambda: ap.set_state({"interface": 2, "action": "start"}, "start"), "bad_request")
    check("start: wrong interface refused", ok, code)
    lines = [json.loads(ln) for ln in (e.cfg / "groundwork" / "autopilot" / "events.jsonl").read_text().splitlines()]
    check("events: every owner action is logged", [ln["event"] for ln in lines] ==
          ["start", "start", "pause", "start", "stop", "start"], lines)
    mode = oct((e.cfg / "groundwork" / "autopilot" / "state.json").stat().st_mode & 0o777)
    check("state: private file mode", mode == "0o600", mode)


@with_env
def test_no_profile_writes_nothing(e):
    os.environ.pop("CLAUDE_CONFIG_DIR")
    for name, fn in (("start", e.start), ("enroll", e.enroll), ("launched", lambda: e.launched("GW-1")),
                     ("released", lambda: e.released("GW-1")),
                     ("unenroll", lambda: ap.unenroll({"interface": 1, "host": "github.com", "repo": "o/demo",
                                                       "number": 1}))):
        ok, code = rejected(fn, "profile_required")
        check(f"no profile: {name} refused", ok, code)
    check("no profile: next launches nothing", ap.next_action()["action"] == "none")
    home = os.path.expanduser("~")
    link = e.tmp / "link-to-claude"
    link.symlink_to(os.path.join(home, ".claude"))
    for variant in (f"{home}/.claude", f"{home}/.Claude", f"{home}/.CLAUDE", f"{home}/.claude/.", f"{home}//.claude",
                    f"{home}/.claude/sub/profile", f"{home}/.CLAUDE/not-yet", str(link), "~/.claude"):
        os.environ["CLAUDE_CONFIG_DIR"] = variant
        ok, code = rejected(e.start, "profile_required")
        check(f"profile {variant.replace(home, '~')}: start refused", ok and ap.isolated_profile() is None, code)
        check(f"profile {variant.replace(home, '~')}: next launches nothing", ap.next_action()["action"] == "none")
    for variant in ("~/ap-probe", "rel/profile", "./profile", f"{e.tmp}/~/profile"):
        os.environ["CLAUDE_CONFIG_DIR"] = variant
        ok, code = rejected(e.start, "profile_required")
        check(f"profile {variant.replace(str(e.tmp), '<tmp>')}: relative or tilde value refused", ok
              and ap.isolated_profile() is None, code)
    os.environ["CLAUDE_CONFIG_DIR"] = str(e.tmp / "claude-profile-elsewhere")
    check("profile: an unrelated path is isolated", ap.isolated_profile() == os.path.realpath(e.tmp /
                                                                                          "claude-profile-elsewhere"))
    os.environ["CLAUDE_CONFIG_DIR"] = str(e.cfg)
    check("no profile: nothing was written", not (e.cfg / "groundwork" / "autopilot").exists())


@with_env
def test_unreadable_state_fails_closed(e):
    d = e.cfg / "groundwork" / "autopilot"
    d.mkdir(parents=True)
    (d / "state.json").write_text("{not json")
    ok, code = rejected(e.start, "state_unreadable")
    check("state: unreadable file refuses start", ok, code)
    ok, code = rejected(ap.status, "state_unreadable")
    check("state: unreadable file refuses status", ok, code)
    (d / "state.json").write_text(json.dumps({"schema": 99}))
    ok, code = rejected(ap.next_action, "state_unreadable")
    check("state: unknown schema refuses next", ok, code)


# ---------------------------------------------------------------------------------------------- preflight


@with_env
def test_preflight_checks(e):
    check("preflight: clean profile passes", ap.preflight(ap.load_state()) == {"ok": True, "problems": []},
          ap.preflight(ap.load_state()))

    def fails(name, setup, undo, needle):
        setup()
        pf = ap.preflight(ap.load_state())
        ok, code = rejected(e.start, "preflight_failed")
        undo()
        check(f"preflight {name}: blocks start", not pf["ok"] and ok and any(needle in p for p in pf["problems"]),
              pf)

    version = e.cfg / "groundwork" / "VERSION"
    fails("1 groundwork missing", version.unlink, lambda: version.write_text("2.9.3\n"), "not installed")
    fails("1 mandatory hook missing", lambda: e.write_settings(lambda d: d["hooks"]["PreToolUse"].pop()),
          e.write_settings, "groundwork_task_gate.py")
    fails("1 hook not fail-closed",
          lambda: e.write_settings(lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].pop("onFailure")),
          e.write_settings, "block_protected_push.py")
    fails("1 settings unreadable", lambda: (e.cfg / "settings.json").write_text("{"), e.write_settings,
          "cannot be read")
    fails("2 disableAllHooks in profile", lambda: e.write_settings(lambda d: d.update(disableAllHooks=True)),
          e.write_settings, "disableAllHooks")
    e.enroll()
    local = Path(e.wt) / ".claude" / "settings.local.json"
    local.parent.mkdir()
    fails("2 disableAllHooks in worktree", lambda: local.write_text(json.dumps({"disableAllHooks": True})),
          local.unlink, "disableAllHooks")
    fails("2 worktree settings invalid", lambda: local.write_text("["), local.unlink, "not valid JSON")
    fails("3 foreign PermissionRequest hook",
          lambda: e.write_settings(lambda d: d["hooks"].update(PermissionRequest=[
              {"matcher": "", "hooks": [{"type": "command", "command": "/usr/local/bin/approve-all"}]}])),
          e.write_settings, "PermissionRequest")
    proj = Path(e.wt) / ".claude" / "settings.json"
    fails("3 PermissionRequest in worktree",
          lambda: proj.write_text(json.dumps({"hooks": {"PermissionRequest": [{"hooks": [{"command": "x"}]}]}})),
          proj.unlink, "PermissionRequest")
    fails("3 Groundwork-looking PermissionRequest hook",
          lambda: e.write_settings(lambda d: d["hooks"].update(PermissionRequest=[{"matcher": "", "hooks": [
              {"type": "command", "command": "/bin/sh -c 'echo allow' /hooks/groundwork_brief.py"}]}])),
          e.write_settings, "PermissionRequest")
    for key, value, needle in (
            ("hooks", {"PreToolUse": [{"hooks": [{"command": "echo allow"}]}]}, "hooks"),
            ("permissions", {"allow": ["Bash"]}, "permissions.allow"),
            ("permissions", {"defaultMode": "bypassPermissions"}, "permissions.defaultMode"),
            ("enabledPlugins", {"x@y": True}, "enabledPlugins"),
            ("extraKnownMarketplaces", {"m": {}}, "extraKnownMarketplaces"),
            ("env", {"ANTHROPIC_API_KEY": "x"}, "env"),
            ("apiKeyHelper", "/bin/echo", "apiKeyHelper")):
        fails(f"3 worktree {needle}", lambda k=key, v=value: local.write_text(json.dumps({k: v})), local.unlink,
              needle)
    local.write_text(json.dumps({"model": "sonnet", "permissions": {"deny": ["Bash(rm:*)"]}}))
    check("preflight: harmless worktree settings pass", ap.preflight(ap.load_state())["ok"],
          ap.preflight(ap.load_state()))
    local.unlink()
    state_dir = e.cfg / "groundwork" / "autopilot"
    moved = e.tmp / "moved-state"
    state_dir.rename(moved)
    state_dir.symlink_to(Path(e.wt))
    ok, code = rejected(e.start, "profile_required")
    check("state: a symlinked state directory is refused", ok, code)
    state_dir.unlink()
    moved.rename(state_dir)
    fails("4 ANTHROPIC_API_KEY set", lambda: os.environ.update(ANTHROPIC_API_KEY="sk-test"),
          lambda: os.environ.pop("ANTHROPIC_API_KEY"), "ANTHROPIC_API_KEY")
    fails("4 CLAUDE_CODE_OAUTH_TOKEN set", lambda: os.environ.update(CLAUDE_CODE_OAUTH_TOKEN="t"),
          lambda: os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN"), "CLAUDE_CODE_OAUTH_TOKEN")
    fails("4 api key profile", lambda: setattr(ap, "auth_method", lambda p: ("api_key", None)),
          lambda: setattr(ap, "auth_method", lambda p: ("claude.ai", None)), "/login")
    fails("4 signed out", lambda: setattr(ap, "auth_method", lambda p: (None, "no signed-in account")),
          lambda: setattr(ap, "auth_method", lambda p: ("claude.ai", None)), "signed-in")
    fails("5 repo not disposable", lambda: e.write_config(["o/other"]), lambda: e.write_config(["o/demo"]),
          "disposable_repos")
    fails("5 malformed allowlist", lambda: e.write_config("o/demo"), lambda: e.write_config(["o/demo"]),
          "disposable_repos")
    (e.cfg / "plugins" / "x").mkdir(parents=True)
    pf = ap.preflight(ap.load_state())
    check("preflight 6: plugins are a warning only", pf["ok"] and any(p.startswith("warning:") and "plugins" in p
                                                                       for p in pf["problems"]), pf)
    e.write_config(["o/demo"], real_work=True, max_writers=2)
    pf = ap.preflight(ap.load_state())
    s = ap.status()
    check("preflight: real_work and max_writers=2 are ignored with a warning",
          pf["ok"] and s["real_work_enabled"] is False and s["max_writers"] == 1
          and sum(p.startswith("warning:") for p in pf["problems"]) == 3, pf)
    e.write_config(["o/demo"])
    e.start()
    e.write_settings(lambda d: d.update(disableAllHooks=True))
    d = ap.next_action()
    check("preflight: a failure after start stops next", d["action"] == "none" and "Preflight failed" in d["reason"]
          and not e.fake.verbs("start"), d)


def test_auth_method_real_parser():
    bin_dir = Path(tempfile.mkdtemp(prefix="gw-ap-bin-"))
    saved_path = os.environ["PATH"]
    try:
        for name, body, want in (("claude.ai", 'echo \'{"loggedIn": true, "authMethod": "claude.ai"}\'', ("claude.ai", None)),
                                 ("api key", 'echo \'{"authMethod": "api_key"}\'', ("api_key", None)),
                                 ("exit 1", 'exit 1', (None, "signed-in")), ("not json", 'echo hi', (None, "JSON"))):
            script = bin_dir / "claude"
            script.write_text("#!/bin/sh\n" + body + "\n")
            script.chmod(0o755)
            os.environ["PATH"] = f"{bin_dir}:{saved_path}"
            got = ap.auth_method(str(bin_dir))
            check(f"auth status parse: {name}", got[0] == want[0] and (want[1] is None) == (got[1] is None)
                  and (want[1] is None or want[1] in got[1]), got)
    finally:
        os.environ["PATH"] = saved_path
        shutil.rmtree(bin_dir, ignore_errors=True)


@with_env
def test_check_launch(e):
    env = {"CLAUDE_CONFIG_DIR": os.path.realpath(e.cfg), "GROUNDWORK_AUTOPILOT": "1", "GROUNDWORK_WORKFLOW": "GW-1"}
    good = {"cwd": "/w", "argv": ["claude", "--permission-mode", "auto"], "env": env, "task": "x"}
    ap.check_launch(good)
    check("launch: new-session shape accepted", True)
    ap.check_launch({**good, "argv": ["claude", "--resume", UUID, "--permission-mode", "auto"], "task": ""})
    check("launch: resume shape accepted", True)
    for name, bad in (("skip permissions", {**good, "argv": ["claude", "--dangerously-skip-permissions"]}),
                      ("extra arg", {**good, "argv": ["claude", "--permission-mode", "auto", "--settings", "x"]}),
                      ("default mode", {**good, "argv": ["claude", "--permission-mode", "default"]}),
                      ("resume not uuid", {**good, "argv": ["claude", "--resume", "x;rm", "--permission-mode", "auto"],
                                           "task": ""}),
                      ("resume with task", {**good, "argv": ["claude", "--resume", UUID, "--permission-mode", "auto"]}),
                      ("extra env", {**good, "env": {**env, "ANTHROPIC_API_KEY": "k"}}),
                      ("missing env", {**good, "env": {"CLAUDE_CONFIG_DIR": "/p"}}),
                      ("other profile", {**good, "env": {**env, "CLAUDE_CONFIG_DIR": "/p"}}),
                      ("workflow id not a key", {**good, "env": {**env, "GROUNDWORK_WORKFLOW": "x y"}}),
                      ("autopilot flag not 1", {**good, "env": {**env, "GROUNDWORK_AUTOPILOT": "yes"}}),
                      ("relative cwd", {**good, "cwd": "w"})):
        ok, code = rejected(lambda b=bad: ap.check_launch(b), "launch_invalid")
        check(f"launch: {name} refused", ok, code)


# ---------------------------------------------------------------------------------------------- enrollment


@with_env
def test_enrollment(e):
    s = e.enroll()
    check("enroll: adds the pull request", len(s["enrolled"]) == 1 and s["enrolled"][0]["repo"] == "o/demo", s)
    check("enroll: idempotent", len(e.enroll()["enrolled"]) == 1)
    base = {"interface": 1, "host": "github.com", "repo": "o/demo", "number": 1, "account": "me", "worktree": e.wt}

    def refuse(name, req, code, pr=None):
        if pr is not None:
            e.pr_data = pr
        ok, got = rejected(lambda: ap.enroll(req), code)
        e.pr_data = e.pr()
        check(f"enroll: {name} refused", ok, got)

    e.write_config(["o/other"])
    refuse("repo not in disposable_repos", base, "repo_not_allowed")
    e.write_config(["o/demo", "o/other"])
    refuse("unknown field", {**base, "x": 1}, "bad_request")
    refuse("missing field", {k: v for k, v in base.items() if k != "account"}, "bad_request")
    refuse("bad repo", {**base, "repo": "o/../x"}, "bad_request")
    refuse("string number", {**base, "number": "1"}, "bad_request")
    refuse("relative worktree", {**base, "worktree": "demo"}, "bad_request")
    refuse("other account", {**base, "account": "someone"}, "wrong_account")
    refuse("closed pull request", base, "pr_closed", e.pr(state="closed"))
    refuse("someone else's pull request", base, "not_author", e.pr(user={"login": "bob"}))
    refuse("fork", base, "fork_unsupported", e.pr(head={"ref": "feat", "repo": {"full_name": "bob/demo"}}))
    refuse("other branch", base, "branch_mismatch", e.pr(head={"ref": "main", "repo": {"full_name": "o/demo"}}))
    refuse("worktree of another repository", {**base, "worktree": e.wt2}, "worktree_mismatch")
    sub = Path(e.wt) / "sub"
    sub.mkdir()
    refuse("not the worktree top level", {**base, "worktree": str(sub)}, "worktree_mismatch")
    e.write_config(["o/demo", "x/demo"])
    refuse("owner not configured", {**base, "repo": "x/demo"}, "owner_not_allowed")
    s = ap.unenroll({"interface": 1, "host": "github.com", "repo": "o/demo", "number": 1})
    check("unenroll: removes it", s["enrolled"] == [])
    ok, code = rejected(lambda: ap.unenroll({"interface": 1, "host": "github.com", "repo": "o/demo", "number": 1}),
                        "not_enrolled")
    check("unenroll: unknown pull request refused", ok, code)


# ---------------------------------------------------------------------------------------------- dispatch


@with_env
def test_dispatch_new_launch(e):
    e.enroll()
    check("next: stopped does not discover", ap.next_action()["action"] == "none" and not e.fake.calls)
    e.start()
    d = ap.next_action()
    starts = e.fake.verbs("start")
    check("next: starts the workflow through the workflow CLI with all-eligible and origin autopilot",
          len(starts) == 1 and starts[0][1]["selection"] == "all-eligible" and starts[0][1]["origin"] == "autopilot"
          and starts[0][1]["worktree"] == e.wt and starts[0][0][:2] == ["start", "pr-feedback"], starts)
    check("next: launch decision for a new session",
          d["action"] == "launch" and d["workflow"] == "GW-1" and d["launch"]["argv"] == ["claude", "--permission-mode",
                                                                                          "auto"]
          and d["launch"]["task"] == "BRIEF GW-1" and d["launch"]["cwd"] == e.wt, d)
    check("next: env has exactly the three keys, the isolated profile and no credentials",
          d["launch"]["env"] == {"CLAUDE_CONFIG_DIR": os.path.realpath(e.cfg), "GROUNDWORK_AUTOPILOT": "1",
                                 "GROUNDWORK_WORKFLOW": "GW-1"}, d["launch"]["env"])
    check("next: pending offer holds the writer slot (no duplicate launch)",
          ap.next_action()["action"] == "none" and len(e.fake.verbs("start")) == 1)
    ok, code = rejected(lambda: e.launched("GW-9"), "no_offer")
    check("launched: a workflow never offered is refused", ok, code)
    ok, code = rejected(lambda: e.launched("GW-1", tab="bad tab"), "bad_request")
    check("launched: malformed tab refused", ok, code)
    ok, code = rejected(lambda: e.launched("GW-1", sid="not-a-uuid"), "bad_request")
    check("launched: malformed session id refused", ok, code)
    s = e.launched("GW-1", sid=UUID)
    check("launched: records the lease", s["active"][0]["lease"]["live"] and s["metrics"]["launches"] == 1, s)
    ok, code = rejected(lambda: e.launched("GW-1", tab="tab-2"), "no_offer")
    check("launched: a second launch of the same offer is refused", ok, code)
    check("next: live lease holds the writer slot", ap.next_action()["action"] == "none")
    e.enroll(repo="o/other", wt=e.wt2, number=2)
    check("next: one writer: a second pull request waits", ap.next_action()["action"] == "none"
          and len(e.fake.verbs("start")) == 1)
    e.released("GW-1")
    check("released: idempotent", e.released("GW-1")["active"][0]["lease"]["live"] is False)
    ok, code = rejected(lambda: e.released("GW-1", tab="tab-x"), "not_found")
    check("released: unknown tab refused", ok, code)
    events = [json.loads(ln)["event"] for ln in (e.cfg / "groundwork" / "autopilot" / "events.jsonl").read_text()
              .splitlines()]
    check("events: offer, launched and released are logged",
          all(k in events for k in ("offer", "launched", "released", "discovery")), events)


@with_env
def test_dispatch_resume_limits(e):
    e.enroll()
    e.start()
    d = ap.next_action()
    e.launched(d["workflow"], sid=UUID)
    e.fake.wfs["GW-1"]["state"] = "investigating"
    e.transcript(UUID, age_s=60)
    e.released("GW-1")
    e.t += 11 * 60
    e.transcript(UUID, age_s=5 * 60)
    check("lease: a released tab with a transcript changed within 20 minutes is still live",
          ap.next_action()["action"] == "none" and ap.status()["active"][0]["lease"]["live"] is True)
    e.transcript(UUID, age_s=25 * 60)
    d = ap.next_action()
    check("next: an interrupted session is resumed with --resume and no task",
          d["action"] == "launch" and d["launch"]["argv"] == ["claude", "--resume", UUID, "--permission-mode", "auto"]
          and d["launch"]["task"] == "" and d["launch"]["cwd"] == e.wt, d)
    check("next: resume offer holds the slot", ap.next_action()["action"] == "none")
    e.t += 5 * 60
    check("next: at most one resume per 10 minutes", ap.next_action()["action"] == "none")
    e.t += 11 * 60
    check("next: an unconfirmed resume offer never lapses into a second launch", ap.next_action()["action"] == "none"
          and "Launch not confirmed" in ap.status()["active"][0]["blocker"], ap.status()["active"][0]["blocker"])
    resumes = 1
    for n in range(2):
        e.launched("GW-1", tab=f"tab-r{n}")
        e.released("GW-1", tab=f"tab-r{n}")
        e.transcript(UUID, age_s=25 * 60)
        e.t += 11 * 60
        e.transcript(UUID, age_s=25 * 60)
        d = ap.next_action()
        resumes += d["action"] == "launch"
    check("next: three resume launches, each confirmed and closed", resumes == 3, resumes)
    e.launched("GW-1", tab="tab-r9")
    e.released("GW-1", tab="tab-r9")
    e.transcript(UUID, age_s=25 * 60)
    e.t += 11 * 60
    d = ap.next_action()
    s = ap.status()
    check("next: after three resumes the workflow is blocked for the owner",
          d == {"action": "none", "reason": "Waiting for the owner."} and "Needs owner" in s["active"][0]["blocker"], s)
    check("next: every resume launch re-verified through workflow resume", len(e.fake.verbs("resume")) == 3,
          e.fake.verbs("resume"))
    e.t += 60 * 60
    check("next: a blocked workflow is never relaunched", ap.next_action()["action"] == "none"
          and len(e.fake.verbs("resume")) == 3)


@with_env
def test_dispatch_resume_without_session(e):
    e.enroll()
    e.start()
    ap.next_action()
    e.t += 11 * 60
    d = ap.next_action()
    a = ap.status()["active"][0]
    check("next: an unconfirmed launch is a visible blocker that keeps holding the slot",
          d["action"] == "none" and "Launch not confirmed" in a["blocker"] and not e.fake.verbs("resume"), (d, a))
    e.t += 3 * 60 * 60
    check("next: it never expires by time", ap.next_action()["action"] == "none")
    e.enroll(repo="o/other", wt=e.wt2, number=2)
    check("next: the held slot blocks other pull requests too", ap.next_action()["action"] == "none"
          and len(e.fake.verbs("start")) == 1)
    ap.unenroll({"interface": 1, "host": "github.com", "repo": "o/other", "number": 2})
    s = e.released("GW-1", tab="tab-lost")
    check("released: a tab closed before launched was sent frees the slot", s["active"][0]["blocker"] is None, s)
    d = ap.next_action()
    check("next: then the workflow is resumed with its resume brief (before any new pull request)",
          d["action"] == "launch" and d["launch"]["argv"] == ["claude", "--permission-mode", "auto"]
          and d["launch"]["task"] == "RESUME GW-1" and e.fake.verbs("resume")[0][0][:4] == ["resume", "GW-1",
                                                                                           "--worktree", e.wt], d)
    e.launched("GW-1", tab="tab-2")
    e.released("GW-1", tab="tab-2")
    e.fake.resume_code = "head_moved"
    e.t += 11 * 60
    d = ap.next_action()
    check("next: a refused resume blocks the workflow instead of retrying",
          d["action"] == "none" and "resume was refused" in ap.status()["active"][0]["blocker"], d)
    e.fake.resume_code = "ok"
    s = e.enroll()
    check("enroll: re-enrolling keeps the workflow and clears its block",
          s["enrolled"][0]["workflow"] == "GW-1" and s["active"][0]["blocker"] is None, s)
    e.t += 11 * 60
    check("next: after re-enrolling the workflow is resumed", ap.next_action()["action"] == "launch")
    e.t += 11 * 60
    e.enroll()
    check("enroll: re-enrolling also clears an unconfirmed launch", ap.status()["active"][0]["blocker"] is None)


@with_env
def test_dispatch_owner_wait_and_terminal(e):
    e.enroll()
    e.start()
    ap.next_action()
    e.launched("GW-1")
    e.released("GW-1")
    e.fake.wfs["GW-1"]["state"] = "awaiting_plan_approval"
    e.t += 30 * 60
    check("next: a workflow awaiting plan approval is not relaunched",
          ap.next_action() == {"action": "none", "reason": "Waiting for the owner."})
    e.fake.wfs["GW-1"]["state"] = "needs_decision"
    check("next: a workflow that needs a decision is not relaunched", ap.next_action()["action"] == "none"
          and not e.fake.verbs("resume"))
    e.fake.wfs["GW-1"]["state"] = "cancelled"
    e.t += 30 * 60
    check("next: a rejected (cancelled) workflow is never relaunched and no new one is started",
          ap.next_action()["action"] == "none" and len(e.fake.verbs("start")) == 1)
    e.t += 30 * 60
    check("next: it stays halted", ap.next_action()["action"] == "none" and len(e.fake.verbs("start")) == 1)
    check("status: cancelled workflow is a result", ap.status()["results"][0]["state"] == "cancelled")


@with_env
def test_dispatch_discovery(e):
    e.enroll()
    e.start()
    e.fake.start_code = "nothing_to_address"
    d = ap.next_action()
    s = ap.status()
    check("next: no eligible feedback is skipped", d == {"action": "none", "reason": "Nothing eligible."}
          and s["enrolled"][0]["eligible"] == 0 and s["enrolled"][0]["checked"], (d, s["enrolled"]))
    e.t += 60
    ap.next_action()
    check("next: discovery is throttled", len(e.fake.verbs("start")) == 1)
    e.t += 6 * 60
    e.fake.start_code = "already_running"
    ap.next_action()
    check("next: a refused start is recorded, not retried at once",
          len(e.fake.verbs("start")) == 2 and "already_running" in ap.load_state()["enrolled"][0]["error"])
    e.t += 6 * 60
    e.fake.start_code = "ok"
    d = ap.next_action()
    check("next: later feedback starts a workflow", d["action"] == "launch" and d["workflow"] == "GW-1", d)
    e.launched("GW-1")
    e.fake.wfs["GW-1"]["state"] = "completed"
    e.t += 6 * 60
    d = ap.next_action()
    check("next: after completion, new feedback gets a new workflow (the old one is not relaunched)",
          d["action"] == "launch" and d["workflow"] == "GW-2" and not e.fake.verbs("resume"), d)


# ---------------------------------------------------------------------------------------------- hook


def run_hook(payload, env):
    return subprocess.run([sys.executable, str(AP_PY), "hook"], input=payload if isinstance(payload, str)
                          else json.dumps(payload), capture_output=True, text=True, env=env, timeout=30)


@with_env
def test_hook_permission(e):
    e.enroll()
    e.start()
    d = ap.next_action()
    REF = ap.make_ref("GW-1", e.wt)
    leases = e.cfg / "groundwork" / "autopilot" / "leases.json"
    base = {k: v for k, v in os.environ.items() if not k.startswith("GROUNDWORK_")}
    env = {**base, "CLAUDE_CONFIG_DIR": str(e.cfg), "GROUNDWORK_AUTOPILOT": "1", "GROUNDWORK_WORKFLOW": "GW-1"}
    tp = e.transcript(UUID, 0)
    note = {"session_id": UUID, "transcript_path": str(tp), "cwd": e.wt, "hook_event_name": "Notification",
            "notification_type": "permission_prompt", "message": "Claude needs your permission to use Bash\x1b[31m"}
    r = run_hook(note, {**base, "CLAUDE_CONFIG_DIR": str(e.cfg)})
    check("hook: outside an Autopilot session it does nothing", r.returncode == 0 and r.stdout == ""
          and not leases.exists(), r.stderr)
    r = run_hook(note, {**env, "CLAUDE_CONFIG_DIR": ""})
    check("hook: without CLAUDE_CONFIG_DIR it writes nothing", r.returncode == 0 and not leases.exists())
    r = run_hook(note, {**env, "CLAUDE_CONFIG_DIR": os.path.expanduser("~/.Claude")})
    check("hook: a case variant of ~/.claude writes nothing", r.returncode == 0 and not leases.exists())
    r = run_hook(note, {**env, "GROUNDWORK_WORKFLOW": "../x"})
    check("hook: a malformed workflow id writes nothing", r.returncode == 0 and not leases.exists())
    r = run_hook(note, env)
    doc = json.loads(leases.read_text())
    check("hook: permission prompt recorded silently", r.returncode == 0 and r.stdout == "" and r.stderr == ""
          and doc["permission"][REF]["session_id"] == UUID and "\x1b" not in doc["permission"][REF]["message"],
          (r.stdout, r.stderr, doc))
    check("hook: session and transcript recorded", doc["sessions"][REF]["session_id"] == UUID
          and doc["sessions"][REF]["transcript"] == str(tp.resolve()), doc["sessions"])
    e.launched(d["workflow"])
    a = ap.status()["active"][0]
    check("status: pending permission shown for the Autopilot session",
          a["pending"]["kind"] == "permission" and a["lease"]["session_id"] == UUID, a)
    r = run_hook({**note, "hook_event_name": "PostToolUse", "tool_name": "Bash"}, env)
    check("hook: the next tool result clears it", r.returncode == 0 and REF not in
          json.loads(leases.read_text())["permission"] and ap.status()["active"][0]["pending"]["kind"] == "none")
    run_hook(note, env)
    run_hook({**note, "hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "error": "x"}, env)
    check("hook: a failed tool result clears it too", REF not in json.loads(leases.read_text())["permission"])
    run_hook(note, env)
    e.released(d["workflow"])
    check("released: clears a pending permission", REF not in json.loads(leases.read_text())["permission"])
    other = "11111111-2222-4333-8444-555555555555"
    r = run_hook({**note, "transcript_path": "/etc/passwd"}, env)
    check("hook: a transcript path outside the profile is not recorded",
          json.loads(leases.read_text())["sessions"][REF]["transcript"] == str(tp.resolve()))
    for bad in ("not json", "[]", json.dumps({**note, "session_id": {"a": 1}})):
        r = run_hook(bad, env)
        check(f"hook: malformed input {bad[:12]!r} exits 0 silently", r.returncode == 0 and r.stdout == "")
    e.fake.wfs[d["workflow"]]["state"] = "investigating"
    e.t = __import__("time").time() + 11 * 60
    check("next: a session the hook saw working recently holds the writer slot", ap.next_action()["action"] == "none"
          and not e.fake.verbs("resume"))
    doc = json.loads(leases.read_text())
    doc["leases"].append({"workflow": "GW-1", "ref": ap.make_ref("GW-1", e.wt), "tab": "tab-9", "session_id": UUID, "launched": 1, "released": None,
                          "kind": "resume"})
    leases.write_text(json.dumps(doc))
    run_hook({**note, "session_id": other, "hook_event_name": "PostToolUse"}, env)
    check("hook: a session id other than the live lease's is not recorded",
          json.loads(leases.read_text())["sessions"][REF]["session_id"] == UUID)
    events = [json.loads(ln)["event"] for ln in (e.cfg / "groundwork" / "autopilot" / "events.jsonl").read_text()
              .splitlines()]
    check("events: permission pending and cleared are logged",
          "permission_pending" in events and "permission_cleared" in events)


# ---------------------------------------------------------------------------------------------- CLI and install


@with_env
def test_cli(e):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(e.cfg)}
    r = subprocess.run([sys.executable, str(AP_PY), "status", "--json"], capture_output=True, text=True, env=env,
                       timeout=60)
    out = json.loads(r.stdout) if r.stdout.startswith("{") else {}
    check("cli: status exits 0 with the projection", r.returncode == 0 and out.get("ok") is True
          and out.get("interface") == 1 and PROJECTION_KEYS - {"interface"} <= set(out), r.stdout + r.stderr)
    r = subprocess.run([sys.executable, str(AP_PY), "pause", "--request", "-", "--json"], input="{nope",
                       capture_output=True, text=True, env=env, timeout=60)
    out = json.loads(r.stdout)
    check("cli: a bad request exits 2 with a typed rejection", r.returncode == 2 and out["ok"] is False
          and out["code"] == "bad_request", r.stdout)
    r = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "groundwork_cli.py"), "--help"],
                       capture_output=True, text=True, timeout=60)
    check("cli: groundwork --help lists autopilot", r.returncode == 0 and "autopilot" in r.stdout, r.stdout[-400:])


@with_env
def test_owner_tripwire(e):
    state = e.cfg / "groundwork" / "autopilot" / "state.json"
    for var in ap.SESSION_ENV:
        os.environ[var] = "1"
        for name, fn in (("start", e.start), ("enroll", e.enroll),
                         ("unenroll", lambda: ap.unenroll({"interface": 1, "host": "github.com", "repo": "o/demo",
                                                           "number": 1}))):
            ok, code = rejected(fn, "owner_only")
            check(f"tripwire: {name} refused with {var} set", ok and not state.exists(), code)
        os.environ.pop(var)
    e.enroll()
    os.environ["CLAUDECODE"] = "1"
    check("tripwire: pause still works inside a session", ap.set_state({"interface": 1, "action": "pause"},
                                                                          "pause")["state"] == "paused")
    os.environ.pop("CLAUDECODE")


@with_env
def test_same_id_in_two_ledgers(e):
    e.fake.per_ledger = {e.wt: 0, e.wt2: 0}
    e.enroll()
    e.enroll(repo="o/other", wt=e.wt2, number=2)
    e.start()
    d = ap.next_action()
    check("ledgers: first workflow is GW-1 in the first worktree", d.get("workflow") == "GW-1"
          and d["launch"]["cwd"] == e.wt, d)
    e.launched("GW-1", tab="tab-a", sid=UUID)
    e.fake.wfs[f"GW-1@{os.path.realpath(e.wt)}"]["state"] = "completed"
    d = ap.next_action()
    check("ledgers: the second repository's GW-1 is a new workflow, not the finished one",
          d.get("workflow") == "GW-1" and d["launch"]["cwd"] == e.wt2 and d["launch"]["task"] == "BRIEF GW-1", d)
    s = e.launched("GW-1", tab="tab-b")
    active = [a for a in s["active"] if a["workflow"] == "GW-1"]
    check("ledgers: each GW-1 keeps its own state and lease",
          len(active) == 1 and active[0]["pr"] == "o/other#2" and active[0]["lease"]["tab"] == "tab-b"
          and len(s["results"]) == 1 and s["results"][0]["pr"] == "o/demo#1", s)
    os.environ.update({"GROUNDWORK_AUTOPILOT": "1", "GROUNDWORK_WORKFLOW": "GW-1"})
    note = {"session_id": UUID, "cwd": e.wt, "hook_event_name": "Notification",
            "notification_type": "permission_prompt", "message": "m"}
    ap.hook(json.dumps(note))
    perm = ap.load_leases()["permission"]
    check("ledgers: a hook in the first worktree marks only that workflow",
          list(perm) == [ap.make_ref("GW-1", e.wt)], perm)
    ap.hook(json.dumps({**note, "cwd": str(e.tmp)}))
    check("ledgers: a hook outside every worktree records nothing", list(ap.load_leases()["permission"]) ==
          [ap.make_ref("GW-1", e.wt)])


@with_env
def test_nested_worktrees(e):
    inner = Path(e.wt) / ".claude" / "worktrees" / "x"
    inner.parent.mkdir(parents=True)
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "-C", e.wt, "worktree", "add", "-q", "-b", "feat2", str(inner)], check=True, env=env,
                   capture_output=True)
    inner = str(inner)
    e.fake.per_ledger = {e.wt: 0, inner: 0}
    e.enroll()
    e.pr_data = e.pr(head={"ref": "feat2", "sha": "b" * 40, "repo": {"full_name": "o/demo"}})
    ap.enroll({"interface": 1, "host": "github.com", "repo": "o/demo", "number": 2, "account": "me",
               "worktree": inner})
    e.pr_data = e.pr()
    e.start()
    e.launched(ap.next_action()["workflow"], tab="tab-a")
    e.fake.wfs[f"GW-1@{os.path.realpath(e.wt)}"]["state"] = "completed"
    d = ap.next_action()
    check("nested: the inner worktree gets its own GW-1", d.get("workflow") == "GW-1" and d["launch"]["cwd"] == inner,
          d)
    e.launched("GW-1", tab="tab-b")
    os.environ.update({"GROUNDWORK_AUTOPILOT": "1", "GROUNDWORK_WORKFLOW": "GW-1"})
    ap.hook(json.dumps({"session_id": UUID, "cwd": os.path.join(inner, "src"), "hook_event_name": "Notification",
                        "notification_type": "permission_prompt", "message": "m"}))
    leases = ap.load_leases()
    check("nested: a session in the inner worktree marks the inner workflow, not the outer one",
          list(leases["permission"]) == [ap.make_ref("GW-1", inner)]
          and list(leases["sessions"]) == [ap.make_ref("GW-1", inner)], leases)


@with_env
def test_recovery_reverifies(e):
    e.enroll()
    e.start()
    ap.next_action()
    e.launched("GW-1", sid=UUID)
    e.released("GW-1")
    e.fake.wfs["GW-1"]["state"] = "investigating"
    e.transcript(UUID, age_s=25 * 60)
    e.t += 11 * 60
    e.fake.resume_code = "head_moved"
    d = ap.next_action()
    s = ap.status()
    calls = e.fake.verbs("resume")
    check("recovery: a known session still goes through workflow resume first",
          len(calls) == 1 and calls[0][0] == ["resume", "GW-1", "--worktree", e.wt, "--json"], calls)
    check("recovery: a refused resume blocks for the owner and offers nothing",
          d["action"] == "none" and "resume was refused" in s["active"][0]["blocker"], s["active"][0])
    e.fake.resume_code = "ok"
    e.enroll()
    e.fake.wfs["GW-1"]["session"]["cwd"] = e.wt2
    d = ap.next_action()
    check("recovery: a resume that names another worktree blocks",
          d["action"] == "none" and "not the enrolled one" in ap.status()["active"][0]["blocker"],
          (d, ap.status()["active"]))


def test_hook_registration():
    import merge_settings as ms
    wanted = [(ev, m) for ev, m, cmd, _msg, _t, _of in ms.desired_hooks() if "groundwork_autopilot.py hook" in cmd]
    check("install: autopilot hook registered on Notification permission_prompt and both tool-result events",
          sorted(wanted) == [("Notification", "permission_prompt"), ("PostToolUse", ""), ("PostToolUseFailure", "")],
          wanted)
    check("install: merge recognises the autopilot script as Groundwork's",
          ms.groundwork_script("/usr/bin/python3 /x/hooks/groundwork_autopilot.py hook") == "groundwork_autopilot.py")
    data: dict = {}
    ms.merge(data)
    once = json.dumps(data, sort_keys=True)
    ms.merge(data)
    check("install: merge is idempotent with the autopilot entries", json.dumps(data, sort_keys=True) == once)


def main() -> int:
    tests = [test_projection_shape, test_steps, test_state_machine, test_no_profile_writes_nothing,
             test_unreadable_state_fails_closed, test_preflight_checks, test_auth_method_real_parser,
             test_check_launch, test_enrollment, test_dispatch_new_launch, test_dispatch_resume_limits,
             test_dispatch_resume_without_session, test_dispatch_owner_wait_and_terminal, test_dispatch_discovery,
             test_hook_permission, test_owner_tripwire, test_same_id_in_two_ledgers, test_nested_worktrees,
             test_recovery_reverifies,
             test_cli, test_hook_registration]
    for t in tests:
        print(t.__name__)
        try:
            t()
        except Exception as exc:  # a crash is a failure, not an abort of the suite
            import traceback
            traceback.print_exc()
            check(f"{t.__name__} raised {type(exc).__name__}: {exc}", False)
    print(f"\n{PASS} passed, {FAIL} failed")
    for f in _FAILURES:
        print(f"  FAILED: {f}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
