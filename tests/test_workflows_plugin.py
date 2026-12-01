#!/usr/bin/env python3
"""Deterministic checks for the groundwork-workflows plugin - no Claude Code needed.

Run: python3 tests/test_workflows_plugin.py   (or: python3 -m pytest tests -q)
Proves the manifests, the command and skill files, their front matter, the state-engine
step ids, and the Bash guard decisions. It does NOT prove that Claude follows the commands;
that needs a live session.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN = REPO_ROOT / "plugins" / "groundwork-workflows"
MARKETPLACE = REPO_ROOT / ".claude-plugin" / "marketplace.json"
GUARD = PLUGIN / "scripts" / "workflow_guard.py"
COMMANDS = ["dev-ops", "gke-factory", "sre-agent", "solution-design", "agent-team", "aws-readonly"]
SKILLS = ["run-workflow", "validate-infra", "independent-review", "write-docs"]
ENGINE_WORKFLOW = {"dev-ops": "dev-ops", "sre-agent": "sre-agent", "solution-design": "solution-design",
                   "agent-team": "agent-team", "aws-readonly": "aws-readonly"}
STEP_IDS = {
    "dev-ops": ["ticket", "plan", "implement", "validate", "review", "approval", "pr", "knowledge-note"],
    "sre-agent": ["scope", "evidence", "hypotheses", "rca", "review", "knowledge-note"],
}
WORKFLOWS_DIR = REPO_ROOT / "workflows"
GATEWAY_READ_TOOLS = [f"mcp__groundwork-gateway__{t}" for t in
                      ("k8s_get", "k8s_describe", "k8s_logs", "k8s_events", "k8s_rollout_status")]

_FAILURES: list[str] = []
PASS = FAIL = 0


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


def front_matter(path: Path) -> tuple[dict, str]:
    """Top-level `key: value` pairs of a Markdown file's front matter, and the body."""
    text = path.read_text()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return {}, text
    fields = {}
    for line in m.group(1).splitlines():
        km = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", line)
        if km:
            fields[km.group(1)] = km.group(2).strip()
    return fields, m.group(2)


def test_manifests() -> None:
    print("manifests")
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    check("plugin.json name", plugin.get("name") == "groundwork-workflows")
    check("plugin.json has version, description, author",
          all(plugin.get(k) for k in ("version", "description", "author")))
    market = json.loads(MARKETPLACE.read_text())
    check("marketplace has name, owner, plugins", all(market.get(k) for k in ("name", "owner", "plugins")))
    entry = next((p for p in market.get("plugins", []) if p.get("name") == "groundwork-workflows"), None)
    check("marketplace lists groundwork-workflows", entry is not None)
    check("marketplace source resolves to the plugin",
          entry is not None and (REPO_ROOT / entry["source"]).resolve() == PLUGIN.resolve(), str(entry))
    check("no CLAUDE.md at plugin root (not loaded by Claude Code)", not (PLUGIN / "CLAUDE.md").exists())
    finish()


def test_commands_and_skills() -> None:
    print("commands / skills")
    for name in COMMANDS:
        path = PLUGIN / "commands" / f"{name}.md"
        check(f"command {name} exists", path.is_file())
        if not path.is_file():
            continue
        fm, body = front_matter(path)
        check(f"command {name} has front matter description", bool(fm.get("description")))
        check(f"command {name} is user-triggered only", fm.get("disable-model-invocation") == "true")
        if name == "gke-factory":
            check("gke-factory delegates to dev-ops", "dev-ops.md" in body and "Do not define steps" in body)
            continue
        check(f"command {name} drives the state engine", "groundwork-workflows:run-workflow" in body
              and f"workflow `{ENGINE_WORKFLOW[name]}`" in body)
        check(f"command {name} routes into a playbook", "~/.claude/groundwork/playbooks/" in body)
        for step in STEP_IDS.get(name, []):
            check(f"command {name} names step {step}", f"| `{step}` |" in body)
        definition = WORKFLOWS_DIR / f"{ENGINE_WORKFLOW[name]}.json"
        if name in STEP_IDS and definition.is_file():
            engine_ids = [s["id"] for s in json.loads(definition.read_text())["steps"]]
            check(f"command {name} step table matches the engine definition", engine_ids == STEP_IDS[name],
                  f"engine {engine_ids} vs command {STEP_IDS[name]}")
    for name in SKILLS:
        path = PLUGIN / "skills" / name / "SKILL.md"
        check(f"skill {name} exists", path.is_file())
        if path.is_file():
            check(f"skill {name} has front matter description", bool(front_matter(path)[0].get("description")))
    review = (PLUGIN / "skills" / "independent-review" / "SKILL.md").read_text()
    check("review skill uses ecc:code-reviewer with model set", "ecc:code-reviewer" in review and "model: opus" in review)
    check("review skill binds to the fingerprint", "groundwork task fingerprint" in review and "Reviewed:" in review)
    engine = (PLUGIN / "skills" / "run-workflow" / "SKILL.md").read_text()
    for verb in ("start", "next", "claim", "submit", "fail", "status"):
        check(f"run-workflow uses `groundwork workflow {verb}`", f"groundwork workflow {verb}" in engine)
    check("run-workflow leaves approval to a human", "human-only" in engine and "own terminal" in engine)
    check("no new agents shipped", not (PLUGIN / "agents").exists())
    finish()


