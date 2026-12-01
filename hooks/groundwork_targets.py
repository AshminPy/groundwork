#!/usr/bin/env python3
"""Where a cloud or cluster change lands, and whether the owner has confirmed that target.

The task gate calls decide() for a change made with aws, gcloud, gsutil, bq, az, kubectl, helm, terraform or tofu. It
finds the real target (AWS account ID, GCP project ID, Kubernetes API server, Terraform directory and workspace), looks
it up in the owner's registry, and returns one of:

  pass     the change runs: a local cluster, or a confirmed non-production target (a reversible change)
  deny     the change does not run, with the reason and what to do: the tool's changes go through git (the owner's
           rule), or the target is not confirmed yet (Claude runs the one confirm prompt, then retries)
  prompt   the owner approves each change: production, irreversible in non-production, or a target that cannot be
           determined

Channels (per tool, in the registry): "confirm" (direct changes to confirmed targets) or "git" (changes go through the
tool's git repository; direct changes are refused except on a local cluster). Tools not listed use "confirm".

The registry is $CLAUDE_CONFIG_DIR/groundwork/targets.json. Only `confirm` and `forget` write it, and the task gate makes
each of those a permission prompt, so an entry exists only because the owner approved it. Entries expire after
expire_days and are confirmed again.

  python3 groundwork_targets.py list
  python3 groundwork_targets.py confirm <key> --as nonprod|prod [--label TEXT]
  python3 groundwork_targets.py forget <key>
  python3 groundwork_targets.py channel <tool>=confirm|git [<tool>=…]
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

TOOLS = {"aws", "gcloud", "gsutil", "bq", "az", "kubectl", "helm", "terraform", "tofu"}
CLASSES = ("nonprod", "prod")
EXPIRE_DAYS = 90
CACHE_SECONDS = 300
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}
AWS_IRREVERSIBLE = re.compile(r"^(delete|terminate|remove|deregister|purge|destroy|cancel|revoke|disable|detach|"
                              r"release|reset|restore|stop)")


def _base() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")) / "groundwork"


def registry_path() -> Path:
    return _base() / "targets.json"


def load() -> dict:
    try:
        data = json.loads(registry_path().read_text())
    except (OSError, ValueError):
        data = {}
    data.setdefault("channels", {})
    data.setdefault("targets", {})
    data.setdefault("expire_days", EXPIRE_DAYS)
    return data


def save(data: dict) -> None:
    p = registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(p)


def _run(argv: list[str], env: dict, timeout: float = 6.0) -> str:
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env={**os.environ, **env})
    except FileNotFoundError:
        raise RuntimeError(f"{argv[0]} is not installed")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{' '.join(argv[:3])} did not answer in time")
    if out.returncode != 0:
        last = (out.stderr.strip().splitlines() or [f"exit {out.returncode}"])[-1]
        raise RuntimeError(f"{' '.join(argv[:3])} failed: {last[:160]}")
    return out.stdout.strip()


def _aws_state(env: dict) -> str:
    """What decides the AWS identity besides the profile: the config and credential files, the SSO token cache, and
    credentials in the environment. Part of the cache key, so a re-login or a change of keys is never served stale."""
    parts = []
    for p in ("~/.aws/config", "~/.aws/credentials", "~/.aws/sso/cache"):
        try:
            parts.append(str(os.stat(os.path.expanduser(p)).st_mtime_ns))
        except OSError:
            parts.append("-")
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SESSION_TOKEN", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE"):
        parts.append(hashlib.sha256((env.get(k) or os.environ.get(k) or "").encode()).hexdigest()[:12])
    return "-".join(parts)


def _cached(key: str, fetch) -> dict:
    path = _base() / "cache" / (re.sub(r"[^A-Za-z0-9_.-]", "_", key)[:180] + ".json")
    try:
        data = json.loads(path.read_text())
        if time.time() - data["at"] < CACHE_SECONDS:
            return data["value"]
    except (OSError, ValueError, KeyError):
        pass
    value = fetch()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps({"at": time.time(), "value": value}))
    return value


def _flag(args: list[str], *names: str) -> str | None:
    for i, a in enumerate(args):
        for n in names:
            if a == n and i + 1 < len(args):
                return args[i + 1]
            if a.startswith(n + "="):
                return a.split("=", 1)[1]
    return None


GCLOUD_VALUE_FLAGS = {"--verbosity", "--configuration", "--account", "--billing-project", "--format", "--flags-file",
                      "--flatten", "--impersonate-service-account", "--trace-token", "--project", "--region", "--zone",
                      "--filter", "--limit", "--page-size", "--sort-by", "--uri"}


GCLOUD_BOOL_FLAGS = {"-q", "--quiet", "-h", "--help", "--log-http", "--no-log-http", "--user-output-enabled",
                     "--no-user-output-enabled", "--async", "--no-async", "--dry-run"}


def _gcloud_words(args: list[str]) -> list[str]:
    """gcloud's positional words, skipping the values of its flags written with a space (`--verbosity debug`). An
    unknown flag without `=` before the first positional may take a value that hides the command group, so the target
    cannot be determined (fails closed)."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            if not out and "=" not in a and a not in GCLOUD_VALUE_FLAGS and a not in GCLOUD_BOOL_FLAGS:
                raise RuntimeError(f"gcloud flag {a} before the command group is not known, so its project cannot "
                                   "be determined")
            i += 2 if a in GCLOUD_VALUE_FLAGS and "=" not in a else 1
            continue
        out.append(a)
        i += 1
    return out


