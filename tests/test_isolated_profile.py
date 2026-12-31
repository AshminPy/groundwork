#!/usr/bin/env python3
"""install.sh and uninstall.sh into a dedicated CLAUDE_CONFIG_DIR profile: every command in that profile's
settings.json runs the profile's own copy, no hook is registered twice, and the default ~/.claude is untouched.

Run: python3 tests/test_isolated_profile.py   (or: python3 -m pytest tests -q)
HOME is a temporary directory holding a stand-in ~/.claude; claude, openspec, npm, launchctl and gh are stubs.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LEGACY_STATUSLINE = {"type": "command", "command": "python3 ~/.claude/groundwork/bin/groundwork_statusline.py"}

_FAILURES: list[str] = []
PASS = FAIL = 0


def check(name: str, condition: bool, detail: object = "") -> None:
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


class Profile:
    """A temporary HOME with a populated default profile, and a dedicated profile inside it."""

    def __init__(self, root: Path):
        self.home = root / "home"
        self.default = self.home / ".claude"
        self.cfg = self.home / "claude autopilot"  # inside HOME, with a space: hook commands must quote it
        (self.default / "hooks").mkdir(parents=True)
        (self.default / "hooks" / "mine.py").write_text("# mine\n")
        (self.default / "settings.json").write_text(json.dumps({"statusLine": LEGACY_STATUSLINE, "hooks": {"Stop": [
            {"hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/require_material_review.py"}]}]}}))
        (self.home / ".zshrc").write_text("# my zshrc\n")
        bin_dir = root / "bin"
        bin_dir.mkdir()
        stubs = {
            "claude": 'case "$1" in --version) echo "2.1.316 (Claude Code)";; esac; exit 0',
            "openspec": "exit 0",
            "npm": "exit 0",
            "launchctl": "exit 0",
            "gh": "exit 1",
        }
        for name, body in stubs.items():
            (bin_dir / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
            os.chmod(bin_dir / name, 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GROUNDWORK_")}
        self.env.update(PATH=f"{bin_dir}:{os.environ['PATH']}", HOME=str(self.home),
                        CLAUDE_CONFIG_DIR=str(self.cfg), NODE_USE_SYSTEM_CA="0")

    def run(self, script: str) -> None:
        r = subprocess.run(["bash", str(REPO_ROOT / script)], capture_output=True, text=True, env=self.env,
                           timeout=300)
        check(f"{script} exits 0", r.returncode == 0, r.stdout[-1200:] + r.stderr[-600:])

    def settings(self) -> dict:
        return json.loads((self.cfg / "settings.json").read_text())

    def outside(self) -> dict:
        """Every file and directory under HOME that is not part of the dedicated profile."""
        return {str(f.relative_to(self.home)): f.read_bytes() if f.is_file() else None
                for f in sorted(self.home.rglob("*")) if f != self.cfg and self.cfg not in f.parents}


def commands(settings: dict) -> list:
    """(event, matcher, command) of every hook, plus the statusLine command."""
    out = [(event, group.get("matcher"), h["command"])
           for event, groups in settings.get("hooks", {}).items() for group in groups for h in group["hooks"]]
    if "statusLine" in settings:
        out.append(("statusLine", None, settings["statusLine"]["command"]))
    return out


def scripts_run(command: str) -> list:
    """The .py paths a hook or statusLine command names (the shell fallback after `||` is not part of them)."""
    return [w for w in shlex.split(command.split(" || ")[0]) if w.endswith(".py")]


def test_dedicated_profile_runs_only_its_own_files() -> None:
    print("dedicated profile: install twice, then uninstall")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        before = p.outside()
        p.run("install.sh")
        first = (p.cfg / "settings.json").read_bytes()
        found = commands(p.settings())
        check("statusLine runs the profile's own script",
              scripts_run(p.settings()["statusLine"]["command"])
              == [str(p.cfg / "groundwork" / "bin" / "groundwork_statusline.py")], p.settings()["statusLine"])
        check("no command names ~/.claude or the default profile path",
              not [c for c in found if "~/.claude" in c[2] or str(p.default) in c[2]],
              [c for c in found if "~/.claude" in c[2] or str(p.default) in c[2]])
        scripts = [s for c in found for s in scripts_run(c[2])]
        stray = [s for s in scripts if p.cfg not in Path(s).parents or not Path(s).is_file()]
        check("every script a command runs exists inside the profile", scripts != [] and stray == [], stray)

        p.run("install.sh")
        check("reinstall leaves settings.json unchanged", (p.cfg / "settings.json").read_bytes() == first)
        keys = [(event, matcher, tuple(os.path.basename(s) for s in scripts_run(cmd)))
                for event, matcher, cmd in commands(p.settings())]
        check("no hook script is registered twice for one event and matcher", len(keys) == len(set(keys)),
              sorted({str(k) for k in keys if keys.count(k) > 1}))
        check("install: default ~/.claude and the rest of HOME unchanged", p.outside() == before,
              sorted(set(p.outside()) ^ set(before)))

        p.run("uninstall.sh")
        left = p.settings()
        check("uninstall removes every Groundwork command from the profile",
              not [c for c in commands(left) if re.search(r"groundwork|require_material_review|block_protected", c[2])],
              commands(left))
        check("uninstall: default ~/.claude and the rest of HOME unchanged", p.outside() == before,
              sorted(set(p.outside()) ^ set(before)))
    finish()


def test_statusline_from_an_earlier_install() -> None:
    """Earlier releases registered the default profile's statusline script in every profile."""
    print("dedicated profile: an earlier release's statusLine is repointed, or removed by uninstall")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.cfg.mkdir()
        (p.cfg / "settings.json").write_text(json.dumps({"statusLine": LEGACY_STATUSLINE}))
        p.run("uninstall.sh")
        check("uninstall removes the earlier statusLine", "statusLine" not in p.settings(), p.settings())

        (p.cfg / "settings.json").write_text(json.dumps({"statusLine": LEGACY_STATUSLINE}))
        p.run("install.sh")
        check("upgrade repoints the earlier statusLine at the profile",
              str(p.cfg) in p.settings()["statusLine"]["command"], p.settings()["statusLine"])
    finish()


