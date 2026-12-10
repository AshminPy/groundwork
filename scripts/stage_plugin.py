#!/usr/bin/env python3
"""Copy the Groundwork plugin files from a repository checkout into a plugin directory.

The installer stages the plugin into <config dir>/groundwork/plugin/ and registers that directory as a local
marketplace. Claude Code runs a directory marketplace's hooks in place, so staging keeps the installed controls out
of the editable checkout.

Staged files: .claude-plugin/plugin.json, .claude-plugin/marketplace.json, types/index.d.ts, skills/, agents/, hooks/hooks.json,
hooks/groundwork_run.sh, hooks/groundwork_mod.tsx, README.md, LICENSE. Hook scripts are not staged; they are installed to <config dir>/hooks/
and reached from hooks.json as ${CLAUDE_PLUGIN_ROOT}/../../hooks/<script>.

--guidance-only stages the manifest, skills and agents without hooks/, for `claude plugin eval` runs, whose temporary
configuration has no interpreter pin and no hook scripts.

The destination is replaced as a whole (staged beside it, then swapped), so a removed skill does not linger.

Usage: stage_plugin.py [--guidance-only] [--repo DIR] DEST
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FILES = (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "types/index.d.ts", "README.md", "LICENSE")
DIRS = ("skills", "agents")
HOOK_FILES = ("hooks/hooks.json", "hooks/groundwork_run.sh", "hooks/groundwork_mod.tsx")


def stage(repo: Path, dest: Path, guidance_only: bool = False) -> list[str]:
    files = list(FILES) + ([] if guidance_only else list(HOOK_FILES))
    missing = [f for f in files + list(DIRS) if not (repo / f).exists()]
    if missing:
        raise SystemExit(f"stage_plugin: missing in {repo}: {', '.join(missing)}")
    dest = dest.resolve() if dest.exists() else Path(os.path.abspath(dest))
    tmp = dest.with_name(dest.name + ".staging")
    old = dest.with_name(dest.name + ".old")
    for p in (tmp, old):
        if p.exists():
            shutil.rmtree(p)
    tmp.mkdir(parents=True)
    staged = []
    for f in files:
        (tmp / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / f, tmp / f)
        staged.append(f)
    for d in DIRS:
        shutil.copytree(repo / d, tmp / d, ignore=shutil.ignore_patterns(".DS_Store", "__pycache__"))
        staged.extend(str(p.relative_to(tmp)) for p in sorted((tmp / d).rglob("*")) if p.is_file())
    if not guidance_only:
        os.chmod(tmp / "hooks" / "groundwork_run.sh", 0o755)
    if dest.exists():
        dest.rename(old)
    tmp.rename(dest)
    if old.exists():
        shutil.rmtree(old)
    return staged


def main(argv: list[str]) -> int:
    guidance_only = "--guidance-only" in argv
    args = [a for a in argv if a != "--guidance-only"]
    repo = REPO
    if "--repo" in args:
        i = args.index("--repo")
        repo = Path(args[i + 1]).resolve()
        del args[i:i + 2]
    if len(args) != 1 or args[0].startswith("-"):
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    staged = stage(repo, Path(os.path.expanduser(args[0])), guidance_only)
    print(f"Staged {len(staged)} plugin files into {args[0]}" + (" (guidance only)" if guidance_only else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