def _literal(value: str | None, what: str) -> str | None:
    if value is not None and ("$" in value or "`" in value):
        raise RuntimeError(f"the {what} comes from a variable or command output")
    return value


def resolve(tool: str, args: list[str], env: dict, cwd: str) -> dict:
    """{"key", "what", "local"} for the target this command changes; raises when it cannot be determined."""
    if tool == "aws":
        profile = _literal(_flag(args, "--profile") or env.get("AWS_PROFILE") or os.environ.get("AWS_PROFILE"), "profile")
        extra = {"AWS_PROFILE": profile} if profile else {}
        ident = _cached(f"aws-{profile or 'default'}-{_aws_state(env)}", lambda: json.loads(_run(
            ["aws", "sts", "get-caller-identity", "--output", "json"], {**env, **extra})))
        return {"key": f"aws:{ident['Account']}", "what": f"AWS account {ident['Account']} ({ident.get('Arn', '')})",
                "local": False}
    if tool in ("gcloud", "gsutil", "bq"):
        if tool == "gcloud" and (_flag(args, "--configuration") is not None or env.get("CLOUDSDK_ACTIVE_CONFIG_NAME")):
            raise RuntimeError("the command chooses its gcloud configuration")
        words = _gcloud_words(args) if tool == "gcloud" else [a for a in args if not a.startswith("-")]
        project = _flag(args, "--project", "--project_id") or env.get("CLOUDSDK_CORE_PROJECT") or (
            words[2] if tool == "gcloud" and words[:1] == ["projects"] and len(words) > 2 else None)
        project = _literal(project, "project")
        if not project:  # not cached: `gcloud config set project` between calls must be seen
            project = _run(["gcloud", "config", "get-value", "project"], env)
        if not project or project == "(unset)":
            raise RuntimeError("no GCP project is set")
        return {"key": f"gcp:{project}", "what": f"GCP project {project}", "local": False}
    if tool == "az":
        sub = _literal(_flag(args, "--subscription"), "subscription") or \
            _run(["az", "account", "show", "--query", "id", "-o", "tsv"], env)
        return {"key": f"azure:{sub}", "what": f"Azure subscription {sub}", "local": False}
    if tool in ("kubectl", "helm"):
        named = next((f for f in ("--server", "-s", "--cluster", "--user", "--token", "--kube-apiserver",
                                  "--kube-token", "--kube-as-user") if _flag(args, f) is not None), None)
        if named:
            raise RuntimeError(f"the command chooses its cluster or identity with {named}")
        context = _literal(_flag(args, "--context", "--kube-context"), "context")
        kubeconfig = _literal(_flag(args, "--kubeconfig") or env.get("KUBECONFIG"), "kubeconfig")
        argv = ["kubectl", "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"]
        if context:
            argv[3:3] = ["--context", context]
        if kubeconfig:
            argv[1:1] = ["--kubeconfig", kubeconfig]
        server = _run(argv, env)  # not cached: `kubectl config use-context` between calls must be seen
        if not server:
            raise RuntimeError("no Kubernetes cluster is selected")
        host = urlparse(server).hostname or ""
        return {"key": f"k8s:{server}", "what": f"Kubernetes API {server}" + (f" (context {context})" if context else ""),
                "local": host in LOCAL_HOSTS or host.endswith(".localhost")}
    if tool in ("terraform", "tofu"):
        chdir = _literal(next((a.split("=", 1)[1] for a in args if a.startswith("-chdir=")), None), "-chdir directory")
        root = os.path.realpath(os.path.join(cwd, chdir or "."))
        ws = env.get("TF_WORKSPACE")
        if not ws:
            try:
                ws = (Path(root) / ".terraform" / "environment").read_text().strip()
            except OSError:
                ws = "default"
        _literal(ws, "workspace")
        return {"key": f"tf:{root}#{ws}", "what": f"{tool} in {root}, workspace {ws}", "local": False}
    raise RuntimeError(f"{tool} targets are not known to Groundwork")


def irreversible(tool: str, words: list[str], args: list[str]) -> bool:
    """A change that cannot be undone from git or a backup: deletes and the like."""
    if tool == "aws":
        if words[:1] == ["s3"]:
            return words[1:2] in (["rm"], ["rb"], ["mv"]) or (words[1:2] == ["sync"] and "--delete" in args)
        return len(words) > 1 and bool(AWS_IRREVERSIBLE.match(words[1]))
    if tool in ("gcloud", "az"):
        return any(w in ("delete", "purge", "remove", "reset", "stop") or w.startswith("remove-") for w in words)
    if tool in ("gsutil", "bq"):
        return words[:1] in (["rm"], ["rb"], ["mv"])
    if tool == "kubectl":  # any position: flag values (`-n prod delete …`) come before the verb
        return any(w in ("delete", "drain", "replace") for w in words) or "--force" in args
    if tool == "helm":
        return any(w in ("uninstall", "delete") for w in words)
    if tool in ("terraform", "tofu"):
        return True  # applies and state changes are not undone from a local backup
    return True