def test_own_statusline_is_kept() -> None:
    print("dedicated profile: a user's own statusLine is kept")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.cfg.mkdir()
        own = {"type": "command", "command": "my-own-statusline.sh"}
        (p.cfg / "settings.json").write_text(json.dumps({"statusLine": own}))
        p.run("install.sh")
        check("install keeps it", p.settings()["statusLine"] == own, p.settings()["statusLine"])
        p.run("uninstall.sh")
        check("uninstall keeps it", p.settings().get("statusLine") == own, p.settings())
    finish()


def test_installed_rules_point_into_the_profile() -> None:
    print("dedicated profile: installed rules name the profile's own files")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.run("install.sh")
        rules = {f.name: f.read_text() for f in (p.cfg / "rules" / "groundwork").glob("*.md")}
        stray = sorted(n for n, text in rules.items() if "~/.claude" in text)
        check("no installed rule names ~/.claude", rules != {} and stray == [], stray)
        check("the router names the profile's playbooks",
              f"{p.cfg}/groundwork/playbooks/<category>.md" in rules.get("task-routing.md", ""))
        del p.env["CLAUDE_CONFIG_DIR"]
        p.run("install.sh")
        check("the default profile's rules are copied unchanged",
              (p.default / "rules" / "groundwork" / "task-routing.md").read_bytes()
              == (REPO_ROOT / "rules" / "task-routing.md").read_bytes())
    finish()


def make_backup(root: Path, source: Path, marker: str, day: str = "01") -> None:
    """A backup as setup.sh writes it, taken before version 1.0.0 was installed."""
    backup = root / f"groundwork-202601{day}-000000"
    (backup / "claude").mkdir(parents=True)
    (backup / "claude" / "marker").write_text(marker)
    (backup / "BACKUP-INFO.txt").write_text(f"source={source}\nexisted=yes\ngroundwork_version_before=1.0.0\n")


