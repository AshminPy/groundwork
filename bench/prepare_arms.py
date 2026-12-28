"""Build the three arms under $GW_BENCH_HOME (default ~/gw-bench), then record what each one really contains.

    python3 -m bench.prepare_arms --candidate-ref <git ref> [--stable-ref v2.9.0]

V: an empty CLAUDE_CONFIG_DIR and a bin/ with claude, node, npm, npx, python3 and git.
S: the same, plus ECC, OpenSpec (into the arm's own npm prefix) and Groundwork installed by the stable tag's own
   install.sh. An install into a non-default config dir leaves launchd, shell rc files, plugins and global npm alone,
   so ECC and OpenSpec are installed here, at the same pinned versions for S and C.
C: the same as S, with install.sh from the candidate ref.
Downloads ECC and OpenSpec; makes no model call. Every step runs with the allow-listed arm environment plus proxy and
CA settings. The owner's shell startup files, report launchd plist and config directories are checked unchanged.
Writes $GW_BENCH_HOME/arms-meta.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import arms

ECC_REF = "v2.2.1"
OPENSPEC_VERSION = "1.13.2"
STABLE_REF = "v2.9.0"
LINKS = ("claude", "node", "npm", "npx", "git")
# Install-time extras: the proxy and CA settings git and npm need. No credentials.
INSTALL_ENV_KEEP = ("GIT_SSL_CAINFO", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "npm_config_https_proxy",
                    "npm_config_proxy", "npm_config_noproxy", "npm_config_cafile")
PLIST = Path("~/Library/LaunchAgents/com.groundwork.report.plist").expanduser()
# The parts of a config dir that are Groundwork's behaviour; their hashes are the arm's config fingerprint.
MANIFEST = ("settings.json", "CLAUDE.md", "rules", "hooks", "output-styles", "groundwork/playbooks",
            "groundwork/bin", "groundwork/VERSION")


def install_env(arm: str) -> dict:
    env = arms.arm_env(arm)
    env.update({k: os.environ[k] for k in INSTALL_ENV_KEEP if k in os.environ})
    return env


def sh(cmd: list[str], env: dict, cwd: str | None = None, check: bool = True) -> subprocess.CompletedProcess:
    print("  $ " + " ".join(cmd), flush=True)
    r = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, timeout=900)
    if check and r.returncode != 0:
        raise SystemExit(f"FAILED ({r.returncode}): {' '.join(cmd)}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r


def git_out(*args: str) -> str:
    return subprocess.run(["git", "-C", str(arms.REPO_ROOT), *args], capture_output=True, text=True,
                          check=True).stdout


def ref_info(ref: str) -> dict:
    version = re.search(r"^## (\d+\.\d+\.\d+)", git_out("show", f"{ref}:CHANGELOG.md"), re.M)
    return {"ref": ref, "commit": git_out("rev-parse", f"{ref}^{{commit}}").strip(),
            "version": version.group(1) if version else None}


def make_bin(arm: str) -> None:
    d = arms.arm_dirs(arm)
    for name in ("config", "bin", "home"):
        d[name].mkdir(parents=True, exist_ok=True)
    sources = {name: shutil.which(name) for name in LINKS}
    sources["python3"] = sys.executable   # the interpreter running this, so hooks get Python 3.10+
    for name, src in sources.items():
        if not src:
            raise SystemExit(f"{name} not found on PATH")
        dst = d["bin"] / name
        dst.unlink(missing_ok=True)
        dst.symlink_to(src)


def install_openspec(arm: str) -> None:
    d = arms.arm_dirs(arm)
    prefix = d["root"] / "npm"
    env = install_env(arm)
    sh(["npm", "install", "--prefix", str(prefix), "--no-fund", "--no-audit",
        f"@fission-ai/openspec@{OPENSPEC_VERSION}"], env)
    link = d["bin"] / "openspec"
    link.unlink(missing_ok=True)
    link.symlink_to(prefix / "node_modules" / ".bin" / "openspec")
    sh(["openspec", "config", "set", "telemetry.enabled", "false"], env, check=False)


def install_ecc(arm: str) -> None:
    env = install_env(arm)
    if "ecc@ecc" in sh(["claude", "plugin", "list"], env, check=False).stdout:
        return
    sh(["claude", "plugin", "marketplace", "add", f"affaan-m/ECC#{ECC_REF}"], env)
    sh(["claude", "plugin", "install", "ecc@ecc", "--scope", "user", "--config", "hook_profile=standard"], env)


def install_groundwork(arm: str, ref: str) -> None:
    env = install_env(arm)
    with tempfile.TemporaryDirectory(prefix="gw-install-") as tmp:
        archive = subprocess.run(["git", "-C", str(arms.REPO_ROOT), "archive", ref], capture_output=True, check=True)
        subprocess.run(["tar", "-x", "-C", tmp], input=archive.stdout, check=True)
        sh(["bash", str(Path(tmp) / "install.sh")], env, cwd=tmp)


def behaviour_settings(data: bytes) -> bytes | None:
    """settings.json without the colour theme, which the first login writes; None when nothing else is in it."""
    try:
        d = json.loads(data)
        d.pop("theme", None)
    except (ValueError, AttributeError, TypeError):
        return data
    return json.dumps(d, sort_keys=True).encode() if d else None


def manifest(config: Path) -> dict[str, str]:
    """Hashes of the arm's behaviour files, with its own config path masked so two arms can be compared."""
    out = {}
    for name in MANIFEST:
        root = config / name
        for p in sorted([root] if root.is_file() else root.rglob("*") if root.is_dir() else []):
            if p.is_file() and "__pycache__" not in p.parts:
                data = p.read_bytes()
                if name == "settings.json":
                    data = behaviour_settings(data)
                if data is None:
                    continue
                data = data.replace(str(config.parent).encode(), b"<ARM>")
                out[str(p.relative_to(config))] = hashlib.sha256(data).hexdigest()
    return out