def test_tool_scope() -> None:
    print("tool scope")
    fm, body = front_matter(PLUGIN / "commands" / "sre-agent.md")
    allowed = [t.strip() for t in fm.get("allowed-tools", "").split(",") if t.strip()]
    check("sre-agent pre-approves exactly the gateway read tools", sorted(allowed) == sorted(GATEWAY_READ_TOOLS), str(allowed))
    check("sre-agent does not pre-approve k8s_request_change", "k8s_request_change" not in fm.get("allowed-tools", ""))
    check("sre-agent registers the sre guard", "workflow_guard.py\" sre" in (PLUGIN / "commands" / "sre-agent.md").read_text())
    check("aws-readonly registers the aws guard",
          "workflow_guard.py\" aws-readonly" in (PLUGIN / "commands" / "aws-readonly.md").read_text())
    finish()


def guard(mode: str, command: str, tool: str = "Bash") -> int:
    payload = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([sys.executable, str(GUARD), mode], input=payload, capture_output=True,
                          text=True, timeout=10).returncode


def test_guard() -> None:
    print("workflow_guard.py")
    allowed = ["aws ec2 describe-instances --region us-east-1", "aws --profile ro s3api list-buckets | jq .",
               "aws --output=json sts get-caller-identity", "aws ec2 describe-vpcs 2>/dev/null || true",
               "groundwork workflow next", "for r in a b; do aws ec2 describe-regions; done"]
    denied = ["aws ec2 terminate-instances --instance-ids i-1", "aws s3 rm s3://b/k", "aws s3 ls",
              "aws secretsmanager get-secret-value --secret-id a", "aws ssm get-parameter --name a --with-decryption",
              "aws ec2 get-password-data --instance-id i-1", "aws ecr get-login-password", "aws eks get-token --cluster-name c",
              "bash -c 'aws iam create-user --user-name x'", "echo $(aws sts get-caller-identity)",
              "ls && aws ec2 run-instances", "xargs aws ec2 stop-instances", "aws", "aws ec2", "grep aws notes.txt",
              "AWS_PROFILE=prod aws s3 rm s3://b --recursive",
              "AWS_REGION=eu-west-1 aws ec2 terminate-instances --instance-ids i-1",
              "if true; then aws ec2 terminate-instances --instance-ids i-1; fi",
              "{ aws ec2 stop-instances --instance-ids i-1; }", "! aws ec2 stop-instances",
              "for r in a b; do aws ec2 stop-instances; done",
              "python3 -c \"import os; os.system('aws s3 rm s3://b')\"",
              "aws lambda get-function --function-name f", "aws s3api get-object --bucket b --key k out",
              "aws ec2 describe-instances\naws s3 rm s3://b --recursive",
              "aws ec2 describe-instances\r\naws iam delete-user --user-name x",
              "aws ec2 describe-instances & aws ec2 stop-instances --instance-ids i-1"]
    for c in allowed:
        rc = guard("aws-readonly", c)
        check(f"aws-readonly allows: {c!r}", rc == 0, f"rc={rc}")
    for c in denied:
        rc = guard("aws-readonly", c)
        check(f"aws-readonly denies: {c!r}", rc == 2, f"rc={rc}")
    for c in ["kubectl delete pod x", "/usr/local/bin/kubectl get pods", "sh -c 'helm upgrade x y'",
              "terraform apply", "gcloud container clusters list",
              "python3 -c \"import subprocess; subprocess.run(['kubectl','delete','ns','x'])\"",
              "node -e \"require('child_process').execSync('kubectl delete ns x')\"",
              "perl -e 'system q(kubectl delete ns x)'", "awk 'BEGIN{system(\"helm uninstall x\")}'",
              "AWS_PROFILE=x kubectl get pods", "if true; then flux suspend ks x; fi",
              "echo hi\nkubectl delete pod x", "sleep 1 & kubectl delete pod x"]:
        rc = guard("sre", c)
        check(f"sre denies: {c!r}", rc == 2, f"rc={rc}")
    for c in ["groundwork workflow status", "groundwork task intake 'pod crash'", "ls rca/"]:
        rc = guard("sre", c)
        check(f"sre allows: {c!r}", rc == 0, f"rc={rc}")
    check("non-Bash tool is ignored", guard("aws-readonly", "aws ec2 run-instances", tool="Read") == 0)
    check("unknown mode blocks", guard("other", "ls") == 2)
    finish()


def test_readme_and_hygiene() -> None:
    print("README / hygiene")
    readme = (PLUGIN / "README.md").read_text()
    for url in ("https://code.claude.com/docs/en/plugins-reference", "https://code.claude.com/docs/en/plugin-marketplaces",
                "https://code.claude.com/docs/en/plugins/components.md"):
        check(f"README cites {url}", url in readme)
    text = "\n".join(p.read_text() for p in PLUGIN.rglob("*") if p.is_file() and p.suffix in {".md", ".json", ".py"})
    check("no company identifiers", not re.search(r"sectigo|SectigoSRE", text, re.I))
    check("no AI attribution", not re.search(r"Co-Authored-By|Generated with Claude", text))
    finish()


if __name__ == "__main__":
    for t in (test_manifests, test_commands_and_skills, test_tool_scope, test_guard, test_readme_and_hygiene):
        try:
            t()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