def decide(tool: str, args: list[str], env: dict, cwd: str) -> tuple[str, str]:
    """("pass" | "deny" | "prompt", text) for a change made with `tool`; see the module docstring."""
    data = load()
    channel = data["channels"].get(tool, "confirm")
    try:
        target = resolve(tool, args, env, cwd)
    except Exception as exc:
        return "prompt", (f"Groundwork cannot confirm where this {tool} change lands ({exc}). Approve only if you know "
                          "the target and the change is meant.")
    if target["local"]:
        return "pass", ""
    if channel == "git":
        return "deny", (f"{tool} changes go through their git repository (infrastructure as code or GitOps), so this "
                        f"direct change to {target['what']} is not run. Make the change in the repository and open a "
                        "pull request.")
    entry = data["targets"].get(target["key"])
    if entry and time.time() - entry.get("confirmed_at", 0) > data["expire_days"] * 86400:
        entry = None
    if not entry:
        me = os.path.abspath(__file__)
        return "deny", (f"{target['what']} is not confirmed for changes yet. Ask the owner once by running: "
                        f"python3 {me} confirm '{target['key']}' --as nonprod --label '{target['what']}' "
                        "(use --as prod if it is production). That command shows the owner one permission prompt; "
                        "then retry.")
    words = [a for a in args if not a.startswith("-")]
    if entry["class"] == "prod":
        return "prompt", (f"PRODUCTION change to {target['what']} ({entry.get('label', '')}). Approve only if this task "
                          "is meant to change production.")
    if irreversible(tool, words, args):
        return "prompt", (f"an irreversible change ({' '.join(words[:2])}) in non-production {target['what']} ("
                          f"{entry.get('label', '')}); no backup can be taken.")
    return "pass", ""


def describe_confirm(argv: list[str]) -> str | None:
    """The permission-prompt text for `confirm` / `forget` / `channel` (the gate shows it), or None for anything else."""
    if len(argv) >= 2 and argv[0] == "confirm":
        cls = _flag(argv, "--as") or "?"
        label = _flag(argv, "--label") or ""
        word = "PRODUCTION" if cls == "prod" else "NON-PRODUCTION" if cls == "nonprod" else cls
        return (f"record {argv[1]} as {word} ({label}). Non-production: Claude makes reversible changes there without "
                "asking. Production: every change asks you. Decline if this is wrong.")
    if len(argv) >= 2 and argv[0] == "forget":
        return f"forget the confirmed target {argv[1]}; changes there need a new confirmation."
    if argv[:1] == ["channel"] and _channels(argv[1:]):
        return ("set how changes are made: " + ", ".join(f"{t} = {c}" for t, c in _channels(argv[1:]).items())
                + " (git: only through the repository; confirm: directly, to confirmed targets).")
    return None


def _channels(words: list[str]) -> dict | None:
    """`gcloud git` or `gcloud=git kubectl=git …` as {tool: channel}; None when any part is invalid."""
    pairs = [w.split("=", 1) for w in words] if all("=" in w for w in words) else \
        ([words] if len(words) == 2 else [])
    out = {t: c for t, c in (p for p in pairs if len(p) == 2)}
    if not out or len(out) != len(pairs) or any(t not in TOOLS or c not in ("confirm", "git") for t, c in out.items()):
        return None
    return out


def main(argv: list[str]) -> int:
    data = load()
    if argv[:1] == ["list"]:
        for tool, ch in sorted(data["channels"].items()):
            print(f"channel  {tool:10} {ch}")
        for key, e in sorted(data["targets"].items()):
            age = int((time.time() - e.get("confirmed_at", 0)) / 86400)
            print(f"{e['class']:8} {key}  {e.get('label', '')}  (confirmed {age} days ago)")
        return 0
    if argv[:1] == ["confirm"] and len(argv) >= 2:
        cls = _flag(argv, "--as")
        if cls not in CLASSES:
            print("--as nonprod or --as prod is required", file=sys.stderr)
            return 2
        data["targets"][argv[1]] = {"class": cls, "label": _flag(argv, "--label") or "", "confirmed_at": time.time()}
        save(data)
        print(f"{argv[1]} recorded as {cls}")
        return 0
    if argv[:1] == ["forget"] and len(argv) == 2:
        data["targets"].pop(argv[1], None)
        save(data)
        print(f"{argv[1]} forgotten")
        return 0
    if argv[:1] == ["channel"] and _channels(argv[1:]):
        data["channels"].update(_channels(argv[1:]))
        save(data)
        print("channels: " + ", ".join(f"{t}={c}" for t, c in sorted(data["channels"].items())))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
