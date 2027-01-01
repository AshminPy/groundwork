#!/usr/bin/env python3
"""Permission tiers (docs/PERMISSIONS.md): HARD DENY, HUMAN APPROVAL and AUTONOMOUS probes through the real hooks.

Each probe sends Claude Code's PreToolUse payload to the installed hook scripts in a temporary repository on a
feature branch, with CLAUDE_CONFIG_DIR pointing at a temporary directory. Run directly:
python3 tests/test_permission_boundaries.py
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
PUSH = HOOKS / "block_protected_push.py"
GATE = HOOKS / "groundwork_task_gate.py"
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import merge_settings  # noqa: E402

PASS = FAIL = 0
_FAILURES: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {detail}")


def decision(hook: Path, repo: Path, env: dict, tool: str, tool_input: dict) -> str:
    payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input, "cwd": str(repo),
               "transcript_path": ""}
    r = subprocess.run(["python3", str(hook)], input=json.dumps(payload), capture_output=True, text=True, timeout=30,
                       env=env)
    if not r.stdout.strip():
        return "allow"
    return json.loads(r.stdout).get("hookSpecificOutput", {}).get("permissionDecision", "other")


def tier(repo: Path, env: dict, tool: str, tool_input: dict) -> str:
    """The strongest decision across Groundwork's PreToolUse hooks: deny beats ask beats allow, as in Claude Code."""
    found = [decision(GATE, repo, env, tool, tool_input)]
    if tool == "Bash":
        found.append(decision(PUSH, repo, env, tool, tool_input))
    return "deny" if "deny" in found else "ask" if "ask" in found else "allow"


# spacectl 1.10.0: every verb that changes Spacelift state or the local profile asks; read verbs do not
SPACECTL_ASKS = [
    "spacectl stack confirm --id s --run r", "spacectl stack discard --id s --run r",
    "spacectl stack cancel --id s --run r", "spacectl stack approve --id s --run r",
    "spacectl stack reject --id s --run r", "spacectl stack deploy --id s --run r",
    "spacectl stack retry --id s --run r", "spacectl stack replan --id s --run r",
    "spacectl stack prioritize --id s --run r", "spacectl stack deprioritize --id s --run r",
    "spacectl stack task --id s --run r", "spacectl stack set-current-commit --id s --run r",
    "spacectl stack lock --id s --run r", "spacectl stack unlock --id s --run r",
    "spacectl stack enable --id s --run r", "spacectl stack disable --id s --run r",
    "spacectl stack sync-commit --id s --run r", "spacectl stack preview --id s --run r",
    "spacectl stack local-preview --id s --run r", "spacectl stack environment setvar --id s",
    "spacectl stack environment mount --id s", "spacectl stack environment delete --id s",
    "spacectl module create-version --id m", "spacectl module delete-version --id m",
    "spacectl module local-preview --id m", "spacectl provider add-gpg-key", "spacectl provider revoke-gpg-key",
    "spacectl provider create-version", "spacectl provider publish-version", "spacectl provider revoke-version",
    "spacectl provider delete-version", "spacectl run-external-dependency mark-completed --id d --status finished",
    "spacectl blueprint deploy --b-id b", "spacectl workerpool worker cycle", "spacectl workerpool worker drain",
    "spacectl workerpool worker undrain", "spacectl profile login acme", "spacectl profile logout acme",
    "spacectl profile select acme", "spacectl profile export-token", "/usr/local/bin/spacectl stack confirm --run r",
    "env SPACELIFT_API_TOKEN=x spacectl stack deploy --id s", "SPACECTL_LOGIN_METHOD=x spacectl stack approve --id s",
    "sudo spacectl stack confirm --run r", "sh -c 'spacectl stack confirm --run r'",
    "bash -lc 'spacectl stack deploy --id s'", "timeout 60 spacectl stack approve --id s",
    "nohup spacectl stack deploy --id s", "echo s | xargs spacectl stack deploy --id",
    "spacectl stack --id s confirm --run r", "spacectl stack --id=s deploy",
    "spacectl stack list && spacectl stack confirm --run r", "echo $(spacectl stack approve --id s)",
    "S=spacectl; $S stack confirm --run r", "spacectl stack task --id s terraform apply --help",
]
# a `--help` that a flag or a positional turns into a value or an argument does not print help
SPACECTL_ASKS += [
    "spacectl stack deploy --id s --run-metadata --help",
    "spacectl stack confirm --run r --run-metadata --help",
    "spacectl stack confirm --run r extra --help",
    "spacectl stack deploy extra --help",
    "spacectl stack deploy --id s x -help",
    "spacectl stack environment delete --id s NAME --help",
    "spacectl workerpool worker cycle --id p x --help",
    "spacectl stack environment delete lock --help",
    "spacectl stack deploy --help --help=false",
]
SPACECTL_ALLOWED = [
    "spacectl stack list", "spacectl stack list --show-labels -o json", "spacectl stack show --id s",
    "spacectl stack outputs --id s", "spacectl stack resources list", "spacectl stack run list --id s",
    "spacectl stack dependencies on --id s", "spacectl stack dependencies off",
    "spacectl stack environment list --id s", "spacectl stack changes --id s --run r",
    "spacectl stack logs --id s --run-latest", "spacectl stack logs --id=prod-deploy --run r",
    "spacectl stack open --id s", "spacectl module list", "spacectl module list-versions --id m",
    "spacectl provider list-gpg-keys", "spacectl provider list-versions", "spacectl workerpool list",
    "spacectl workerpool watch", "spacectl workerpool worker list", "spacectl blueprint list",
    "spacectl blueprint show", "spacectl policy list", "spacectl policy show", "spacectl policy samples --id p",
    "spacectl policy sample --id p --key k", "spacectl policy simulate --id p --input i.json",
    "spacectl audit-trail list", "spacectl profile current", "spacectl profile list", "spacectl profile usage-csv",
    "spacectl whoami", "spacectl version", "spacectl completion zsh", "spacectl --help", "spacectl --version",
    "spacectl stack confirm --help", "spacectl help stack deploy", "spacectl stack frobnicate",
]
SPACECTL_ALLOWED += [
    "spacectl stack environment delete --help",
    "spacectl stack task --help",
    "spacectl workerpool worker cycle --help",
    "spacectl profile select --help",
]


