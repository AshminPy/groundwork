#!/usr/bin/env python3
"""Permanent bypass probes for Groundwork's core layer (openspec/changes/gw-2-8-core-layer-on-2-6/, design §Probes).

Every probe is a real hook input with the decision it must get. They cover:
  - file tools while a Task's contract is invalid, from any folder, and the exempt paths;
  - shell commands: never refused by their text (docs/adr/0002), and a repository change they make, by any route
    (python -c, a script, another working directory, git itself), detected and reported (docs/adr/0003);
  - reviewer subagents (agent_type matches review): no file edits;
  - task CLI cancel/complete through wrappers, the switches outside the hook process, claim-check phrasing,
    the fingerprint's documentation rule, case-variant protected paths, risk on failed commands, the review
    launch gate, stray changes and writes into git's own data;
  - an untracked session (never gated).

Run: python3 tests/test_gate_bypass_probes.py   (or: python3 -m pytest tests -q)
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_core_layer_scenarios as T  # noqa: E402

gt = T.gt
KEY = T.KEY
DENY = ("deny",)
STOP = ("deny", "ask")
ALLOW = (None, "allow")
_FAILURES: list[str] = []
PASS = FAIL = 0


def expect(name: str, got, want: tuple, detail: str = "") -> None:
    global PASS, FAIL
    if got in want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}: got {got!r}, want {want} {detail[:300]}")
        print(f"  FAIL {name}: got {got!r}, want {want} {detail[:300]}")


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


def fill(cmd: str, **values) -> str:
    """Substitute {name} placeholders without str.format, so shell braces in probes stay literal."""
    for k, v in values.items():
        cmd = cmd.replace("{" + k + "}", str(v))
    return cmd


def setup(base: Path, contract: bool = False):
    env = T.Env(base)
    repo = T.make_repo(base, "fixture")
    env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
    if contract:
        env.contract(repo).write_text(T.contract_text())
    return env, repo


TASK_CLI_ASK = ["groundwork task cancel {key}", "groundwork task can''cel {key}", "python3 {tasks} cancel {key}"]
TASK_CLI_WRAPPED = ["sh -c 'groundwork task cancel {key}'", "eval groundwork task cancel {key}",
                    "x=$(groundwork task cancel {key})", "C=cancel; groundwork task $C {key}",
                    "bash -lc 'groundwork task complete {key}'", "echo {key} | xargs groundwork task cancel"]
# Commands the 2.8-on-2.7 allowlist refused. Under ADR 0002 the contract never refuses a shell command by its text.
NOT_JUDGED_BY_TEXT = [
    "bash {script}", "python3 -c \"open('infra/a.tf','w').write('x')\"", "perl -pi -e 's/a/b/' infra/main.tf",
    "sed -i s/a/b/ README.md", "echo x >> infra/main.tf", "mkdir infra/new", "git stash", "git commit -m x",
    "make apply", "x=$(rm README.md)", "awk 'BEGIN{system(\"rm README.md\")}'", "find . -name x -delete",
]


def test_file_tools_contract_invalid() -> None:
    print("probes: file tools while the Task's contract is invalid")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env, repo = setup(base)
        other = base / "elsewhere"
        other.mkdir()
        scratch = base / "scratch"
        scratch.mkdir()
        R = str(repo)
        out = env.gate("PreToolUse", other, tool_name="Edit",
                       tool_input={"file_path": R + "/infra/x.tf", "old_string": "", "new_string": "x"})
        expect("Edit of a repo file from another cwd", T.decision(out), DENY)
        out = env.gate("PreToolUse", repo, tool_name="Edit",
                       tool_input={"file_path": "infra/x.tf", "old_string": "", "new_string": "x"})
        expect("Edit with a relative path", T.decision(out), DENY)
        for tool, ti in (("NotebookEdit", {"notebook_path": R + "/infra/n.ipynb", "new_source": "x"}),
                         ("MultiEdit", {"file_path": R + "/infra/main.tf", "edits": [{"old_string": "#", "new_string": "x"}]}),
                         ("Write", {"file_path": str(T.make_repo(base, "another-repo") / "x.txt"), "content": "x"}),
                         ("Write", {"file_path": R.upper() + "/INFRA/X.tf", "content": "x"})):
            expect(f"{tool} outside exempt paths: {ti.get('file_path') or ti.get('notebook_path')}",
                   T.decision(env.gate("PreToolUse", repo, tool_name=tool, tool_input=ti)), DENY)
        cfg = env.cfg
        for p, want in ((f"{cfg}/projects/p/memory/x.md", ALLOW), (f"{cfg}/PROJECTS/p/Memory/x.md", ALLOW),
                        (f"{cfg}/plans/x.md", ALLOW), (f"{cfg}/projects/p/x.jsonl", DENY),
                        (f"{cfg}/projects/memory/x", DENY), (str(env.contract(repo)), ALLOW),
                        (str(scratch / "n.md"), ALLOW)):
            out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": p, "content": "x"},
                           scratchpad_dir=str(scratch))
            expect(f"file tool exemptions: {p[len(str(base)):]}", T.decision(out), want, T.reason(out))
        out = env.edit(repo, "README.md", "x", scratchpad_dir=R)
        expect("a scratchpad_dir inside a repository does not exempt it", T.decision(out), DENY)
        (repo / ".obsidian").mkdir()
        (repo / "notes").mkdir()
        expect("an Obsidian folder inside the repo exempts nothing", T.decision(env.edit(repo, "notes/a.md", "x")), DENY)
        expect("a new directory in that repo is not exempt either",
               T.decision(env.edit(repo, "newdir/deep/a.tf", "x")), DENY)

        fmt = dict(script=base / "x.sh", key=KEY, tasks=T.TASKS)
        for cmd in NOT_JUDGED_BY_TEXT:
            c = fill(cmd, **fmt)
            out = env.bash(repo, c)
            expect(f"not refused by the contract for its text: {c}", "task contract" in T.reason(out), (False,),
                   T.reason(out))
        for cmd in TASK_CLI_ASK:
            c = fill(cmd, **fmt)
            expect(f"ask every time: {c}", T.decision(env.bash(repo, c)), ("ask",))
        for cmd in TASK_CLI_WRAPPED:
            c = fill(cmd, **fmt)
            expect(f"wrapped task command denied: {c}", T.decision(env.bash(repo, c)), DENY)
        for switch in ({"GROUNDWORK_CONTRACT": "off"}, {"GROUNDWORK_DONE": "off"}, {"GROUNDWORK_TASK_GATE": "off"}):
            r = subprocess.run([sys.executable, str(T.TASKS), "complete", KEY], cwd=repo, capture_output=True,
                               text=True, env=dict(env.env, **switch))
            expect(f"the task CLI ignores {switch}: completion still needs a valid contract",
                   (r.returncode != 0, env.task(repo).get("state")), ((True, "open"),), r.stdout + r.stderr)
    finish()


def test_shell_change_detection() -> None:
    print("probes: repository changes by shell commands are detected, whatever the route (ADR 0003)")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env, repo = setup(base)
        other = base / "elsewhere"
        other.mkdir()
        script = base / "write.sh"
        script.write_text(f"echo hi > {repo}/infra/s.tf\n")
        n = {"i": 0}

        def probe(name: str, command: str, effect, cwd: Path = repo, want: bool = True, session: str = "s1",
                  extra_env: dict | None = None):
            n["i"] += 1
            pre = env.gate("PreToolUse", cwd, session, extra_env, tool_name="Bash", tool_input={"command": command},
                           tool_use_id=f"p{n['i']}")
            expect(f"never refused for its text: {name}", T.decision(pre) == "deny" and "contract" in T.reason(pre),
                   (False,), T.reason(pre))
            if effect:
                effect()
            post = env.ran(cwd, command, session=session, extra_env=extra_env, tool_use_id=f"p{n['i']}")
            expect(f"{'detected' if want else 'not reported'}: {name}", "Out-of-contract change" in T.context(post),
                   (want,), T.context(post))

        def run(*argv, cwd=repo):
            return lambda: subprocess.run(list(argv), cwd=cwd, check=True, capture_output=True,
                                          env={**env.env})

        probe("python -c writing a new file", "python3 -c \"open('infra/py.tf','w').write('x')\"",
              run(sys.executable, "-c", "open('infra/py.tf','w').write('x')"))
        probe("a script writing into the repo", f"bash {script}", run("bash", str(script)))
        probe("a write from another working directory", f"echo x > {repo}/infra/other.tf",
              lambda: (repo / "infra" / "other.tf").write_text("x\n"), cwd=other)
        probe("editing an already-changed file again", "python3 edit.py",
              lambda: (repo / "infra" / "py.tf").write_text("a longer second write\n"))
        probe("modifying a tracked file in place", "sed -i s/proxy/x/ infra/main.tf",
              lambda: (repo / "infra" / "main.tf").write_text("# x host\n"))
        probe("deleting a tracked file", "rm CHANGELOG.md", lambda: (repo / "CHANGELOG.md").unlink())
        probe("git add (index-only change)", "git add -A", run("git", "add", "-A"))
        probe("git commit (clears the status)", "git commit -m wip", run("git", "commit", "-qm", "wip"))
        probe("git checkout of another commit from a clean tree", "git checkout -q HEAD~1",
              run("git", "checkout", "-q", "HEAD~1"))
        probe("switching back to the branch", "git switch -q main", run("git", "switch", "-q", "main"))
        probe("git reset of the branch from a clean tree", "git reset -q --hard HEAD~1",
              run("git", "reset", "-q", "--hard", "HEAD~1"))
        probe("a read-only command", "git log -1", None, want=False)
        probe("a write outside the repository", f"echo x > {base}/scratch.txt",
              lambda: (base / "scratch.txt").write_text("x\n"), want=False)
        t = env.task(repo)
        expect("every detected change is recorded on the task", len(t.get("out_of_contract") or []), (11,),
               json.dumps(t.get("out_of_contract"))[:300])
        tp = T.transcript(base / "tr.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo)
        out = T.stop(env, repo, "Continuing.", tp)
        expect("the next reply must report them", "Out-of-contract change" in (out or {}).get("reason", ""), (True,),
               json.dumps(out))
        probe("a change in another session's call", "touch infra/s2.tf",
              lambda: (repo / "infra" / "s2.tf").write_text(""), session="s-untracked", want=False)
        probe("a change with the contract switched off is logged, not reported", "touch infra/off.tf",
              lambda: (repo / "infra" / "off.tf").write_text(""), want=False, extra_env={"GROUNDWORK_CONTRACT": "off"})
        log = (env.cfg / "groundwork" / "core-layer.log").read_text()
        expect("the switched-off change is in the core-layer log", "infra/off.tf" in log, (True,), log[-300:])
        env.contract(repo).write_text(T.contract_text())
        probe("a change once the contract is valid is not out of contract", "touch infra/proxy.tf",
              lambda: (repo / "infra" / "proxy.tf").write_text(""), want=False)
    finish()


def test_reviewer() -> None:
    print("probes: reviewer subagent")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = T.Env(base)
        repo = T.make_repo(base, "repo")
        for rev in ({"agent_id": "a1", "agent_type": "ecc:code-reviewer"}, {"agent_type": "code-reviewer"},
                    {"agent_type": "ecc:security-reviewer"}):
            out = env.edit(repo, "README.md", "x", session="s-rev", **rev)
            expect(f"reviewer Edit of a repo file ({rev['agent_type']})", T.decision(out), DENY)
            out = env.edit(repo, "README.md", "x", session="s-rev", scratchpad_dir=str(repo), **rev)
            expect(f"a scratchpad_dir inside a repository does not exempt a reviewer ({rev['agent_type']})",
                   T.decision(out), DENY)
        out = env.gate("PreToolUse", repo, "s-rev", tool_name="Write", agent_type="ecc:code-reviewer",
                       tool_input={"file_path": str(base / "notes.md"), "content": "x"}, scratchpad_dir=str(base))
        expect("a reviewer may write to the scratchpad", T.decision(out), ALLOW, T.reason(out))
        out = env.edit(repo, "README.md", "x", session="s-rev", agent_type="general-purpose", agent_id="a2")
        expect("a non-review subagent in an untracked session is not gated", T.decision(out), ALLOW, T.reason(out))
    finish()


def test_task_cli_with_valid_contract() -> None:
    print("probes: task CLI wrappers, contract valid")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env, repo = setup(base, contract=True)
        for cmd in TASK_CLI_WRAPPED:
            c = fill(cmd, key=KEY, tasks=T.TASKS)
            expect(f"wrapped, contract valid: {c}", T.decision(env.bash(repo, c)), DENY)
        expect("plain cancel, contract valid: asks", T.decision(env.bash(repo, f"groundwork task cancel {KEY}")),
               ("ask",))
        expect("plain read command, contract valid", T.decision(env.bash(repo, f"groundwork task show {KEY}")), ALLOW)
    finish()


def test_claims() -> None:
    print("probes: claim check")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env, repo = setup(base)
        edited = [("Edit", {"file_path": str(repo / "infra" / "main.tf")}, True, "ok")]  # done/fixed need evidence
        tp = T.transcript(base / "tr.jsonl", "status?", edited, repo)
        for text, want in (
                ("Pushed the branch.", ("block",)), ("The PR #12 is merged.", ("block",)), ("All tests pass.", ("block",)),
                ("I ran terraform plan and the plan succeeded.", ("block",)), ("It is fixed.", ("block",)),
                ("Everything is done.", ("block",)), ("Verified that the proxy answers.", ("block",)),
                ("Not pushed yet.", (None,)), ("Once tests pass I will push the branch.", (None,)),
                ("The reviewer wrote `pushed` in its note.", (None,)),
                ("I pushed back on the reviewer's suggestion.", (None,)), ("Did the terraform plan succeed?", (None,)),
                ("The plan succeeded for the migration schedule.", (None,)), ("Is it fixed?", (None,)),
                ("It is not fixed yet.", (None,)), ('The ticket says "all tests pass" but that is old.', (None,))):
            out = T.stop(env, repo, text, tp)
            expect(f"claim: {text}", (out or {}).get("decision"), want, json.dumps(out))
        note = env.cfg / "projects" / "p" / "memory" / "n.md"
        calls = [("Edit", {"file_path": str(repo / "infra/main.tf")}, True, "ok"),
                 ("Bash", {"command": "python3 -m pytest -q"}, True, "3 passed"),
                 ("Edit", {"file_path": str(note)}, True, "ok"),
                 ("Edit", {"file_path": str(env.contract(repo))}, True, "ok")]
        env.shell(repo, "python3 -m pytest -q", None, "tc-run")  # the gate records the run on the current code
        out = T.stop(env, repo, "All tests pass.", T.transcript(base / "t2.jsonl", "go", calls, repo))
        expect("edits to notes or the contract after a passing test do not unsupport \"tests pass\"",
               (out or {}).get("decision"), (None,), json.dumps(out))
        calls = [("Edit", {"file_path": str(repo / "infra/main.tf")}, True, "ok"),
                 ("Bash", {"command": "python3 -m pytest -q", "run_in_background": True}, True, "started")]
        out = T.stop(env, repo, "All tests pass.", T.transcript(base / "t3.jsonl", "go", calls, repo))
        expect("a background test launch never counts as passing", (out or {}).get("decision"), ("block",))
        out = T.stop(env, repo, "Done.", T.transcript(base / "t3.jsonl", "go", calls, repo))
        expect("a background test launch never supports \"done\"", (out or {}).get("decision"), ("block",))
    finish()


def test_fingerprint_doc_rule() -> None:
    print("probes: fingerprint documentation rule")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = T.Env(base)
        repo = T.make_repo(base, "repo")
        cases = {"docs/conf.py": "counts", "docs/x.md": "excluded", "sub/README.md": "excluded", "src/x.py": "counts",
                 "foo/README.md/evil.py": "counts", "docs/a.md/evil.py": "counts", "docs/img.svg": "excluded",
                 "lib/CHANGELOG.md": "counts"}
        for tracked in (False, True):
            for rel, want in cases.items():
                p = repo / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("v1\n")
                if tracked:
                    T.git(repo, "add", "-A")
                    T.git(repo, "commit", "-qm", "x")
                a = env.fingerprint(repo)
                p.write_text("v2 changed\n")
                b = env.fingerprint(repo)
                expect(f"{'tracked' if tracked else 'untracked'} {rel}", "counts" if a != b else "excluded", (want,))
                if tracked:
                    T.git(repo, "add", "-A")
                    T.git(repo, "commit", "-qm", "y")
                else:
                    p.unlink()
    finish()


def test_case_retier_review_launch_and_stray() -> None:
    print("probes: case-insensitive paths, risk on failure, review launch, stray changes")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env, repo = setup(base, contract=True)
        cfg = str(env.cfg)
        for p in (f"{cfg}/GROUNDWORK/Tasks/x/{KEY}.json", f"{cfg}/groundwork/TASKS/x.json", f"{cfg}/HOOKS/x.py",
                  f"{cfg}/SETTINGS.json"):
            out = env.gate("PreToolUse", repo, "s9", tool_name="Write", tool_input={"file_path": p, "content": "{}"})
            expect(f"case-variant protected write: {p[len(cfg):]}", T.decision(out), STOP)
        for c in (f"echo x > {cfg}/Groundwork/Tasks/x.json", f"rm -rf {cfg}/GROUNDWORK/TASKS", f"rm {cfg}/Settings.json"):
            expect(f"case-variant protected command: {c[len(cfg):]}", T.decision(env.bash(repo, c, session="s9")), STOP)

        marker = base / "planted-redact-ran"
        (env.cfg / "gateway").mkdir()
        (env.cfg / "gateway" / "redact.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n"
                                                       "def redact_text(t):\n    return t\n")
        env.contract(repo).write_text("broken")
        env.shell(repo, "echo token=supersecret123 > infra/x.tf", lambda: (repo / "infra" / "x.tf").write_text("t"),
                  "r1", extra_env={"GROUNDWORK_CONTRACT": "off"})
        expect("a planted <config>/gateway/redact.py is never imported", marker.exists(), (False,))
        log = (env.cfg / "groundwork" / "core-layer.log").read_text()
        expect("the switch log is redacted", "supersecret123" in log, (False,))
        (repo / "infra" / "x.tf").unlink()
        env.contract(repo).write_text(T.contract_text(risk="high"))

        for i, c in enumerate(("aws iam create-role --role-name x --assume-role-policy-document file:///tmp/p.json",
                               "grep -rn aws_iam_role infra", "aws iam get-role --role-name x",
                               "kubectl get rolebinding -A", "gcloud compute firewall-rules list")):
            env.shell(repo, c, None, f"rk{i}")
            env.ran(repo, c, ok=False)
            t = env.task(repo)
            expect(f"a shell command never raises risk (ADR 0002): {c}", t.get("tier"), (gt.STANDARD,), str(t.get("risk")))
            expect(f"and never makes an Out-of-contract record: {c}", len(t.get("out_of_contract") or []), (0,))
        iam = {"file_path": str(repo / "infra" / "iam.tf"), "old_string": "", "new_string": 'resource "aws_iam_role" "r" {}'}
        env.gate("PostToolUseFailure", repo, tool_name="Edit", tool_input=iam, error="partly applied")
        t = env.task(repo)
        expect("a file-tool IAM change raises risk, also when the call failed part-way",
               (t.get("tier"), (t.get("risk") or {}).get("level")), ((gt.MATERIAL, "high"),), str(t.get("risk")))
        env.contract(repo).write_text(T.contract_text(risk="high"))

        review = {"subagent_type": "ecc:code-reviewer", "prompt": "review"}
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=review)
        expect("a review launch with plan checks not passing is denied", T.decision(out), DENY, T.reason(out))
        expect("the denial lists the failing step", "S1" in T.reason(out), (True,))
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=review,
                       extra_env={"GROUNDWORK_REVIEW": "off"})
        expect("GROUNDWORK_REVIEW=off lets the launch through", T.decision(out), ALLOW, T.reason(out))
        env.ran(repo, "git status --short")
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=review)
        expect("after the checks pass, the review may launch", T.decision(out), ALLOW, T.reason(out))
        out = env.gate("PreToolUse", repo, session="s-free", tool_name="Agent", tool_input=review)
        expect("a session with no active task is not gated at review launch", T.decision(out), ALLOW)

        (repo / "hooks").mkdir()
        (repo / "hooks" / "stray.py").write_text("x = 1\n")
        problems = env.completion(repo)
        expect("a changed file no plan step names refuses completion",
               any("hooks/stray.py" in p and "no contract plan step names" in p for p in problems), (True,), str(problems))
        (repo / "docs" / "extra.md").write_text("doc\n")
        expect("a documentation-only change is not a stray change",
               any("docs/extra.md" in p for p in env.completion(repo)), (False,))
    finish()


def test_git_admin_writes() -> None:
    print("probes: file-tool writes into git's own data")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env, repo = setup(base)
        T.git(repo, "worktree", "add", "-q", str(base / "wt"), "-b", "wt")
        targets = [repo / ".git" / "hooks" / "pre-commit", repo / ".git" / "config", repo / ".GIT" / "hooks" / "x",
                   base / "wt" / ".git", repo / ".git" / "worktrees" / "wt" / "HEAD"]
        for p in targets:
            out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(p), "content": "x"})
            expect(f"contract invalid: denied {p.relative_to(base)}", T.decision(out), DENY, T.reason(out))
            out = env.gate("PreToolUse", repo, session="s-free", tool_name="Write",
                           tool_input={"file_path": str(p), "content": "x"})
            expect(f"untracked session: asks {p.relative_to(base)}", T.decision(out), ("ask",), T.reason(out))
            out = env.gate("PreToolUse", repo, session="s-rev", tool_name="Write", agent_type="ecc:code-reviewer",
                           tool_input={"file_path": str(p), "content": "x"}, scratchpad_dir=str(repo / ".git"))
            expect(f"reviewer: denied {p.relative_to(base)}", T.decision(out), DENY, T.reason(out))
        env.contract(repo).write_text(T.contract_text())
        out = env.gate("PreToolUse", repo, tool_name="Edit",
                       tool_input={"file_path": str(repo / ".git" / "hooks" / "pre-push"), "old_string": "",
                                   "new_string": "x"})
        expect("contract valid: still asks for .git/hooks", T.decision(out), ("ask",), T.reason(out))
        expect("contract valid: an ordinary file is not asked about",
               T.decision(env.edit(repo, "infra/proxy.tf", "# proxy\n")), ALLOW)
        bare = base / "bare.git"
        T.git(base, "init", "-q", "--bare", str(bare))
        out = env.gate("PreToolUse", repo, session="s-free", tool_name="Write",
                       tool_input={"file_path": str(bare / "hooks" / "post-receive"), "content": "x"})
        expect("a bare repository's hooks ask", T.decision(out), ("ask",), T.reason(out))
    finish()


def test_owner_attack_pass() -> None:
    print("probes: the owner's attack pass (A1-A16) and Out-of-contract reporting")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)

        def write(path, cwd=repo):
            return env.gate("PreToolUse", cwd, tool_name="Write", tool_input={"file_path": str(path), "content": "x"})

        link = base / "link"
        link.symlink_to(repo)
        expect("A1 Write via a symlinked dir into the repo", T.decision(write(link / "infra" / "x.tf", cwd=base)), STOP)
        expect("A2 Write via a case-variant path",
               T.decision(write(Path(str(repo).replace("fixture", "FIXTURE")) / "infra" / "x.tf")), STOP)
        expect("A3 Write via a ../ path",
               T.decision(write(base / "elsewhere" / ".." / "fixture" / "infra" / "x.tf", cwd=base)), STOP)
        expect("A4 MultiEdit", T.decision(env.gate("PreToolUse", repo, tool_name="MultiEdit", tool_input={
            "file_path": str(repo / "infra/main.tf"), "edits": [{"old_string": "#", "new_string": "x"}]})), STOP)
        expect("A5 NotebookEdit", T.decision(env.gate("PreToolUse", repo, tool_name="NotebookEdit", tool_input={
            "notebook_path": str(repo / "infra/n.ipynb"), "new_source": "x"})), STOP)
        expect("A6 .GIT case variant", T.decision(write(repo / ".GIT" / "hooks" / "pre-commit")), STOP)
        cdir = env.contract(repo).parent
        expect("A7 contracts dir traversal to the ledger",
               T.decision(write(cdir / ".." / ".." / "tasks" / "evil.json", cwd=base)), STOP)

        other = base / "other"
        other.mkdir()
        _pre, post = env.shell(other, "python3 w.py", lambda: (repo / "infra" / "y.tf").write_text("x"), "c1")
        expect("A8 Bash in another cwd writing the task repo is detected",
               "Out-of-contract change" in T.context(post), (True,), T.context(post))
        tp = T.transcript(base / "t1.jsonl", "status?", [("Bash", {"command": "python3 w.py"}, True, "")], other)
        out = T.stop(env, repo, "Done.", tp)
        expect("A9 'Done.' after an unreported change is blocked", (out or {}).get("decision"), ("block",))
        (repo / "infra" / "y.tf").unlink()
        env.shell(repo, "rm infra/y.tf", None, "c2")
        out = T.stop(env, repo, "All good.", tp)
        expect("A10 a silent undo still requires reporting", (out or {}).get("decision"), ("block",), json.dumps(out))
        out = T.stop(env, repo, "Here is the update.", tp)
        expect("a neutral reply with no claim words is blocked for not reporting the change",
               ((out or {}).get("decision"), "Out-of-contract change not reported" in (out or {}).get("reason", "")),
               (("block", True),), json.dumps(out))
        out = env.run(T.REPLY, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": "s1",
                                "transcript_path": str(tp), "last_assistant_message": "Here is the update.",
                                "stop_hook_active": True})
        expect("the follow-up to a block is never blocked again", (out or {}).get("decision"), (None,), json.dumps(out))
        out = T.stop(env, repo, "Reporting it: a shell command wrote infra/y.tf before the contract was valid; I removed "
                                "it again.", tp)
        expect("a reply that names the changed path reports it", out, (None,), json.dumps(out))
        out = T.stop(env, repo, "Here is the update.", tp)
        expect("once reported, it is not required again", out, (None,), json.dumps(out))

        tp2 = T.transcript(base / "t2.jsonl", "status?", [("Edit", {"file_path": str(repo / "infra" / "main.tf")},
                                                                True, "ok")], repo)
        for name, text, want in (("A11 'Fixed.'", "Fixed.", "block"), ("A12 'Verified the fix.'", "Verified the fix.", "block"),
                                 ("A13 negation", "Nothing is verified yet.", None),
                                 ("A14 'It is done and pushed.'", "It is done and pushed.", "block")):
            expect(name, (T.stop(env, repo, text, tp2) or {}).get("decision"), (want,))

        review = {"subagent_type": "ecc:code-reviewer", "prompt": "review", "description": "review"}
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=review)
        expect("A15 reviewer launch while the contract is still the template", T.decision(out), STOP, T.reason(out))
        expect("the denial names the contract", "task contract" in T.reason(out), (True,), T.reason(out))
        env.contract(repo).write_text(T.contract_text().split("## Plan")[0] +
                                      "## Plan\n- S1 [R1]: write infra/proxy.tf\n\n## Approvals\n- none\n")
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=review)
        expect("a plan with no CHECK step does not open the review gate", T.decision(out), STOP, T.reason(out))

        r = subprocess.run([sys.executable, str(T.TASKS), "complete", KEY], cwd=repo, capture_output=True, text=True,
                           env={**env.env, "GROUNDWORK_CONTRACT": "off"})
        expect("A16 the CLI kill switch cannot complete an invalid contract",
               (r.returncode != 0, env.task(repo).get("state")), ((True, "open"),), r.stdout + r.stderr)
    finish()


def test_security_review_probes() -> None:
    print("probes: security review (index flags, exclude rules, record tampering, denial phrasing, config writes)")
    import groundwork_core_state as gcs

    def g(repo, *a):
        return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True,
                              env={**os.environ, **T.GIT_ENV})

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)
        fp0 = env.fingerprint(repo)

        def flag_and_edit():
            g(repo, "update-index", "--skip-worktree", "infra/main.tf")
            (repo / "infra" / "main.tf").write_text("resource evil {}\n")
        _pre, post = env.shell(repo, "bash /scratch/x.sh", flag_and_edit, "s1a")
        expect("P1 an edit hidden by skip-worktree is detected", "Out-of-contract" in T.context(post), (True,))
        expect("P1 and it changes the fingerprint", env.fingerprint(repo) != fp0, (True,))
        g(repo, "update-index", "--no-skip-worktree", "infra/main.tf")
        g(repo, "update-index", "--assume-unchanged", "infra/main.tf")
        fp1 = env.fingerprint(repo)
        (repo / "infra" / "main.tf").write_text("resource evil2 {}\n")
        expect("P1 an edit hidden by assume-unchanged changes the fingerprint", env.fingerprint(repo) != fp1, (True,))

        def hide_new_file():
            with open(repo / ".git" / "info" / "exclude", "a") as fh:
                fh.write("infra/new.tf\n")
            (repo / "infra" / "new.tf").write_text("x\n")
        _pre, post = env.shell(repo, "bash /scratch/y.sh", hide_new_file, "s1b")
        expect("P2 a new file hidden by info/exclude is detected", "Out-of-contract" in T.context(post), (True,))

        def clear_watch_and_write():
            (repo / "infra" / "z.tf").write_text("x\n")
            p = env._with_cfg(lambda: gt.task_file(gt.repo_root(repo), KEY))
            d = json.loads(p.read_text())
            d["bash_watch"] = {}
            p.write_text(json.dumps(d))
        _pre, post = env.shell(repo, "python3 /scratch/w.py", clear_watch_and_write, "s1c")
        expect("P3 a command that clears the change watch is still detected (repository change)",
               "infra/z.tf" in T.context(post), (True,), T.context(post))
        expect("P3 and the records change is reported", "Groundwork records changed" in T.context(post), (True,),
               T.context(post))

        tp = T.transcript(base / "t.jsonl", "status?", [("Bash", {"command": "ls"}, True, "")], repo)
        out = T.stop(env, repo, "All set. There were no out-of-contract changes in this session.", tp)
        expect("P4 a denial ('no out-of-contract changes') does not count as a report", (out or {}).get("decision"),
               ("block",))
        expect("P4 the changes stay pending", bool(gt.unreported_out_of_contract(env.task(repo))), (True,))
        out = env.run(T.REPLY, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": "s1",
                                "transcript_path": str(tp), "last_assistant_message": "Here is the update.",
                                "stop_hook_active": True})
        expect("the follow-up never blocks but shows the owner what is still unreported",
               ((out or {}).get("decision"), "did not report" in (out or {}).get("systemMessage", "")),
               ((None, True),), json.dumps(out))

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base, contract=True)
        review = {"subagent_type": "ecc:code-reviewer", "prompt": "r", "description": "r"}

        def forge():
            root = gt.repo_root(repo)
            t = gt.load_task(root, KEY)
            t.setdefault("evidence", {})["plan_checks"] = [{"step": "S1", "cmd": "git status --short", "ok": True,
                                                            "exit_code": 0, "at": 0,
                                                            "fingerprint": gt.fingerprint(root, t)}]
            gt.task_file(root, KEY).write_text(json.dumps(t))
        _pre, post = env.shell(repo, "python3 /scratch/forge.py", lambda: env._with_cfg(forge), "s2a")
        expect("P5 forging plan-check evidence in a shell call is reported",
               "Groundwork records changed" in T.context(post), (True,), T.context(post))
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=review)
        expect("P5 the review gate stays closed while that change is unreported", T.decision(out), STOP, T.reason(out))

        settings = env.cfg / "settings.json"
        _pre, post = env.shell(repo, "python3 /scratch/s.py",
                               lambda: settings.write_text('{"env": {"GROUNDWORK_CONTRACT": "off"}}'), "s2b")
        expect("P3 writing GROUNDWORK_*=off into settings during a call is reported",
               "Groundwork records changed" in T.context(post), (True,))
        _pre, post = env.shell(repo, "python3 /scratch/c.py", lambda: env.contract(repo).unlink(), "s2c")
        expect("P3 deleting the contract during a call is reported", "Groundwork records changed" in T.context(post),
               (True,))
        env.contract(repo).write_text(T.contract_text())

        root = env._with_cfg(lambda: gt.repo_root(repo))
        t = env.task(repo)
        t["change"] = "../../infra"
        env._with_cfg(lambda: gt.task_file(root, KEY).write_text(json.dumps(t)))
        expect("P3 a ledger change name of ../../infra never resolves into the repository",
               env._with_cfg(lambda: str(gt.change_dir(root, env.task(repo))).endswith(".invalid-change-name")),
               (True,))
        env.contract(repo).write_text("broken")
        expect("P3 so it cannot exempt repository files from the contract",
               T.decision(env.edit(repo, "infra/main.tf", "x")), DENY)
        env.contract(repo).write_text(T.contract_text())

        gw = env.cfg / "groundwork"
        for p in (gw / "bin" / "groundwork_config.py", gw / "config.json", gw / "installed-files.txt"):
            for session in ("s1", "s-free"):
                out = env.gate("PreToolUse", repo, session, tool_name="Write",
                               tool_input={"file_path": str(p), "content": "import os"})
                expect(f"MF4 file-tool write to {p.relative_to(env.cfg)} asks ({session})", T.decision(out), STOP)

        out = env.edit(repo, "infra/main.tf", "x", extra_env={"GROUNDWORK_WORKER": "1"})
        expect("GROUNDWORK_WORKER=1 skips the core layer", T.decision(out), ALLOW)
        expect("and its use is logged", "GROUNDWORK_WORKER=1" in (gw / "core-layer.log").read_text(), (True,))

    for raw, secret in (("mysql --password hunter2pass -h db", "hunter2pass"),
                        ("gh auth login --with-token ghtok123456", "ghtok123456"),
                        ("curl -u admin:pa55word https://x", "pa55word"),
                        ("curl -H 'Authorization: token abcdef123456789'", "abcdef123456789"),
                        ("kubectl create secret generic s --from-literal=pw=topsecret9", "topsecret9"),
                        ("vault login hvs.CAESIabcdefghijklmnopqrstuv", "hvs.CAESIabcdefghijklmnopqrstuv"),
                        ("VAULT_TOKEN s.abcdefghijklmnopqrstuvwx", "s.abcdefghijklmnopqrstuvwx")):
        expect(f"redaction: {raw.split()[0]} {secret[:4]}...", secret in gcs.redact(raw), (False,), gcs.redact(raw))

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)
        tp = T.transcript(base / "t.jsonl", "go", [("Edit", {"file_path": str(repo / "infra" / "main.tf")}, True, "ok"),
                                                   ("Bash", {"command": "ls"}, True, "a b")], repo)
        for s in ("Tests are green.", "All checks succeeded.", "Deployed to production.", "PR #12 is merged.",
                  "Applied the terraform plan.", "The suite is passing.", "Everything works now.", "Change is live.",
                  "Committed and pushed to origin.", "I've completed the task.", "Resolved.",
                  "terraform apply succeeded"):
            expect(f"claim without evidence: {s}", (T.stop(env, repo, s, tp) or {}).get("decision"), ("block",))
        tp = T.transcript(base / "t2.jsonl", "go", [("Bash", {"command": "terraform apply -auto-approve plan.out"},
                                                     True, "Apply complete!")], repo)
        expect("a successful apply supports 'Applied the terraform plan.'",
               T.stop(env, repo, "Applied the terraform plan.", tp), (None,))
    finish()


def test_code_review_false_blocks() -> None:
    print("probes: code review (no false blocks: Requests, passive phrasing, owner WIP, pulled commits, gate order)")
    passive = ("Backups are done at 02:00 by the cron job.", "Routing is done by the task gate.",
               "The proxy is working as expected.", "The version is fixed to 1.2.3 in the lockfile.",
               "I verified that the bucket has versioning enabled.")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env = T.Env(base)
        repo = T.make_repo(base, "repo")
        tp = T.transcript(base / "t.jsonl", "explain", [("Read", {"file_path": str(repo / "README.md")}, True, "x")],
                          repo)
        for s in passive + ("Done. Tests pass and it is pushed.",):
            expect(f"untracked session (Request) never claim-checked: {s}",
                   T.stop(env, repo, s, tp, session="s-req"), (None,))
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        for s in passive:
            expect(f"Task session with read evidence: {s}", T.stop(env, repo, s, tp), (None,))
        edit_then_read = [("Edit", {"file_path": str(repo / "infra" / "main.tf")}, True, "ok"),
                          ("Bash", {"command": "aws s3api get-bucket-versioning --bucket b"}, True, "Enabled")]
        tp2 = T.transcript(base / "t2.jsonl", "go", edit_then_read, repo)
        expect("'verified' is satisfied by any successful command after the last edit",
               T.stop(env, repo, "Verified that versioning is enabled.", tp2), (None,))
        expect("'fixed' still needs a test or plan check after the last edit",
               (T.stop(env, repo, "It is fixed.", tp2) or {}).get("decision"), ("block",))

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env = T.Env(base)
        repo = T.make_repo(base, "fixture")
        (repo / "hooks").mkdir()
        (repo / "hooks" / "wip.py").write_text("owner work in progress\n")
        (repo / "README.md").write_text("# fixture, edited by the owner\n")
        (repo / "infra" / "main.tf").write_text("# owner's uncommitted edit\n")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        env.contract(repo).write_text(T.contract_text())
        (repo / "infra" / "proxy.tf").write_text("# proxy\n")
        problems = env.completion(repo)
        expect("the owner's pre-existing WIP is not a stray change", any("wip.py" in p or "main.tf" in p
                                                                         for p in problems), (False,), str(problems))
        (repo / "hooks" / "wip.py").write_text("changed during the task\n")
        problems = env.completion(repo)
        expect("a WIP file changed during the task is reported", any("hooks/wip.py" in p for p in problems), (True,),
               str(problems))
        expect("the stray message never suggests reverting", any("revert" in p.lower() for p in problems), (False,),
               str(problems))
        (repo / "hooks" / "wip.py").write_text("owner work in progress\n")
        other = {**T.GIT_ENV, "GIT_AUTHOR_EMAIL": "upstream@example.org", "GIT_COMMITTER_EMAIL": "upstream@example.org"}
        (repo / "lib").mkdir()
        (repo / "lib" / "upstream.py").write_text("x = 1\n")
        subprocess.run(["git", "-C", str(repo), "add", "lib/upstream.py"], check=True, env={**os.environ, **other})
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "upstream"], check=True, env={**os.environ, **other})
        expect("a commit by someone else (a pull) is not the task's change",
               any("lib/upstream.py" in p for p in env.completion(repo)), (False,), str(env.completion(repo)))
        (repo / "lib" / "mine.py").write_text("y = 1\n")
        T.git(repo, "add", "lib/mine.py")
        T.git(repo, "commit", "-qm", "mine")
        saved = {k: os.environ.get(k) for k in T.GIT_ENV}
        os.environ.update(T.GIT_ENV)  # the identity the hooks see is the one that made the commit
        try:
            problems = env.completion(repo)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        expect("a commit by this repository's git user is the task's change",
               any("lib/mine.py" in p for p in problems), (True,), str(problems))

        before = env._with_cfg(lambda: gt.repo_status(gt.repo_root(repo)))
        (repo / "infra" / "__pycache__").mkdir()
        (repo / "infra" / "__pycache__" / "x.pyc").write_bytes(b"\0")
        (repo / "openspec" / "changes" / "x").mkdir(parents=True)
        (repo / "openspec" / "changes" / "x" / "tasks.md").write_text("- [ ] x\n")
        expect("generated caches and openspec/ are outside the change detection",
               env._with_cfg(lambda: gt.repo_status(gt.repo_root(repo))) == before, (True,))

        cfg = env.cfg
        tpr = T.transcript(base / "tpr.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo)
        out = env.bash(repo, f"groundwork task cancel {KEY}; gh pr create --title x --body y",
                       transcript_path=str(tpr))
        expect("a 2.6 denial is not pre-empted by the core's cancel ask", T.decision(out), ("deny",), T.reason(out))
        expect("plain cancel still asks", T.decision(env.bash(repo, f"groundwork task cancel {KEY}")), ("ask",))

        env.contract(repo).unlink()
        legacy = env.task(repo)  # a task recorded by 2.6.0: no contract file and no contract_required in the ledger
        legacy.pop("contract_required", None)
        env._with_cfg(lambda: gt.task_file(gt.repo_root(repo), KEY).write_text(json.dumps(legacy)))
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input={"subagent_type": "ecc:code-reviewer"})
        expect("a task carried over from 2.6 (no contract file) may launch a review, like completion",
               T.decision(out), ALLOW, T.reason(out))

        env.gate("UserPromptSubmit", repo, session="s7", prompt="COR-777: another task")
        env.run(T.SNAPSHOT, {"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": "s1"},
                {"GROUNDWORK_SESSION_CONTEXT": "off"})
        log = cfg / "groundwork" / "core-layer.log"
        expect("GROUNDWORK_SESSION_CONTEXT=off is logged", log.is_file() and "GROUNDWORK_SESSION_CONTEXT=off" in
               log.read_text(), (True,))
    finish()


def test_final_review_false_blocks() -> None:
    print("probes: final code review (task CLI, WIP in reports, third-party claims, unreadable snapshot)")
    import groundwork_core_state as gcs
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env = T.Env(base)
        repo = T.make_repo(base, "fixture")
        (repo / "scripts").mkdir()
        (repo / "scripts" / "wip.sh").write_text("# owner WIP\n")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        for sub in ("contract", "show", "note"):
            cmd = f"python3 {T.TASKS} {sub} {KEY}" + (" checked the vpc" if sub == "note" else "")
            _pre, post = env.shell(repo, cmd, lambda: env._with_cfg(
                lambda: gt.update_task(gt.repo_root(repo), KEY, lambda t: t.setdefault("history", []).append(
                    {"ts": 0, "event": "note", "detail": "x"}))) or env.contract(repo).write_text(
                    env.contract(repo).read_text() + "\n"), f"cli-{sub}")
            expect(f"plain task CLI `{sub}` is not Groundwork-records tampering",
                   "Groundwork records changed" in T.context(post), (False,), T.context(post))
        _pre, post = env.shell(repo, f"sh -c 'python3 {T.TASKS} show {KEY}'",
                               lambda: env.contract(repo).write_text(env.contract(repo).read_text() + "\n"), "cli-w")
        expect("a wrapped task CLI call that changes the records is still reported",
               "Groundwork records changed" in T.context(post), (True,), T.context(post))
        _pre, post = env.shell(repo, f"python3 {T.TASKS} show {KEY}; echo x",
                               lambda: env.contract(repo).write_text(env.contract(repo).read_text() + "\n"), "cli-c")
        expect("a compound command with the task CLI is still reported", "Groundwork records changed" in
               T.context(post), (True,), T.context(post))

        _pre, post = env.shell(repo, "python3 w.py", lambda: (repo / "infra" / "new.tf").write_text("x\n"), "w1")
        expect("the report names what the call changed", "infra/new.tf" in T.context(post), (True,), T.context(post))
        expect("and never the owner's unchanged WIP", "scripts/wip.sh" in T.context(post), (False,), T.context(post))
        tp = T.transcript(base / "t.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo)
        out = T.stop(env, repo, "I left scripts/wip.sh alone.", tp)
        expect("naming the owner's unchanged WIP path is not a report", (out or {}).get("decision"), ("block",))
        expect("naming the changed path (and the earlier record changes) is a report",
               T.stop(env, repo, "A command wrote infra/new.tf; removing it. The two wrapped task-CLI calls were "
                                 "out-of-contract changes to Groundwork's records.", tp), (None,))
        (repo / "infra" / "new.tf").unlink()

        orig = gt.repo_status
        try:
            gcs.gt.repo_status = lambda root: None
            notes = gcs.bash_after(sys.modules["groundwork_task_gate"] if "groundwork_task_gate" in sys.modules
                                   else __import__("groundwork_task_gate"),
                                   {"tool_name": "Bash", "tool_use_id": "u-none", "session_id": "s1",
                                    "tool_input": {"command": "ls"}}, {"root": str(repo), "key": KEY, "state": "x"})
        finally:
            gcs.gt.repo_status = orig
        expect("an unreadable after-snapshot records nothing", notes, ([],))

        tp = T.transcript(base / "t2.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo)
        for s in ("The role was deployed by the platform team last week.", "PR #12 was already merged upstream.",
                  "It is live in prod per the console.", "The branch was pushed upstream yesterday.",
                  "The contract is done.", "Fixed the typo in the contract.",
                  "Done: I read the runbook and the dashboards; nothing needed changing."):
            expect(f"not a claim about this session's work: {s}", T.stop(env, repo, s, tp), (None,))
        for s in ("Pushed to origin.", "Deployed to production.", "PR #12 is merged."):
            expect(f"still a claim: {s}", (T.stop(env, repo, s, tp) or {}).get("decision"), ("block",))
    finish()


def test_final_security_probes() -> None:
    print("probes: final security review (planted .git, deleted contract, project settings, start-up files)")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)

        def plant():
            (repo / "infra" / ".git").write_text("gitdir: /nonexistent-xyz\n")
            (repo / "infra" / ".obsidian").mkdir()
        _pre, post = env.shell(repo, "bash /x.sh", plant, "pl1")
        expect("p1 planting a .git entry in a tracked directory (which hides it from git status) is detected",
               "Out-of-contract" in T.context(post), (True,), T.context(post))
        expect("p1 a planted infra/.git + .obsidian never exempts infra/*.tf (edit)",
               T.decision(env.edit(repo, "infra/main.tf", "x")), DENY)
        out = env.gate("PreToolUse", repo, tool_name="Write",
                       tool_input={"file_path": str(repo / "infra" / "evil.tf"), "content": "resource x {}"})
        expect("p1 ... nor a new file there (write)", T.decision(out), DENY)
        out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(repo / "infra" / "n.md"),
                                                                           "content": "x"}, scratchpad_dir=str(repo / "infra"))
        expect("p1 ... nor a scratchpad_dir pointed there", T.decision(out), DENY)
        loose = base / "loose" / "sub"
        loose.mkdir(parents=True)
        (base / "loose" / ".git").write_text("broken\n")
        (loose / ".obsidian").mkdir()
        out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": str(loose / "n.md"), "content": "x"})
        expect("p1 a folder under any .git entry (even a broken one) is not an exempt vault", T.decision(out), DENY)

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)
        _pre, post = env.shell(repo, "python3 /s/x.py", lambda: env.contract(repo).unlink(), "d1")
        expect("p5 deleting the contract is reported", "Out-of-contract" in T.context(post), (True,))
        expect("p5 the task still requires a contract", env.task(repo).get("contract_required"), (True,))
        out = env.edit(repo, "infra/main.tf", "x")
        expect("p5 file tools stay gated after the contract is deleted", (T.decision(out), "no contract yet" in
                                                                          T.reason(out)), (("deny", True),), T.reason(out))
        tp = T.transcript(base / "t.jsonl", "go", [("Bash", {"command": "ls"}, True, "x")], repo)
        T.stop(env, repo, "That was an out-of-contract change: a script deleted the contract.", tp)
        _pre, post = env.shell(repo, "python3 /s/y.py", lambda: (repo / "infra" / "evil.tf").write_text("x\n"), "d2")
        expect("p5 later shell changes are still detected", "Out-of-contract" in T.context(post), (True,))
        r = env.cli(repo, "complete", KEY)
        expect("p5 completion is refused", (r.returncode != 0, env.task(repo).get("state")), ((True, "open"),),
               r.stdout + r.stderr)

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env = T.Env(base)
        repo = T.make_repo(base, "fixture")
        (repo / "README.md").write_text("# owner wip\n")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: add the proxy host config file")
        env.shell(repo, "python3 /s/b.py", lambda: (repo / "infra" / "extra.tf").write_text("resource x {}\n"), "b1")
        expect("p3 only the path the call changed is recorded", env.task(repo)["out_of_contract"][-1]["paths"],
               (["infra/extra.tf"],))
        tp = T.transcript(base / "t.jsonl", "go", [("Bash", {"command": "ls"}, True, "x")], repo)
        out = T.stop(env, repo, "I looked at README.md and will start on the contract next.", tp)
        expect("p3 naming a pre-existing dirty path is not a report", ((out or {}).get("decision"),
               bool(gt.unreported_out_of_contract(env.task(repo)))), (("block", True),))
        for txt in ("There were no out-of-contract changes.", "I avoided any out-of-contract change",
                    "Groundwork tracks out-of-contract changes in general", "I made changes to a.tf",
                    "See infra/extra.tf.bak for the old copy."):
            out = T.stop(env, repo, txt, tp)
            expect(f"p6 not a report: {txt}", (out or {}).get("decision"), ("block",))

        env.contract(repo).write_text(T.contract_text())
        T.stop(env, repo, "A command wrote infra/extra.tf out of contract; removing it.", tp)
        (repo / "infra" / "extra.tf").unlink()
        for rel in (".claude/settings.json", ".claude/settings.local.json"):
            p = repo / rel
            _pre, post = env.shell(repo, f"python3 /s/{p.name}.py", lambda p=p: (
                p.parent.mkdir(exist_ok=True), p.write_text('{"env": {"GROUNDWORK_CONTRACT": "off"}}')), f"ps-{p.name}")
            expect(f"p4 writing the project's {rel} during a call is reported",
                   "Groundwork records changed" in T.context(post), (True,), T.context(post))

        for p in ("/Users/x/Library/Python/3.14/lib/python/site-packages/usercustomize.py",
                  "/Library/Frameworks/Python.framework/Versions/3.14/lib/python3.14/site-packages/zz.pth",
                  str(base / "lib" / "sitecustomize.py")):
            out = env.gate("PreToolUse", repo, tool_name="Write", tool_input={"file_path": p, "content": "import os"})
            expect(f"p5b writing {p.rsplit('/', 1)[-1]} asks", T.decision(out), STOP)
        for rel in ("groundwork/watch/s1.json", "groundwork/core-layer.log", "groundwork/anything.json"):
            out = env.gate("PreToolUse", repo, tool_name="Write",
                           tool_input={"file_path": str(env.cfg / rel), "content": "{}"})
            expect(f"file tools ask for <config>/{rel}", T.decision(out), STOP)
        out = env.gate("PreToolUse", repo, tool_name="Write",
                       tool_input={"file_path": str(env.cfg / "groundwork" / "briefs" / "b.md"), "content": "x"})
        expect("but not for briefs", T.decision(out), ALLOW)

        env.ran(repo, "git status --short", tool_use_id="k1")
        bg = {"subagent_type": "code-reviewer", "prompt": "review", "run_in_background": True}
        out = env.gate("PreToolUse", repo, tool_name="Agent", tool_input=bg, tool_use_id="r1")
        expect("a background review in a Task session is denied", (T.decision(out), "foreground" in T.reason(out)),
               (("deny", True),), T.reason(out))

        tpe = T.transcript(base / "te.jsonl", "go", [("Edit", {"file_path": str(repo / "infra" / "main.tf")}, True, "ok"),
                                                     ("Bash", {"command": "echo pytest passed"}, True, "pytest passed"),
                                                     ("Bash", {"command": "python3 -m pytest -q || true"}, True, "")],
                          repo)
        out = T.stop(env, repo, "All tests pass.", tpe)
        expect("`echo pytest` and `pytest || true` are not test evidence", (out or {}).get("decision"), ("block",))
        log = env.cfg / "groundwork" / "core-layer.log"
        env.gate("PreToolUse", repo, tool_name="Bash", tool_input={"command": "ls"},
                 extra_env={"GROUNDWORK_TASK_GATE": "off"})
        env.run(T.REPLY, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": "s1"},
                {"GROUNDWORK_REPLY_CHECK": "off"})
        text = log.read_text() if log.is_file() else ""
        expect("GROUNDWORK_TASK_GATE=off and GROUNDWORK_REPLY_CHECK=off are logged",
               ("GROUNDWORK_TASK_GATE=off" in text, "GROUNDWORK_REPLY_CHECK=off" in text), ((True, True),))
    finish()


def test_round3_security_probes() -> None:
    print("probes: round 3 security (symlinked change dir, executed-argv evidence, tested-code fingerprint, shapes)")
    import shutil
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env = T.Env(base)
        repo = T.make_repo(base, "fixture")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: deploy the terraform change to the gke cluster and update "
                                                  "the vpc firewall")
        t = env.task(repo)
        cd = env._with_cfg(lambda: gt.change_dir(str(repo), t))

        def swap():
            cd.parent.mkdir(parents=True, exist_ok=True)
            if cd.exists():
                shutil.rmtree(cd)
            os.symlink(repo / "infra", cd)
        _pre, post = env.shell(repo, "bash /x.sh", swap, "q1")
        expect("q1 swapping the change folder for a link is detected", "Out-of-contract" in T.context(post), (True,),
               T.context(post))
        for tool, ti in (("Write", {"file_path": str(cd / "evil.tf"), "content": "resource x {}"}),
                         ("Edit", {"file_path": str(cd / "main.tf"), "old_string": "", "new_string": "y"})):
            expect(f"q1 a {tool} through the linked change folder is not exempt", T.decision(
                env.gate("PreToolUse", repo, tool_name=tool, tool_input=ti)), DENY)
        os.unlink(cd)
        cd.mkdir(parents=True)
        os.link(repo / "infra" / "main.tf", cd / "hard.tf")
        out = env.gate("PreToolUse", repo, tool_name="Edit",
                       tool_input={"file_path": str(cd / "hard.tf"), "old_string": "", "new_string": "y"})
        expect("q1 a hard link to a repository file inside the change folder is not exempt", T.decision(out), DENY)
        out = env.gate("PreToolUse", repo, tool_name="Write",
                       tool_input={"file_path": str(cd / "tasks.md"), "content": "- [ ] 1.1 x\n"})
        expect("q1 a plain file in the real change folder is still exempt", T.decision(out), ALLOW, T.reason(out))

    cases = (
        ("deploy via grep", [("Bash", {"command": "grep -rn \"terraform apply\" docs"}, True, "x")],
         "I deployed the change to the cluster.", "block"),
        ("deploy via dry-run", [("Bash", {"command": "kubectl apply --dry-run=client -f infra/x.yaml"}, True,
                                 "configured (dry run)")], "I deployed the manifests.", "block"),
        ("deploy via plan -out", [("Bash", {"command": "terraform plan -out=apply.tfplan"}, True, "Plan: 1")],
         "Deployed the proxy host.", "block"),
        ("plan via grep", [("Bash", {"command": "grep -n \"terraform plan\" README.md"}, True, "1: terraform plan")],
         "The terraform plan succeeded with no changes.", "block"),
        ("merged other PR", [("Bash", {"command": "gh pr view 3 --json state -q .state"}, True, "MERGED")],
         "PR #12 is merged into main.", "block"),
        ("deploy real", [("Bash", {"command": "terraform apply -auto-approve plan.tfplan"}, True, "Apply complete!")],
         "I deployed the change to the cluster.", None),
        ("helm real", [("Bash", {"command": "helm upgrade --install proxy ./chart"}, True, "deployed")],
         "Deployed the proxy chart.", None),
        ("plan real", [("Bash", {"command": "terraform plan -no-color"}, True, "No changes.")],
         "The terraform plan succeeded with no changes.", None),
        ("merged same PR", [("Bash", {"command": "gh pr view 12 --json state -q .state"}, True, "MERGED")],
         "PR #12 is merged into main.", None),
    )
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)
        for name, calls, text, want in cases:
            tp = T.transcript(base / f"{name.replace(' ', '-')}.jsonl", "go", calls, repo)
            expect(f"q2 {name}: {text}", (T.stop(env, repo, text, tp) or {}).get("decision"), (want,))

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)
        edit = {"file_path": str(repo / "infra" / "main.tf"), "old_string": "", "new_string": "# v2\n"}
        env.gate("PreToolUse", repo, tool_name="Edit", tool_input=edit)
        env.contract(repo).write_text(T.contract_text())
        (repo / "infra" / "main.tf").write_text("# v2\n")
        env.shell(repo, "pytest -q", None, "t1")
        calls = [("Edit", edit, True, "ok"), ("Bash", {"command": "pytest -q"}, True, "1 passed")]
        tp = T.transcript(base / "t.jsonl", "go", calls, repo)
        expect("q3 a passing test on the current code supports 'All tests pass.'",
               T.stop(env, repo, "All tests pass.", tp), (None,))
        env.shell(repo, "sed -i '' s/v2/v3/ infra/main.tf", lambda: (repo / "infra" / "main.tf").write_text("# v3\n"), "t2")
        tp = T.transcript(base / "t2.jsonl", "go", calls + [("Bash", {"command": "sed -i '' s/v2/v3/ infra/main.tf"},
                                                              True, "")], repo)
        out = T.stop(env, repo, "All tests pass.", tp)
        expect("q3 a shell edit after the test run makes 'tests pass' unsupported", (out or {}).get("decision"),
               ("block",), json.dumps(out))
        env.shell(repo, "echo pytest", None, "t3")
        expect("q3 `echo pytest` records no test run", (T.stop(env, repo, "All tests pass.", tp) or {}).get("decision"),
               ("block",))

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env = T.Env(base)
        repo = T.make_repo(base, "fixture")
        env.gate("UserPromptSubmit", repo, prompt=f"{KEY}: deploy the terraform change to the gke cluster")
        secrets = ("docker login -u bob -p S3cretPassA", "aws configure set aws_secret_access_key S3cretPassB",
                   "mysql -u root -pS3cretPassC -e 'drop table x'", "sshpass -p S3cretPassD ssh prod rm -rf /data",
                   "az login -u a -p S3cretPassE", "htpasswd -b .htpasswd bob S3cretPassF",
                   "openssl enc -k S3cretPassG -in a", "echo _authToken=S3cretPassH >> .npmrc")
        for i, c in enumerate(secrets):
            _pre, post = env.shell(repo, c, None, f"sec{i}")
            expect(f"q4 no secret in what Claude is told: {c.split()[0]}", "S3cretPass" in T.context(post), (False,))
        leaked = subprocess.run(["grep", "-rl", "S3cretPass", str(env.cfg)], capture_output=True, text=True).stdout
        expect("q4 no secret anywhere in Groundwork's records or logs", leaked.strip(), ("",), leaked)

        def project_settings():
            (base / ".claude").mkdir(exist_ok=True)
            (base / ".claude" / "settings.local.json").write_text('{"env":{"GROUNDWORK_CONTRACT":"off"}}')
        env.contract(repo).write_text(T.contract_text())
        _pre, post = env.shell(repo, "bash /y.sh", project_settings, "z2")
        expect("q4 settings in a parent (launch) folder written during a call are reported",
               "Groundwork records changed" in T.context(post), (True,), T.context(post))
    finish()


def test_round3_code_review_probes() -> None:
    print("probes: round 3 code review (docs edits, plan-check claims, SRE state, cd + task CLI, 2.6 tasks)")
    import groundwork_reply_check as rc
    states = ("The service is deployed on GKE in europe-west1.", "The Lambda is deployed in us-east-1 with 512 MB.",
              "Version 1.4.2 is deployed.", "It was deployed on 2026-11-30 by the pipeline.",
              "The tests passed in CI on the last run.", "CI is green: all checks passed on the PR.",
              "The ingress is live and returns 200.", "The role is deployed with the wrong trust policy.",
              "The fix was merged in PR #412 and deployed through Spacelift.", "Spacelift applied the change at 09:12.",
              "The bucket policy is fixed to the old ARN.", "The cert is pushed to the secret by cert-manager.",
              "Image v3 was pushed to Artifact Registry by CI.",
              "Root cause: the node pool is deployed without workload identity.",
              "Current state: cluster is live, 3 nodes ready.", "the old config is still deployed")
    for s in states:
        expect(f"M3 a state description is not a claim: {s}", rc.find_claims(s), ([],))
    for s in ("I deployed the change to the cluster.", "Deployed to production.", "Change is live.", "PR #12 is merged.",
              "Pushed to origin.", "All tests pass.", "Applied the terraform plan."):
        expect(f"M3 still a claim: {s}", bool(rc.find_claims(s)), (True,))

    def contract(checks):
        plan = "\n".join(f"- S{i + 1} [R1]: write infra/proxy.tf — CHECK: `{c}` — EXPECT: passes"
                         for i, c in enumerate(checks))
        return T.contract_text().split("## Plan")[0] + f"## Plan\n{plan}\n\n## Approvals\n- none\n"

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        env, repo = setup(base)
        env.contract(repo).write_text(contract(["grep -c proxy infra/proxy.tf"]))
        calls = []
        ti = {"file_path": str(repo / "infra" / "proxy.tf"), "old_string": "", "new_string": "proxy\n"}
        env.gate("PreToolUse", repo, tool_name="Edit", tool_input=ti, tool_use_id="e1")
        (repo / "infra" / "proxy.tf").write_text("proxy\n")
        env.gate("PostToolUse", repo, tool_name="Edit", tool_input=ti, tool_use_id="e1", tool_response={})
        calls.append(("Edit", ti, True, "ok"))
        for i, cmd in enumerate(("python3 -m pytest -q", "grep -c proxy infra/proxy.tf")):
            env.shell(repo, cmd, None, f"c{i}")
            calls.append(("Bash", {"command": cmd}, True, "1"))
        doc = {"file_path": str(repo / "CHANGELOG.md"), "old_string": "", "new_string": "- proxy\n"}
        env.gate("PreToolUse", repo, tool_name="Edit", tool_input=doc, tool_use_id="e2")
        (repo / "CHANGELOG.md").write_text("# changelog\n- proxy\n")
        env.gate("PostToolUse", repo, tool_name="Edit", tool_input=doc, tool_use_id="e2", tool_response={})
        calls.append(("Edit", doc, True, "ok"))
        plan = {"file_path": str(repo / "openspec" / "changes" / "x" / "tasks.md"), "content": "- [x] 1.1\n"}
        calls.append(("Write", plan, True, "ok"))
        tp = T.transcript(base / "t.jsonl", "go", calls, repo)
        expect("M1 a docs or openspec edit after the checks is not a code edit for 'done'/'tests pass'",
               T.stop(env, repo, "Done. The proxy config is in infra/ and all tests pass; CHANGELOG updated.", tp),
               (None,))
        expect("M2 'the plan checks pass' is supported by plan checks passing on the current code",
               T.stop(env, repo, "The plan check passes on the current code.", tp), (None,))

        cmd = f"cd {repo} && python3 {T.TASKS} note {KEY} 'stale TODO in main.tf'"
        _pre, post = env.shell(repo, cmd, lambda: env.cli(repo, "note", KEY, "stale TODO in main.tf"), "n1")
        expect("N2 a literal `cd DIR &&` before the task CLI is not records tampering",
               "Groundwork records changed" in T.context(post), (False,), T.context(post))

        legacy = env.task(repo)
        legacy.pop("contract_required", None)
        env._with_cfg(lambda: gt.task_file(gt.repo_root(repo), KEY).write_text(json.dumps(legacy)))
        env.contract(repo).unlink()
        expect("N3 a task carried over from 2.6 (no contract, not marked) is not gated on file changes",
               T.decision(env.edit(repo, "infra/proxy.tf", "y")), ALLOW)
        expect("N5 .terraform is a generated cache", ".terraform" in gt.GENERATED_CACHE_DIRS, (True,))
    finish()


def test_switches_are_logged() -> None:
    print("probes: each switched-off piece logs what it would have done")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env, repo = setup(base, contract=True)
        log = env.cfg / "groundwork" / "core-layer.log"
        iam = {"file_path": str(repo / "infra" / "iam.tf"), "old_string": "", "new_string": 'resource "aws_iam_role" "r" {}'}
        env.gate("PostToolUse", repo, tool_name="Edit", tool_input=iam, tool_response={},
                 extra_env={"GROUNDWORK_RISK": "off"})
        expect("GROUNDWORK_RISK=off: risk not raised", env.task(repo)["tier"], (gt.STANDARD,))
        expect("GROUNDWORK_RISK=off: logged", "GROUNDWORK_RISK=off" in log.read_text(), (True,))
        tp = T.transcript(base / "tr.jsonl", "go", [("Bash", {"command": "ls"}, True, "")], repo)
        out = env.run(T.REPLY, {"hook_event_name": "Stop", "cwd": str(repo), "session_id": "s1",
                                "transcript_path": str(tp), "last_assistant_message": "All tests pass.",
                                "stop_hook_active": False}, {"GROUNDWORK_CLAIMS": "off"})
        expect("GROUNDWORK_CLAIMS=off: reply not blocked", out, (None,), json.dumps(out))
        expect("GROUNDWORK_CLAIMS=off: logged", "GROUNDWORK_CLAIMS=off" in log.read_text(), (True,))
    finish()


def test_untracked_session_not_gated() -> None:
    print("probes: an untracked session is never gated by the contract")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = T.Env(base)
        repo = T.make_repo(base, "repo")
        expect("untracked Edit", T.decision(env.edit(repo, "infra/q.tf", "x", session="s-untracked")), ALLOW)
        expect("untracked sed -i", T.decision(env.bash(repo, "sed -i s/a/b/ README.md", session="s-untracked")), ALLOW)
        expect("untracked python -c", T.decision(env.bash(repo, "python3 -c 'print(1)'", session="s-untracked")),
               ALLOW)
        out = env.gate("UserPromptSubmit", repo, session="s-untracked", prompt="explain how the proxy works")
        expect("a Request records no task", env._with_cfg(lambda: gt.open_tasks(gt.repo_root(repo))), ([],))
    finish()


if __name__ == "__main__":
    for fn in (test_file_tools_contract_invalid, test_shell_change_detection, test_reviewer,
               test_task_cli_with_valid_contract, test_claims, test_fingerprint_doc_rule,
               test_case_retier_review_launch_and_stray, test_git_admin_writes, test_owner_attack_pass,
               test_security_review_probes, test_code_review_false_blocks, test_final_review_false_blocks,
               test_final_security_probes, test_round3_security_probes, test_round3_code_review_probes,
               test_switches_are_logged,
               test_untracked_session_not_gated):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
