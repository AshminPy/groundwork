#!/usr/bin/env python3
"""What Groundwork decides about one operation: the Finding type, and the cloud policy. Library for
groundwork_task_gate.py; not registered as a hook. No network, no model calls, no cloud calls.

  AWS   read-only operations listed in aws_read_operations.json (built by scripts/refresh_aws_operations.py) are
        routine; every other operation, including an unknown one, asks
  GCP   infrastructure changes are denied (the route is Terraform, Git, pull request, Spacelift) whether they come
        through a CLI, an API call, an SDK program, an MCP tool or a direct Terraform change; only an exception the
        owner recorded for that exact command turns the denial into one prompt

Text matches, not a parser: a compiled program, an alias or a call built at run time is not seen
(docs/PERMISSIONS.md). Groundwork does not make cloud credentials read-only.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ASK, DENY = "ask", "deny"
# What recorded evidence an operation can affect: nothing, the local repository, or an external system.
NO_EFFECT, LOCAL, EXTERNAL = "none", "local", "external"
UNKNOWN = "UNKNOWN"
TERRAFORM_ROUTE = ("GCP infrastructure changes go through Terraform, Git, a pull request and Spacelift. A plan approval "
                   "does not change that. For a one-time exception the owner runs, in their own terminal and in this "
                   "folder: groundwork task approve KEY --exception '<this exact command>'.")


class Finding(str):
    """Why a command needs the owner, as the label text existing callers read, plus what is done about it.

    outcome  ASK or DENY (no Finding at all means routine)
    effect   NO_EFFECT, LOCAL or EXTERNAL: what recorded evidence the operation can affect
    paths    for LOCAL: where it acts; empty when unknown
    facts    prompt fields the command itself states: action, where, changes, undo, rule
    hint     for DENY: what to do instead
    guard    a destructive command `groundwork task guard` runs; with outcome None it is routine unless a task is bound
    unread   a DENY because the folder shows nothing to judge (no configuration), outranked by a folder that does"""

    def __new__(cls, label: str, outcome: str | None = ASK, effect: str = EXTERNAL, paths: tuple = (), facts: dict | None = None,
                hint: str = "", unread: bool = False):
        self = super().__new__(cls, label)
        self.outcome, self.effect, self.paths = outcome, effect, tuple(paths)
        self.facts, self.hint, self.unread, self.guard = dict(facts or {}), hint, unread, False
        return self

    def within(self, suffix: str) -> "Finding":
        """The same finding, found inside something else (a script, a here-document)."""
        return self.copy(str(self) + suffix)

    def copy(self, label: str | None = None, **changes) -> "Finding":
        new = Finding(str(self) if label is None else label, self.outcome, self.effect, self.paths, self.facts, self.hint,
                      self.unread)
        new.guard = self.guard
        for name, value in changes.items():
            setattr(new, name, value)
        return new


def worst(findings, same_command: bool = False) -> Finding | None:
    """The finding that decides: a denial, else the first prompt. `same_command`: the findings are one command judged
    in each folder it may run in, so a denial from a folder with nothing to read gives way to one that could be read."""
    found = [f for f in findings if f]
    guarded = next((f for f in found if f.guard), None)
    for wanted in (lambda f: f.outcome == DENY and not (same_command and f.unread), lambda f: f.outcome == ASK,
                   lambda f: f.outcome == DENY):
        hit = next((f for f in found if wanted(f)), None)
        if hit:
            return hit.copy(guard=True) if guarded and hit.outcome == ASK else hit
    return found[0] if found else None


def computed(word: str) -> bool:
    return "$" in word or "`" in word


def _clip(text: str, n: int = 160) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


def _words(args: list[str], value_flags) -> list[str]:
    """The positional words, without the values of flags known to take one."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a.startswith("-") and len(a) > 1:
            skip = a in value_flags
        else:
            out.append(a)
    return out


def _flag(args: list[str], *names: str) -> str:
    for i, a in enumerate(args):
        name, eq, value = a.partition("=")
        if name in names:
            return value if eq else (args[i + 1] if i + 1 < len(args) else "")
    return ""


# ---------------------------------------------------------------------------------------------- AWS

