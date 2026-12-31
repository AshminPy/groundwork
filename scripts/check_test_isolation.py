#!/usr/bin/env python3
"""Test-isolation check: no test may write into the real Claude Code config directory.

Runs each tests/test_*.py with HOME pointed at a fresh empty directory and CLAUDE_CONFIG_DIR
unset, so the default ~/.claude resolves inside that directory. A test that creates any file
there would have written into the owner's real ~/.claude on a normal run. Test results
themselves are not judged here; run the suite for that.

Usage: python3 scripts/check_test_isolation.py [--only <substring of test file name>]
Exit 0 when no test wrote there, 1 when one did (each file it created is listed).
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def created_files(home: Path) -> list[str]:
    config = home / ".claude"
    return sorted(str(p.relative_to(home)) for p in config.rglob("*") if p.is_file()) if config.exists() else []


def main(argv: list[str]) -> int:
    only = argv[argv.index("--only") + 1] if "--only" in argv and argv.index("--only") + 1 < len(argv) else ""
    leaks = 0
    for test in sorted((REPO_ROOT / "tests").glob("test_*.py")):
        if only and only not in test.name:
            continue
        with tempfile.TemporaryDirectory(prefix="gw-isolation-") as d:
            home = Path(d)
            env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
            env["HOME"] = str(home)
            subprocess.run([sys.executable, str(test)], cwd=REPO_ROOT, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=1800)
            files = created_files(home)
        if files:
            leaks += 1
            print(f"LEAK  tests/{test.name}: " + ", ".join(files[:10]) + (" …" if len(files) > 10 else ""))
        else:
            print(f"ok    tests/{test.name}")
    print(f"\n{leaks} test file(s) wrote into the config directory")
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