def test_rollback_by_version_uses_the_profiles_backups() -> None:
    print("dedicated profile: rollback --version restores this profile's backup")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.run("install.sh")
        make_backup(p.home / ".claude-backups", p.default, "default")
        make_backup(Path(f"{p.cfg}-backups"), p.cfg, "profile")
        default_before = sorted(str(f) for f in p.default.rglob("*"))
        r = subprocess.run([sys.executable, str(p.cfg / "groundwork" / "bin" / "groundwork_update.py"),
                            "rollback", "--version", "1.0.0"], capture_output=True, text=True, env=p.env, timeout=300)
        check("rollback exits 0", r.returncode == 0, r.stdout[-800:] + r.stderr[-800:])
        marker = p.cfg / "marker"
        check("the profile's own backup is restored", marker.is_file() and marker.read_text() == "profile")
        check("the default profile is untouched", sorted(str(f) for f in p.default.rglob("*")) == default_before)
    finish()


def test_rollback_in_a_shared_backup_folder() -> None:
    """GROUNDWORK_BACKUP_DIR holds both profiles' backups; the default profile's is the newer one."""
    print("shared backup folder: rollback takes only this profile's backup")
    for by_version in (True, False):
        with tempfile.TemporaryDirectory() as tmp:
            p = Profile(Path(tmp))
            p.run("install.sh")
            shared = p.home / "backups"
            make_backup(shared, p.cfg, "profile")
            make_backup(shared, p.default, "default", day="02")
            p.env["GROUNDWORK_BACKUP_DIR"] = str(shared)
            command = ([sys.executable, str(p.cfg / "groundwork" / "bin" / "groundwork_update.py"),
                        "rollback", "--version", "1.0.0"] if by_version
                       else ["bash", str(REPO_ROOT / "setup.sh"), "--rollback"])
            r = subprocess.run(command, capture_output=True, text=True, env=p.env, timeout=300)
            marker = p.cfg / "marker"
            check(f"{'rollback --version' if by_version else 'setup.sh --rollback'} restores the profile's backup",
                  r.returncode == 0 and marker.is_file() and marker.read_text() == "profile",
                  r.stdout[-800:] + r.stderr[-800:])
    finish()


def test_rollback_with_a_trailing_slash() -> None:
    print("CLAUDE_CONFIG_DIR ending in a slash: backups stay beside the profile")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.run("install.sh")
        make_backup(Path(f"{p.cfg}-backups"), p.cfg, "profile")
        p.env["CLAUDE_CONFIG_DIR"] = f"{p.cfg}/"
        r = subprocess.run(["bash", str(REPO_ROOT / "setup.sh"), "--rollback"], capture_output=True, text=True,
                           env=p.env, timeout=300)
        marker = p.cfg / "marker"
        check("rollback restores the profile's backup",
              r.returncode == 0 and marker.is_file() and marker.read_text() == "profile",
              r.stdout[-800:] + r.stderr[-800:])
    finish()


def snapshot(root: Path) -> dict:
    """Every entry under root: a link's target, a file's bytes, or None for a directory."""
    return {str(f.relative_to(root)): os.readlink(f) if f.is_symlink() else f.read_bytes() if f.is_file() else None
            for f in sorted(root.rglob("*"))}