AWS_VALUE_FLAGS = {"--profile", "--region", "--output", "--query", "--endpoint-url", "--ca-bundle", "--color",
                   "--cli-read-timeout", "--cli-connect-timeout", "--cli-binary-format"}
AWS_SWITCHES = {"--debug", "--no-paginate", "--no-verify-ssl", "--no-sign-request", "--no-cli-pager",
                "--cli-auto-prompt", "--no-cli-auto-prompt", "--version"}
# Read-only to AWS, but the result is a secret, a credential or an object's content, or reading changes state.
AWS_ALWAYS_ASK = {
    "acm": {"export-certificate"}, "cloudwatchomni": {"get-space-credentials-for-organization"},
    "codeartifact": {"get-authorization-token"},
    "cognito-identity": {"get-credentials-for-identity", "get-id", "get-open-id-token"},
    "cognito-idp": {"describe-user-pool-client", "list-user-pool-client-secrets"},
    "configservice": {"deliver-config-snapshot"}, "dsql": {"generate-db-connect-auth-token"},
    "ec2": {"export-client-vpn-client-configuration", "export-verified-access-instance-client-configuration",
            "get-password-data"},
    "ecr": {"get-authorization-token", "get-download-url-for-layer", "get-login-password"},
    "ecr-public": {"get-authorization-token", "get-login-password"}, "efs": {"create-mount-session"},
    "eks": {"get-token"}, "glue": {"get-connection", "get-connections"},
    "kinesis": {"receive-dead-letter-queue-records", "receive-queue-records"},
    "kms": {"decrypt", "generate-data-key"}, "lambda": {"get-function", "get-layer-version",
                                                        "get-layer-version-by-arn"},
    "license-manager": {"get-access-token"}, "logs": {"stop-query"},
    "rds": {"download-db-log-file-portion", "generate-db-auth-token"},
    "redshift": {"get-cluster-credentials", "get-cluster-credentials-with-iam", "get-identity-center-auth-token"},
    "redshift-serverless": {"get-credentials"},
    "s3api": {"get-object", "get-object-torrent", "select-object-content"},
    "secretsmanager": {"batch-get-secret-value", "get-secret-value"},
    "service-quotas": {"start-quota-utilization-report"}, "sqs": {"receive-message"},
    "ssm": {"get-access-token"}, "sso": {"get-role-credentials"},
    "sts": {"get-federation-token", "get-session-token", "get-web-identity-token"},
    "support": {"get-attachment", "get-attachment-download-link"}, "wafv2": {"get-decrypted-api-key"},
    "xray": {"cancel-trace-retrieval", "start-trace-retrieval"},
}
# A flag that turns a listed read into one that returns a secret.
AWS_SECRET_FLAGS = {"--with-decryption", "--include-value", "--include-values"}
# Commands the CLI adds itself, so AWS's own data does not list them.
AWS_CLI_READS = {("s3", "ls"), ("logs", "tail"), ("configure", "list"), ("configure", "list-profiles")}

_aws_reads: dict | None = None


def aws_reads() -> dict[str, set[str]]:
    """CLI service -> operations AWS lists as read-only; empty when the data cannot be read (then everything asks)."""
    global _aws_reads
    if _aws_reads is None:
        try:
            data = json.loads((Path(__file__).resolve().parent / "aws_read_operations.json").read_text())
            _aws_reads = {s: set(ops) for s, ops in data["read"].items()}
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            _aws_reads = {}
    return _aws_reads


def aws(args: list[str], assigns: dict | None = None) -> Finding | None:
    """`assigns`: the variables set in front of the command (AWS_PROFILE=… aws …)."""
    assigns = assigns or {}
    i = 0
    while i < len(args) and args[i].startswith("-"):
        name = args[i].split("=", 1)[0]
        if name not in AWS_VALUE_FLAGS and name not in AWS_SWITCHES:
            return _aws_ask("an aws call whose options Groundwork does not know", args, "", "", assigns)
        i += 2 if name in AWS_VALUE_FLAGS and "=" not in args[i] else 1
    rest = args[i:]
    if not rest or rest[0] == "help":
        return None  # `aws --version`, `aws help`
    service = rest[0]
    words = _words(rest[1:], AWS_VALUE_FLAGS)
    op = words[0] if words else ""
    if op == "help":
        return None
    secret = any(a.split("=", 1)[0] in AWS_SECRET_FLAGS for a in args)
    if not secret and not computed(service) and not computed(op):
        if (service, op) in AWS_CLI_READS or op == "wait":
            return None
        if op in aws_reads().get(service, ()) and op not in AWS_ALWAYS_ASK.get(service, ()):
            return None
    label = f"aws s3 {op}" if service == "s3" else f"an aws {service} {op} call"
    return _aws_ask(label, args, service, op, assigns, words[1:])


