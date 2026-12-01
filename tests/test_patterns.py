#!/usr/bin/env python3
"""Tests for scripts/groundwork_patterns.py. Run: python3 tests/test_patterns.py"""
import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "groundwork_patterns.py"
BUNDLED = REPO_ROOT / "intelligence" / "patterns"
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import groundwork_patterns as gp  # noqa: E402


def run(*args, env=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env)


def good():
    return yaml.safe_load((BUNDLED / "gke-app-onboarding" / "pattern.yaml").read_text())


class PatternTests(unittest.TestCase):
    def write(self, root, dirname, data):
        d = Path(root) / dirname
        d.mkdir(parents=True)
        (d / "pattern.yaml").write_text(yaml.safe_dump(data))

    def test_bundled_patterns_validate(self):
        r = run("validate", str(BUNDLED))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2/2 patterns valid", r.stdout)

    def test_missing_required_field_fails(self):
        data = good()
        del data["limitations"]
        self.assertTrue(any("limitations" in e for e in gp.check(data, gp.load_schema())))

    def test_bad_enum_and_extra_key_fail(self):
        data = good()
        data["inputs"][0]["provided_by"] = "robot"
        data["surprise"] = 1
        errs = gp.check(data, gp.load_schema())
        self.assertTrue(any("robot" in e for e in errs))
        self.assertTrue(any("surprise" in e for e in errs))

    def test_id_must_match_directory_and_be_kebab(self):
        with tempfile.TemporaryDirectory() as t:
            self.write(t, "other-name", good())
            r = run("validate", t)
            self.assertEqual(r.returncode, 1)
            self.assertIn("does not match directory", r.stdout)
        data = copy.deepcopy(good())
        data["id"] = "Bad_ID"
        self.assertTrue(gp.check(data, gp.load_schema()))

    def test_empty_directory_fails(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(run("validate", t).returncode, 1)

    def test_list_includes_extra_dirs(self):
        with tempfile.TemporaryDirectory() as t:
            data = good()
            data["id"] = "extra-one"
            self.write(t, "extra-one", data)
            env = dict(os.environ, GROUNDWORK_PATTERN_DIRS=t)
            out = run("list", env=env).stdout
            self.assertIn("extra-one", out)
            self.assertIn("cloudsql-postgres", out)

    def test_no_org_identifiers_in_bundled(self):
        text = "".join(p.read_text() for p in (REPO_ROOT / "intelligence").rglob("*") if p.is_file()).lower()
        for word in ("sectigo", "spacelift", "goldengate"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
