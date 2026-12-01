#!/usr/bin/env python3
"""Tests for the default stop behaviour of the task gate and for cloud-target confirmation
(hooks/groundwork_targets.py). Run: python3 tests/test_targets.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GATE = REPO_ROOT / "hooks" / "groundwork_task_gate.py"
TARGETS = REPO_ROOT / "hooks" / "groundwork_targets.py"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        cfg = base / "claude"
        cfg.mkdir()
        fake = base / "bin"
        fake.mkdir()
        (fake / "aws").write_text('#!/bin/sh\necho "{\\"Account\\": \\"$FAKE_ACCOUNT\\", \\"Arn\\": \\"arn:aws:iam::x\\"}"\n')
        (fake / "kubectl").write_text('#!/bin/sh\necho "$FAKE_SERVER"\n')
        (fake / "gcloud").write_text('#!/bin/sh\necho proj-default\n')
        for f in fake.iterdir():
            f.chmod(0o755)
        env = {**os.environ, **GIT_ENV, "CLAUDE_CONFIG_DIR": str(cfg), "PATH": f"{fake}:{os.environ['PATH']}",
               "FAKE_ACCOUNT": "111111111111", "FAKE_SERVER": "https://10.0.0.5"}
        for k in ("GROUNDWORK_TASK_GATE", "GROUNDWORK_STOP", "GROUNDWORK_WORKER", "AWS_PROFILE"):
            env.pop(k, None)
        repo = base / "repo"
        repo.mkdir()
        subprocess.run("git init -q -b main && echo a > a.txt && git add . && git commit -qm init", shell=True,
                       cwd=repo, env=env, check=True)

        def pre(tool: str, tool_input: dict, session: str = "s", cwd: Path | None = None, **extra) -> tuple[str, str]:
            payload = {"hook_event_name": "PreToolUse", "cwd": str(cwd or repo), "session_id": session,
                       "tool_name": tool, "tool_input": tool_input}
            r = subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                               env={**env, **extra}, timeout=60)
            h = (json.loads(r.stdout) if r.stdout.strip() else {}).get("hookSpecificOutput") or {}
            return h.get("permissionDecision", ""), h.get("permissionDecisionReason", "")

        def bash(cmd: str, session: str = "s", **extra) -> tuple[str, str]:
            return pre("Bash", {"command": cmd}, session, **extra)

        def cache_clear():
            for p in (cfg / "groundwork" / "cache").glob("*") if (cfg / "groundwork" / "cache").exists() else []:
                p.unlink()

        def registry(*args):
            subprocess.run([sys.executable, str(TARGETS), *args], env=env, check=True, capture_output=True)

        # ---- unknown AWS account: refused with the one command that asks the owner
        d, why = bash("aws ec2 create-tags --resources i-1 --tags Key=a,Value=b")
        check("a change to an AWS account nobody confirmed is refused, never a prompt, and names the confirm command",
              d == "deny" and "not confirmed" in why and "confirm 'aws:111111111111' --as nonprod" in why, (d, why))
        d, why = bash(f"python3 {TARGETS} confirm 'aws:111111111111' --as nonprod --label 'AWS account 111111111111'")
        check("the confirm command is the one permission prompt, saying non-production in plain words",
              d == "ask" and "NON-PRODUCTION" in why, (d, why))
        d, _ = bash(f"python3 {TARGETS} list")
        check("listing confirmed targets runs freely", d == "")

        registry("confirm", "aws:111111111111", "--as", "nonprod", "--label", "dev account")
        check("a reversible change to a confirmed non-production account runs with no prompt",
              bash("aws ec2 create-tags --resources i-1 --tags Key=a,Value=b") == ("", ""))
        d, why = bash("aws ec2 terminate-instances --instance-ids i-1")
        check("an irreversible change in non-production asks every time (no backup possible)",
              d == "ask" and "irreversible" in why and "rest of this session" not in why, (d, why))

        cache_clear()
        env["FAKE_ACCOUNT"] = "222222222222"
        registry("confirm", "aws:222222222222", "--as", "prod", "--label", "prod account")
        d, why = bash("aws ec2 create-tags --resources i-1 --tags Key=a,Value=b")
        check("every change to a confirmed production account is a permission prompt naming PRODUCTION",
              d == "ask" and "PRODUCTION" in why, (d, why))

        # ---- channels: tools whose changes go through git
        registry("channel", "gcloud", "git")
        d, why = bash("gcloud compute instances create vm-1 --project proj-a")
        check("a direct change for a tool whose changes go through git is refused, pointing to the repository",
              d == "deny" and "git repository" in why, (d, why))
        check("reads of the same tool run freely", bash("gcloud compute instances list --project proj-a") == ("", ""))
        registry("channel", "kubectl", "git")
        d, why = bash("kubectl -n app delete deploy web")
        check("a kubectl change to a remote cluster under the git channel is refused", d == "deny"
              and "git repository" in why, (d, why))
        cache_clear()
        check("a kubectl change to a local cluster runs", bash("kubectl -n app delete deploy web",
                                                               FAKE_SERVER="https://127.0.0.1:6443") == ("", ""))

        # ---- the registry is written only through the confirm command
        d, why = pre("Write", {"file_path": str(cfg / "groundwork" / "targets.json"), "content": "{}"})
        check("the target registry cannot be written with file tools", d == "deny" and "confirm" in why, (d, why))

        # ---- local work: a complete backup makes the action run; no backup means a refusal, never a prompt
        (repo / "a.txt").write_text("changed\n")
        check("git reset --hard runs without a prompt once everything it discards is backed up",
              bash("git reset --hard") == ("", ""))
        d, why = bash("git push --force origin main")
        check("a forced push asks every time (the remote's commits cannot be backed up), never for the session",
              d == "ask" and "for the rest of this session" not in why, (d, why))
        d, why = bash('rm "$X"')
        check("a delete whose path is unknown asks every time", d == "ask"
              and "for the rest of this session" not in why, (d, why))

        # ---- one prompt per kind of action: approving it approves that kind for the session
        def post(tool: str, tool_input: dict, session: str = "s"):
            payload = {"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": session, "tool_name": tool,
                       "tool_input": tool_input, "tool_response": {}}
            subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           env=env, timeout=60)

        d, why = bash("gh auth status")
        check("the first credential read asks, offering approval for the rest of the session",
              d == "ask" and "for the rest of this session" in why, (d, why))
        check("a refused prompt approves nothing: the next credential read asks again", bash("gh auth status")[0] == "ask")
        post("Bash", {"command": "gh auth status"})  # the owner approved: the call ran
        check("after approval, later credential reads in the session run without a prompt, kubectl's included "
              "(a read, never judged as a cluster change)", bash("kubectl config view") == ("", ""))
        payload = {"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": "other", "tool_name": "Bash",
                   "tool_input": {"command": "gh auth status"}}
        r = subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True,
                           env=env, timeout=60)
        check("an approval belongs to its session: another session is asked", '"ask"' in r.stdout, r.stdout)

        # ---- a scope approved up front in one prompt
        scope = REPO_ROOT / "hooks" / "groundwork_scope.py"
        req = f"python3 {scope} request config claude-session --why 'install hooks'"
        d, why = bash(req)
        check("a scope request is one prompt listing each kind it covers",
              d == "ask" and "changing Claude Code settings" in why and "nested Claude Code session" in why, (d, why))
        settings = str(cfg / "settings.json")
        check("before approval, editing Claude settings asks", pre("Edit", {"file_path": settings})[0] == "ask")
        post("Bash", {"command": req})
        check("after the scope is approved, editing Claude settings runs without a prompt",
              pre("Edit", {"file_path": settings}) == ("", ""))
        check("a kind outside the approved scope still asks",
              bash("ssh build-host uptime")[0] == "ask")
        d, why = bash(f"python3 {scope} request config --target 'aws:333333333333=nonprod'")
        post("Bash", {"command": f"python3 {scope} request config --target 'aws:333333333333=nonprod'"})
        listed = subprocess.run([sys.executable, str(TARGETS), "list"], env=env, capture_output=True, text=True).stdout
        check("a scope can confirm a cloud target in the same prompt", "aws:333333333333" in listed, listed)

        ledger = cfg / "groundwork" / "tasks" / "r" / "X-1.json"
        check("a script that only reads protected files runs; one that writes them asks",
              bash(f"python3 -c \"import json; print(json.load(open('{ledger}')))\"", "fresh") == ("", "")
              and bash(f"python3 -c \"open('{ledger}', 'w').write('x')\"", "fresh")[0] == "ask")

        # ---- independent review of 2.7.0: no self-granted approvals, no wrapper hiding a stop
        scopes = cfg / "groundwork" / "scopes"
        d, _ = pre("Write", {"file_path": str(scopes / "abc.json"), "content": "{\"sudo\": 9999999999}"}, "fresh")
        d2, _ = pre("Edit", {"file_path": str(cfg / "groundwork" / "stops.log")}, "fresh")
        check("writing session approvals or the decision log with file tools asks every time", d == "ask" and d2 == "ask")
        post("Bash", {"command": "sudo ls"}) if bash("sudo ls", "sudo-s")[0] == "ask" else None
        payload = {"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": "sudo-s", "tool_name": "Bash",
                   "tool_input": {"command": "sudo ls"}, "tool_response": {}}
        subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload), capture_output=True, text=True, env=env)
        check("an approved sudo covers later sudo of ungated commands", bash("sudo ls -la", "sudo-s") == ("", ""))
        d, why = bash("sudo git push --force origin main", "sudo-s")
        check("an approved sudo does not cover a command that would be stopped by itself (a forced push)",
              d == "ask" and "for the rest of this session" not in why, (d, why))
        cache_clear()  # the local-cluster lookup above is cached
        d, why = bash("sudo kubectl -n app delete deploy web", "sudo-s")
        check("sudo never hides a cluster change from its target check", d == "deny" and "git repository" in why, (d, why))
        d, why = bash("sh -c 'git reflog expire --expire=now --all && git gc --prune=now'", "fresh")
        check("git gc / reflog expire inside sh -c still ask (unreachable commits cannot be backed up)", d == "ask", (d, why))

        # ---- independent security review of 2.7.0
        state = cfg / "groundwork"
        check("writing any Groundwork record with file tools asks every time (cache, pending prompts, backups), except "
              "investigations and briefs",
              all(pre("Write", {"file_path": str(state / p), "content": "x"}, "fresh")[0] == "ask"
                  for p in ("cache/k8s.json", "scopes/pending.json", "backups/x/manifest.json"))
              and pre("Write", {"file_path": str(state / "investigations" / "r.md"), "content": "x"}, "fresh")[0] == "")
        d, why = bash("kubectl --server=https://10.9.9.9 -n app delete deploy web", "fresh", FAKE_SERVER="https://127.0.0.1:1")
        check("a cluster chosen by --server asks every time (its target cannot be checked), whatever the context",
              d == "ask" and "--server" in why and "rest of this session" not in why, (d, why))
        check("the current context is looked up on every change (no stale local answer after a switch)",
              bash("kubectl -n app delete deploy web", "fresh", FAKE_SERVER="https://127.0.0.1:1") == ("", "")
              and bash("kubectl -n app delete deploy web", "fresh", FAKE_SERVER="https://10.0.0.5")[0] == "deny")
        d, why = bash(f"python3 -I {TARGETS} confirm 'aws:444444444444' --as nonprod", "fresh")
        d2, _ = bash(f"python3 {TARGETS} confirm 'aws:444444444444' --as nonprod; true", "fresh")
        (base / "elsewhere").mkdir()
        copy = base / "elsewhere" / "groundwork_targets.py"  # another copy, as the review found (a renamed script is
        copy.write_text(TARGETS.read_text())                 # the documented by-text residual)
        d3, _ = bash(f"python3 {copy} confirm 'aws:444444444444' --as nonprod", "fresh")
        check("the approval scripts in any other form (interpreter option, second command, copy) ask every time",
              d == "ask" and d2 == "ask" and d3 == "ask", (d, d2, d3))
        d, why = bash("gcloud projects add-iam-policy-binding other-proj --member=user:x --role=roles/viewer",
                      "fresh")
        check("the project named in `gcloud projects <verb> <project>` is the one checked", "other-proj" in why, (d, why))

        # ---- security re-review of 2.7.0
        cache_clear()
        check("helm with a global flag before the subcommand is still a change and gets its target check",
              all(bash(c, "fresh")[0] == "deny" for c in ("helm -n prod uninstall web",
                                                          "helm --namespace prod upgrade web ./chart",
                                                          "helm --kube-context prod uninstall web")))
        grant_cmd = f"echo '{{}}' > {cfg}/settings.json"
        d0, why0 = bash(grant_cmd, "cfg-s")
        post("Bash", {"command": grant_cmd}, "cfg-s")
        check("a plain settings write offers the session `config` approval, and once approved the next one runs",
              d0 == "ask" and "rest of this session" in why0
              and bash(f"cp /dev/null {cfg}/settings.local.json", "cfg-s") == ("", ""), (d0, why0))
        d, why = bash(f"cd {cfg}/groundwork && echo x > scopes/a.json", "cfg-s")
        d2, _ = bash(f"cd {cfg}/groundwork; cp /dev/null stops.log", "cfg-s")
        check("with `config` approved, writing Groundwork's records after a cd still asks every time",
              d == "ask" and d2 == "ask" and "rest of this session" not in why, (d, why))

        registry("confirm", "gcp:prod-x", "--as", "prod")
        registry("channel", "gcloud=confirm")
        d, why = bash("gcloud --verbosity debug projects add-iam-policy-binding prod-x --member=user:a --role=roles/owner",
                      "fresh")
        d2, why2 = bash("gcloud --configuration prodcfg compute instances add-labels vm-1 --labels=a=b", "fresh")
        check("gcloud flags before the command group do not hide the production project; --configuration asks",
              d == "ask" and "PRODUCTION" in why and d2 == "ask" and "configuration" in why2, (d, why, d2, why2))
        d, why = bash("gcloud --access-token-file tok projects add-iam-policy-binding prod-x --member=user:a "
                      "--role=roles/owner", "fresh")
        check("an unknown gcloud flag before the command group asks (its project cannot be determined)",
              d == "ask" and "cannot be determined" in why, (d, why))
        registry("channel", "gcloud=git")
        quoted = [f"cd {cfg}/groundwork && echo x > sc''opes/a.json", f"cd {cfg}/groundwork && cp /tmp/x target*.json",
                  f"cd {cfg} && cd ground''work && echo x > scopes/a.json",
                  f"sh -c 'cd {cfg}/ground\"\"work && echo x > scopes/a.json'",
                  f"bash -c 'echo x > {cfg}/ground\"\"work/scopes/a.json'",
                  f"eval 'echo x > {cfg}/ground\"\"work/scopes/a.json'",
                  f"echo > {cfg}/settings.json && tcsh -c \"echo y > {cfg}/ground\\work/scopes/a.json\"",
                  f"echo > {cfg}/settings.json && busybox sh -c \"echo y > {cfg}/ground\\work/targets.json\""]
        gw = cfg / "groundwork"
        gw.mkdir(parents=True, exist_ok=True)
        rel = [pre("Bash", {"command": c}, "cfg-s", gw) for c in ("echo x > targets.json", "echo x >> stops.log")]
        check("a relative write while the shell is inside Groundwork's folder is never covered by `config`",
              all(d == "ask" and "rest of this session" not in w for d, w in rel), rel)
        check("quoting, globs or a cd cannot make a write to Groundwork's records covered by the `config` approval",
              all(bash(c, "cfg-s")[0] == "ask" and "rest of this session" not in bash(c, "cfg-s")[1] for c in quoted),
              [bash(c, "cfg-s") for c in quoted])

        # ---- nothing is hidden: every stop, prompt and approved use is logged
        log = subprocess.run([sys.executable, str(scope), "log", "100"], env=env, capture_output=True, text=True).stdout
        check("the log shows refusals, prompts, approvals and approved uses",
              all(w in log for w in ("refused", "asked", "approved", "allowed")), log[-600:])

        # ---- modes
        d, why = bash("git status", GROUNDWORK_STOP="ask")
        check("ordinary commands run in every mode", d == "", (d, why))
        d, why = bash('rm "$X"', GROUNDWORK_STOP="deny")
        check("GROUNDWORK_STOP=deny refuses with the reason instead of prompting", d == "deny"
              and "Nothing was run" in why, (d, why))
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