def _aws_ask(label: str, args, service: str, op: str, assigns: dict, resources=()) -> Finding:
    profile = _flag(args, "--profile") or assigns.get("AWS_PROFILE") or UNKNOWN
    region = _flag(args, "--region") or assigns.get("AWS_REGION") or assigns.get("AWS_DEFAULT_REGION") or UNKNOWN
    start = args.index(op) + 1 if op in args else 0
    target = _clip(" ".join(a for a in args[start:])) or " ".join(resources)
    listed = op in aws_reads().get(service, ())
    return Finding(label, facts={
        "action": f"aws {service} {op}".strip(), "where": f"AWS profile {profile}, region {region}",
        "changes": target or UNKNOWN, "undo": "nothing changes, but it returns sensitive data or changes state"
        if listed else UNKNOWN,
        "rule": "AWS is read-only; this operation is not a plain read"})


# ---------------------------------------------------------------------------------------------- GCP

GCP_READ = {"describe", "list", "get", "read", "search", "lookup", "tail", "log", "versions-list", "ls", "show",
            "test-iam-permissions", "search-all-resources", "search-all-iam-policies", "get-value"}
GCP_READ_PREFIX = ("list-", "get-", "describe-", "search-")
GCP_RUN = {"run", "execute", "ssh", "scp", "call", "connect", "start-iap-tunnel", "connect-to-serial-port"}
GCP_WRITE = {"create", "update", "delete", "deploy", "patch", "set", "enable", "disable", "apply", "replace", "import",
             "resize", "move", "rollback", "undelete", "suspend", "resume", "start", "stop", "reset", "restart",
             "promote", "failover", "clone", "submit", "cancel", "abandon", "upgrade", "migrate", "restore", "destroy",
             "add", "remove", "attach", "detach", "invalidate", "invalidate-cdn-cache", "transaction", "rotate",
             "upload", "write", "edit", "perform-maintenance", "simulate-maintenance-event", "bulk", "activate"}
GCP_WRITE_PREFIX = ("add-", "remove-", "set-", "create-", "delete-", "update-", "attach-", "detach-", "promote-",
                    "enable-", "disable-", "move-", "replace-", "reset-", "start-", "stop-", "recreate-", "rolling-",
                    "resize-", "import-", "undelete-", "cancel-", "abandon-", "switch-", "suspend-", "resume-")
GCLOUD_VALUE_FLAGS = {"--project", "--account", "--configuration", "--format", "--filter", "--verbosity", "--region",
                      "--zone", "--location", "--impersonate-service-account", "--billing-project", "--flags-file",
                      "--access-token-file", "--limit", "--page-size", "--sort-by", "--flatten", "--cluster",
                      "--organization", "--folder", "--trace-token"}
GSUTIL_READ = {"ls", "du", "stat", "hash", "version", "help"}
GSUTIL_WRITE = {"rm", "rb", "mb", "mv", "rsync", "setmeta", "compose", "rewrite", "notification", "retention", "kms",
                "web", "versioning", "label", "ubla", "pap", "rpo", "autoclass", "defstorageclass", "requesterpays",
                "logging", "hmac", "acl", "iam", "defacl", "lifecycle", "cors", "bucketpolicyonly", "signurl"}
BQ_READ = {"ls", "show", "head", "version", "help", "wait", "info"}
BQ_WRITE = {"mk", "rm", "load", "insert", "update", "cp", "partition", "cancel", "set-iam-policy",
            "add-iam-policy-binding", "remove-iam-policy-binding", "truncate", "undelete"}
BQ_VALUE_FLAGS = {"--project_id", "--dataset_id", "--location", "--format", "--bigqueryrc", "--credential_file", "--api"}