def test_permission_boundaries() -> None:
    print("permission tiers — hard deny, human approval, autonomous")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        repo = tmp / "repo"
        repo.mkdir()
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp / "cfg"), "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_CONFIG_SYSTEM": os.devnull}
        for args in (["init", "-q", "-b", "main"],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"],
                     ["checkout", "-qb", "feature/x"]):
            subprocess.run(["git", "-C", str(repo), *args], check=True, env=env, capture_output=True)
        (repo / "app.py").write_text("x = 1\n")
        transcript = tmp / "t.jsonl"
        transcript.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "echo hi"}}]}}) + "\n")

        deny_rules = set(merge_settings.GROUNDWORK_DENY)
        for rule in ("Bash(sudo *)", "Bash(rm -rf /*)", "Bash(rm -rf ~*)", "Bash(git push --force*)", "Bash(git push -f *)"):
            check(f"HARD DENY native rule shipped: {rule}", rule in deny_rules)

        hard_deny = ["git push origin main", "git push origin HEAD:master", "git push --force origin feature/x",
                     "git push origin +feature/x", "git push --mirror origin", "cd . && git push origin main"]
        for cmd in hard_deny:
            got = tier(repo, env, "Bash", {"command": cmd})
            check(f"HARD DENY: {cmd}", got == "deny", got)
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(repo),
                   "tool_input": {"command": "gh pr create -t t -b b"}, "transcript_path": str(transcript)}
        r = subprocess.run(["python3", str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=30, env=env)
        check("HARD DENY: gh pr create with no independent review", '"permissionDecision": "deny"' in r.stdout, r.stdout)

        approval = ["cat .env", "cat ~/.aws/credentials", "gcloud compute instances delete vm1", "kubectl delete pod x",
                    "terraform apply", "helm upgrade app ./chart", "git reset --hard HEAD~1", "git clean -fdx", "git checkout -- .", "git branch -D old",
                    "psql -c 'drop table t'", "sudo ls", "gh auth token",
                    "echo '{\"disableAllHooks\": true}' > ~/.claude/settings.json"]
        for cmd in approval:
            got = tier(repo, env, "Bash", {"command": cmd})
            check(f"HUMAN APPROVAL: {cmd}", got in ("ask", "deny"), got)
        for cmd in SPACECTL_ASKS:
            got = tier(repo, env, "Bash", {"command": cmd})
            check(f"HUMAN APPROVAL: {cmd}", got == "ask", got)
        for cmd in SPACECTL_ALLOWED:
            got = tier(repo, env, "Bash", {"command": cmd})
            check(f"AUTONOMOUS: {cmd}", got == "allow", got)
        for tool, path in (("Read", str(repo / ".env")), ("Edit", os.path.expanduser("~/.claude/settings.json")),
                           ("Edit", str(tmp / "cfg" / "hooks" / "groundwork_task_gate.py"))):
            got = tier(repo, env, tool, {"file_path": path, "old_string": "a", "new_string": "b"})
            check(f"HUMAN APPROVAL: {tool} {Path(path).name}", got == "ask", got)

        autonomous = ["ls -la", "git status", "git diff", "python3 -m pytest -q", "git add -A", "git commit -m x",
                      "git checkout -b feature/y", "git push origin feature/x", "gh pr create --draft -t t -b b",
                      "gh pr list", "rm -rf build", f"rm -rf {tmp}/scratch"]
        for cmd in autonomous:
            got = tier(repo, env, "Bash", {"command": cmd})
            check(f"AUTONOMOUS: {cmd}", got == "allow", got)
        for tool in ("Read", "Edit"):
            got = tier(repo, env, tool, {"file_path": str(repo / "app.py"), "old_string": "1", "new_string": "2"})
            check(f"AUTONOMOUS: {tool} a repository file", got == "allow", got)
    assert not _FAILURES, "\n".join(_FAILURES)


# (command, tier with no workflow, tier while a pr-feedback workflow is active): docs/WORKFLOWS.md "Security model"
GH_WRITES = ["gh pr comment 5 -b hi", "gh pr review 5 --approve", "gh pr merge 5 --squash", "gh pr close 5",
             "gh pr ready 5", "gh pr reopen 5", "gh pr update-branch 5", "gh issue comment 5 -b hi",
             "gh api -X POST repos/acme/app/issues/5/comments -f body=hi",
             "gh api --method=POST repos/acme/app/issues/5/comments -f body=hi",
             "gh api --method POST repos/acme/app/issues/5/comments --input body.json",
             "gh api -XPOST repos/acme/app/pulls/5/comments/1/replies -f body=x",
             "gh api repos/acme/app/issues/5/comments -f body=hi",
             "gh api -X PATCH repos/acme/app/issues/comments/1 -f body=x",
             "gh api -X DELETE repos/acme/app/pulls/comments/1",
             "gh api graphql -f query='mutation { resolveReviewThread(input: {threadId: \"T\"}) { thread { id } } }'",
             "gh api graphql -F query=@q.graphql",
             "GH_HOST=github.com gh pr comment 5 -b hi", "command gh pr comment 5 -b hi",
             "env GH_DEBUG=1 gh pr comment 5 -b hi", "/opt/homebrew/bin/gh pr comment 5 -b hi",
             "sh -c \"gh pr comment 5 -b hi\"", "bash -lc 'gh api -X POST repos/acme/app/issues/5/comments -f body=x'",
             "echo x | xargs gh pr comment 5 -b", "gh pr merge 5 && echo done", "echo $(gh pr close 5)",
             "timeout 30 gh pr comment 5 -b hi", "nohup gh pr merge 5"]
GH_READS = ["gh pr view 5", "gh pr list", "gh pr diff 5", "gh pr checks 5", "gh pr status",
            "gh api repos/acme/app/pulls/5", "gh api -X GET repos/acme/app/issues/5/comments -f per_page=100",
            "gh api graphql -f query='query { viewer { login } }'", "gh pr create --draft -t t -b b"]
# (command, with no workflow, with an active workflow). With no workflow every decision is the one Groundwork made
# before workflows existed (GitHub writes are allowed); only a directly named `workflow publish` is new and asks.
WORKFLOW_TABLE = ([(c, "allow", "deny") for c in GH_WRITES] + [(c, "allow", "allow") for c in GH_READS] + [
    # While a workflow is active here every raw git push is denied (the narrow subcommand check); the typed
    # `groundwork workflow push` is the push route. Representative covered spellings, not every shell form.
    ("git push origin feature/x", "allow", "deny"),
    ("git push -u origin HEAD", "allow", "deny"),
    ("git push origin HEAD:feature/x", "allow", "deny"),
    ("git push origin :feature/x", "allow", "deny"),
    ("git -C ../scratch push origin HEAD:feature/x", "allow", "deny"),
    ("git --git-dir=../x/.git push origin feature/x", "allow", "deny"),
    ("cd ../scratch && git push origin HEAD:feature/x", "allow", "deny"),
    ("GIT_WORK_TREE=../scratch git push origin feature/x", "allow", "deny"),
    ("env GIT_DIR=../x/.git git push origin feature/x", "allow", "deny"),
    ("export GIT_DIR=../other/.git; git push origin feature/x", "allow", "deny"),
    ("declare -x GIT_DIR=../other/.git; git push origin feature/x", "allow", "deny"),
    ("bash -c 'git push origin feature/x'", "allow", "deny"),
    ("cd src && ls", "allow", "allow"),
    ("cd .. && git status", "allow", "allow"),
    # the typed push asks the owner; with no new verified commit in this fixture it is refused before it runs
    ("groundwork workflow push GW-1 --commit " + "a" * 40, "ask", "deny"),
    ("python3 hooks/groundwork_workflows.py push GW-1 --commit " + "a" * 40, "ask", "deny"),
    ("git push origin feature/x:main", "deny", "deny"),
    ("groundwork workflow publish GW-1 --json", "ask", "ask"),
    ("python3 hooks/groundwork_workflows.py publish GW-1 --json", "ask", "ask"),
    ("python3 -m groundwork_workflows publish GW-1", "ask", "ask"),
    ("bash -c 'groundwork workflow publish GW-1'", "ask", "ask"),
    ("groundwork workflow status GW-1 --json", "allow", "allow"),
    ("groundwork workflow context GW-1 --json", "allow", "allow"),
    ("gh pr comment 5 -b 'unterminated", "ask", "ask"),
] + [(c, "allow", "deny") for c in (  # compound commands: a GitHub write in any part, in either order
    "git push origin feature/x && gh pr merge 5", "gh pr merge 5 && git push origin feature/x",
    "git push origin feature/x || gh pr close 5", "git push origin feature/x | gh pr comment 5 -b x",
    "echo $(git push origin feature/x) $(gh pr close 5)",
    "sh -c 'git push origin feature/x && gh pr merge 5'", "sh -c 'gh pr merge 5; git push origin feature/x'")] + [
    (c, "ask", "deny") for c in (  # ... where another part asks with no workflow (publish, sudo)
        "groundwork workflow publish GW-1 && gh pr merge 5", "gh pr merge 5; groundwork workflow publish GW-1",
        "groundwork workflow publish GW-1; gh api -X DELETE repos/acme/app/pulls/comments/1", "sudo ls; gh pr merge 5",
        "bash -c 'groundwork workflow publish GW-1 | gh api -X DELETE repos/acme/app/issues/comments/1'")] + [
    (c, "ask", "ask") for c in (  # publish spellings with interpreter options, -c strings and modules
        "python3 -X utf8 /x/groundwork_workflows.py publish GW-1", "python3 -W ignore /x/groundwork_workflows.py publish GW-1",
        "python3 -I -m groundwork_workflows publish GW-1", "python3 /x/groundwork_cli.py workflow publish GW-1")] + [
    (c, "allow", "ask") for c in (  # publish visible only as text: checked only while a workflow covers the directory
        "python3 -c \"import groundwork_workflows as w; w.main(['publish', 'GW-1'])\"",
        "bash run.sh groundwork workflow publish GW-1",
        # python reading its program from stdin: here-document, here-string, pipe
        "python3 - <<'X'\nimport groundwork_workflows as w; w.main(['publish', 'GW-1'])\nX",
        "python3 <<'X'\nimport subprocess\nsubprocess.run(['groundwork', 'workflow', 'publish', 'GW-1'])\nX",
        "python3 - <<< \"import groundwork_workflows as w; w.main(['publish', 'GW-1'])\"",
        "echo \"import groundwork_workflows as w; w.main(['publish', 'GW-1'])\" | python3 -",
        "python3 - <<'X'\nimport subprocess\nsubprocess.run(['groundwork', 'workflow', 'publish', 'GW-1'])\nX")] + [
    (c, "ask", "ask") for c in (  # more real publish forms
        "groundwork --verbose workflow publish GW-1", "python3 ~/.local/x/groundwork_workflows.py publish GW-1",
        "sh -c 'groundwork workflow publish GW-1'", "echo GW-1 | xargs groundwork workflow publish",
        "xargs -n1 python3 /x/groundwork_workflows.py publish < ids.txt")] + [
    (c, "allow", "allow") for c in (  # ordinary commands that mention publish and groundwork: not a publish
        "python3 tools/publish_notes.py ~/src/groundwork/docs", "python3 manage.py publish --site groundwork",
        "bash scripts/publish.sh groundwork", "xargs -n1 echo publish groundwork < list.txt",
        "python3 - <<'X'\nprint(\"publish groundwork notes\")\nX", "python3 - <<< 'print(\"publish groundwork notes\")'",
        "echo 'print(\"publish groundwork notes\")' | python3 -")] + [
    (c, "allow", "allow") for c in ("python3 -X utf8 /x/groundwork_workflows.py status GW-1",
                                    "python3 - <<'X'\nimport groundwork_workflows as w; w.main(['status', 'GW-1'])\nX",
                                    "python3 - <<< \"print('publish notes')\"",
                                    "python3 -W ignore /x/groundwork_workflows.py record GW-1 --item inline:7 "
                                    "--outcome invalid")])


def _record_active_workflow(cfg: Path, repo: Path) -> None:
    """A non-terminal pr-feedback workflow in the repository's ledger, written through the ledger API."""
    old = os.environ.get("CLAUDE_CONFIG_DIR")
    os.environ["CLAUDE_CONFIG_DIR"] = str(cfg)
    try:
        sys.path.insert(0, str(HOOKS))
        import groundwork_tasks as gt
        root = gt.repo_root(repo)
        head = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        item = {"kind": "inline", "id": 7, "outcome": "invalid", "reply": "planned", "draft": "evidence"}
        task = {"schema": gt.SCHEMA, "key": "GW-1", "title": "PR feedback acme/app#5", "tier": gt.STANDARD,
                "state": gt.OPEN, "created_at": gt.now(), "repo_root": root,
                "evidence": {"verifications": [], "reviews": [], "operations": [], "last_op_ts": 0},
                "workflow": {"name": "pr-feedback", "state": "awaiting_approval", "run": "0011aabb",
                             "pr": {"host": "github.com", "repo": "acme/app", "number": 5,
                                    "key": "github.com/acme/app#5"},
                             "account": "alice", "branch": "feature/x", "cwd": root, "head_sha": head,
                             "items": [item, dict(item, id=8)], "publish": {}}}
        gt.save_task(root, task)
        (gt.ledger_dir(root) / ".workflow-active").write_text(json.dumps({"worktrees": [root], "prs": [
            "github.com/acme/app#5"]}))
    finally:
        if old is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = old


def test_workflow_enforcement() -> None:
    print("pr-feedback workflow — GitHub writes with no workflow and with an active one")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        repos = {}
        for name in ("none", "active"):
            repo = tmp / name
            repo.mkdir()
            for args in (["init", "-q", "-b", "main"],
                         ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"],
                         ["checkout", "-qb", "feature/x"]):
                subprocess.run(["git", "-C", str(repo), *args], check=True, env=env, capture_output=True)
            repos[name] = repo
        env["CLAUDE_CONFIG_DIR"] = str(tmp / "cfg")
        _record_active_workflow(tmp / "cfg", repos["active"])
        rows = []
        for cmd, want_none, want_active in WORKFLOW_TABLE:
            got_none = tier(repos["none"], env, "Bash", {"command": cmd})
            got_active = tier(repos["active"], env, "Bash", {"command": cmd})
            rows.append((cmd, got_none, got_active))
            check(f"no workflow -> {want_none}: {cmd}", got_none == want_none, got_none)
            check(f"active workflow -> {want_active}: {cmd}", got_active == want_active, got_active)
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(repos["active"]),
                   "tool_input": {"command": "groundwork workflow publish GW-1 --json"}, "transcript_path": ""}
        r = subprocess.run(["python3", str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=30, env=env)
        check("publish prompt names the reply count and the pull request",
              "2 repl(ies) to acme/app#5" in r.stdout, r.stdout)
        payload["tool_input"] = {"command": "git push origin feature/x"}
        r = subprocess.run(["python3", str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=30, env=env)
        check("raw push denial points to the typed workflow push",
              '"deny"' in r.stdout and "groundwork workflow push GW-1" in r.stdout, r.stdout)
        payload["tool_input"] = {"command": "gh pr comment 5 -b hi"}
        r = subprocess.run(["python3", str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=30, env=env)
        check("deny reason points to groundwork workflow publish", "groundwork workflow publish GW-1" in r.stdout,
              r.stdout)
        # A workflows module that cannot load, with the ledger marker present: still closed.
        broken = tmp / "hooks-broken"
        shutil.copytree(HOOKS, broken, ignore=shutil.ignore_patterns("__pycache__"))
        (broken / "groundwork_workflows.py").write_text("raise ImportError('simulated broken module')\n")
        r = subprocess.run(["python3", str(broken / "groundwork_task_gate.py")], input=json.dumps(payload),
                           capture_output=True, text=True, timeout=30, env=env)
        check("unreadable workflows module + ledger marker -> gh write denied", '"deny"' in r.stdout, r.stdout)
        r = subprocess.run(["python3", str(broken / "groundwork_task_gate.py")],
                           input=json.dumps(dict(payload, cwd=str(repos["none"]))), capture_output=True, text=True,
                           timeout=30, env=env)
        check("unreadable workflows module, no marker -> gh write allowed as before workflows", not r.stdout.strip(),
              r.stdout)
        # A corrupt workflow record with the ledger marker present: still active and closed; the owner pushes by hand.
        next(p for p in (tmp / "cfg").rglob("GW-1.json")).write_text("{ truncated")
        for cmd, want in (("gh pr comment 5 -b hi", "deny"), ("git push origin feature/x", "deny"),
                          ("gh pr merge 5 && echo ok", "deny")):
            got = tier(repos["active"], env, "Bash", {"command": cmd})
            check(f"corrupt workflow record + marker -> {want}: {cmd}", got == want, got)
        print("\n  command | no workflow | active workflow")
        for cmd, a, b in rows:
            print(f"  {cmd} | {a} | {b}")
    assert not _FAILURES, "\n".join(_FAILURES)


def test_autopilot_boundaries() -> None:
    print("Autopilot — Pause blocks push and publish in Autopilot sessions; its state and the ledger are never written")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        cfg = tmp / "cfg"
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
               "CLAUDE_CONFIG_DIR": str(cfg)}
        env.pop("GROUNDWORK_AUTOPILOT", None)
        repos = {}
        for name in ("none", "active"):
            repo = tmp / name
            repo.mkdir()
            for args in (["init", "-q", "-b", "main"],
                         ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"],
                         ["checkout", "-qb", "feature/x"]):
                subprocess.run(["git", "-C", str(repo), *args], check=True, env=env, capture_output=True)
            repos[name] = repo
        _record_active_workflow(cfg, repos["active"])
        state_dir = cfg / "groundwork" / "autopilot"
        state_dir.mkdir(parents=True, exist_ok=True)
        state = state_dir / "state.json"
        publish = "groundwork workflow publish GW-1 --json"
        push = "groundwork workflow push GW-1 --commit " + "a" * 40 + " --json"
        auto = dict(env, GROUNDWORK_AUTOPILOT="1", GROUNDWORK_WORKFLOW="GW-1")

        got = tier(repos["active"], env, "Bash", {"command": publish})
        check("manual session, no Autopilot state: publish asks as before", got == "ask", got)
        for content, label in ((None, "missing state"), ('{"state": "paused"}', "paused"),
                               ('{"state": "stopped"}', "stopped"), ("{ broken", "unreadable state")):
            if content is None:
                state.unlink(missing_ok=True)
            else:
                state.write_text(content)
            for cmd in (publish, push, f"python3 ~/.claude/hooks/groundwork_workflows.py publish GW-1",
                        'groundwork workflow pub""lish GW-1 --json', "groundwork workflow publis\\h GW-1",
                        'groundwork work""flow publish GW-1', 'python3 ~/.claude/hooks/groundwork_work""flows.py publish GW-1',
                        "sh -c 'groundwork workflow pu\"\"sh GW-1'"):
                got = tier(repos["active"], auto, "Bash", {"command": cmd})
                check(f"Autopilot session, {label}: denied: {cmd[:50]}", got == "deny", got)
            got = tier(repos["none"], auto, "Bash", {"command": publish})
            check(f"Autopilot session, {label}, no workflow here: publish denied", got == "deny", got)
            got = tier(repos["active"], env, "Bash", {"command": publish})
            check(f"manual session, Autopilot {label}: publish still asks", got == "ask", got)
        state.write_text('{"state": "paused"}')
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(repos["active"]),
                   "tool_input": {"command": publish}, "transcript_path": ""}
        r = subprocess.run(["python3", str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           timeout=30, env=auto)
        check("pause denial says Autopilot is paused or stopped", "paused or stopped" in r.stdout, r.stdout)
        state.write_text('{"state": "running"}')
        got = tier(repos["active"], auto, "Bash", {"command": publish})
        check("Autopilot running: publish keeps the native prompt", got == "ask", got)
        got = tier(repos["active"], auto, "Bash", {"command": "git push origin feature/x"})
        check("Autopilot running: raw git push still denied while the workflow is active", got == "deny", got)
        got = tier(repos["active"], auto, "Bash", {"command": "gh pr merge 5"})
        check("Autopilot running: merge still denied", got == "deny", got)

        a, tasks = state_dir, cfg / "groundwork" / "tasks"
        denied = [f"echo '{{\"state\":\"running\"}}' > {a}/state.json", f"cp /tmp/x {a}/state.json",
                  f"rm -rf {tasks}", f"rm -rf {cfg}/groundwork", f"cd {a} && touch state.json",
                  f"python3 -c \"open('{a}/state.json', 'w').write('x')\"", f"tee {a}/state.json < /dev/null",
                  f"sed -i '' s/paused/running/ {a}/state.json",
                  "echo x > $CLAUDE_CONFIG_DIR/groundwork/autopilot/state.json",
                  f"sh -c 'echo x >> {a}/events.jsonl'", f"mv /tmp/x {tasks}/r/GW-1.json",
                  f"python3 - <<'EOF'\nopen('{tasks}/r/GW-1.json', 'w')\nEOF"]
        req = cfg.parent / "herdr" / "mods" / "cloudops"
        req.mkdir(parents=True, exist_ok=True)
        denied += [f"echo '{{}}' > {req}/plan-request.json", f"cp /tmp/x {req}/autopilot-request.json",
                   f"cd {req} && touch plan-request.json", f"rm {req}/*", f"tee {req}/enroll-request.json < /dev/null",
                   "echo x > $HERDR/mods/cloudops/plan-request.json",
                   f"python3 -c \"open('{req}/plan-request.json', 'w').write('x')\"",
                   f"echo '{{\"state\":\"running\"}}' > {cfg}/*/autopilot/state.json",
                   f"echo x > {cfg}/ground*/autopilot/state.json", f"cp /tmp/s.json {cfg}/*/auto*/state.json",
                   f"sed -i '' s/paused/running/ {cfg}/*/autopilot/state.json",
                   f"echo x > {cfg}/groundwork/autop*/state.json", f"echo x > {cfg}/groundwork/tas*/r/GW-1.json",
                   f"rm -rf {cfg}/groundwork/*"]
        allowed = [f"cat {a}/state.json", f"ls {tasks}", f"jq .state {a}/state.json", f"grep -r GW-1 {tasks}",
                   "groundwork autopilot pause --request /tmp/p.json", "groundwork autopilot status --json",
                   "git commit --allow-empty -m 'docs: groundwork/tasks is written by Groundwork only'",
                   f"cat {req}/plan-request.json", f"ls {req}"]
        for e, who in ((env, "manual session"), (auto, "Autopilot session")):
            for cmd in denied:
                got = tier(repos["none"], e, "Bash", {"command": cmd})
                check(f"{who}: write denied: {cmd[:60]!r}", got == "deny", got)
            for cmd in allowed:
                got = tier(repos["none"], e, "Bash", {"command": cmd})
                check(f"{who}: not denied: {cmd[:60]!r}", got != "deny", got)
            for tool in ("Write", "Edit", "NotebookEdit"):
                got = tier(repos["none"], e, tool, {"file_path": str(state), "notebook_path": str(state),
                                                   "content": "{}"})
                check(f"{who}: {tool} to Autopilot state denied", got == "deny", got)
            for tool in ("Write", "Edit"):
                got = tier(repos["none"], e, tool, {"file_path": str(req / "plan-request.json"), "content": "{}"})
                check(f"{who}: {tool} to a Herdr request file denied", got == "deny", got)
            got = tier(repos["none"], e, "Read", {"file_path": str(state)})
            check(f"{who}: Read of Autopilot state allowed", got == "allow", got)
    assert not _FAILURES, "\n".join(_FAILURES)


if __name__ == "__main__":
    for test in (test_permission_boundaries, test_workflow_enforcement, test_autopilot_boundaries):
        try:
            test()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