def test_linked_profiles_are_refused() -> None:
    """Every script that writes refuses an isolated profile holding a link, before changing anything."""
    print("dedicated profile: a symlinked profile or managed path is refused")
    linked = ("the profile itself", "the profile, pointing at ~/.claude", "hooks", "rules", "groundwork",
              "output-styles", "commands", "settings.json", "hooks/groundwork_tasks.py",
              "groundwork/bin", "rules/harness", "backups")
    for name in linked:
        with tempfile.TemporaryDirectory() as tmp:
            p = Profile(Path(tmp))
            target = p.home / "elsewhere"
            if name == "the profile itself":
                target.mkdir()
                p.cfg.symlink_to(target)
            elif name.startswith("the profile,"):
                p.cfg.symlink_to(p.default)
            else:
                entry = p.cfg / name
                entry.parent.mkdir(parents=True)
                if name.endswith((".json", ".py")):
                    target.write_text("{}")
                else:
                    target.mkdir()
                entry.symlink_to(target)
                # pre-Groundwork rule files: install.sh moves these into the profile's backups/
                if name == "rules/harness":
                    (target / "evidence-policy.md").write_text("legacy")
                if name == "backups":
                    (p.cfg / "rules" / "harness").mkdir(parents=True)
                    (p.cfg / "rules" / "harness" / "evidence-policy.md").write_text("legacy")
            before = snapshot(p.home)
            for script in (["install.sh"], ["uninstall.sh"], ["setup.sh", "--non-interactive"],
                           ["setup.sh", "--rollback"]):
                r = subprocess.run(["bash", str(REPO_ROOT / script[0]), *script[1:]], capture_output=True,
                                   text=True, env=p.env, timeout=300)
                check(f"linked {name}: {' '.join(script)} refuses",
                      r.returncode != 0 and "symlink" in r.stderr and snapshot(p.home) == before,
                      (r.returncode, r.stderr[-300:], sorted(set(snapshot(p.home)) ^ set(before))[:5]))
    finish()


def test_links_above_the_profile_are_allowed_and_compare_as_one_directory() -> None:
    print("dedicated profile reached through a linked parent: rollback compares real paths")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        alias = Path(tmp) / "alias"
        alias.symlink_to(p.home)
        through_alias = alias / p.cfg.name
        p.env["CLAUDE_CONFIG_DIR"] = str(through_alias)
        p.run("install.sh")
        for by_version in (False, True):
            root = Path(tmp) / f"backups-{by_version}"
            make_backup(root, p.cfg, "older")
            make_backup(root, through_alias, "newest", day="02")
            p.env["CLAUDE_CONFIG_DIR"] = str(through_alias)
            command = ([sys.executable, str(REPO_ROOT / "scripts" / "groundwork_update.py"), "rollback",
                        "--version", "1.0.0"] if by_version else ["bash", str(REPO_ROOT / "setup.sh"), "--rollback"])
            env = {**p.env, "GROUNDWORK_BACKUP_DIR": str(root)}
            if by_version:
                (p.cfg / "groundwork" / "bin").mkdir(parents=True, exist_ok=True)
                (p.cfg / "groundwork" / "bin" / "setup.sh").write_text((REPO_ROOT / "setup.sh").read_text())
                (p.cfg / "groundwork" / "bin" / "scripts" / "lib").mkdir(parents=True, exist_ok=True)
                (p.cfg / "groundwork" / "bin" / "scripts" / "lib" / "profile.sh").write_text(
                    (REPO_ROOT / "scripts" / "lib" / "profile.sh").read_text())
            r = subprocess.run(command, capture_output=True, text=True, env=env, timeout=300)
            marker = p.cfg / "marker"
            check(f"{'by version' if by_version else 'newest'}: a backup recorded under the other name is found",
                  r.returncode == 0 and marker.is_file() and marker.read_text() == "newest",
                  r.stdout[-600:] + r.stderr[-600:])
    finish()


def shell(p: "Profile", script: str, *args: str, env=None, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(REPO_ROOT / script), *args], capture_output=True, text=True,
                          env=env or p.env, cwd=cwd, timeout=300)


def test_a_linked_profile_spelled_with_dot_components_is_refused() -> None:
    print("a link to the default profile spelled with /. or /.. is refused by every writing command")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        (p.home / ".zshrc").write_text("# mine\n")
        del p.env["CLAUDE_CONFIG_DIR"]
        p.run("install.sh")
        p.cfg.symlink_to(p.default)
        before = snapshot(p.home)
        for spelled in (f"{p.cfg}/.", f"{p.cfg}/./", f"{p.cfg}//.//", f"{p.cfg}/rules/.."):
            env = {**p.env, "CLAUDE_CONFIG_DIR": spelled}
            for script in (["install.sh"], ["uninstall.sh"], ["setup.sh", "--non-interactive"],
                           ["setup.sh", "--rollback"], ["setup.sh", "--doctor"]):
                r = shell(p, *script, env=env)
                check(f"{spelled[len(str(p.home)) + 1:]}: {' '.join(script)} refuses",
                      r.returncode != 0 and "nothing was changed" in r.stderr and snapshot(p.home) == before,
                      (r.returncode, r.stderr[-300:], sorted(set(snapshot(p.home)) ^ set(before))[:5]))
    finish()