def _gcp_deny(what: str, args: list[str], where: str = "", unread: bool = False) -> Finding:
    return Finding(what, DENY, hint=TERRAFORM_ROUTE, unread=unread, facts={
        "action": what, "where": where or _gcp_where(args), "changes": _clip(" ".join(args)) or UNKNOWN,
        "undo": UNKNOWN, "rule": "GCP infrastructure changes go through Terraform"})


def _gcp_ask(what: str, args: list[str], rule: str, undo: str = UNKNOWN) -> Finding:
    return Finding(what, facts={"action": what, "where": _gcp_where(args), "changes": _clip(" ".join(args)) or UNKNOWN,
                                "undo": undo, "rule": rule})


def _gcp_where(args: list[str]) -> str:
    project = _flag(args, "--project", "--project_id") or UNKNOWN
    place = _flag(args, "--region", "--zone", "--location")
    return f"GCP project {project}" + (f", {place}" if place else "")


def _gcp_kind(word: str) -> str:
    if word in GCP_RUN:
        return "run"
    if word in GCP_READ or word.startswith(GCP_READ_PREFIX):
        return "read"
    if word in GCP_WRITE or word.startswith(GCP_WRITE_PREFIX):
        return "write"
    return ""


def gcloud(args: list[str]) -> Finding | None:
    """The verb is read by position: the first word after the command group that is one (`gcloud run jobs list`)."""
    words = _words(args, GCLOUD_VALUE_FLAGS)
    while words and words[0] in ("alpha", "beta", "preview"):
        words = words[1:]
    if not words or words[0] in ("version", "info", "help", "topic", "cheat-sheet"):
        return None
    top, rest = words[0], words[1:]
    text = "gcloud " + " ".join(words)
    if top in ("config", "components", "init", "auth", "feedback", "survey"):  # this machine's own gcloud setup
        if any(w in ("list", "get", "get-value", "describe") for w in rest[:2]):
            return None
        return _gcp_ask(f"a gcloud {top} change", args, "it changes this machine's gcloud setup")
    if top == "storage" and rest[:1] and rest[0] in ("cp", "mv", "rm", "rsync", "cat", "ls", "du", "hash", "sign-url"):
        return _bucket("gcloud storage", rest, args)
    for n, w in enumerate(rest):
        if computed(w):
            break
        kind = _gcp_kind(w)
        if kind == "read":
            if any(x in GCP_WRITE for x in rest[n + 1:]):
                return _gcp_ask("a gcloud command whose action is not clear", args, "a changing word follows a read")
            if "key-string" in w:
                return _gcp_ask("a gcloud command that prints a key", args, "it returns a credential")
            return None
        if kind == "run" and w == "run" and rest[n + 1:n + 2] and _gcp_kind(rest[n + 1]) == "write":
            continue  # `run` is the command group after an unknown flag's value
        if kind == "run":
            return _gcp_ask(f"a gcloud command that runs something ({w})", args, "it runs something that exists")
        if kind == "write":
            return _gcp_deny(f"a gcloud mutation ({_clip(text, 80)})", args)
    if _gcp_kind(top) == "write" and not rest:
        return _gcp_deny(f"a gcloud mutation ({_clip(text, 80)})", args)
    return _gcp_ask(f"a gcloud command Groundwork does not know ({_clip(text, 80)})", args, "the action is unknown")


def _bucket(tool: str, words: list[str], args: list[str]) -> Finding | None:
    """`gsutil` / `gcloud storage` object commands: writing to or deleting from a bucket is a change; reading an
    object's content out of one asks."""
    sub, targets = words[0], words[1:]
    if sub in ("ls", "du", "hash", "stat"):
        return None
    if sub in ("cat", "sign-url") or (sub in ("cp", "rsync") and targets and not targets[-1].startswith("gs://")
                                      and not computed(targets[-1])):
        return _gcp_ask(f"{tool} {sub} (reads objects out of a bucket)", args, "it copies bucket content")
    return _gcp_deny(f"{tool} {sub}", args)


def gsutil(args: list[str]) -> Finding | None:
    words = _words(args, {"-o", "-h", "-u", "-i"})
    if not words or words[0] in GSUTIL_READ:
        return None
    sub = words[0]
    if sub in ("cp", "cat", "rsync"):
        return _bucket("gsutil", words, args)
    if sub in GSUTIL_WRITE:
        if words[1:2] == ["get"] or (sub in ("label", "hmac", "kms") and words[1:2] == ["list"]):
            return None
        return _gcp_deny(f"gsutil {sub}", args)
    return _gcp_ask(f"gsutil {sub}", args, "the action is unknown")


