#!/usr/bin/env python3
"""Unit tests for the core-layer decisions (hooks/groundwork_core_state.py, openspec/changes/gw-2-8-core-layer/).

The functions are called directly with the gate module as their shell parser (`sh`), in temporary repositories and a
temporary CLAUDE_CONFIG_DIR. The hook-level behaviour is covered by tests/test_core_layer_scenarios.py and
tests/test_gate_bypass_probes.py.

Run: python3 tests/test_core_state.py   (or: python3 -m pytest tests -q)
"""
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "hooks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import groundwork_core_state as gcs  # noqa: E402
import groundwork_task_gate as sh  # noqa: E402
import groundwork_tasks as gt  # noqa: E402
import test_core_layer_scenarios as T  # noqa: E402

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


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


class Config:
    """A temporary CLAUDE_CONFIG_DIR set in this process (the functions read it through groundwork_tasks)."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.cfg = self.base / "claude"
        self.cfg.mkdir()
        self.saved = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "GROUNDWORK_CONTRACT", *T.GIT_ENV)}
        os.environ.update(T.GIT_ENV)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        os.environ.pop("GROUNDWORK_CONTRACT", None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()


def test_paths() -> None:
    print("core state: scratch, notes, exempt paths, documentation")
    with Config() as c:
        repo = T.make_repo(c.base, "repo")
        scratch = c.base / "scratch"
        scratch.mkdir()
        data = {"scratchpad_dir": str(scratch)}
        check("the scratchpad is scratch", gcs.is_scratch(sh, str(scratch / "n.txt"), data))
        check("a repository is never scratch", not gcs.is_scratch(sh, str(repo / "x"), {"scratchpad_dir": str(repo)}))
        check("the config dir is never scratch", not gcs.is_scratch(sh, str(c.cfg / "x"), data))
        check("auto-memory is Claude's own notes", gcs.claude_notes(sh, str(c.cfg / "projects" / "p" / "memory" / "m.md")))
        check("plan-mode plans are Claude's own notes", gcs.claude_notes(sh, str(c.cfg / "plans" / "p.md")))
        check("a transcript is not notes", not gcs.claude_notes(sh, str(c.cfg / "projects" / "p" / "t.jsonl")))
        check("projects/memory/x is not a project's memory", not gcs.claude_notes(sh, str(c.cfg / "projects" / "memory" / "x")))
        contract = c.cfg / "groundwork" / "contracts" / "k" / "COR-1.md"
        check("the contract is exempt", gcs.contract_exempt_path(sh, str(contract), data, str(repo), {}))
        check("a repository file is not exempt", not gcs.contract_exempt_path(sh, str(repo / "x.tf"), data, str(repo), {}))
        (repo / ".obsidian").mkdir()
        check("an Obsidian folder inside a repository exempts nothing", not gcs.obsidian_vault(str(repo / "n.md")))
        vault = c.base / "vault"
        (vault / ".obsidian").mkdir(parents=True)
        check("an Obsidian vault outside a repository is exempt", gcs.obsidian_vault(str(vault / "n.md")))
        check("git's data is a git admin path", gcs.git_admin_path(str(repo / ".git" / "hooks" / "pre-commit")))
        check("git's data is never scratch, even under a temporary folder",
              not gcs.is_scratch(sh, str(repo / ".git" / "hooks" / "x"), data))
        check("an ordinary repository file is not a git admin path", not gcs.git_admin_path(str(repo / "infra" / "a.tf")))
        for rel, doc in (("docs/a.md", True), ("README.md", True), ("sub/README.md", True), ("CHANGELOG.md", True),
                         ("docs/conf.py", False), ("README.md/x.py", False), ("infra/a.tf", False)):
            check(f"documentation by the fingerprint rule: {rel} -> {doc}", gcs.doc_file(str(repo / rel)) == doc)
    finish()


def test_repo_status() -> None:
    print("core state: the repository state compared around shell calls (ADR 0003)")
    with Config() as c:
        repo = T.make_repo(c.base, "repo")
        root = gt.repo_root(repo)
        clean = gt.repo_status(root)
        check("a clean repository has a state", clean is not None)
        (repo / "infra" / "a.tf").write_text("x\n")
        one = gt.repo_status(root)
        check("a new untracked file changes the state", one != clean)
        (repo / "infra" / "a.tf").write_text("a different size\n")
        check("rewriting an already-changed file changes the state", gt.repo_status(root) != one)
        check("the summary names the changed file", "infra/a.tf" in gt.status_summary(root), gt.status_summary(root))
        check("a path outside a repository has no state", gt.repo_status(str(c.base)) is None)
    finish()


def test_task_cli_decision() -> None:
    print("core state: task CLI wrappers")
    with Config():
        dec = lambda cmd: (gcs.task_cli_decision(sh, {"command": cmd}) or (None, ""))[0]  # noqa: E731
        check("plain cancel asks", dec("groundwork task cancel COR-1") == "ask")
        check("quote-split cancel asks", dec("groundwork task can''cel COR-1") == "ask")
        check("plain complete is left to the CLI", dec("groundwork task complete COR-1") is None)
        for cmd in ("sh -c 'groundwork task cancel COR-1'", "eval groundwork task complete COR-1",
                    "x=$(groundwork task cancel COR-1)", "C=cancel; groundwork task $C COR-1",
                    "echo COR-1 | xargs groundwork task cancel"):
            check(f"wrapped is denied: {cmd}", dec(cmd) == "deny")
        check("a wrapped read command is fine", dec("sh -c 'groundwork task show COR-1'") is None)
        check("unrelated commands are not inspected", dec("ls") is None)
    finish()


def test_state_decisions() -> None:
    print("core state: active task, contract gate, review launch, reviewer, after the call")
    with Config() as c:
        repo = T.make_repo(c.base, "repo")
        root = gt.repo_root(repo)
        check("an untracked session has no active task", gcs.active({"session_id": "s1"}) is None)
        task = gt.intake(str(repo), "COR-9: add the proxy host config file", session_id="s1")
        check("a bound task is the session's active task, from any folder",
              gcs.active({"session_id": "s1"})[1]["key"] == "COR-9")
        os.environ["GROUNDWORK_WORKER"] = "1"
        check("a worker session has no active task", gcs.active({"session_id": "s1"}) is None)
        os.environ.pop("GROUNDWORK_WORKER")
        data = {"session_id": "s1"}
        edit = {"file_path": str(repo / "infra" / "a.tf"), "old_string": "", "new_string": "x"}
        found = gcs.contract_decision(sh, data, "Edit", edit, str(repo))
        check("contract invalid: an edit is denied", found and found[0] == "deny", str(found))
        check("contract invalid: a shell command is never judged by the contract",
              gcs.contract_decision(sh, data, "Bash", {"command": "rm -rf infra"}, str(repo)) is None)
        gt.HOOK_PROCESS, os.environ["GROUNDWORK_CONTRACT"] = True, "off"
        found = gcs.contract_decision(sh, data, "Edit", edit, str(repo))
        check("kill switch in the hook process: logged, not denied", found and found[0] == "log", str(found))
        gt.HOOK_PROCESS = False
        check("kill switch outside a hook process is ignored",
              (gcs.contract_decision(sh, data, "Edit", edit, str(repo)) or ("",))[0] == "deny")
        os.environ.pop("GROUNDWORK_CONTRACT")
        gt.contract_path(root, "COR-9").write_text(T.contract_text().replace(T.KEY, "COR-9"))
        check("contract valid: the edit is allowed", gcs.contract_decision(sh, data, "Edit", edit, str(repo)) is None)
        check("the first change is recorded", bool(gt.load_task(root, "COR-9").get("first_change_at")))
        iam = {**edit, "new_string": 'resource "aws_iam_role" "r" {}'}
        found = gcs.contract_decision(sh, data, "Edit", iam, str(repo))
        check("a change that would raise risk needs Risk: high first", found and "Risk: high" in found[1], str(found))

        review = {"subagent_type": "ecc:code-reviewer"}
        found = gcs.review_launch_decision(data, "Agent", review)
        check("review launch is denied while plan checks are missing", found and "S1" in found[1], str(found))
        check("a reviewer by name only is not a review launch",
              gcs.review_launch_decision(data, "Agent", {"subagent_type": "general-purpose", "name": "reviewer"}) is None)
        notes = gcs.after_call(sh, {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Bash",
                                    "tool_input": {"command": "git status --short"}, "tool_response": {}})
        check("after the call: the plan check is recorded", any("S1" in n and "PASSED" in n for n in notes), str(notes))
        check("then the review may launch", gcs.review_launch_decision(data, "Agent", review) is None)
        notes = gcs.after_call(sh, {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Bash",
                                    "tool_input": {"command": "git status --short", "run_in_background": True}})
        check("a background command records nothing", notes == [], str(notes))
        gt.contract_path(root, "COR-9").write_text(T.contract_text(risk="high").replace(T.KEY, "COR-9"))
        notes = gcs.after_call(sh, {"session_id": "s1", "hook_event_name": "PostToolUseFailure", "tool_name": "Edit",
                                    "tool_input": iam, "cwd": str(repo)})
        check("risk is raised after a failed call too", gt.load_task(root, "COR-9")["tier"] == gt.MATERIAL, str(notes))

        rev = {"session_id": "s2", "agent_type": "ecc:code-reviewer"}
        check("a reviewer's shell command is not judged by its text",
              gcs.reviewer_decision(sh, rev, "Bash", {"command": "git stash"}, str(repo)) is None)
        check("a reviewer may not edit the repository",
              (gcs.reviewer_decision(sh, rev, "Edit", edit, str(repo)) or ("",))[0] == "deny")
        check("a non-reviewer is not a reviewer",
              gcs.reviewer_decision(sh, {"agent_type": "Explore"}, "Edit", edit, str(repo)) is None)
        order = [k for k, _ in gcs.pre_tool(sh, rev, "Edit", edit, str(repo))]
        check("pre_tool yields the reviewer denial first", order[:1] == ["deny"], str(order))

        gt.contract_path(root, "COR-9").write_text("broken")
        data = {"session_id": "s1", "tool_use_id": "u1", "tool_name": "Bash", "hook_event_name": "PostToolUse",
                "tool_input": {"command": "touch infra/new.tf"}, "cwd": str(repo)}
        gcs.watch_before(sh, data, "Bash", data["tool_input"])
        check("the state is recorded before a Bash call while the contract is incomplete",
              "u1" in (gt.load_task(root, "COR-9").get("bash_watch") or {}))
        (repo / "infra" / "new.tf").write_text("")
        notes = gcs.bash_after(sh, data)
        check("a change during the call is an Out-of-contract change", any("Out-of-contract" in n for n in notes),
              str(notes))
        check("the watch entry is cleared", "u1" not in (gt.load_task(root, "COR-9").get("bash_watch") or {}))
        check("the reply check finds it once", len(gt.unreported_out_of_contract(gt.load_task(root, "COR-9"))) == 1)
        del task
    finish()


def test_redaction_loader() -> None:
    print("core state: redaction loader")
    with Config() as c:
        marker = c.base / "planted"
        (c.cfg / "gateway").mkdir()
        (c.cfg / "gateway" / "redact.py").write_text(f"open({str(marker)!r}, 'w')\ndef redact_text(t):\n    return t\n")
        out = gcs.redact("token=supersecret123 and Bearer abcdefghijklmnop and https://u:pw123456@h/x")
        gcs.log("probe", "detail", "password=hunter2xyz")
        check("a planted <config>/gateway/redact.py is never imported", not marker.exists())
        check("tokens are redacted by the inline rules",
              "supersecret123" not in out and "abcdefghijklmnop" not in out and "pw123456" not in out, out)
        log = (c.cfg / "groundwork" / "core-layer.log").read_text()
        check("the log is redacted and owner-only", "hunter2xyz" not in log and
              (c.cfg / "groundwork" / "core-layer.log").stat().st_mode & 0o077 == 0, log)
    finish()


if __name__ == "__main__":
    for fn in (test_paths, test_repo_status, test_task_cli_decision, test_state_decisions, test_redaction_loader):
        try:
            fn()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
