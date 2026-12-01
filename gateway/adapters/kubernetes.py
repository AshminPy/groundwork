"""Kubernetes adapter: validated kubectl argv construction and execution (argv list, no shell, timeout)."""
import base64
import binascii
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from urllib.parse import urlparse

ENV_KUBECTL = "GROUNDWORK_GATEWAY_KUBECTL"

NAME_RE = re.compile(r"^[a-z0-9](?:[-a-z0-9.]{0,251}[a-z0-9])?$")          # DNS-1123 subdomain
LABEL_RE = re.compile(r"^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$")            # DNS-1123 label
CONTEXT_CHARS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:/-]{0,252}$")
_SEL_KEY = r"[A-Za-z0-9](?:[A-Za-z0-9._/-]{0,251}[A-Za-z0-9])?"
_SEL_VAL = r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,61}[A-Za-z0-9])?"
_SEL_TERM = rf"{_SEL_KEY}(?:==|!=|=){_SEL_VAL}"
SELECTOR_RE = re.compile(rf"^{_SEL_TERM}(?:,{_SEL_TERM}){{0,15}}$")
UNREACHABLE_MARKERS = ("unable to connect to the server", "connection refused", "no such host", "i/o timeout",
                       "context deadline exceeded", "tls handshake timeout")


class ValidationError(ValueError):
    """Input rejected before anything runs."""


class Unavailable(RuntimeError):
    """kubectl or the cluster could not be reached."""


def display(argv) -> str:
    return shlex.join(argv)


def kubectl_binary():
    override = os.environ.get(ENV_KUBECTL)
    if override:
        return override
    return shutil.which("kubectl")


def run(argv, timeout):
    """Run kubectl with argv[0] replaced by the resolved binary. Returns (exit_code, stdout, stderr)."""
    binary = kubectl_binary()
    if not binary:
        raise Unavailable("kubectl is not installed or not on PATH")
    try:
        proc = subprocess.run([binary] + list(argv[1:]), capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, shell=False, check=False)
    except subprocess.TimeoutExpired as exc:
        raise Unavailable(f"kubectl timed out after {timeout}s") from exc
    except OSError as exc:
        raise Unavailable(f"kubectl could not be started: {exc}") from exc
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def is_unreachable(stderr: str) -> bool:
    low = stderr.lower()
    return any(m in low for m in UNREACHABLE_MARKERS)


def context_server_host(context: str, timeout: int):
    """Host of the API server that `context` points to, read from the local kubeconfig (credentials are not
    printed: no --raw). Raises Unavailable or ValidationError."""
    code, out, err = run(["kubectl", "config", "view", "--minify", "--context", context, "-o", "json"], timeout)
    if code != 0:
        raise ValidationError(f"context {context!r} is not usable from the kubeconfig")
    try:
        clusters = json.loads(out).get("clusters") or []
        server = clusters[0]["cluster"]["server"]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ValidationError(f"context {context!r} has no cluster server in the kubeconfig") from exc
    return (urlparse(server).hostname or "").lower()


def context_ca_sha256(context: str, timeout: int) -> str:
    """Hex sha256 of the CA bytes embedded in the kubeconfig cluster entry of `context`, or "" when the cluster has
    no embedded CA. Only the jsonpath-selected CA field is read; it is hashed in memory and never returned or
    logged. Raises ValidationError."""
    code, out, _ = run(["kubectl", "config", "view", "--minify", "--raw", "--context", context, "-o",
                        "jsonpath={.clusters[0].cluster.certificate-authority-data}"], timeout)
    if code != 0:
        raise ValidationError(f"context {context!r} is not usable from the kubeconfig")
    data = out.strip()
    if not data:
        return ""
    try:
        return hashlib.sha256(base64.b64decode(data, validate=True)).hexdigest()
    except (binascii.Error, ValueError) as exc:
        raise ValidationError(f"context {context!r} has an unreadable cluster CA") from exc


def base(context: str, namespace, all_namespaces: bool = False):
    argv = ["kubectl", "--context", context]
    if all_namespaces:
        argv.append("--all-namespaces")
    elif namespace is not None:
        argv += ["--namespace", namespace]
    return argv