def bq(args: list[str]) -> Finding | None:
    words = _words(args, BQ_VALUE_FLAGS)
    if not words or words[0] in BQ_READ or words[0] == "get-iam-policy":
        return None
    if words[0] in BQ_WRITE:
        return _gcp_deny(f"bq {words[0]}", args)
    return _gcp_ask(f"bq {words[0]}", args, "it may change data")


HTTP_CLIENTS = {"curl", "wget", "http", "https", "xh"}
GOOGLE_API = re.compile(r"\bgoogleapis\.com\b", re.IGNORECASE)
AWS_API = re.compile(r"\bamazonaws\.com\b", re.IGNORECASE)
HTTP_BODY = ("-d", "--data", "-F", "--form", "-T", "--upload-file", "--json", "--post-data", "--post-file", "--body-data",
             "--body-file", "--url-query")


def http(name: str, args: list[str]) -> Finding | None:
    """A cloud API reached over HTTP."""
    if any(AWS_API.search(a) for a in args):
        return Finding("an HTTP call to an AWS API", facts={
            "action": "HTTP call to AWS", "changes": _clip(" ".join(args)), "rule": "AWS API calls are confirmed"})
    if not any(GOOGLE_API.search(a) for a in args):
        return None
    method, unclear = "", False
    for i, a in enumerate(args):
        flag, eq, value = a.partition("=")
        if flag in ("-X", "--request", "--method"):
            method = value if eq else (args[i + 1] if i + 1 < len(args) else "")
        elif a.startswith("-X") and len(a) > 2:
            method = a[2:]
        elif a.startswith(HTTP_BODY):
            method = method or "POST"
        elif a in ("-K", "--config") or (re.match(r"^-[A-Za-z]{2,}$", a) and re.search(r"[XdFTK]", a)):
            unclear = True  # a cluster of short flags that may hold one of these
        elif name in ("http", "https", "xh") and not a.startswith("-"):
            if re.fullmatch(r"[A-Z]+", a):
                method = a
            elif "://" not in a and re.search(r"[=@]", a):
                method = method or "POST"
    method = method.strip("'\"").upper()
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        return _gcp_deny(f"an HTTP {method} to a Google API", args)
    if unclear or method not in ("", "GET", "HEAD"):
        return _gcp_ask("an HTTP call to a Google API whose method is not clear", args, "the method is unknown")
    return None


# An import of a cloud SDK in Python or JavaScript source. Only an import statement counts, so a file that merely
# mentions one (a test, a document) does not match.
_IMPORT = r"(?:^|[;\n:])[ \t]*(?:from|import)[ \t]+"
GOOGLE_SDK = re.compile(_IMPORT + r"(?:[\w., ]*\b)?(?:google\.cloud|googleapiclient)\b|"
                        r"\b(?:__import__|import_module)\(\s*['\"](?:google\.cloud|googleapiclient)|"
                        r"\b(?:require\(|from\s+)['\"](?:@google-cloud/|googleapis['\"])")
AWS_SDK = re.compile(_IMPORT + r"(?:[\w., ]*\b)?(?:boto3|botocore|aiobotocore)\b|"
                     r"\b(?:__import__|import_module)\(\s*['\"](?:boto3|botocore)|"
                     r"\b(?:require\(|from\s+)['\"](?:@aws-sdk/|aws-sdk['\"])")
CHANGING_CALL = re.compile(r"\.(?:insert|create|update|patch|delete|set_iam_policy|setIamPolicy)(?:_\w+|[A-Z]\w*)?\s*\(")