def test_doctor_and_verify_do_not_write_through_a_link() -> None:
    print("linked groundwork/: --doctor refuses and --verify reports it, neither writes")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.run("install.sh")
        target = p.home / "elsewhere"
        (p.cfg / "groundwork").rename(target)
        (p.cfg / "groundwork").symlink_to(target)
        before = snapshot(p.home)
        r = shell(p, "setup.sh", "--doctor")
        check("--doctor refuses", r.returncode != 0 and "symlink" in r.stderr and snapshot(p.home) == before,
              r.stdout[-300:] + r.stderr[-300:])
        r = shell(p, "setup.sh", "--verify")
        check("--verify reports a FAIL",
              r.returncode != 0 and "Profile isolation" in r.stdout and "FAIL" in r.stdout
              and snapshot(p.home) == before, r.stdout[-600:] + r.stderr[-300:])
    finish()


def test_relative_profiles_of_one_name_do_not_share_backups() -> None:
    print("two profiles named alike from different folders, one backup folder: no cross restore")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        root = Path(tmp) / "shared"
        folders = [p.home / "one", p.home / "two"]
        env = {**p.env, "CLAUDE_CONFIG_DIR": "prof", "GROUNDWORK_BACKUP_DIR": str(root)}
        for folder in folders:
            (folder / "prof").mkdir(parents=True)
            (folder / "prof" / "marker").write_text(folder.name)
            r = shell(p, "setup.sh", "--non-interactive", env=env, cwd=folder)
            check(f"setup in {folder.name} backs up", root.is_dir() and any(root.iterdir()), r.stderr[-400:])
        sources = sorted(re.search(r"^source=(.+)$", f.read_text(), re.M).group(1)
                         for f in root.glob("*/BACKUP-INFO.txt"))
        check("backups record absolute sources",
              sources == sorted(os.path.realpath(f / "prof") for f in folders), sources)
        r = shell(p, "setup.sh", "--rollback", env=env, cwd=folders[0])
        marker = folders[0] / "prof" / "marker"
        check("rollback restores the first folder's own backup",
              r.returncode == 0 and marker.read_text() == "one", r.stdout[-400:] + r.stderr[-400:])

        # backups from an earlier release recorded the name as typed
        legacy = Path(tmp) / "legacy"
        make_backup(legacy, Path("prof"), "somebody else's", day="02")
        env["GROUNDWORK_BACKUP_DIR"] = str(legacy)
        before = snapshot(folders[0])
        for args in (["--rollback"], ["--rollback", str(next(legacy.iterdir()))]):
            r = shell(p, "setup.sh", *args, env=env, cwd=folders[0])
            check(f"a relative source is refused ({len(args)} argument form)",
                  r.returncode != 0 and "relative" in r.stderr + r.stdout or "absolute" in r.stderr,
                  r.stderr[-400:])
            check("the profile is untouched", snapshot(folders[0]) == before)
        r = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "groundwork_update.py"), "rollback",
                            "--version", "1.0.0"], capture_output=True, text=True, env=env, cwd=folders[0],
                           timeout=300)
        check("rollback --version does not take it either",
              r.returncode != 0 and snapshot(folders[0]) == before, r.stdout[-400:] + r.stderr[-400:])
    finish()


