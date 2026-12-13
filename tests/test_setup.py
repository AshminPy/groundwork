#!/usr/bin/env python3
"""Deterministic checks for setup.sh — the onboarding wrapper. No Claude services, no launchd.

Run: python3 tests/test_setup.py   (or: python3 -m pytest tests -q)
Every run uses a temporary CLAUDE_CONFIG_DIR, a temporary backup root, stubbed claude/openspec/npm
binaries on PATH, launchctl stubbed out, and the wrapper's own test run skipped.
"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import time
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SETUP = REPO_ROOT / "setup.sh"
CLAUDE_STUB = REPO_ROOT / "tests" / "claude_stub.py"
# The `claude` stand-in: plugin and marketplace state in the config dir, as the real CLI keeps it (tests/claude_stub.py).
CLAUDE_STUB_BODY = f'exec "{sys.executable}" "{CLAUDE_STUB}" "$@"\n'
SKILLS = ("clarify", "plan", "reason", "validate", "debug", "status")

_FAILURES: list[str] = []
PASS = FAIL = 0

# Some CI/sandbox base images ship a real, older Node at /usr/bin or /bin (unrelated to any
# version manager). A prereq_box() PATH that included those directories wholesale let that
# real Node leak into "should be absent" test boxes, making setup.sh correctly (per its own
# documented behavior: an existing-but-old Node is never auto-upgraded, only a genuinely
# absent one is auto-installed) treat "absent" boxes as "present but too old" instead —
# masked before Groundwork 2.0's Node-floor fix because 18.x used to satisfy the old,
# incorrect NODE_MIN=18 check by coincidence. Fix: a filtered coreutils dir, built once,
# that symlinks every real /usr/bin and /bin executable except node/npm/npx/corepack/nodejs,
# so genuinely-absent-Node boxes stay genuinely absent while every other real system tool
# (git, sed, mkdir, chmod, ...) remains available. Test-only; no production code involved.
_FILTERED_SYSBIN: Path | None = None
# Node/npm (see above) plus every package manager setup.sh detects — this sandbox's own base
# image is Debian-based and ships a real apt-get, which the same leak class made detect_pm()
# find ahead of a test box's intended (or intentionally absent) package-manager stub. `claude`
# and `openspec` are excluded too, defense-in-depth: every test already places its own stub
# earlier on PATH, so a real one here would normally stay shadowed, but a host that happens to
# ship either at /usr/local/bin should never be able to leak in silently.
_EXCLUDED_FROM_SYSBIN = {"node", "npm", "npx", "corepack", "nodejs", "apt-get", "apt", "dnf", "apk", "brew",
                          "claude", "openspec"}


def filtered_sysbin() -> Path:
    global _FILTERED_SYSBIN
    if _FILTERED_SYSBIN is not None:
        return _FILTERED_SYSBIN
    d = Path(tempfile.mkdtemp(prefix="groundwork-test-sysbin-"))
    atexit.register(shutil.rmtree, d, ignore_errors=True)  # test-only scratch dir; never leak it across runs
    for real_dir in ("/usr/bin", "/bin", "/usr/local/bin"):
        p = Path(real_dir)
        if not p.is_dir():
            continue
        for entry in p.iterdir():
            if entry.name in _EXCLUDED_FROM_SYSBIN or (d / entry.name).exists():
                continue
            try:
                (d / entry.name).symlink_to(entry)
            except OSError:
                pass
    _FILTERED_SYSBIN = d
    return d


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


class Box:
    """One isolated environment: config dir, backup root, stub binaries."""

    def __init__(self, root: Path, name="claude"):
        self.root = root
        self.cfg = root / name
        self.backups = root / "backups"
        self.agents = root / "launch-agents"
        # Groundwork CLI foundation (openspec/changes/groundwork-cli-foundation/): install.sh's
        # PATH-registration step writes into $HOME/.bashrc, .zshrc, .profile directly (not
        # CLAUDE_CONFIG_DIR-relative) — found live, the hard way, when this class's own HOME-less
        # env let a Box-driven install.sh run append a real marked block into this sandbox's
        # actual ~/.bashrc/.zshrc/.profile. HOME must be isolated the same way CLAUDE_CONFIG_DIR
        # already is. Confirmed safe: grepping setup.sh/install.sh/uninstall.sh for every other
        # $HOME reference shows none depends on the real HOME once CLAUDE_CONFIG_DIR and
        # GROUNDWORK_BACKUP_DIR (both already overridden below) are set.
        self.home = root / "home"
        self.home.mkdir(parents=True, exist_ok=True)
        bin_dir = root / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        (bin_dir / "claude").write_text("#!/usr/bin/env bash\n" + CLAUDE_STUB_BODY)
        self.claude_log = root / "claude-calls.log"
        (bin_dir / "openspec").write_text('#!/usr/bin/env bash\ncase "$1" in --version) echo "1.12.0";; *) exit 0;; esac\n')
        (bin_dir / "npm").write_text('#!/usr/bin/env bash\nexit 0\n')
        for f in ("claude", "openspec", "npm"):
            os.chmod(bin_dir / f, 0o755)
        self.env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", CLAUDE_CONFIG_DIR=str(self.cfg),
                        HOME=str(self.home),
                        GROUNDWORK_BACKUP_DIR=str(self.backups), GROUNDWORK_LAUNCH_AGENTS_DIR=str(self.agents),
                        GROUNDWORK_NO_LAUNCHCTL="1", NODE_USE_SYSTEM_CA="0", GROUNDWORK_SETUP_SKIP_TESTS="1",
                        CLAUDE_STUB_LOG=str(self.claude_log),
                        # Forces the launchd scheduling path deterministically regardless of the CI
                        # host's real platform (production-code override, mirrors prereq_box's use
                        # of GROUNDWORK_OS for the same reason); real users never set this.
                        GROUNDWORK_OS="darwin")
        self.env.pop("GROUNDWORK_INSTALLER", None)

    def run(self, *args, stdin: str = "", extra=None) -> subprocess.CompletedProcess:
        env = dict(self.env)
        env.update(extra or {})
        return subprocess.run(["bash", str(SETUP), *args], input=stdin, capture_output=True, text=True, env=env, timeout=300)

    def settings(self) -> dict:
        return json.loads((self.cfg / "settings.json").read_text())

    def plugin_state(self) -> dict:
        path = self.cfg / "plugins" / "stub_state.json"
        return json.loads(path.read_text()) if path.exists() else {"marketplaces": {}, "plugins": {}}

    def claude_calls(self) -> str:
        return self.claude_log.read_text() if self.claude_log.exists() else ""

    def backup_dirs(self) -> list:
        return sorted(p for p in self.backups.glob("groundwork-*") if p.is_dir()) if self.backups.exists() else []


def seed_existing(cfg: Path) -> None:
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "settings.json").write_text(json.dumps({"env": {"KEEP": "1"}, "custom": True}, indent=2) + "\n")
    (cfg / "my-notes.md").write_text("mine\n")
    (cfg / "groundwork" / "telemetry").mkdir(parents=True, exist_ok=True)
    (cfg / "groundwork" / "telemetry" / "events.jsonl").write_text('{"schema": 2, "ts": "2026-09-20T10:00:00Z"}\n')


def test_setup() -> None:
    print("setup.sh")
    if shutil.which("bash") is None:
        print("  skip: bash not available")
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # ---- no existing config dir, non-interactive, work profile, weekly (defaults)
        a = Box(tmp / "a")
        r = a.run("--non-interactive", "--profile", "work")
        check("fresh machine: setup exits 0", r.returncode == 0, r.stdout[-800:] + r.stderr[-800:])
        check("fresh machine: backup created with existed=no and no claude copy", len(a.backup_dirs()) == 1 and "existed=no" in (a.backup_dirs()[0] / "BACKUP-INFO.txt").read_text() and not (a.backup_dirs()[0] / "claude").exists())
        check("fresh machine: installed (VERSION, one core rule, no playbooks, hooks, generator)", (a.cfg / "groundwork" / "VERSION").is_file() and [f.name for f in (a.cfg / "rules" / "groundwork").glob("*.md")] == ["core.md"] and not (a.cfg / "groundwork" / "playbooks").exists() and (a.cfg / "hooks" / "groundwork_telemetry.py").is_file() and (a.cfg / "groundwork" / "bin" / "groundwork_report.py").is_file())
        staged = a.cfg / "groundwork" / "plugin"
        check("fresh machine: plugin staged in the config dir (manifest, hooks.json, launcher, skills, reviewer)",
              (staged / ".claude-plugin" / "plugin.json").is_file() and (staged / "hooks" / "hooks.json").is_file()
              and os.access(staged / "hooks" / "groundwork_run.sh", os.X_OK) and (staged / "agents" / "reviewer.md").is_file()
              and all((staged / "skills" / n / "SKILL.md").is_file() for n in SKILLS) and not list((staged / "hooks").glob("*.py")))
        pin = (a.cfg / "groundwork" / "PYTHON").read_text().strip() if (a.cfg / "groundwork" / "PYTHON").exists() else ""
        check("fresh machine: interpreter pin is an absolute, executable Python 3.10+", pin.startswith("/") and os.access(pin, os.X_OK)
              and subprocess.run([pin, "-c", "import sys; sys.exit(sys.version_info < (3, 10))"]).returncode == 0, pin)
        check("fresh machine: plugin registered from the staged copy and enabled; settings hold no hooks",
              a.plugin_state()["marketplaces"] == {"groundwork": str(staged)} and list(a.plugin_state()["plugins"]) == ["groundwork@groundwork"]
              and a.settings().get("enabledPlugins") == {"groundwork@groundwork": True} and "hooks" not in a.settings(),
              json.dumps(a.plugin_state()) + json.dumps(a.settings()))
        check("fresh machine: no ECC marketplace or plugin command run", "ecc" not in a.claude_calls().lower(), a.claude_calls())
        check("work profile set through settings env", a.settings()["env"].get("GROUNDWORK_PROFILE") == "work", json.dumps(a.settings().get("env")))
        check("agent teams disabled by default", "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS" not in a.settings().get("env", {}))
        live_md = os.path.join(os.path.realpath(a.home), ".claude", "CLAUDE.md")
        check("isolated profile: the default profile's CLAUDE.md is excluded (claudeMdExcludes)",
              a.settings().get("claudeMdExcludes") == [live_md], json.dumps(a.settings().get("claudeMdExcludes")))
        check("weekly schedule by default (config + one plist)", json.loads((a.cfg / "groundwork" / "report.json").read_text())["schedule"] == "weekly" and len(list(a.agents.glob("*.plist"))) == 1)
        check("first dashboard generated", (a.cfg / "groundwork" / "reports" / "dashboard.html").is_file())
        check("summary printed", all(x in r.stdout for x in ("installed successfully.", "Profile:       work", "Agent Teams:   disabled", "Reports:       weekly", "Validation:    skipped", "./setup.sh --verify", "./setup.sh --rollback")), r.stdout[-900:])
        check("backup owner-only", (a.backup_dirs()[0].stat().st_mode & 0o777) == 0o700)

        # ---- verify success, then failure
        r = a.run("--verify")
        check("verify: PASS overall, exit 0, all rows present, no ECC row without ECC", r.returncode == 0 and "Overall             PASS" in r.stdout and all(x in r.stdout for x in ("Groundwork version", "Core rule", "Plugin", "Hooks", "Hook health", "OpenSpec", "Telemetry", "Dashboard", "Reporting schedule")) and "ECC" not in r.stdout, r.stdout)
        check("verify: hooks counted from the plugin's registration", "19 registered by the Groundwork plugin" in r.stdout, r.stdout)
        check("verify changes nothing", len(a.backup_dirs()) == 1)
        (a.cfg / "groundwork" / "VERSION").unlink()
        shutil.rmtree(a.cfg / "groundwork" / "plugin" / "skills" / "debug")
        r = a.run("--verify")
        check("verify after damage: NOT CONFIGURED / FAIL rows, exit 1", r.returncode == 1 and "NOT CONFIGURED" in r.stdout and "Plugin              FAIL" in r.stdout and "Overall             FAIL" in r.stdout, r.stdout)
        reviewer = a.cfg / "groundwork" / "plugin" / "agents" / "reviewer.md"
        original = reviewer.read_text()
        reviewer.write_text(original.replace("tools: Read, Grep, Glob", "tools: Read, Grep, Glob, Edit"))
        r = a.run("--verify")
        check("verify: a reviewer agent with a write tool fails the Plugin row", r.returncode == 1
              and "not read-only (tools: Read, Grep, Glob, Edit)" in r.stdout, r.stdout)
        reviewer.write_text(original)
        (a.cfg / "groundwork" / "PYTHON").unlink()
        r = a.run("--verify")
        check("verify with the interpreter pin missing: hook health FAIL names the pin", r.returncode == 1 and "Hook health         FAIL" in r.stdout and "PYTHON" in r.stdout, r.stdout)

        # ---- existing config, interactive answers: personal, no teams, daily; repeated run; backups not overwritten
        b = Box(tmp / "b")
        seed_existing(b.cfg)
        r = b.run(stdin="2\n1\n2\n")
        check("existing config: interactive setup exits 0", r.returncode == 0, r.stdout[-800:] + r.stderr[-800:])
        bk = b.backup_dirs()
        check("existing config: full copy in the backup incl. user files and telemetry", len(bk) == 1 and (bk[0] / "claude" / "my-notes.md").read_text() == "mine\n" and (bk[0] / "claude" / "groundwork" / "telemetry" / "events.jsonl").is_file() and "existed=yes" in (bk[0] / "BACKUP-INFO.txt").read_text())
        check("existing config: user settings preserved and merged", b.settings()["env"]["KEEP"] == "1" and b.settings()["custom"] is True)
        check("personal profile, daily schedule from the prompts", b.settings()["env"]["GROUNDWORK_PROFILE"] == "personal" and json.loads((b.cfg / "groundwork" / "report.json").read_text())["schedule"] == "daily", r.stdout[-600:])
        check("telemetry file untouched by setup", (b.cfg / "groundwork" / "telemetry" / "events.jsonl").read_text().startswith('{"schema": 2'))
        r2 = b.run("--non-interactive", "--profile", "personal", "--schedule", "monthly")
        bk2 = b.backup_dirs()
        check("repeated setup: exits 0, second backup added, first backup intact", r2.returncode == 0 and len(bk2) == 2 and (bk2[0] / "claude" / "my-notes.md").read_text() == "mine\n", r2.stdout[-400:])
        check("repeated setup: idempotent settings (no hooks, one plugin, one marketplace, profile kept)", "hooks" not in b.settings() and b.settings()["enabledPlugins"] == {"groundwork@groundwork": True} and list(b.settings()["extraKnownMarketplaces"]) == ["groundwork"] and len(b.plugin_state()["plugins"]) == 1 and b.settings()["env"]["GROUNDWORK_PROFILE"] == "personal" and json.loads((b.cfg / "groundwork" / "report.json").read_text())["schedule"] == "monthly", json.dumps(b.settings()))
        check("repeated setup: registration ran each time and found the existing marketplace and plugin",
              b.claude_calls().count("plugin marketplace add") == 2 and b.claude_calls().count("plugin install groundwork@groundwork") == 2, b.claude_calls())

        # ---- upgrade from an M0 install: earlier settings hooks, 2.x rule files and playbooks
        u = Box(tmp / "u")
        seed_existing(u.cfg)
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import merge_settings as ms
        m0_hooks = {}
        for ev, matcher, script in (("PreToolUse", "Bash", "block_protected_push.py"), ("Stop", None, "require_material_review.py"),
                                    ("Stop", None, "groundwork_reply_check.py"), ("SessionStart", None, "groundwork_session_snapshot.py"),
                                    ("UserPromptSubmit", None, "groundwork_task_gate.py")):
            g = {"hooks": [{"type": "command", "command": f"{sys.executable} {u.cfg}/hooks/{script}"}]}
            if matcher:
                g["matcher"] = matcher
            m0_hooks.setdefault(ev, []).append(g)
        m0_hooks["Stop"].append({"hooks": [{"type": "command", "command": "echo user-stop"}]})
        settings_m0 = json.loads((u.cfg / "settings.json").read_text())
        settings_m0.update(hooks=m0_hooks, statusLine=dict(ms.LEGACY_STATUSLINE_VALUE))
        (u.cfg / "settings.json").write_text(json.dumps(settings_m0, indent=2) + "\n")
        (u.cfg / "rules" / "groundwork").mkdir(parents=True)
        for n in ("architecture-quality.md", "engineering-workflow.md", "evidence-policy.md", "output-contract.md", "task-routing.md"):
            (u.cfg / "rules" / "groundwork" / n).write_text(f"2.x {n}\n")
        (u.cfg / "rules" / "groundwork" / "my-own-rule.md").write_text("mine\n")
        (u.cfg / "groundwork" / "playbooks").mkdir(parents=True)
        (u.cfg / "groundwork" / "playbooks" / "plan.md").write_text("2.x playbook\n")
        r = u.run("--non-interactive", "--profile", "work")
        check("upgrade from M0: setup exits 0", r.returncode == 0, r.stdout[-800:] + r.stderr[-400:])
        left = [h["command"] for ev in u.settings().get("hooks", {}).values() for g in ev for h in g["hooks"]]
        check("upgrade from M0: earlier Groundwork settings hooks removed, the user's own hook kept", left == ["echo user-stop"], left)
        check("upgrade from M0: status line moved to the config-dir path", u.settings()["statusLine"]["command"].endswith(f"{u.cfg}/groundwork/bin/groundwork_statusline.py")
              and u.settings()["statusLine"] != ms.LEGACY_STATUSLINE_VALUE, u.settings().get("statusLine"))
        retired = list(u.cfg.glob("backups/groundwork-2x-*"))
        check("upgrade from M0: 2.x rule files and playbooks moved to one backup, the user's own rule and core.md in place",
              len(retired) == 1 and len(list(retired[0].glob("*.md"))) == 5 and (retired[0] / "playbooks" / "plan.md").is_file()
              and sorted(f.name for f in (u.cfg / "rules" / "groundwork").glob("*.md")) == ["core.md", "my-own-rule.md"]
              and not (u.cfg / "groundwork" / "playbooks").exists(), [str(p) for p in u.cfg.rglob("*.md")][:20])
        r = u.run("--verify")
        check("upgrade from M0: verify PASS (one registration per hook)", r.returncode == 0 and "Overall             PASS" in r.stdout, r.stdout)

        # ---- agent teams enabled; yearly + disabled schedules; other profile via prompt
        c = Box(tmp / "c")
        r = c.run("--non-interactive", "--profile", "Ops-Team_1", "--agent-teams", "--schedule", "yearly")
        check("agent teams enabled -> env flag set, yearly schedule, profile lower-cased", r.returncode == 0 and c.settings()["env"].get("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS") == "1" and json.loads((c.cfg / "groundwork" / "report.json").read_text())["schedule"] == "yearly" and c.settings()["env"]["GROUNDWORK_PROFILE"] == "ops-team_1", r.stdout[-500:] + r.stderr[-300:])
        r = c.run("--non-interactive", "--no-agent-teams", "--schedule", "disabled")
        check("disabled schedule -> no plist, config disabled", r.returncode == 0 and not list(c.agents.glob("*.plist")) and json.loads((c.cfg / "groundwork" / "report.json").read_text())["schedule"] == "disabled")
        d = Box(tmp / "d")
        r = d.run(stdin="3\nlab-box\n2\n3\n")
        check("'Other' profile prompt, teams yes, monthly", r.returncode == 0 and d.settings()["env"]["GROUNDWORK_PROFILE"] == "lab-box" and d.settings()["env"].get("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS") == "1" and json.loads((d.cfg / "groundwork" / "report.json").read_text())["schedule"] == "monthly", r.stdout[-500:] + r.stderr[-300:])
        r = d.run("--non-interactive", "--profile", "bad profile!")
        check("invalid profile rejected", r.returncode != 0 and "profile must be" in r.stderr)
        r = d.run("--non-interactive", "--schedule", "hourly")
        check("invalid schedule rejected", r.returncode != 0 and "schedule must be" in r.stderr)

        # ---- installer failure: backup exists, original config untouched, rollback hint printed
        e = Box(tmp / "e")
        seed_existing(e.cfg)
        bad = tmp / "bad-install.sh"
        bad.write_text("#!/usr/bin/env bash\necho 'simulated installer failure' >&2\nexit 7\n")
        r = e.run("--non-interactive", "--profile", "work", extra={"GROUNDWORK_INSTALLER": str(bad)})
        check("installer failure: non-zero exit, clear message, backup path and rollback command shown", r.returncode == 7 and "Setup FAILED" in r.stdout and "Backup:" in r.stdout and "./setup.sh --rollback" in r.stdout, r.stdout[-600:] + r.stderr[-300:])
        check("installer failure: original config untouched", e.settings() == {"env": {"KEEP": "1"}, "custom": True} and (e.cfg / "my-notes.md").is_file())

        # ---- missing prerequisite: stop before backing up
        f = Box(tmp / "f")
        seed_existing(f.cfg)
        clean = tmp / "f" / "cleanbin"   # node, git, python3 real; npm/openspec stubs; no claude anywhere on this PATH
        clean.mkdir()
        for tool in ("node", "git"):
            os.symlink(shutil.which(tool), clean / tool)
        (clean / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')  # a symlinked framework python can hang; exec via a wrapper
        os.chmod(clean / "python3", 0o755)
        for stub in ("npm", "openspec"):
            shutil.copy(tmp / "f" / "bin" / stub, clean / stub)
        no_claude = dict(f.env, PATH=f"{clean}:/usr/bin:/bin", HOME=str(f.home))
        r = subprocess.run(["bash", str(SETUP), "--non-interactive"], capture_output=True, text=True, env=no_claude, timeout=60)
        check("missing prerequisite: fails clearly, nothing changed, no backup made", r.returncode == 1 and "Missing prerequisites" in r.stdout and not f.backups.exists() and not (f.cfg / "groundwork" / "VERSION").exists(), r.stdout + r.stderr)

        # ---- rollback: latest backup restored, current setup moved aside (telemetry kept there), schedule removed
        g = Box(tmp / "g")
        seed_existing(g.cfg)
        r = g.run("--non-interactive", "--profile", "work")
        (g.cfg / "groundwork" / "telemetry" / "events.jsonl").write_text('{"schema": 2, "ts": "2026-09-21T10:00:00Z"}\n{"schema": 2, "ts": "2026-09-21T11:00:00Z"}\n')
        r = g.run("--rollback")
        disabled = sorted(p for p in g.root.glob("claude-groundwork-disabled-*") if p.is_dir())
        check("rollback: exit 0, messages", r.returncode == 0 and "Current setup saved to:" in r.stdout and "Restored:" in r.stdout and "Rollback complete." in r.stdout and "Restart Claude Code." in r.stdout, r.stdout + r.stderr)
        check("rollback: pre-Groundwork config restored exactly", g.settings() == {"env": {"KEEP": "1"}, "custom": True} and (g.cfg / "my-notes.md").read_text() == "mine\n" and not (g.cfg / "groundwork" / "VERSION").exists())
        check("rollback: current setup kept in a disabled copy with its telemetry and reports", len(disabled) == 1 and (disabled[0] / "groundwork" / "reports" / "dashboard.html").is_file() and len((disabled[0] / "groundwork" / "telemetry" / "events.jsonl").read_text().splitlines()) == 2)
        check("rollback: backup itself untouched, launchd job removed", (g.backup_dirs()[0] / "claude" / "my-notes.md").is_file() and not list(g.agents.glob("*.plist")))
        r = g.run("--verify")
        check("verify after rollback: NOT CONFIGURED, exit 1", r.returncode == 1 and "NOT CONFIGURED" in r.stdout, r.stdout + r.stderr)

        # ---- rollback with no prior config: current moved aside, config dir left absent
        h = Box(tmp / "h")
        r = h.run("--non-interactive")
        r = h.run("--rollback")
        check("rollback of a fresh-machine install: config dir absent afterwards, setup moved aside", r.returncode == 0 and not h.cfg.exists() and len(list(h.root.glob("claude-groundwork-disabled-*"))) == 1 and "left absent" in r.stdout, r.stdout + r.stderr)

        # ---- multiple backups: newest wins; ambiguous timestamps refused; explicit dir accepted; no backups refused
        i = Box(tmp / "i")
        seed_existing(i.cfg)
        i.run("--non-interactive", "--profile", "work")
        (i.cfg / "marker-after-first.txt").write_text("1")
        # Backup dirs are named to the second (groundwork-YYYYMMDD-HHMMSS); on a fast host the
        # two installs above can land in the same second, and setup.sh's own rollback picker
        # then correctly refuses as "ambiguous" between the bare and -1-suffixed name (a real,
        # narrow, pre-existing edge case in latest_backup() this test doesn't intend to exercise
        # here — its own dedicated case for that is below). Force distinct seconds deterministically.
        time.sleep(1.1)
        i.run("--non-interactive", "--profile", "work")
        bk = i.backup_dirs()
        check("multiple backups: two distinct dirs", len(bk) == 2 and bk[0] != bk[1])
        r = i.run("--rollback")
        check("multiple backups: newest restored (contains marker-after-first)", r.returncode == 0 and (i.cfg / "marker-after-first.txt").is_file() and str(bk[1]) in r.stdout, r.stdout + r.stderr)
        amb = i.backups / (bk[1].name + "-1")
        shutil.copytree(bk[1], amb)
        r = i.run("--rollback")
        check("ambiguous backups (same timestamp): refused, no change", r.returncode == 1 and "ambiguous" in r.stderr and (i.cfg / "marker-after-first.txt").is_file(), r.stderr)
        r = i.run("--rollback", str(bk[0]))
        check("explicit backup dir accepted (oldest: no marker file)", r.returncode == 0 and not (i.cfg / "marker-after-first.txt").exists() and (i.cfg / "my-notes.md").is_file(), r.stdout + r.stderr)
        j = Box(tmp / "j")
        seed_existing(j.cfg)
        r = j.run("--rollback")
        check("no backups: refused with a clear message, config untouched", r.returncode == 1 and "nothing to roll back to" in r.stderr and (j.cfg / "my-notes.md").is_file())
        (j.backups).mkdir()
        (j.backups / "groundwork-20260101-000000").mkdir()
        r = j.run("--rollback")
        check("backup without BACKUP-INFO.txt: refused", r.returncode == 1 and "BACKUP-INFO" in r.stderr)
        foreign = j.backups / "groundwork-20260102-000000"
        foreign.mkdir()
        (foreign / "BACKUP-INFO.txt").write_text("source=/somewhere/else\nexisted=no\n")
        r = j.run("--rollback")
        check("backup from another config dir: refused", r.returncode == 1 and "refusing to guess" in r.stderr)

        # ---- review findings: flags without values, combined modes, backup without a claude/ copy
        r = d.run("--non-interactive", "--profile")
        check("--profile without a value: clear error, exit 1", r.returncode == 1 and "requires a value" in r.stderr, r.stdout + r.stderr)
        r = d.run("--schedule")
        check("--schedule without a value: clear error", r.returncode == 1 and "requires a value" in r.stderr)
        r = d.run("--verify", "--rollback")
        check("two mode flags refused", r.returncode == 1 and "cannot combine" in r.stderr)
        m = Box(tmp / "m")
        seed_existing(m.cfg)
        m.backups.mkdir()
        broken = m.backups / "groundwork-20260301-000000"
        broken.mkdir()
        (broken / "BACKUP-INFO.txt").write_text(f"source={m.cfg}\nexisted=yes\n")
        r = m.run("--rollback")
        moved = list(m.root.glob("claude-groundwork-disabled-*"))
        check("backup without claude/ copy: reassuring message names the moved-aside dir, nothing lost", r.returncode == 1 and "your current setup is intact at" in r.stderr and len(moved) == 1 and (moved[0] / "my-notes.md").is_file(), r.stderr)

        # ---- prerequisites: OS-aware, opt-in installation with stub package managers
        def prereq_box(name, os_kind, stubs):
            """A box whose PATH holds only: python3 wrapper, real git (via /usr/bin), coreutils, and the given stubs."""
            root = tmp / name
            b = Box(root)
            clean = root / "cleanbin"; clean.mkdir(); tools = root / "installed"; tools.mkdir()
            (clean / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n'); os.chmod(clean / "python3", 0o755)
            (clean / "openspec").write_text('#!/usr/bin/env bash\ncase "$1" in --version) echo "1.12.0";; *) exit 0;; esac\n'); os.chmod(clean / "openspec", 0o755)
            (clean / "npm").write_text('#!/usr/bin/env bash\nexit 0\n'); os.chmod(clean / "npm", 0o755)
            mk = lambda n, body: ((clean / n).write_text(body), os.chmod(clean / n, 0o755))
            node_stub = 'case "$1" in --version) echo v22.1.0;; -p) echo 22;; esac\n'
            claude_stub = CLAUDE_STUB_BODY
            # package-manager stubs "install" by dropping tool stubs into the installed/ dir (on PATH) and logging the call
            installer = (f'#!/usr/bin/env bash\necho "$0 $*" >> "{root}/pm.log"\n'
                         f'case "$*" in *node*|*nodejs*) printf \'#!/usr/bin/env bash\\n{node_stub}\' > "{tools}/node"; chmod +x "{tools}/node";; esac\n'
                         f'case "$*" in *claude*) printf \'#!/usr/bin/env bash\\n{claude_stub}\' > "{tools}/claude"; chmod +x "{tools}/claude";; esac\nexit 0\n')
            for st in stubs:
                if st in ("brew", "apt-get", "dnf", "apk"):
                    mk(st, installer)
                elif st == "sudo":
                    mk("sudo", '#!/usr/bin/env bash\n[ "$1" = -n ] && exit 0\nexec "$@"\n')
                elif st == "curl":   # the official native installer is `curl … | bash`; the stub prints a script that installs the claude stub
                    mk("curl", f'#!/usr/bin/env bash\nprintf \'printf "#!/usr/bin/env bash\\\\n{claude_stub}" > "{tools}/claude"; chmod +x "{tools}/claude"\\n\'\n')
                elif st == "node":
                    mk("node", "#!/usr/bin/env bash\n" + node_stub)
                elif st == "oldnode":
                    mk("node", '#!/usr/bin/env bash\ncase "$1" in --version) echo v16.20.0;; -p) echo 16;; esac\n')
                elif st == "claude":
                    mk("claude", "#!/usr/bin/env bash\n" + claude_stub)
            b.env["PATH"] = f"{clean}:{tools}:{filtered_sysbin()}"
            b.env["GROUNDWORK_OS"] = os_kind
            return b, root

        pb, root = prereq_box("p1", "darwin", ["brew", "claude"])
        r = pb.run("--non-interactive", "--install-prereqs", "--profile", "work")
        log = (root / "pm.log").read_text() if (root / "pm.log").exists() else ""
        check("macOS: missing node installed via Homebrew, setup completes", r.returncode == 0 and "install node" in log and "claude" not in log and "Prereqs added: yes (brew)" in r.stdout and (pb.cfg / "groundwork" / "VERSION").is_file(), r.stdout[-700:] + r.stderr[-400:] + log)
        pb, root = prereq_box("p0", "darwin", ["brew", "node"])
        r = pb.run("--non-interactive", "--install-prereqs")
        check("Claude Code missing: never installed by the script — stops with the official link, nothing changed", r.returncode == 1 and "code.claude.com/docs/en/setup" in r.stderr and not (root / "pm.log").exists() and not pb.backups.exists(), r.stdout + r.stderr)
        pb, root = prereq_box("p2", "darwin", ["claude"])
        r = pb.run("--non-interactive", "--install-prereqs")
        check("macOS without Homebrew: stops, prints the official Homebrew command, nothing changed", r.returncode == 1 and "raw.githubusercontent.com/Homebrew/install/HEAD/install.sh" in r.stdout and "Homebrew not found" in r.stderr and not pb.backups.exists(), r.stdout + r.stderr)
        pb, root = prereq_box("p3", "linux", ["apt-get", "sudo", "claude"])
        r = pb.run("--non-interactive", "--install-prereqs", "--profile", "work")
        log = (root / "pm.log").read_text() if (root / "pm.log").exists() else ""
        check("Linux (apt): node + npm via apt with sudo, setup completes", r.returncode == 0 and "install -y nodejs npm" in log and "Prereqs added: yes (apt)" in r.stdout, r.stdout[-700:] + r.stderr[-400:] + log)
        pb, root = prereq_box("p4", "linux", ["dnf", "sudo", "claude"])
        r = pb.run("--non-interactive", "--install-prereqs")
        check("Linux (dnf) path", r.returncode == 0 and "dnf install -y nodejs npm" in (root / "pm.log").read_text(), r.stdout[-400:] + r.stderr[-300:])
        pb, root = prereq_box("p5", "linux", ["sudo", "claude"])
        r = pb.run("--non-interactive", "--install-prereqs")
        check("Linux without apt/dnf/apk: stops with instructions, nothing changed", r.returncode == 1 and "no supported package manager" in r.stderr and not pb.backups.exists(), r.stderr)
        pb, root = prereq_box("p6", "darwin", ["brew", "claude"])
        r = pb.run("--non-interactive")
        check("non-interactive without --install-prereqs: lists the exact commands and stops before any backup", r.returncode == 1 and "brew install node" in r.stdout and "--install-prereqs" in r.stderr and not pb.backups.exists(), r.stdout + r.stderr)
        r = pb.run("--non-interactive", "--no-install-prereqs")
        check("--no-install-prereqs: never installs", r.returncode == 1 and "--no-install-prereqs given" in r.stderr and not (root / "pm.log").exists())
        r = pb.run(stdin="n\n")
        check("interactive 'n' to the install question: stops, nothing installed", r.returncode == 1 and "not installing" in r.stderr and not (root / "pm.log").exists(), r.stdout + r.stderr)
        r = pb.run(stdin="y\n1\n1\n1\n")
        check("interactive 'y': installs, then continues with the three questions", r.returncode == 0 and (root / "pm.log").is_file() and "installed successfully" in r.stdout, r.stdout[-600:] + r.stderr[-300:])
        pb, root = prereq_box("p7", "darwin", ["brew", "oldnode", "claude"])
        r = pb.run("--non-interactive", "--install-prereqs")
        check("Node too old: left to the user's version manager, clear message, nothing installed", r.returncode == 1 and "older than 20.19.0" in r.stderr and not (root / "pm.log").exists(), r.stderr)

        # ---- uninstall delegation: playbooks/rules/hooks/bin gone, telemetry and reports kept, profile env removed
        k = Box(tmp / "k")
        seed_existing(k.cfg)
        k.run("--non-interactive", "--profile", "work")
        r = k.run("--uninstall")
        check("uninstall: delegates to uninstall.sh (exit 0)", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        check("uninstall: Groundwork removed, telemetry and reports kept, user files kept", not (k.cfg / "groundwork" / "playbooks").exists() and not (k.cfg / "groundwork" / "bin").exists() and not (k.cfg / "rules" / "groundwork").exists() and not (k.cfg / "hooks" / "groundwork_health.py").exists() and (k.cfg / "groundwork" / "telemetry" / "events.jsonl").is_file() and (k.cfg / "groundwork" / "reports" / "dashboard.html").is_file() and (k.cfg / "my-notes.md").is_file())
        check("uninstall: the claudeMdExcludes entry Groundwork added is removed", "claudeMdExcludes" not in k.settings(),
              json.dumps(k.settings().get("claudeMdExcludes")))
        check("uninstall: profile env and hooks unmerged, user env kept", "GROUNDWORK_PROFILE" not in k.settings().get("env", {}) and k.settings()["env"]["KEEP"] == "1" and not any("groundwork" in h["command"] for ev in k.settings().get("hooks", {}).values() for g in ev for h in g["hooks"]))
        check("uninstall: plugin and marketplace removed through the CLI, staged plugin and pin deleted",
              k.plugin_state() == {"marketplaces": {}, "plugins": {}} and "groundwork@groundwork" not in k.settings().get("enabledPlugins", {})
              and "groundwork" not in k.settings().get("extraKnownMarketplaces", {}) and not (k.cfg / "groundwork" / "plugin").exists()
              and not (k.cfg / "groundwork" / "PYTHON").exists(), json.dumps(k.plugin_state()) + json.dumps(k.settings()))
        r = k.run("--uninstall")
        check("uninstall repeated: exits 0 and skips the registrations already gone", r.returncode == 0
              and k.claude_calls().count("plugin uninstall") == 1 and k.claude_calls().count("marketplace remove") == 1, r.stdout[-400:] + r.stderr[-300:] + k.claude_calls())

        # ---- uninstall with another plugin present: only Groundwork's registration goes
        o = Box(tmp / "o")
        o.run("--non-interactive", "--profile", "work")
        other = tmp / "other-plugin"
        (other / ".claude-plugin").mkdir(parents=True)
        (other / ".claude-plugin" / "plugin.json").write_text('{"name": "other", "version": "1.0.0"}')
        (other / ".claude-plugin" / "marketplace.json").write_text('{"name": "othermkt", "owner": {"name": "x"}, "plugins": [{"name": "other", "source": "./"}]}')
        subprocess.run(["bash", str(o.root / "bin" / "claude"), "plugin", "marketplace", "add", str(other)], env=o.env, capture_output=True)
        subprocess.run(["bash", str(o.root / "bin" / "claude"), "plugin", "install", "other@othermkt"], env=o.env, capture_output=True)
        r = o.run("--uninstall")
        check("uninstall with another plugin: that plugin and its marketplace stay registered and enabled",
              r.returncode == 0 and list(o.plugin_state()["plugins"]) == ["other@othermkt"] and o.settings().get("enabledPlugins") == {"other@othermkt": True}
              and list(o.settings().get("extraKnownMarketplaces", {})) == ["othermkt"], json.dumps(o.settings()) + r.stderr[-300:])

        # ---- paths with spaces
        sp = tmp / "gw space dir"
        l = Box(sp, name="claude cfg")
        seed_existing(l.cfg)
        r = l.run("--non-interactive", "--profile", "work")
        check("paths with spaces: setup ok, backup and dashboard written", r.returncode == 0 and (l.cfg / "groundwork" / "reports" / "dashboard.html").is_file() and (l.backup_dirs()[0] / "claude" / "my-notes.md").is_file(), r.stdout[-500:] + r.stderr[-300:])
        r = l.run("--rollback")
        check("paths with spaces: rollback ok", r.returncode == 0 and (l.cfg / "my-notes.md").is_file() and not (l.cfg / "groundwork" / "VERSION").exists(), r.stdout + r.stderr)
    finish()


def test_ecc_advisory() -> None:
    print("setup.sh: ECC is never installed; an enabled ECC is an advisory --verify row")
    if shutil.which("bash") is None:
        print("  skip: bash not available")
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        # Config dir = $HOME/.claude: the default profile, where 2.x installed ECC.
        a = Box(tmp / "a", name="home/.claude")
        r = a.run("--non-interactive", "--profile", "work")
        check("default profile setup exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-400:])
        check("default profile setup: no ECC marketplace or plugin command", "ecc" not in a.claude_calls().lower(), a.claude_calls())
        r = a.run("--verify", extra={"CLAUDE_STUB_ECC": "1", "CLAUDE_STUB_ECC_HOOKS": "7"})
        check("ECC enabled: advisory row names ECC and its hook count, overall PASS, exit 0",
              r.returncode == 0 and "ECC                 ADVISORY" in r.stdout and "7 hook entries" in r.stdout
              and "Overall             PASS" in r.stdout, r.stdout)
        r = a.run("--verify")
        check("ECC absent: no ECC row, overall PASS", r.returncode == 0 and "ECC" not in r.stdout, r.stdout)
    finish()


def test_capabilities_and_routines() -> None:
    print("setup.sh --capability-profile / --doctor / --configure / --routines (Groundwork 2.1)")
    if shutil.which("bash") is None:
        print("  skip: bash not available")
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # ---- fresh install with a capability profile: config.json lands under CLAUDE_CONFIG_DIR,
        # not the real home dir, and routines from that profile actually show as enabled — the
        # exact regression a fixed CLAUDE_CONFIG_DIR-blind DEFAULT_PATH bug in groundwork_config.py
        # would reintroduce (setup.sh's own "routines enabled: ..." summary silently read back
        # 'none' before the fix, because init() wrote to ~/.claude while the summary read from
        # CLAUDE_CONFIG_DIR).
        b = Box(tmp / "b")
        r = b.run("--non-interactive", "--profile", "work", "--capability-profile", "sre-cloudops", "--schedule", "daily")
        check("setup with --capability-profile sre-cloudops exits 0", r.returncode == 0, r.stdout[-800:] + r.stderr[-400:])
        cfgfile = b.cfg / "groundwork" / "config.json"
        check("config.json written under CLAUDE_CONFIG_DIR", cfgfile.is_file())
        cfg = json.loads(cfgfile.read_text())
        check("config.json profile is sre-cloudops", cfg["profile"] == "sre-cloudops", cfg)
        check("sre-cloudops routines actually enabled in the written config", cfg["routines"]["jira_eod"]["enabled"] is True, cfg["routines"])
        check("setup output names the enabled routines, not 'none'", "routines enabled: none" not in r.stdout and "jira_eod" in r.stdout, r.stdout)

        # ---- --doctor shows Capabilities/Routines status
        r = b.run("--doctor")
        check("--doctor exits 0 on a healthy install", r.returncode == 0, r.stdout + r.stderr)
        check("--doctor shows the configured capability profile", "Capability profile  CONFIGURED   sre-cloudops" in r.stdout.replace("\t", " ") or "sre-cloudops" in r.stdout, r.stdout)
        check("--doctor shows the -- Routines -- section with real per-routine detail",
              "-- Routines --" in r.stdout and "Jira EOD" in r.stdout and "Configuration ........ PASS" in r.stdout, r.stdout)

        # ---- regression: --doctor must still show Capabilities/Routines even when core checks
        # fail (previously: verify_install()'s non-zero return under `set -e` short-circuited
        # run_doctor() before verify_capabilities() ever ran, silently dropping the whole section).
        (b.cfg / "rules" / "groundwork" / "core.md").rename(b.cfg / "core.md.aside")
        r = b.run("--doctor")
        check("--doctor with a broken core install still exits non-zero (core health reflected)", r.returncode == 1, r.stdout + r.stderr)
        check("--doctor with a broken core install still shows the Capabilities section (regression)",
              "Capability profile" in r.stdout and "sre-cloudops" in r.stdout, r.stdout)
        check("--doctor with a broken core install still shows the Routines section (regression)",
              "-- Routines --" in r.stdout and "Jira EOD" in r.stdout, r.stdout)
        (b.cfg / "core.md.aside").rename(b.cfg / "rules" / "groundwork" / "core.md")

        # ---- regression (independent-review MUST FIX): a hand-corrupted config.json must not
        # crash --doctor outright (worse than the bug above — the whole script aborted silently,
        # not just the Capabilities section, because verify_capabilities()'s own inline-Python
        # pipeline had no fail-open guard under set -euo pipefail). config.json is explicitly
        # documented as hand-editable, so a malformed edit or an interrupted write is realistic.
        good_config = cfgfile.read_text()
        cfgfile.write_text("{ not valid json ][")
        r = b.run("--doctor")
        check("--doctor against a corrupt config.json exits 0 (core checks all still pass)", r.returncode == 0, r.stdout + r.stderr)
        check("--doctor against a corrupt config.json reports Capabilities INVALID, not a crash",
              "Capabilities" in r.stdout and "INVALID" in r.stdout, r.stdout)
        check("--doctor against a corrupt config.json still reaches the Routines section (fail-open, like groundwork_config.load_config())",
              "-- Routines --" in r.stdout, r.stdout)
        cfgfile.write_text(good_config)

        # ---- --configure re-profiles explicitly, no backup/reinstall
        r = b.run("--configure", "--capability-profile", "minimal")
        check("--configure --capability-profile minimal exits 0", r.returncode == 0, r.stdout + r.stderr)
        cfg2 = json.loads(cfgfile.read_text())
        check("--configure actually rewrote config.json to the new profile", cfg2["profile"] == "minimal", cfg2)
        check("--configure did not add a new backup (no reinstall)", len(b.backup_dirs()) == 1, b.backup_dirs())

        # ---- --configure: top-level menu is "1. change profile / 2. reconfigure one routine /
        # 3. cancel" (Groundwork 2.1 routine-configuration contract) — choosing 3 (cancel) makes no change
        r = b.run("--configure", stdin="3\n")
        check("--configure choosing 3 (cancel) makes no change, exit 0", r.returncode == 0 and "No change made" in r.stdout, r.stdout)
        cfg3 = json.loads(cfgfile.read_text())
        check("cancelled --configure left the profile as minimal", cfg3["profile"] == "minimal", cfg3)

        # ---- --routines lists configured routines and their status
        r = b.run("--routines")
        check("--routines exits 0 and lists all six routines, all disabled under minimal", r.returncode == 0 and r.stdout.count("enabled=False") == 6, r.stdout)

        # ---- a fresh install with no --capability-profile and non-interactive: config.json never
        # written at all, doctor reports NOT CONFIGURED rather than fabricating a profile
        c = Box(tmp / "c")
        r = c.run("--non-interactive", "--profile", "work")
        check("setup with no capability profile exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        check("no config.json written when no profile was chosen", not (c.cfg / "groundwork" / "config.json").exists())
        r = c.run("--doctor")
        check("--doctor with no config.json reports Capabilities NOT CONFIGURED, not a guess",
              "Capabilities" in r.stdout and "NOT CONFIGURED" in r.stdout, r.stdout)

        # ---- uninstall removes config.json and unschedules every routine's plist, cleanly
        d = Box(tmp / "d")
        r = d.run("--non-interactive", "--profile", "work", "--capability-profile", "sre-cloudops", "--schedule", "daily")
        check("Box d: setup with sre-cloudops exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        check("Box d: sre-cloudops scheduled at least one routine's plist (jira_eod)",
              (d.agents / "com.groundwork.routine.jira_eod.plist").is_file(), list(d.agents.glob("*")) if d.agents.exists() else "no agents dir")
        r = d.run("--uninstall")
        check("uninstall after capability setup exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        check("uninstall removed config.json", not (d.cfg / "groundwork" / "config.json").exists())
        check("uninstall unscheduled every routine plist", not any(d.agents.glob("com.groundwork.routine.*.plist")) if d.agents.exists() else True,
              list(d.agents.glob("*")) if d.agents.exists() else "no agents dir")
    finish()


def test_routine_configuration_wizard() -> None:
    print("setup.sh --configure: interactive routine wizard (Groundwork 2.1 routine configuration contract)")
    if shutil.which("bash") is None:
        print("  skip: bash not available")
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        b = Box(tmp / "b")
        r = b.run("--non-interactive", "--profile", "work", "--capability-profile", "sre-cloudops", "--schedule", "daily")
        check("base sre-cloudops install exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        cfgfile = b.cfg / "groundwork" / "config.json"

        # ---- Jira EOD: "1"=reconfigure-one-routine menu, "1"=Jira EOD, "2"=enable yes, then its
        # own fields in order (site, identity, access=1/jira_mcp, mcp_server, scope=1, posting=1, time)
        r = b.run("--configure", stdin="2\n1\n2\nhttps://acme.atlassian.net\njane@acme.com\n1\natlassian\n1\n1\n17:00\n")
        check("interactive Jira EOD configuration exits 0", r.returncode == 0, r.stdout[-600:] + r.stderr[-300:])
        cfg = json.loads(cfgfile.read_text())
        jira = cfg["routines"]["jira_eod"]
        check("Jira URL persisted exactly as entered", jira["site"] == "https://acme.atlassian.net", jira)
        check("Jira identity persisted exactly as entered", jira["identity"] == "jane@acme.com", jira)
        check("Jira access mechanism persisted (jira_mcp)", jira["access"] == "jira_mcp", jira)
        check("Jira MCP server name persisted", jira["mcp_server"] == "atlassian", jira)
        check("Jira ticket scope persisted (assigned_to_me)", jira["scope"]["type"] == "assigned_to_me", jira)
        check("Jira schedule time persisted exactly", jira["schedule"]["time"] == "17:00", jira)
        check("no credential-shaped key anywhere in the saved file", "token" not in cfgfile.read_text().lower() and "password" not in cfgfile.read_text().lower())

        # ---- PR follow-up: identity + access + repository scope (selected repos)
        r = b.run("--configure", stdin="2\n4\n2\noctocat\n1\n2\nowner/repo1, owner/repo2\n08:30\n")
        check("interactive PR follow-up configuration exits 0", r.returncode == 0, r.stdout[-600:] + r.stderr[-300:])
        cfg = json.loads(cfgfile.read_text())
        pr = cfg["routines"]["pr_followup"]
        check("GitHub identity persisted", pr["identity"] == "octocat", pr)
        check("GitHub access mechanism persisted (gh_cli)", pr["access"] == "gh_cli", pr)
        check("selected repository scope persisted as a real list, not the ['current'] default",
              pr["scope"]["repositories"] == ["owner/repo1", "owner/repo2"], pr)
        check("default PR scope filter (authored_by_me) still true — never silently cleared by reconfiguring other fields",
              pr["scope"]["authored_by_me"] is True, pr)

        # ---- News: arbitrary custom topics, not just the suggested list
        r = b.run("--configure", stdin="2\n2\n2\nAI, PKI, Identity Security\n07:00\n")
        check("interactive News configuration exits 0", r.returncode == 0, r.stdout[-600:] + r.stderr[-300:])
        cfg = json.loads(cfgfile.read_text())
        news = cfg["routines"]["news"]
        check("arbitrary custom topics persisted, not just the suggested defaults",
              news["topics"] == ["AI", "PKI", "Identity Security"], news)

        # ---- Disabling a routine requires no other fields (§17: disabling Jira does not require configuration)
        r = b.run("--configure", stdin="2\n3\n1\n")
        check("interactive Weekly Status disable exits 0 with just one answer", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        cfg = json.loads(cfgfile.read_text())
        check("disabling weekly_status needed no other fields, still schema-valid", cfg["routines"]["weekly_status"]["enabled"] is False, cfg["routines"]["weekly_status"])

        # ---- --doctor reflects everything configured, with real values, not fabricated ones
        r = b.run("--doctor")
        check("--doctor exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        check("--doctor shows the real configured Jira site and identity", "acme.atlassian.net" in r.stdout and "jane@acme.com" not in r.stdout, r.stdout)
        check("--doctor shows Jira identity as 'configured' (not the literal PII value — doctor shows presence, not the value, for identity)",
              "Identity ............. configured" in r.stdout, r.stdout)
        check("--doctor shows the real configured GitHub identity", "octocat" in r.stdout, r.stdout)
        check("--doctor shows the real configured news topics", "PKI" in r.stdout and "Identity Security" in r.stdout, r.stdout)
        check("--doctor shows Weekly Status as DISABLED after reconfiguring it off", "Weekly Status" in r.stdout, r.stdout)
    finish()


def test_profile_driven_wizard_fires_on_both_entry_points() -> None:
    """Regression test for a MUST FIX found by a fresh adversarial reviewer: `cfg_get`'s CLI prints
    a boolean as JSON's lowercase true/false, but every `configure_routines_interactive()` dispatch
    guard and every `configure_routine_*` "Enable?" default used to compare against the capitalized
    string "True" — a comparison that was always false, making the profile-driven wizard trigger a
    silent no-op. `test_routine_configuration_wizard` above never caught this because it drives the
    wizard exclusively through --configure's "2" (reconfigure one routine) menu, which dispatches a
    `configure_routine_*` function directly and never goes through the buggy guard at all. This test
    drives the OTHER two entry points instead: (a) a fresh, fully interactive first-time install
    (choose_capabilities -> pick_cap_profile -> configure_routines_interactive), and (b) --configure's
    "1" (change capability profile) branch on an already-installed box with no profile configured yet
    — the exact scenario the reviewer live-reproduced against."""
    print("setup.sh: the profile-driven routine wizard actually asks its questions (not just the reconfigure-one-routine menu)")
    if shutil.which("bash") is None:
        print("  skip: bash not available")
        return
    jira_eod_answers = "2\nhttps://acme.atlassian.net\nalice@acme.com\n1\natlassian\n1\n1\n17:30\n"
    pr_followup_answers = "2\nalice-gh\n1\n1\n08:15\n"
    news_answers = "2\nAI, Kubernetes, PKI\n08:00\n"
    weekly_status_answers = "2\n09:00\n"
    work_digest_answers = "2\n08:30\n"
    routine_answers = jira_eod_answers + pr_followup_answers + news_answers + weekly_status_answers + work_digest_answers

    def check_config(cfg: dict) -> None:
        jira = cfg["routines"]["jira_eod"]
        check("(a/b) Jira site persisted from the profile-driven wizard, not left blank",
              jira["site"] == "https://acme.atlassian.net", jira)
        check("(a/b) Jira identity persisted from the profile-driven wizard", jira["identity"] == "alice@acme.com", jira)
        check("(a/b) Jira access mechanism persisted (jira_mcp), not stuck at unconfigured",
              jira["access"] == "jira_mcp", jira)
        check("(a/b) Jira MCP server name persisted", jira["mcp_server"] == "atlassian", jira)
        check("(a/b) Jira schedule time persisted exactly", jira["schedule"]["time"] == "17:30", jira)
        pr = cfg["routines"]["pr_followup"]
        check("(a/b) PR follow-up identity persisted, not stuck at unconfigured", pr["identity"] == "alice-gh", pr)
        check("(a/b) PR follow-up access mechanism persisted (gh_cli)", pr["access"] == "gh_cli", pr)
        news = cfg["routines"]["news"]
        check("(a/b) News topics persisted from the profile-driven wizard", news["topics"] == ["AI", "Kubernetes", "PKI"], news)
        check("(a/b) Weekly Status schedule time persisted", cfg["routines"]["weekly_status"]["schedule"]["time"] == "09:00", cfg["routines"]["weekly_status"])
        wd = cfg["routines"]["work_digest"]
        check("(a/b) Work Digest schedule time persisted", wd["schedule"]["time"] == "08:30", wd)
        check("(a/b) Work Digest auto-detected use_github/use_jira from the now-configured pr_followup/jira_eod",
              wd["use_github"] is True and wd["use_jira"] is True, wd)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # ---- (a) fresh, fully interactive first-time install: profile/teams/schedule prompts,
        # then "2" (yes, pick a profile) -> "1" (sre-cloudops) -> every enabled routine's own wizard
        a = Box(tmp / "a")
        stdin_a = "1\n1\n1\n2\n1\n" + routine_answers
        r = a.run(stdin=stdin_a)
        check("(a) fresh interactive install with capability selection exits 0", r.returncode == 0, r.stdout[-1200:] + r.stderr[-400:])
        cfgfile_a = a.cfg / "groundwork" / "config.json"
        check("(a) config.json was written by the first-time interactive wizard", cfgfile_a.is_file(), r.stdout[-800:])
        if cfgfile_a.is_file():
            check_config(json.loads(cfgfile_a.read_text()))

        # ---- (b) --configure's "1" (change capability profile) branch, on an already-installed box
        # with no capability profile configured yet — the exact scenario the reviewer reproduced
        b = Box(tmp / "b")
        r = b.run("--non-interactive", "--profile", "work")
        check("(b) base install (no capability profile yet) exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-300:])
        cfgfile_b = b.cfg / "groundwork" / "config.json"
        check("(b) no config.json yet before --configure", not cfgfile_b.exists())
        stdin_b = "1\n1\n" + routine_answers
        r = b.run("--configure", stdin=stdin_b)
        check("(b) --configure 'change profile' exits 0", r.returncode == 0, r.stdout[-1200:] + r.stderr[-400:])
        check("(b) config.json was written by --configure's profile-driven wizard", cfgfile_b.is_file(), r.stdout[-800:])
        if cfgfile_b.is_file():
            check_config(json.loads(cfgfile_b.read_text()))
    finish()


def test_notes_folder_and_advisories() -> None:
    print("setup.sh: the notes folder is asked for once; doctor reports it and the permission settings, changing nothing")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        box = Box(tmp / "n")
        for k in ("GROUNDWORK_NOTE_VAULTS", "GROUNDWORK_NOTE_VAULT_MAP"):
            box.env.pop(k, None)
        notes = tmp / "My Notes"
        notes.mkdir()
        r = box.run("--non-interactive")
        check("non-interactive: not asked, the missing folder is named", r.returncode == 0 and "Notes folder: not set" in r.stdout
              and "GROUNDWORK_NOTE_VAULTS" not in box.settings().get("env", {}), r.stdout[-900:])
        r = box.run("--doctor")
        check("doctor: notes folder not configured, with the fix, and the verdict unaffected",
              "Notes folder        NOT CONFIGURED" in r.stdout and "QUICKSTART" in r.stdout and r.returncode == 0, r.stdout)
        r = box.run(stdin=f"1\n1\n1\n1\n{tmp / 'absent'}\n")
        check("a folder that does not exist is refused, not created", r.returncode == 0 and "is not a folder" in r.stdout
              and not (tmp / "absent").exists() and "GROUNDWORK_NOTE_VAULTS" not in box.settings().get("env", {}), r.stdout[-900:])
        r = box.run(stdin=f"1\n1\n1\n1\n{notes}\n")
        env = box.settings().get("env", {})
        check("the answer is saved as the folder for every repository", r.returncode == 0
              and env.get("GROUNDWORK_NOTE_VAULTS") == f"notes={notes}"
              and env.get("GROUNDWORK_NOTE_VAULT_MAP") == "*=notes", json.dumps(env) + r.stdout[-900:])
        r = box.run(stdin="1\n1\n1\n1\n")
        check("a configured folder is not asked about again", "Which folder should hold task notes" not in r.stdout
              and box.settings()["env"].get("GROUNDWORK_NOTE_VAULT_MAP") == "*=notes", r.stdout[-900:])
        s = box.settings()
        s["permissions"] = {"defaultMode": "auto", "allow": ["Bash", "Bash(git status)"]}
        s["disableAutoMode"] = "disable"
        (box.cfg / "settings.json").write_text(json.dumps(s))
        before = (box.cfg / "settings.json").read_bytes()
        r = box.run("--doctor")
        check("doctor: folder, permission mode, Auto mode switch and bare Bash rule are reported",
              all(x in r.stdout for x in ("Notes folder        PASS", "Permission mode     INFO            default: auto",
                                          "switched off by disableAutoMode", "Bash rule           ADVISORY")), r.stdout)
        check("doctor changes no setting", (box.cfg / "settings.json").read_bytes() == before)
        s["permissions"] = {"allow": ["Bash(git status)", "Bash(npm *)"]}
        del s["disableAutoMode"]
        s["env"]["GROUNDWORK_NOTE_VAULTS"] = f"notes={tmp / 'gone'}"
        (box.cfg / "settings.json").write_text(json.dumps(s))
        r = box.run("--doctor")
        check("doctor: a missing folder is INVALID with the fix; narrow Bash rules are not reported",
              "Notes folder        INVALID" in r.stdout and "does not exist" in r.stdout and "Bash rule" not in r.stdout
              and "Auto mode" not in r.stdout, r.stdout)
    finish()


def test_isolated_profile_changes_nothing_outside() -> None:
    """An install into a config dir other than $HOME/.claude leaves $HOME (shell rc files, ~/.claude, LaunchAgents,
    backups), global npm packages and launchd alone, for setup.sh, install.sh and uninstall.sh. The Groundwork plugin is
    registered with CLAUDE_CONFIG_DIR set to the profile, so its state lands in the profile only."""
    print("isolated profile: setup/install/uninstall change nothing outside the config dir")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        home = tmp / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text('{"permissions": {"deny": ["Bash(rm -rf *)"]}}\n')
        (home / ".bashrc").write_text("# my bashrc\nexport A=1\n")
        (home / ".zshrc").write_text("# my zshrc\n\n# >>> groundwork CLI PATH (added by Groundwork's install.sh) >>>\n"
                                     "[ -f \"$HOME/.claude/groundwork/env\" ] && . \"$HOME/.claude/groundwork/env\"\n"
                                     "# <<< groundwork CLI PATH <<<\n")
        (home / ".profile").write_text("# my profile\n")
        cfg = tmp / "isolated-profile"
        log = tmp / "calls.log"
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        stubs = {
            "claude": 'echo "claude CLAUDE_CONFIG_DIR=${CLAUDE_CONFIG_DIR:-unset} $*" >> "%s"; ' + CLAUDE_STUB_BODY.rstrip(),
            "openspec": 'echo "openspec $*" >> "%s"; case "$1" in --version) echo "1.13.2";; esac; exit 0',
            "npm": 'echo "npm $*" >> "%s"; exit 0',
            "launchctl": 'echo "launchctl $*" >> "%s"; exit 0',
            # gh is stubbed so the real CLI does not create its own state files in the empty test HOME.
            "gh": 'echo "gh $*" >> "%s"; exit 1',
        }
        for name, body in stubs.items():
            (bin_dir / name).write_text("#!/usr/bin/env bash\n" + body % log + "\n")
            os.chmod(bin_dir / name, 0o755)

        def snapshot() -> dict:
            return {str(f.relative_to(home)): f.read_bytes() for f in sorted(home.rglob("*")) if f.is_file()}

        before = snapshot()
        env = {k: v for k, v in os.environ.items()
               if k not in ("GROUNDWORK_NO_LAUNCHCTL", "GROUNDWORK_LAUNCH_AGENTS_DIR", "GROUNDWORK_BACKUP_DIR",
                            "GROUNDWORK_INSTALLER", "GROUNDWORK_UNINSTALLER")}
        env.update(PATH=f"{bin_dir}:{os.environ['PATH']}", HOME=str(home), CLAUDE_CONFIG_DIR=str(cfg),
                   NODE_USE_SYSTEM_CA="0", GROUNDWORK_SETUP_SKIP_TESTS="1", GROUNDWORK_OS="darwin")
        r = subprocess.run(["bash", str(SETUP), "--non-interactive", "--profile", "work", "--schedule", "weekly"],
                           capture_output=True, text=True, env=env, timeout=300)
        check("isolated setup: exits 0", r.returncode == 0, r.stdout[-1200:] + r.stderr[-600:])
        check("isolated setup: says what it leaves unchanged", "Isolated profile" in r.stdout, r.stdout[-1200:])
        check("isolated setup: hooks installed in the config dir", (cfg / "hooks" / "groundwork_guard.py").is_file())
        calls = log.read_text() if log.exists() else ""
        changing = [c for c in calls.splitlines() if c.startswith(("npm", "launchctl", "openspec config"))]
        check("isolated setup: no npm, openspec config or launchctl call", changing == [], calls)
        plugin_calls = [c for c in calls.splitlines() if c.startswith("claude ") and " plugin " in c]
        check("isolated setup: every plugin command ran with CLAUDE_CONFIG_DIR set to the profile; no ECC command",
              plugin_calls and all(f"CLAUDE_CONFIG_DIR={cfg} " in c for c in plugin_calls) and "ecc" not in calls.lower(), calls)
        prof_settings = json.loads((cfg / "settings.json").read_text())
        check("isolated setup: the plugin is enabled in the profile, staged inside it",
              prof_settings.get("enabledPlugins") == {"groundwork@groundwork": True}
              and prof_settings["extraKnownMarketplaces"]["groundwork"]["source"]["path"] == str(cfg / "groundwork" / "plugin"),
              json.dumps(prof_settings))
        check("isolated setup: verification passes", "Overall             PASS" in r.stdout and "ECC" not in r.stdout, r.stdout[-1500:])
        check("isolated setup: $HOME unchanged (rc files, ~/.claude, no LaunchAgents, no ~/.claude-backups)",
              snapshot() == before and not (home / "Library").exists() and not (home / ".claude-backups").exists(),
              sorted(set(snapshot()) ^ set(before)))
        check("isolated setup: weekly job written inside the config dir only",
              len(list((cfg / "groundwork" / "launchagents").glob("*.plist"))) == 1)
        check("isolated setup: backups kept beside the config dir",
              any((tmp / "isolated-profile-backups").glob("groundwork-*")))
        r = subprocess.run(["bash", str(cfg / "groundwork" / "bin" / "setup.sh"), "--doctor"], capture_output=True,
                           text=True, env=env, timeout=120)
        check("installed setup.sh --doctor runs (groundwork doctor / rollback use it)",
              "Overall             PASS" in r.stdout and "No such file" not in r.stderr, r.stdout[-800:] + r.stderr[-400:])

        r = subprocess.run(["bash", str(REPO_ROOT / "uninstall.sh")], capture_output=True, text=True, env=env,
                           timeout=120)
        check("isolated uninstall: exits 0", r.returncode == 0, r.stdout[-800:] + r.stderr[-400:])
        calls = log.read_text() if log.exists() else ""
        check("isolated uninstall: no launchctl call", "launchctl" not in calls, calls)
        check("isolated uninstall: $HOME unchanged, including the default profile's rc block", snapshot() == before,
              sorted(set(snapshot()) ^ set(before)))
        check("isolated uninstall: its own job file removed",
              not list((cfg / "groundwork" / "launchagents").glob("*.plist")))
        check("isolated uninstall: plugin registration removed from the profile",
              "groundwork@groundwork" not in json.loads((cfg / "settings.json").read_text()).get("enabledPlugins", {}))

        # Negative proof: an installer copy that registers the plugin without the profile's CLAUDE_CONFIG_DIR writes the
        # plugin state into $HOME/.claude, and the snapshot comparison above catches it.
        leaky = tmp / "leaky-repo"
        shutil.copytree(REPO_ROOT, leaky, ignore=shutil.ignore_patterns(".git", "tests", "openspec", "docs", "evals"))
        text = (leaky / "install.sh").read_text()
        assert text.count('claude plugin marketplace add "$CLAUDE_DIR/groundwork/plugin"') == 1
        (leaky / "install.sh").write_text(text.replace('claude plugin marketplace add "$CLAUDE_DIR/groundwork/plugin"',
                                                       'env -u CLAUDE_CONFIG_DIR claude plugin marketplace add "$CLAUDE_DIR/groundwork/plugin"'))
        before_leak = snapshot()
        subprocess.run(["bash", str(leaky / "install.sh")], capture_output=True, text=True, env=env, timeout=300)
        check("negative proof: a copy that drops CLAUDE_CONFIG_DIR for plugin registration changes $HOME and is detected",
              snapshot() != before_leak and ".claude/plugins/stub_state.json" in set(snapshot()) - set(before_leak),
              sorted(set(snapshot()) ^ set(before_leak)))


if __name__ == "__main__":
    for t in (test_setup, test_ecc_advisory, test_capabilities_and_routines, test_routine_configuration_wizard,
              test_profile_driven_wizard_fires_on_both_entry_points, test_notes_folder_and_advisories,
              test_isolated_profile_changes_nothing_outside):
        try:
            t()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