def program(text: str) -> Finding | None:
    """The source of a script or inline program that uses a cloud SDK."""
    if GOOGLE_SDK.search(text) or (GOOGLE_API.search(text) and re.search(_IMPORT + r"[\w., ]*(?:requests|urllib|httpx)",
                                                                         text)):
        call = CHANGING_CALL.search(text) or re.search(r"\.(?:post|put)\s*\(", text)
        if call:
            return _gcp_deny(f"a program that changes GCP through its SDK or API (gcloud SDK: {call.group(0).strip()})", [])
        return _gcp_ask("a program that uses the GCP SDK or API (gcloud SDK)", [], "its calls cannot all be checked")
    if AWS_SDK.search(text) or (AWS_API.search(text) and re.search(_IMPORT + r"[\w., ]*(?:requests|urllib|httpx)", text)):
        return Finding("an aws SDK program", facts={"action": "program that uses the AWS SDK",
                                                    "rule": "AWS SDK programs are confirmed"})
    return None


# ---------------------------------------------------------------------------------------------- Terraform

TERRAFORM = {"terraform", "tofu", "terragrunt"}
PROVIDER_IN_LOCK = re.compile(r'^\s*provider\s+"([^"]+)"', re.MULTILINE)
PROVIDER_SOURCE = re.compile(r'\bsource\s*=\s*"([\w.-]+/[\w-]+|[\w.-]+/[\w-]+/[\w-]+)"')
PROVIDER_BLOCK = re.compile(r'"?provider"?\s*[:"\s]\s*[{"]*\s*"?([\w-]+)"?')
REQUIRED = re.compile(r"required_providers")
RESOURCE = re.compile(r'\b(?:resource|data)\s+"([a-z0-9]+)_')


def providers(folder: str) -> set[str] | None:
    """The provider names a Terraform folder shows; an empty set when the folder holds no configuration at all; None
    when it holds some but names no provider."""
    names, seen = set(), False
    try:
        files = sorted(Path(folder).iterdir())[:400]
    except OSError:
        return set()
    for p in files:
        if not p.name.endswith((".tf", ".tofu", ".tf.json", ".hcl")):
            continue
        try:
            if not p.is_file():
                continue
            text = p.read_text(errors="replace")[:1_000_000]
        except OSError:
            return None
        seen = True
        if p.name == ".terraform.lock.hcl":
            names.update(s.rsplit("/", 1)[-1] for s in PROVIDER_IN_LOCK.findall(text))
            continue
        names.update(m.lower() for m in re.findall(r'\bprovider\s+"([\w-]+)"', text))
        names.update(m.lower() for m in RESOURCE.findall(text))
        block = REQUIRED.search(text)
        if block:
            names.update(s.rsplit("/", 1)[-1].lower() for s in PROVIDER_SOURCE.findall(text[block.end():]))
        if p.name.endswith(".json") and '"google' in text:
            names.add("google")
    if not seen:
        return set()
    return names or None


TERRAFORM_VERBS = {"apply", "destroy", "import", "taint", "untaint", "state", "force-unlock", "workspace", "plan", "init",
                   "validate", "output", "show", "fmt", "console", "graph", "providers", "refresh", "test", "get"}


TERRAGRUNT_VALUES = ("--working-dir", "--terragrunt-working-dir", "--config", "--terragrunt-config")


def terraform(name: str, args: list[str], cwd: str, base: str | None) -> Finding | None:
    words = [a for a in args if not a.startswith("-")]
    every = False
    if name == "terragrunt":
        every = "run-all" in words or "stack" in words or "--all" in args
        # flags with values, `run`, `stack run` and `exec -- terraform` come before the verb
        skip = {args.index(f) + 1 for f in TERRAGRUNT_VALUES if f in args}
        words = [a for i, a in enumerate(args) if i not in skip and not a.startswith("-")]
        words = words[next((i for i, w in enumerate(words) if w in TERRAFORM_VERBS or computed(w)), len(words)):]
    sub = words[0] if words else ""
    changes = sub in ("apply", "destroy", "import", "taint", "untaint") or (
        sub == "state" and words[1:2] and words[1] in ("rm", "mv", "push", "replace-provider"))
    if not changes:
        if sub == "force-unlock" or (sub == "workspace" and words[1:2] and words[1] in ("delete", "new")):
            return Finding(f"terraform {sub}", facts={"action": f"{name} {sub}", "where": cwd or UNKNOWN})
        if sub and computed(sub):
            return Finding("terraform with a computed command", facts={"action": name, "where": cwd or UNKNOWN})
        return None
    chdir = _flag(args, "-chdir", "--chdir", "--terragrunt-working-dir", "--working-dir")
    unknown = base == "" or computed(chdir)
    folder = os.path.normpath(os.path.join(cwd or "/", os.path.expanduser(chdir))) if chdir else cwd
    found = None if unknown or every else providers(folder)
    label = f"terraform {sub}" + (f" ({name})" if name != "terraform" else "")
    if found and not any(p.startswith("google") for p in found):
        return Finding(label, facts={"action": label, "where": folder, "changes": "providers " + ", ".join(sorted(found)),
                                     "rule": "a direct Terraform change"})
    why = "a Google provider" if found else "providers that cannot be read"
    return _gcp_deny(f"{label} in a folder with {why}", args, where=folder or UNKNOWN,
                     unread=found is not None and not found)