def test_a_backup_holding_a_link_is_refused_before_anything_moves() -> None:
    print("a backup with a linked managed folder is refused and the current profile stays")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.run("install.sh")
        for name in ("groundwork", "hooks"):
            root = Path(tmp) / f"backups-{name}"
            make_backup(root, p.cfg, "linked")
            (next(root.iterdir()) / "claude" / name).symlink_to(p.default)
            before = snapshot(p.home)
            r = shell(p, "setup.sh", "--rollback", env={**p.env, "GROUNDWORK_BACKUP_DIR": str(root)})
            check(f"linked {name} in the backup: refused, nothing changed",
                  r.returncode != 0 and "symlink" in r.stderr and snapshot(p.home) == before,
                  r.stderr[-400:])
    finish()


def test_printed_commands_act_on_the_profile_from_a_new_terminal() -> None:
    print("isolated profile with a space in its path: printed commands stay inside it")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        agents = p.home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True)
        (agents / "com.groundwork.report.plist").write_text("manual job")
        (p.default / "groundwork").mkdir(parents=True)
        (p.default / "groundwork" / "report.json").write_text("manual config")
        calls = Path(tmp) / "launchctl.log"
        (Path(tmp) / "bin" / "launchctl").write_text(f'#!/usr/bin/env bash\necho "$*" >> "{calls}"\n')
        p.env["GROUNDWORK_OS"] = "darwin"
        p.env["GROUNDWORK_LAUNCH_AGENTS_DIR"] = str(agents)  # inherited from the manual shell
        before = p.outside()
        r = shell(p, "setup.sh", "--non-interactive")
        out = r.stdout + r.stderr
        check("no direct schedule command is printed", "groundwork_report.py schedule" not in out, out[-800:])
        lines = [line.strip() for line in out.splitlines() if "setup.sh --" in line]
        check("every printed setup.sh command names the profile",
              lines != [] and all("CLAUDE_CONFIG_DIR=" in line for line in lines), lines)
        verify = next(line for line in lines if line.endswith("--verify"))
        clean = {k: v for k, v in p.env.items() if k != "CLAUDE_CONFIG_DIR" and not k.startswith("GROUNDWORK_")}
        r = subprocess.run(["bash", "-c", verify], capture_output=True, text=True, env=clean, cwd=REPO_ROOT,
                           timeout=300)
        check("the printed verify command checks this profile", f"{p.cfg}/groundwork" in r.stdout,
              verify + r.stdout[-600:] + r.stderr[-300:])
        after = {k: v for k, v in p.outside().items() if not k.startswith(f"{p.cfg.name}-backups")}
        check("the manual job, config and the rest of HOME are unchanged", after == before,
              sorted(set(after) ^ set(before)))
        check("launchd was not called", not calls.exists(), calls.read_text() if calls.exists() else "")
    finish()


def test_a_backup_recorded_in_another_letter_case_is_found() -> None:
    print("dedicated profile: a backup recorded in another letter case is the same profile's")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.run("install.sh")
        other = p.home / p.cfg.name.upper()
        if not other.exists():
            print("  skipped: this disk is case-sensitive")
            return
        root = Path(tmp) / "backups"
        make_backup(root, p.cfg, "older")
        make_backup(root, other, "newest", day="02")
        r = subprocess.run(["bash", str(REPO_ROOT / "setup.sh"), "--rollback"], capture_output=True, text=True,
                           env={**p.env, "GROUNDWORK_BACKUP_DIR": str(root)}, timeout=300)
        marker = p.cfg / "marker"
        check("the newest backup is restored",
              r.returncode == 0 and marker.is_file() and marker.read_text() == "newest",
              r.stdout[-600:] + r.stderr[-600:])
    finish()


def test_a_backup_that_is_only_a_link_is_refused() -> None:
    """An earlier release backed a linked profile up as the link itself: restoring it restores nothing."""
    print("dedicated profile: rollback refuses a backup that holds a link instead of a copy")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.run("install.sh")
        backup = Path(f"{p.cfg}-backups") / "groundwork-20260101-000000"
        backup.mkdir(parents=True)
        (backup / "claude").symlink_to(p.cfg)
        (backup / "BACKUP-INFO.txt").write_text(f"source={p.cfg}\nexisted=yes\n")
        before = snapshot(p.home)
        r = subprocess.run(["bash", str(REPO_ROOT / "setup.sh"), "--rollback"], capture_output=True, text=True,
                           env=p.env, timeout=300)
        check("refused with nothing changed",
              r.returncode != 0 and "symlink" in r.stderr and snapshot(p.home) == before, r.stderr[-400:])
    finish()