def fingerprint(config: Path) -> str:
    return hashlib.sha256(json.dumps(manifest(config), sort_keys=True).encode()).hexdigest()


def missing_scripts(settings: Path) -> list[str]:
    """Hook scripts that do not exist, or point outside this arm's config dir. The status line is not run by
    `claude -p`, and stable releases point it at the default config dir."""
    try:
        d = json.loads(settings.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    cmds = [h.get("command", "") for ev in (d.get("hooks") or {}).values() for g in ev for h in g.get("hooks", [])]
    bad = set()
    for c in cmds:
        for part in shlex.split(c):
            if part.endswith(".py"):
                script = Path(os.path.expanduser(part))
                if not script.exists() or not script.resolve().is_relative_to(settings.parent.resolve()):
                    bad.add(c)
    return sorted(bad)


def describe(arm: str) -> dict:
    env = arms.arm_env(arm)
    config = arms.arm_dirs(arm)["config"]

    def out(cmd):
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
        except OSError:
            return None
        return (r.stdout or r.stderr).strip() if r.returncode == 0 else None

    version = config / "groundwork" / "VERSION"
    files = manifest(config)
    try:
        hooks = sorted((json.loads((config / "settings.json").read_text()).get("hooks") or {}))
    except (OSError, json.JSONDecodeError):
        hooks = []
    has_openspec = shutil.which("openspec", path=env["PATH"]) is not None
    return {"arm": arm, "config_dir": str(config), "claude_version": out(["claude", "--version"]),
            "plugins": out(["claude", "plugin", "list"]),
            "openspec_version": out(["openspec", "--version"]) if has_openspec else None,
            "groundwork_version": version.read_text().strip() if version.exists() else None,
            "hooks_in_settings": hooks, "missing_hook_scripts": missing_scripts(config / "settings.json"),
            "manifest": files,
            "config_fingerprint": fingerprint(config)}


def read_meta() -> dict:
    path = arms.bench_home() / "arms-meta.json"
    return json.loads(path.read_text()) if path.exists() else {}


def check(described: dict, recorded: dict) -> list[str]:
    """Arms whose installed contents are not what the plan says, or changed since preparation."""
    bad = []
    for arm in arms.ARMS:
        m, was = described.get(arm), (recorded.get("arms") or {}).get(arm)
        if not m or not was or m["config_fingerprint"] != was["config_fingerprint"]:
            bad.append(arm)
            continue
        ecc = "ecc@ecc" in (m["plugins"] or "")
        if arm == "V":
            good = not ecc and m["openspec_version"] is None and m["groundwork_version"] is None
        else:
            expected = recorded["refs"][arm]["version"]
            good = (ecc and m["openspec_version"] == OPENSPEC_VERSION and m["groundwork_version"] == expected
                    and bool(m["hooks_in_settings"]) and not m["missing_hook_scripts"])
        if not good:
            bad.append(arm)
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stable-ref", default=STABLE_REF)
    ap.add_argument("--candidate-ref", required=True)
    a = ap.parse_args(argv)
    if sys.version_info < (3, 10):
        raise SystemExit("needs Python 3.10+")
    refs = {"S": ref_info(a.stable_ref), "C": ref_info(a.candidate_ref)}
    if refs["S"]["commit"] == refs["C"]["commit"]:
        raise SystemExit("the candidate ref is the stable release: there is nothing to compare")
    if arms.bench_home().exists():
        raise SystemExit(f"{arms.bench_home()} already exists: move it away, or set GW_BENCH_HOME, for clean profiles")
    plist = lambda: hashlib.sha256(PLIST.read_bytes()).hexdigest() if PLIST.exists() else None   # noqa: E731
    before, rc_before, started = plist(), arms.owner_rc_hashes(), time.time()
    for arm in arms.ARMS:
        print(f"== arm {arm} ==", flush=True)
        make_bin(arm)
        if arm != "V":
            install_openspec(arm)
            install_ecc(arm)
            install_groundwork(arm, refs[arm]["commit"])
    touched = arms.owner_touched(started, [str(arms.bench_home())])
    if plist() != before or arms.owner_rc_hashes() != rc_before or touched:
        print(f"FAILED: preparation changed the owner's files (plist, shell startup files or {touched})",
              file=sys.stderr)
        return 3
    meta = {"refs": refs, "ecc_ref": ECC_REF, "openspec_version": OPENSPEC_VERSION,
            "arms": {arm: describe(arm) for arm in arms.ARMS}}
    (arms.bench_home() / "arms-meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    bad = check(meta["arms"], meta)
    if bad:
        print(f"FAILED: arm metadata does not match the plan for {bad}", file=sys.stderr)
        return 4
    for arm in arms.ARMS:
        print(f"log in once: HOME={arms.arm_dirs(arm)['home']} CLAUDE_CONFIG_DIR={arms.arm_dirs(arm)['config']} "
              "claude   (then /login)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