def spacelift(args: list[str]) -> Finding | None:
    words = [a for a in args if not a.startswith("-")]
    if words[:1] == ["stack"] and words[1:2] and words[1] in ("deploy", "confirm", "discard", "approve", "task", "retry",
                                                              "preview", "cancel", "replan", "delete", "lock", "unlock",
                                                              "disable", "enable", "set-current-commit", "sync-commit"):
        return Finding(f"a Spacelift run (terraform {words[1]})", facts={
            "action": f"spacectl stack {words[1]}", "where": "Spacelift", "rule": "a delivery-workflow run"})
    return None


# ---------------------------------------------------------------------------------------------- dispatch


def command(name: str, args: list[str], cwd: str, base: str | None = None, assigns: dict | None = None) -> Finding | None:
    """The cloud policy for one command; None when it is routine or not a cloud command."""
    if name == "aws":
        return aws(args, assigns)
    if name == "gcloud":
        return gcloud(args)
    if name == "gsutil":
        return gsutil(args)
    if name == "bq":
        return bq(args)
    if name in HTTP_CLIENTS:
        return http(name, args)
    if name in TERRAFORM:
        return terraform(name, args, cwd, base)
    if name == "spacectl":
        return spacelift(args)
    return None


GIT_HOSTING_WRITE = re.compile(r"^(?:push_files|create_or_update_file|create_branch|delete_branch|merge_pull_request|"
                               r"merge_merge_request|update_pull_request_branch|create_tag|create_commit|"
                               r"create_merge_request|fork_repository)$")
GIT_HOSTING_FILE = re.compile(r"^(?:delete_file|create_repository|delete_repository|create_file|update_file)$")
GIT_HOSTS = re.compile(r"git_?hub|git_?lab|bitbucket|gitea", re.IGNORECASE)
GCP_TOOL = re.compile(r"(?:^|_)(?:gcp|gcloud|gke|google_?cloud|cloud_?run|cloud_?sql|bigquery)(?:_|$)", re.IGNORECASE)
TOOL_READ = {"list", "get", "describe", "read", "search", "fetch", "show", "check", "count", "view", "find"}
TOOL_CHANGE = {"create", "update", "delete", "patch", "deploy", "insert", "set", "enable", "disable", "apply", "remove",
               "add", "import", "move", "start", "stop", "restart", "reset", "resize", "attach", "detach", "grant",
               "revoke", "undelete", "submit", "write", "upload", "put"}


def mcp_tool(tool: str) -> Finding | None:
    """An MCP tool recognized by its name: a write to a Git host, or a GCP tool."""
    if not tool.startswith("mcp__"):
        return None
    server, _, name = tool[len("mcp__"):].rpartition("__")
    snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace("-", "_").lower()
    if GIT_HOSTING_WRITE.match(snake) or (GIT_HOSTING_FILE.match(snake) and GIT_HOSTS.search(server)):
        return Finding(f"a Git-hosting MCP write ({name})", DENY, hint=(
            "It would change a repository without Groundwork's checks. Commit and push with git, and open the pull "
            "request with `gh pr create`."))
    if not GCP_TOOL.search(server.replace("-", "_") + "_" + snake):
        return None
    parts = snake.split("_")
    if parts[0] in TOOL_READ:
        return None
    if set(parts) & TOOL_CHANGE:
        return _gcp_deny(f"a gcloud change through the MCP tool {name}", [])
    return _gcp_ask(f"a gcloud MCP tool ({name})", [], "what it changes is not clear from its name")