def test_a_users_own_rule_is_left_alone() -> None:
    print("dedicated profile: a user's own rule")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        own = p.cfg / "rules" / "groundwork" / "own.md"
        own.parent.mkdir(parents=True)
        own.write_text("see ~/.claude/notes\n")
        p.run("install.sh")
        check("a user's own rule keeps its text", own.read_text() == "see ~/.claude/notes\n", own.read_text())
    finish()


def test_edited_statusline_from_an_earlier_install() -> None:
    print("dedicated profile: an earlier statusLine with an added key is still repointed")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        p.cfg.mkdir()
        edited = {**LEGACY_STATUSLINE, "padding": 0}
        (p.cfg / "settings.json").write_text(json.dumps({"statusLine": edited}))
        p.run("uninstall.sh")
        check("uninstall removes it", "statusLine" not in p.settings(), p.settings())
        (p.cfg / "settings.json").write_text(json.dumps({"statusLine": edited}))
        p.run("install.sh")
        line = p.settings()["statusLine"]
        check("upgrade repoints it and keeps the added key",
              str(p.cfg) in line["command"] and line.get("padding") == 0, line)
    finish()


def clean_env(p: "Profile") -> dict:
    """The environment of a new terminal: nothing names the dedicated profile."""
    return {k: v for k, v in p.env.items() if k != "CLAUDE_CONFIG_DIR" and not k.startswith("GROUNDWORK_")}


def test_a_profile_path_with_dot_dot_or_a_line_break_is_refused() -> None:
    print('".." anywhere in the profile path, or a line break, is refused before anything is written')
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        other = Path(tmp) / "other" / "work"
        other.mkdir(parents=True)
        (p.home / "link").symlink_to(other)
        (p.home / "sub").mkdir()
        before = snapshot(Path(tmp))
        cases = {
            "missing component": f"{p.home}/new/../.claude",
            "link component": f"{p.home}/link/../.claude",
            "relative": "../.claude",
            "line break": f"{p.cfg}\nx",
        }
        for label, spelled in cases.items():
            env = {**p.env, "CLAUDE_CONFIG_DIR": spelled}
            for script in (["install.sh"], ["uninstall.sh"], ["setup.sh", "--non-interactive"],
                           ["setup.sh", "--rollback"], ["setup.sh", "--doctor"]):
                r = subprocess.run(["bash", str(REPO_ROOT / script[0]), *script[1:]], capture_output=True,
                                   text=True, env=env, cwd=p.home / "sub", timeout=300)
                check(f"{label}: {' '.join(script)} refuses",
                      r.returncode != 0 and "nothing was changed" in r.stderr and snapshot(Path(tmp)) == before,
                      (r.returncode, r.stderr[-300:], sorted(set(snapshot(Path(tmp))) ^ set(before))[:5]))
    finish()


def test_the_printed_profile_command_keeps_the_profiles_own_hooks() -> None:
    print("isolated profile: the printed 'set later' command, run from a new terminal")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        r = shell(p, "setup.sh", "--non-interactive")
        start = re.search(r"Start Claude:\n\s*(.+)$", r.stdout, re.MULTILINE)
        ran = subprocess.run(["bash", "-c", re.sub(r"claude$", "printenv CLAUDE_CONFIG_DIR", start.group(1))],
                             capture_output=True, text=True, env=clean_env(p), timeout=30) if start else None
        check("the printed start command opens this profile",
              ran is not None and ran.stdout.strip() == str(p.cfg), (r.stdout[-800:], ran and ran.stdout))
        printed = re.search(r"set later: (.+)\)$", r.stdout, re.MULTILINE)
        check("the command is printed", printed is not None, r.stdout[-800:])
        if printed:
            before = p.outside()
            command = printed.group(1).replace("NAME", "work")
            r = subprocess.run(["bash", "-c", command], capture_output=True, text=True, env=clean_env(p),
                               cwd=REPO_ROOT, timeout=300)
            named = [c for c in commands(p.settings()) if str(p.default) in c[2] or "~/.claude" in c[2]]
            check("it succeeds and no hook names the default profile", r.returncode == 0 and named == [],
                  (command, r.stderr[-300:], named[:3]))
            check("nothing outside the profile changed", p.outside() == before)
    finish()


