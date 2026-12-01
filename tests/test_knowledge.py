#!/usr/bin/env python3
"""Tests for scripts/groundwork_knowledge.py (company knowledge repository layout). Run: python3 tests/test_knowledge.py"""
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "groundwork_knowledge.py"
SHA = "a" * 40
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


def run(*args):
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def edit(path: Path, fn):
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def approve(data):
    data["approval"] = {"state": "approved", "approved_by": ["a-person"], "approved_at": "2026-11-30"}
    data["evidence"] = [{"repo": "org/repo", "path": "main.tf", "commit": SHA}]


def fresh(base: Path, name: str) -> Path:
    d = base / name
    code, out = run("init", d)
    assert code == 0, out
    return d


def expect_fail(label, d, needle):
    run("index", d)
    code, out = run("validate", d)
    check(label, code == 1 and needle in out, out[-400:])


def main():
    with tempfile.TemporaryDirectory(prefix="gw-knowledge-") as tmp:
        base = Path(tmp)
        d = fresh(base, "k1")
        for sub in ("standards", "patterns/gke", "patterns/cloudsql", "patterns/aws", "patterns/cloudflare",
                    "patterns/onprem", "playbooks", "validators"):
            check(f"init creates {sub}/", (d / sub).is_dir())
        for f in ("registry.yaml", "CHANGELOG.md", "CODEOWNERS", "README.md"):
            check(f"init creates {f}", (d / f).is_file())
        code, out = run("validate", d)
        check("a new repository validates", code == 0 and "0 approved" in out, out)
        reg = yaml.safe_load((d / "registry.yaml").read_text())
        check("the registry indexes every artifact as a candidate", reg["counts"] == {
            "standard": 4, "pattern": 2, "playbook": 2, "validator": 3} and reg["approved"] == 0, str(reg["counts"]))

        (d / "standards" / "naming.yaml").write_text("kind: standard\nid: naming\n")
        code, out = run("init", d)
        check("init never overwrites an existing file", code == 0 and
              (d / "standards" / "naming.yaml").read_text() == "kind: standard\nid: naming\n", out)

        d = fresh(base, "k2")
        edit(d / "standards" / "naming.yaml", lambda x: x.update(approval={"state": "approved"}))
        expect_fail("approved without approvers is refused", d, "approved needs approved_by and approved_at")
        d = fresh(base, "k3")

        def no_evidence(x):
            approve(x)
            x["evidence"] = []
        edit(d / "standards" / "naming.yaml", no_evidence)
        expect_fail("approved without pinned evidence is refused", d, "approved needs evidence")
        d = fresh(base, "k4")
        edit(d / "standards" / "naming.yaml", lambda x: (approve(x), x["evidence"][0].update(commit="main")))
        expect_fail("evidence must name a commit SHA", d, "commit")

        d = fresh(base, "k5")
        edit(d / "playbooks" / "gke-onboarding.yaml", approve)
        expect_fail("an approved playbook may not use candidate artifacts", d, "approved, but uses a candidate")
        d = fresh(base, "k6")
        edit(d / "playbooks" / "gke-onboarding.yaml",
             lambda x: x["steps"][0]["uses"].append("pattern:no-such-pattern"))
        expect_fail("a missing reference is refused", d, "pattern 'no-such-pattern', which does not exist")
        d = fresh(base, "k7")
        edit(d / "validators" / "naming.yaml", lambda x: x.update(enforces=["naming/no-such-rule"]))
        expect_fail("a validator must enforce an existing rule", d, "not a standard rule")
        d = fresh(base, "k8")
        edit(d / "validators" / "naming.yaml", lambda x: x["checks"][0].update(expr="([unclosed"))
        expect_fail("an invalid regex is refused", d, "invalid regex")
        d = fresh(base, "k9")
        edit(d / "standards" / "security.yaml", lambda x: x["rules"].append(dict(x["rules"][0])))
        expect_fail("rule ids are unique within a standard", d, "rule ids must be unique")
        d = fresh(base, "k10")
        (d / "standards" / "naming.yaml").rename(d / "standards" / "names.yaml")
        expect_fail("an id must equal its file name", d, "must equal its file name")
        d = fresh(base, "k11")
        (d / "validators" / "naming.yaml").rename(d / "standards" / "naming-check.yaml")
        expect_fail("an artifact in the wrong folder is refused", d, "does not belong in standards/")
        d = fresh(base, "k12")
        edit(d / "standards" / "naming.yaml", lambda x: x.update(approval={"state": "deprecated",
                                                                           "superseded_by": "naming-v2"}))
        expect_fail("superseded_by must exist", d, "superseded_by 'naming-v2'")

        d = fresh(base, "k13")
        edit(d / "standards" / "tagging.yaml", lambda x: x.update(version="0.2.0"))
        code, out = run("validate", d)
        check("a stale registry fails validation", code == 1 and "registry.yaml is stale" in out, out[-300:])
        code, _ = run("index", d, "--check")
        check("index --check fails when stale", code == 1)
        run("index", d)
        code, _ = run("index", d, "--check")
        check("index --check passes once regenerated", code == 0)

        d = fresh(base, "k14")
        for rel in ("standards/naming.yaml", "validators/naming.yaml"):
            edit(d / rel, approve)
        run("index", d)
        code, out = run("validate", d)
        check("a fully approved chain validates", code == 0 and "2 approved" in out, out[-300:])
        code, out = run("list", d, "--approved")
        lines = [ln for ln in out.splitlines() if ln.strip()]
        check("list --approved shows only approved artifacts", len(lines) == 2 and all("approved" in ln for ln in lines),
              out)

        code, out = run("validate", REPO_ROOT / "intelligence" / "template")
        check("the bundled template validates", code == 0, out[-300:])
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
