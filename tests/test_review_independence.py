#!/usr/bin/env python3
"""Regression cases for review independence (openspec/changes/harden-autonomy-evidence-review).

A review clears the MATERIAL Stop gate only when a reviewer subagent's own result names the current
content fingerprint. Run directly: python3 tests/test_review_independence.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_hooks import (HOOKS, REVIEW_HOOK, check, git, make_repo, repo_fp, run_hook,  # noqa: E402
                        write_review_events, write_tasks)
import test_hooks  # noqa: E402

TASKS = HOOKS / "groundwork_tasks.py"


def approve(fp: str) -> str:
    return f"No blocking issues.\n\nREVIEW RESULT\nVerdict: approve\nMust-fix: 0\nReviewed: {fp}\n"


def gate(repo: Path, transcript: Path) -> str:
    return run_hook(REVIEW_HOOK, {"cwd": str(repo), "transcript_path": str(transcript)})


def test_review_independence() -> None:
    print("review independence — fresh context, bound to the reviewed content")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        repo = make_repo(tmp)
        (repo / "app.py").write_text("print('v1')\n")
        write_tasks(repo, done=True)

        # The author writes its own REVIEW RESULT in its reply text: that is not a review call.
        t = tmp / "self-review.jsonl"
        t.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": approve(repo_fp(repo))}]}}) + "\n")
        out = gate(repo, t)
        check("author's own REVIEW RESULT text -> block", '"decision": "block"' in out
              and "no independent fresh-context review" in out, out)

        # A subagent review of the current content clears the gate.
        t = write_review_events(tmp, "current.jsonl", [{"kind": "review", "id": "r1", "result": approve(repo_fp(repo))}])
        check("subagent review naming the current fingerprint -> allow", gate(repo, t) == "", gate(repo, t))

        # Ticking task boxes, or archiving, changes only openspec/: the review stays current.
        (repo / "openspec" / "changes" / "add-thing" / "tasks.md").write_text("- [x] first\n- [x] second\n- [x] third\n")
        check("plan-only change after review -> still allow", gate(repo, t) == "", gate(repo, t))

        # Staging or committing without a content change keeps the review current.
        git(repo, "add", "app.py")
        check("staging after review -> still allow", gate(repo, t) == "", gate(repo, t))

        # A code change after the review makes it stale.
        reviewed = repo_fp(repo)
        (repo / "app.py").write_text("print('v2')\n")
        out = gate(repo, t)
        check("code change after review -> block as stale", '"decision": "block"' in out and "stale" in out
              and reviewed in out and repo_fp(repo) in out, out)

        # A fresh review of the new content clears it again.
        t2 = write_review_events(tmp, "rereview.jsonl", [
            {"kind": "review", "id": "r1", "result": approve(reviewed)},
            {"kind": "edit"},
            {"kind": "review", "id": "r2", "result": approve(repo_fp(repo))}])
        check("fresh review after the change -> allow", gate(repo, t2) == "", gate(repo, t2))

        # A malformed or wrong-length fingerprint never matches.
        t3 = write_review_events(tmp, "bad-fp.jsonl", [{"kind": "review", "id": "r1", "result": approve("not-a-hash")}])
        out = gate(repo, t3)
        check("unparseable Reviewed value -> block", '"decision": "block"' in out and "no REVIEW RESULT block" in out, out)

        # A background reviewer: the Agent tool_result only says it launched. Its verdict is in the subagent
        # transcript Claude Code writes under <session>/subagents/, matched by the meta file's toolUseId.
        t4 = write_review_events(tmp, "async.jsonl", [
            {"kind": "review", "id": "toolu_async1", "result": "Async agent launched successfully.\nagentId: a1"}])
        out = gate(repo, t4)
        check("background reviewer still running (no subagent transcript yet) -> block", '"decision": "block"' in out, out)
        sub = t4.with_suffix("") / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-a1.meta.json").write_text(json.dumps({"toolUseId": "toolu_async1", "name": "code-reviewer"}))
        (sub / "agent-a1.jsonl").write_text("\n".join(json.dumps(e) for e in [
            {"type": "user", "message": {"content": "review app.py"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": approve(repo_fp(repo))}]}},
        ]) + "\n")
        check("background reviewer's own transcript names the current fingerprint -> allow", gate(repo, t4) == "", gate(repo, t4))
        (sub / "agent-a1.meta.json").write_text(json.dumps({"toolUseId": "toolu_other", "name": "code-reviewer"}))
        out = gate(repo, t4)
        check("subagent transcript for a different tool call is not used -> block", '"decision": "block"' in out, out)

        # A reviewer that quotes an earlier approval above its own final verdict: the last block decides.
        quoted = approve(repo_fp(repo)) + "\nMy own verdict:\n\nREVIEW RESULT\nVerdict: changes-required\nMust-fix: 2\n" \
            f"Reviewed: {repo_fp(repo)}\n"
        t5 = write_review_events(tmp, "quoted.jsonl", [{"kind": "review", "id": "r1", "result": quoted}])
        out = gate(repo, t5)
        check("quoted earlier approval above a final MUST FIX block -> block on the final one",
              '"decision": "block"' in out and "2 unresolved MUST FIX" in out, out)

        # The fingerprint command is what the block messages point to.
        r = subprocess.run(["python3", str(TASKS), "fingerprint"], cwd=repo, capture_output=True, text=True, timeout=30)
        check("`groundwork task fingerprint` prints fingerprint and head", r.returncode == 0
              and f"fingerprint: {repo_fp(repo)}" in r.stdout and "head: " in r.stdout, r.stdout + r.stderr)
        r = subprocess.run(["python3", str(TASKS), "fingerprint"], cwd=tmp, capture_output=True, text=True, timeout=30)
        check("fingerprint outside a repository -> exit 2", r.returncode == 2, r.stdout + r.stderr)
    test_hooks.finish()


GATE = HOOKS / "groundwork_task_gate.py"
REVIEW_CHECK = HOOKS.parent / "scripts" / "review_check.py"


def commit_fp(repo: Path, rev: str = "HEAD") -> str:
    r = subprocess.run(["python3", str(TASKS), "fingerprint", "--commit", rev], cwd=repo, capture_output=True,
                       text=True, timeout=30)
    return r.stdout.split("fingerprint: ", 1)[1].split()[0]


def pr_gate(repo: Path, transcript: Path, cmd: str, cfg: Path) -> str:
    return run_hook(GATE, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd},
                           "cwd": str(repo), "transcript_path": str(transcript)}, env={"CLAUDE_CONFIG_DIR": str(cfg)})


def ci_check(repo: Path, body: str) -> subprocess.CompletedProcess:
    import os
    return subprocess.run(["python3", str(REVIEW_CHECK)], cwd=repo, capture_output=True, text=True, timeout=30,
                          env={**os.environ, "PR_BODY": body})


def test_pr_review() -> None:
    print("review independence — pull requests, including committed changes")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        cfg = tmp / "cfg"
        repo = make_repo(tmp)
        (repo / "app.py").write_text("print('v1')\n")
        write_tasks(repo, done=True)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "v1")

        reviewed = repo_fp(repo)
        check("clean tree: the commit fingerprint equals the working-tree fingerprint", commit_fp(repo) == reviewed)
        none = write_review_events(tmp, "pr-none.jsonl", [{"kind": "bash", "command": "echo work"}])
        out = pr_gate(repo, none, "gh pr create --title t --body b", cfg)
        check("gh pr create with no review -> deny", '"permissionDecision": "deny"' in out
              and "no independent reviewer subagent" in out and reviewed in out, out)
        check("draft PR before the review -> allowed", pr_gate(repo, none, "gh pr create --draft -t t -b b", cfg) == "")
        skill = write_review_events(tmp, "pr-skill.jsonl", [{"kind": "review", "id": "s1", "review_name": "Skill",
                                                               "input": {"skill": "code-review"}, "result": approve(reviewed)}])
        out = pr_gate(repo, skill, "gh pr create -t t -b b", cfg)
        check("gh pr create after an inline Skill review only -> deny", '"permissionDecision": "deny"' in out
              and "inline as a Skill" in out, out)
        good = write_review_events(tmp, "pr-good.jsonl", [{"kind": "review", "id": "r1", "result": approve(reviewed)}])
        check("gh pr create after a review of the commit -> allowed", pr_gate(repo, good, "gh pr create -t t -b b", cfg) == "")
        check("wrapped in cd && ... -> still checked", '"deny"' in pr_gate(tmp, none, f"cd {repo} && gh pr create -t t", cfg))

        # A plan-only commit keeps the review current; a code commit after the review makes it stale.
        (repo / "openspec" / "changes" / "add-thing" / "tasks.md").write_text("- [x] first\n- [x] second\n- [x] third\n")
        git(repo, "commit", "-qam", "plan")
        check("plan-only commit after the review -> still allowed", pr_gate(repo, good, "gh pr create -t t -b b", cfg) == "")
        (repo / "app.py").write_text("print('v2')\n")
        git(repo, "commit", "-qam", "v2")
        out = pr_gate(repo, good, "gh pr create -t t -b b", cfg)
        check("code commit after the review -> deny as stale", '"deny"' in out and "stale" in out
              and reviewed in out and commit_fp(repo) in out, out)
        must = write_review_events(tmp, "pr-must.jsonl", [{"kind": "review", "id": "r2", "result":
                                   "REVIEW RESULT\nVerdict: changes-required\nMust-fix: 1\nReviewed: " + commit_fp(repo)}])
        out = pr_gate(repo, must, "gh pr create -t t -b b", cfg)
        check("review with a MUST FIX -> deny", '"deny"' in out and "1 unresolved MUST FIX" in out, out)
        out = pr_gate(repo, must, "gh pr new --fill", cfg)
        check("gh pr new (the built-in alias) is checked too", '"deny"' in out and "1 unresolved MUST FIX" in out, out)
        out = pr_gate(repo, must, "gh pr edit 7 --body-file body.md", cfg)
        check("gh pr edit of the description -> checked like pr create", '"deny"' in out and "1 unresolved MUST FIX" in out, out)
        check("gh pr edit -b with no review -> denied", '"deny"' in pr_gate(repo, none, "gh pr edit 7 -b text", cfg))
        check("gh pr edit without a description change -> allowed", pr_gate(repo, none, "gh pr edit 7 --add-label x", cfg) == "")
        check("other gh commands are not affected", pr_gate(repo, none, "gh pr list", cfg) == "")

        # The CI check reads the review from the PR description and the fingerprint from the PR head commit.
        r = ci_check(repo, "Summary.\n\n" + approve(commit_fp(repo)))
        check("CI: description names the head fingerprint -> pass", r.returncode == 0, r.stdout + r.stderr)
        r = ci_check(repo, "Summary.\n\n" + approve(reviewed))
        check("CI: description names an older fingerprint -> fail as changed after review", r.returncode == 1
              and "changed after the review" in r.stderr, r.stderr)
        r = ci_check(repo, "Summary only.")
        check("CI: no REVIEW RESULT block -> fail with the fix", r.returncode == 1 and commit_fp(repo) in r.stderr, r.stderr)
        r = ci_check(repo, "REVIEW RESULT\nVerdict: changes-required\nMust-fix: 2\nReviewed: " + commit_fp(repo))
        check("CI: MUST FIX in the recorded review -> fail", r.returncode == 1 and "2 unresolved" in r.stderr, r.stderr)
    test_hooks.finish()


def _commit(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", name)


def test_pr_review_target() -> None:
    print("review independence — the PR check fingerprints the repository the command targets")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir).resolve()
        cfg = tmp / "cfg"
        a, b, b2 = make_repo(tmp, "a"), make_repo(tmp, "b"), make_repo(tmp, "b2")
        _commit(a, "a.txt", "A\n")
        _commit(b, "b.txt", "B\n")
        _commit(b2, "b2.txt", "B2\n")
        git(a, "remote", "add", "origin", "git@github.com:owner/a.git")
        git(b, "remote", "add", "origin", "git@github.com:owner/b.git")
        git(b2, "remote", "add", "origin", "https://github.com/Owner/B.git")
        git(b, "checkout", "-qb", "br")
        _commit(b, "feature.txt", "feature\n")
        git(b, "checkout", "-q", "main")
        git(b, "tag", "br", "main")  # a tag with the branch's name must not stand in for the branch
        wt = tmp / "b-wt"
        git(b, "worktree", "add", "-q", "-b", "wt", str(wt))
        _commit(wt, "wt.txt", "worktree\n")

        def review(name: str, fp: str) -> Path:
            return write_review_events(tmp, name, [{"kind": "review", "id": name, "result": approve(fp)}])

        fp_a, fp_b, fp_br, fp_wt = commit_fp(a), commit_fp(b), commit_fp(b, "refs/heads/br"), commit_fp(wt)
        check("fixture: the four commits have different fingerprints", len({fp_a, fp_b, fp_br, fp_wt}) == 4)
        r_a, r_b, r_br, r_wt = (review("t-a.jsonl", fp_a), review("t-b.jsonl", fp_b), review("t-br.jsonl", fp_br),
                                review("t-wt.jsonl", fp_wt))
        none = write_review_events(tmp, "t-none.jsonl", [{"kind": "bash", "command": "echo work"}])
        old = review("t-old.jsonl", commit_fp(b, "HEAD~1"))
        allowed = lambda out: out == ""  # noqa: E731
        denied = lambda out, *words: '"deny"' in out and all(w in out for w in words)  # noqa: E731

        # Single repository: the session's own HEAD.
        check("single repo: approved HEAD -> allowed", allowed(pr_gate(b, r_b, "gh pr create -t t -b b", cfg)))
        check("single repo: stale review -> denied", denied(pr_gate(b, old, "gh pr create -t t -b b", cfg), "stale"))
        check("single repo: no review -> denied",
              denied(pr_gate(b, none, "gh pr create -t t -b b", cfg), "no independent reviewer subagent"))
        out = pr_gate(b, r_a, "gh pr create -t t -b b", cfg)
        check("single repo: review of another repository's commit -> denied", denied(out, fp_a, fp_b)
              and "Repository checked" not in out, out)

        # Cross-repository: a session in A publishing from B.
        out = pr_gate(a, r_br, f"cd {b} && gh pr create --repo owner/b --base main --head br -t t -b b", cfg)
        check("cross-repo: cd B && gh pr create --repo --head br, review of br -> allowed", allowed(out), out)
        check("cross-repo: cd B && gh pr create --head br -> allowed",
              allowed(pr_gate(a, r_br, f"cd {b} && gh pr create --head br -t t", cfg)))
        check("cross-repo: chained cd a && cd b -> follows both",
              allowed(pr_gate(a, r_br, f"cd {tmp} && cd b && gh pr create --head br -t t", cfg)))
        check("cross-repo: env -C B gh pr create -> allowed",
              allowed(pr_gate(a, r_br, f"env -C {b} gh pr create --head br -t t", cfg)))
        out = pr_gate(a, r_a, f"cd {b} && gh pr create --head br -t t", cfg)
        check("cross-repo: review of A, PR from B -> denied naming B's commit and repository",
              denied(out, fp_a, fp_br, f"Repository checked: {b}"), out)
        check("cross-repo: cd B && gh pr create (B's HEAD), review of br -> denied",
              denied(pr_gate(a, r_br, f"cd {b} && gh pr create -t t", cfg), fp_b))
        out = pr_gate(a, r_br, f"git -C {b} push -u origin br && gh pr create --repo owner/b --head br -t t", cfg)
        check("cross-repo: git -C B push && gh pr create --repo owner/b --head br -> allowed", allowed(out), out)
        out = pr_gate(a, r_br, f"git -C {b} push -u origin br && gh pr create --head br -t t", cfg)
        check("cross-repo: git -C B does not move gh; --head br is not a branch of A -> denied",
              denied(out, "not a local branch", str(a)), out)
        out = pr_gate(a, r_a, f"git -C {b} push -u origin br && gh pr create -t t", cfg)
        check("cross-repo: git -C B && gh pr create in A, review of A -> allowed", allowed(out), out)
        check("cross-repo: cd B joined by ; -> denied (the cd may fail)",
              denied(pr_gate(a, r_br, f"cd {b}; gh pr create --head br -t t", cfg), "which directory"))
        check("cross-repo: cd inside a subshell -> denied",
              denied(pr_gate(a, r_br, f"(cd {b}) && gh pr create --head br -t t", cfg), "which directory"))
        check("cross-repo: cd to a computed directory -> denied",
              denied(pr_gate(a, r_br, 'cd "$REPO" && gh pr create --head br -t t', cfg), "which directory"))
        check("cross-repo: GH_REPO prefix inside B -> allowed",
              allowed(pr_gate(a, r_br, f"cd {b} && GH_REPO=owner/b gh pr create --head br -t t", cfg)))
        check("cross-repo: --repo clone named but no --head -> denied",
              denied(pr_gate(a, r_br, f"git -C {b} fetch && gh pr create --repo owner/b -t t", cfg), "no `--head`"))
        out = pr_gate(a, r_br, f"git -C {b} fetch && git -C {b2} fetch && gh pr create --repo owner/b --head br -t t", cfg)
        check("cross-repo: two clones of --repo named -> denied as ambiguous", denied(out, "more than one"), out)
        check("cross-repo: --head names a branch the clone does not have -> denied",
              denied(pr_gate(a, r_br, f"cd {b} && gh pr create --head no-such -t t", cfg), "not a local branch"))
        check("cross-repo: --head computed -> denied",
              denied(pr_gate(a, r_br, f'cd {b} && gh pr create --head "$BR" -t t', cfg), "not a local branch"))
        check("cross-repo: gh pr edit of the description outside the clone -> denied",
              denied(pr_gate(a, r_b, f"git -C {b} fetch && gh pr edit 7 --repo owner/b -b x", cfg), "no `--head`"))
        check("cross-repo: cd B && gh pr edit of the description, review of B -> allowed",
              allowed(pr_gate(a, r_b, f"cd {b} && gh pr edit 7 -b x", cfg)))
        check("cross-repo: draft PR stays unchecked", allowed(pr_gate(a, none, "gh pr create --draft --repo owner/zz", cfg)))
        out = pr_gate(a, r_br, f"bash -c 'cd {b} && gh pr create --head br -t t'", cfg)
        check("nested: bash -c 'cd B && gh pr create', review of br -> allowed", allowed(out), out)
        check("nested: bash -c 'gh pr create' with no review -> denied",
              denied(pr_gate(a, none, "bash -c 'gh pr create -t t'", cfg), "no independent reviewer subagent"))
        check("nested: eval gh pr create with no review -> denied",
              denied(pr_gate(a, none, "eval gh pr create -t t", cfg), "no independent reviewer subagent"))
        check("nested: command substitution with no review -> denied",
              denied(pr_gate(a, none, "echo $(gh pr create -t t)", cfg), "no independent reviewer subagent"))

        # Forms where gh does not run where the last literal cd points: A's reviewed HEAD must not stand in for B.
        for label, cmd in [("cd after || (may be skipped)", f"true || cd {b} && gh pr create -t t"),
                           ("cd in a pipeline", f"echo x | cd {b} && gh pr create -t t"),
                           ("cd redefined as a function", f"function cd {{ :; }}; cd {b} && gh pr create -t t"),
                           ("cd run through eval", f"eval cd {b} && gh pr create -t t"),
                           ("GIT_DIR prefix", f"GIT_DIR={b}/.git gh pr create -t t"),
                           ("export GIT_WORK_TREE", f"export GIT_WORK_TREE={b} && gh pr create -t t")]:
            check(f"target: {label} -> denied", denied(pr_gate(a, r_a, cmd, cfg)), cmd)
        check("target: function cd in a session in B -> denied (gh would run in B)",
              denied(pr_gate(b, r_a, f"function cd {{ :; }}; cd {a} && gh pr create -t t", cfg), "function"))
        check("target: C=cd; $C B resolves to cd B -> checks B",
              allowed(pr_gate(a, r_br, f"C=cd; $C {b} && gh pr create --head br -t t", cfg))
              and denied(pr_gate(a, r_a, f"C=cd; $C {b} && gh pr create --head br -t t", cfg)))
        old_cdpath = os.environ.get("CDPATH")
        os.environ["CDPATH"] = str(tmp)
        try:
            check("target: relative cd with CDPATH set -> denied",
                  denied(pr_gate(a, r_a, "cd b && gh pr create -t t", cfg), "which directory"))
        finally:
            os.environ.pop("CDPATH") if old_cdpath is None else os.environ.__setitem__("CDPATH", old_cdpath)

        # Flags as gh's parser reads them, and gh reached indirectly.
        out = pr_gate(b, r_b, "gh pr create -Hbr -t t", cfg)
        check("flags: -Hbr (attached value) checks branch br, not HEAD", denied(out, fp_br), out)
        check("flags: -H=br and -Hbr with a review of br -> allowed",
              allowed(pr_gate(b, r_br, "gh pr create -H=br -t t", cfg)) and allowed(pr_gate(b, r_br, "gh pr create -Hbr", cfg)))
        check("flags: -Rowner/zz (attached) -> denied as no local clone",
              denied(pr_gate(a, r_a, "gh pr create -Rowner/zz -Hmain -t t", cfg), "no local clone"))
        check("flags: gh pr edit -bx with no review -> denied", denied(pr_gate(a, none, "gh pr edit 7 -bx", cfg)))
        for value in ("0", "f", "F", "false", "False", "FALSE", "nope"):
            check(f"flags: --draft={value} is not a draft -> checked",
                  denied(pr_gate(a, none, f"gh pr create --draft={value} -t t", cfg)))
        for value in ("1", "t", "true", "True"):
            check(f"flags: --draft={value} is a draft -> unchecked",
                  allowed(pr_gate(a, none, f"gh pr create --draft={value} -t t", cfg)))
        check("flags: -dt t (draft in a short cluster) -> unchecked", allowed(pr_gate(a, none, "gh pr create -dw", cfg)))
        for cmd in ("gh pr create --draft --draft=false -t t", "gh pr create -d --draft=false -t t",
                    "gh pr create --draft=true --draft=0 -t t", "gh pr create -d --draft=maybe -t t"):
            check(f"flags: the last --draft value wins ({cmd[16:-5]}) -> checked", denied(pr_gate(a, none, cmd, cfg)), cmd)
        for cmd in ("gh pr create --draft=false --draft -t t", "gh pr create --draft=0 -d -t t", "gh pr create -d -t t"):
            check(f"flags: a genuine draft ({cmd[16:-5]}) -> unchecked", allowed(pr_gate(a, none, cmd, cfg)), cmd)
        for label, cmd in [("env -S", "env -S 'gh pr create -t t'"),
                           ("env --split-string=", "env --split-string='gh pr create -t t'"),
                           ("env -S with trailing args", "env -S 'gh pr' create -t t"),
                           ("env -iS cluster", "env -iS 'gh pr edit 7 -b x'"),
                           ("env -C B -S", f"env -C {b} -S 'gh pr create -t t'")]:
            check(f"split string: {label} with no review -> denied",
                  denied(pr_gate(a, none, cmd, cfg), "no independent reviewer subagent"), cmd)
        check("split string: env -C B -S 'gh pr create --head br' with a review of br -> allowed",
              allowed(pr_gate(a, r_br, f"env -C {b} -S 'gh pr create --head br -t t'", cfg)))
        check("split string: env -C B -S checks B, not the session repository",
              denied(pr_gate(a, r_a, f"env -C {b} -S 'gh pr create -t t'", cfg), fp_b))
        for label, opts in [("-C B", f"-C {b}"), ("-u X -C B", f"-u X -C {b}"), ("-v -C B", f"-v -C {b}"),
                            ("--chdir B", f"--chdir {b}"), ("-i -C B", f"-i -C {b}")]:
            cmd = f"env -S '{opts}' gh pr create -t t"
            check(f"split string: env -S '{label}' checks B, not the session repository",
                  denied(pr_gate(a, r_a, cmd, cfg), fp_b), pr_gate(a, r_a, cmd, cfg))
        check("split string: env -S '-C B' gh pr create --head br with a review of br -> allowed",
              allowed(pr_gate(a, r_br, f"env -S '-C {b}' gh pr create --head br -t t", cfg)))
        check("split string: env -S '-C B gh pr create --head br' (command inside the string) -> allowed",
              allowed(pr_gate(a, r_br, f"env -S '-C {b} gh pr create --head br -t t'", cfg)))
        check("split string: env -S'--chdir=B gh pr create' checks B",
              denied(pr_gate(a, r_a, f"env -S'--chdir={b} gh pr create -t t'", cfg), fp_b))
        for label, cmd in [("env -u X -C B", f"env -u X -C {b} gh pr create -t t"),
                           ("env --unset X --chdir B", f"env --unset X --chdir {b} gh pr create -t t")]:
            check(f"wrapper: {label} checks B, not the session repository",
                  denied(pr_gate(a, r_a, cmd, cfg), fp_b), pr_gate(a, r_a, cmd, cfg))
        check("wrapper: env -iu X -C B (value option in a cluster) -> denied, never checked against A",
              denied(pr_gate(a, r_a, f"env -iu X -C {b} gh pr create -t t", cfg)))
        check("wrapper: env -u X -C B gh pr create --head br with a review of br -> allowed",
              allowed(pr_gate(a, r_br, f"env -u X -C {b} gh pr create --head br -t t", cfg)))
        check("split string: unparseable sh -c body naming gh pr create -> denied",
              denied(pr_gate(a, r_a, "bash -c 'gh pr create -t \"unclosed'", cfg), "cannot parse"))
        for cmd in ('git commit -qm "gh pr create fix"', "echo 'gh pr create -t t'",
                    "env FOO='gh pr create' true", "env -S 'echo \"gh pr create\"'", "bash -c 'echo \"gh pr create\"'"):
            check(f"split string: gh pr create inside an unrelated quoted argument -> allowed ({cmd})",
                  allowed(pr_gate(a, none, cmd, cfg)), pr_gate(a, none, cmd, cfg))
        check("indirect: G=gh; $G resolves to gh -> checked",
              denied(pr_gate(a, none, "G=gh; $G pr create -t t", cfg), "no independent reviewer subagent"))
        for label, cmd in [("${G:-gh} name", "${G:-gh} pr create -t t"),
                           ("$(command -v gh) name", "$(command -v gh) pr create -t t"),
                           ("function wrapper", 'f(){ gh "$@"; }; f pr create -t t'),
                           ("xargs gh", "echo pr create -t t | xargs gh"),
                           ("xargs gh with a file", "xargs -a args.txt gh"),
                           ("find -execdir gh", f"find {b} -maxdepth 1 -name .git -execdir gh pr create -t t ';'")]:
            check(f"indirect: {label} -> denied", denied(pr_gate(a, r_a, cmd, cfg)), cmd)
        for cmd in ("echo x | xargs gh pr comment 5 -b", "echo 5 | xargs gh pr view", "xargs -n1 gh issue view < ids",
                    "find . -name x -exec gh api repos/o/r ';'"):
            check(f"indirect: xargs/find running a named gh subcommand that is not PR create/edit -> allowed ({cmd})",
                  allowed(pr_gate(a, none, cmd, cfg)), pr_gate(a, none, cmd, cfg))
        for cmd in ("echo create | xargs gh pr", "xargs -I{} gh {} < args", "echo x | xargs gh -R o/r pr create"):
            check(f"indirect: xargs/find where gh's subcommand comes from input -> denied ({cmd})",
                  denied(pr_gate(a, r_a, cmd, cfg)), cmd)
        check("indirect: text that only mentions gh pr create -> allowed",
              allowed(pr_gate(a, none, "grep -rn 'gh pr create' tests", cfg)))

        # Unresolvable --repo: fail closed, never the session's repository.
        out = pr_gate(a, r_a, "gh pr create --repo owner/b --head br -t t", cfg)
        check("unresolvable: --repo with no local clone named -> denied, not checked against A",
              denied(out, "no local clone of `owner/b`"), out)
        check("unresolvable: --repo for an unknown repository -> denied",
              denied(pr_gate(a, r_a, "gh pr create --repo owner/zzz --head main -t t", cfg), "no local clone"))
        check("unresolvable: --repo computed -> denied",
              denied(pr_gate(a, r_a, 'gh pr create --repo "$R" --head main -t t', cfg), "not a literal"))
        check("unresolvable: outside any repository -> denied",
              denied(pr_gate(tmp, r_a, "gh pr create -t t", cfg), "not inside a git repository"))

        # Several worktrees of one repository.
        check("worktrees: each worktree's own HEAD -> allowed", allowed(pr_gate(wt, r_wt, "gh pr create -t t", cfg)))
        check("worktrees: sibling's HEAD reviewed, not this worktree's -> denied",
              denied(pr_gate(wt, r_b, "gh pr create -t t", cfg), fp_wt))
        check("worktrees: --head names a branch checked out in a sibling worktree -> allowed",
              allowed(pr_gate(b, r_wt, "gh pr create --head wt -t t", cfg)))
        check("worktrees: cd to the sibling worktree -> checks the sibling's HEAD",
              allowed(pr_gate(wt, r_b, f"cd {b} && gh pr create -t t", cfg))
              and denied(pr_gate(wt, r_wt, f"cd {b} && gh pr create -t t", cfg), fp_b))
        check("worktrees: --repo from a worktree of the same repository -> allowed",
              allowed(pr_gate(wt, r_br, "gh pr create --repo owner/b --head br -t t", cfg)))
    test_hooks.finish()


if __name__ == "__main__":
    for fn in (test_review_independence, test_pr_review, test_pr_review_target):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{test_hooks.PASS} passed, {test_hooks.FAIL} failed")
    sys.exit(1 if test_hooks.FAIL else 0)