def test_hints_from_an_isolated_profile_act_on_it() -> None:
    print("isolated profile: the failed-update and --configure hints")
    with tempfile.TemporaryDirectory() as tmp:
        p = Profile(Path(tmp))
        shell(p, "setup.sh", "--non-interactive")
        program = (
            "import sys; sys.path.insert(0, sys.argv[1]); import groundwork_update as u, groundwork_routines as g; "
            "print(*u._printed_commands(), sep='\\n'); "
            "print(g._jira_tools({})[1])"
        )
        bin_dir = p.cfg / "groundwork" / "bin"
        r = subprocess.run([sys.executable, "-c", program, str(bin_dir)], capture_output=True, text=True,
                           env=p.env, timeout=120)
        lines = r.stdout.splitlines()
        check("the hints are built", r.returncode == 0 and len(lines) == 3, r.stdout + r.stderr[-400:])
        if len(lines) == 3:
            check("each names the profile", all("CLAUDE_CONFIG_DIR=" in line for line in lines), lines)
            (p.cfg / "added-after-setup").write_text("x")
            before = p.outside()
            r = subprocess.run(["bash", "-c", f"{lines[0]} rollback"], capture_output=True, text=True,
                               env=clean_env(p), cwd=tmp, timeout=300)
            check("the printed rollback restores this profile",
                  r.returncode == 0 and not (p.cfg / "added-after-setup").exists(),
                  (lines[0], r.stdout[-400:], r.stderr[-400:]))
            after = {k: v for k, v in p.outside().items() if not k.startswith(f"{p.cfg.name}-")}
            check("the default profile and the rest of HOME are unchanged",
                  after == {k: v for k, v in before.items() if not k.startswith(f"{p.cfg.name}-")},
                  sorted(set(after) ^ set(before))[:5])
        r = shell(p, "setup.sh", "--doctor")
        hints = [line for line in (r.stdout + r.stderr).splitlines() if "setup.sh --configure" in line]
        check("every --configure hint names the profile",
              all("CLAUDE_CONFIG_DIR=" in line for line in hints), hints)
    finish()


if __name__ == "__main__":
    for t in (test_dedicated_profile_runs_only_its_own_files, test_statusline_from_an_earlier_install,
              test_own_statusline_is_kept, test_installed_rules_point_into_the_profile,
              test_rollback_by_version_uses_the_profiles_backups, test_rollback_in_a_shared_backup_folder,
              test_rollback_with_a_trailing_slash, test_linked_profiles_are_refused,
              test_links_above_the_profile_are_allowed_and_compare_as_one_directory, test_a_users_own_rule_is_left_alone,
              test_a_backup_that_is_only_a_link_is_refused, test_a_backup_recorded_in_another_letter_case_is_found,
              test_a_linked_profile_spelled_with_dot_components_is_refused, test_doctor_and_verify_do_not_write_through_a_link,
              test_relative_profiles_of_one_name_do_not_share_backups,
              test_a_backup_holding_a_link_is_refused_before_anything_moves,
              test_printed_commands_act_on_the_profile_from_a_new_terminal,
              test_edited_statusline_from_an_earlier_install,
              test_a_profile_path_with_dot_dot_or_a_line_break_is_refused,
              test_the_printed_profile_command_keeps_the_profiles_own_hooks,
              test_hints_from_an_isolated_profile_act_on_it):
        try:
            t()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
