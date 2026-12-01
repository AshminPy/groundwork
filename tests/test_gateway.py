#!/usr/bin/env python3
"""groundwork-gateway: registry, authorization, input validation, context pinning, redaction, audit, MCP protocol.

Unit tests replace subprocess.run with a spy, so no real kubectl runs. The end-to-end tests run the real stdio
server with a fake kubectl (GROUNDWORK_GATEWAY_KUBECTL) that records each invocation. The live test uses only
kind-* contexts (kind-groundwork-demo first) and skips with the reason when none answers.
Run directly: python3 tests/test_gateway.py
"""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from gateway import audit, core, redact, server  # noqa: E402
from gateway.adapters import kubernetes as k8s  # noqa: E402

PASS = FAIL = 0
_FAILURES: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="gw-test-"))
os.environ["GROUNDWORK_GATEWAY_AUDIT"] = str(TMP / "audit.jsonl")
os.environ["GROUNDWORK_GATEWAY_KUBECTL"] = str(TMP / "no-such-kubectl")  # nothing real can start in unit tests
os.environ.pop("GROUNDWORK_GATEWAY_REGISTRY", None)


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {detail}")


class Spy:
    """Stands in for subprocess.run; records every argv and answers like kubectl."""

    def __init__(self, server="https://127.0.0.1:6443", stdout="NAME READY\nweb 1/1\n", code=0, stderr="",
                 raise_exc=None, ca_b64="Y2EtYnl0ZXM="):
        self.calls, self.kwargs = [], []
        self.server, self.stdout, self.code, self.stderr, self.raise_exc = server, stdout, code, stderr, raise_exc
        self.ca_b64 = ca_b64

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        self.kwargs.append(kwargs)
        if self.raise_exc:
            raise self.raise_exc
        if argv[1:3] == ["config", "view"] and "--raw" in argv:
            return subprocess.CompletedProcess(argv, 0, self.ca_b64, "")
        if argv[1:3] == ["config", "view"]:
            body = json.dumps({"clusters": [{"name": "c", "cluster": {"server": self.server}}]})
            return subprocess.CompletedProcess(argv, 0, body, "")
        return subprocess.CompletedProcess(argv, self.code, self.stdout, self.stderr)

    def op_calls(self):
        return [c for c in self.calls if c[1:3] != ["config", "view"]]


def with_spy(spy, fn):
    original = k8s.subprocess.run
    k8s.subprocess.run = spy
    try:
        return fn()
    finally:
        k8s.subprocess.run = original


def audit_lines():
    path = Path(os.environ["GROUNDWORK_GATEWAY_AUDIT"])
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_registry():
    print("registry")
    reg = core.load_registry()
    check("registry default is deny", reg["default_decision"] == "deny")
    check("read operations allowed", all(reg["operations"][o]["decision"] == "allow" for o in
                                         ("k8s.get", "k8s.describe", "k8s.logs", "k8s.events", "k8s.rollout_status")))
    check("changes need approval", reg["operations"]["k8s.rollout_restart"]["decision"] == "approval"
          and reg["operations"]["k8s.scale"]["decision"] == "approval")
    check("only kind contexts allowed", reg["contexts"]["allow_patterns"] == ["^kind-[A-Za-z0-9][A-Za-z0-9._-]*$"])
    for label, mutate in (("unanchored pattern", lambda r: r["contexts"].update(allow_patterns=["kind-"])),
                          ("default allow", lambda r: r.update(default_decision="allow")),
                          ("bad decision", lambda r: r["operations"]["k8s.get"].update(decision="yes")),
                          ("allow on a change operation",
                           lambda r: r["operations"]["k8s.scale"].update(decision="allow"))):
        bad = json.loads(json.dumps(reg))
        mutate(bad)
        p = TMP / "bad-registry.json"
        p.write_text(json.dumps(bad))
        try:
            core.load_registry(p)
            check(f"registry rejects {label}", False, "loaded")
        except ValueError:
            check(f"registry rejects {label}", True)


DENIED_CASES = [
    ("non-kind context", "k8s_get", {"context": "gke_example_us-central1_prod", "kind": "pods"}),
    ("context without kind- prefix", "k8s_get", {"context": "kind", "kind": "pods"}),
    ("context with kind- inside", "k8s_get", {"context": "x-kind-demo", "kind": "pods"}),
    ("context with trailing newline", "k8s_get", {"context": "kind-demo\n", "kind": "pods"}),
    ("context with shell chars", "k8s_get", {"context": "kind-demo;rm -rf /", "kind": "pods"}),
    ("context as a flag", "k8s_get", {"context": "--kubeconfig=/tmp/x", "kind": "pods"}),
    ("unknown tool", "k8s_delete", {"context": "kind-demo", "kind": "pods", "name": "x"}),
    ("kind not allowlisted", "k8s_get", {"context": "kind-demo", "kind": "clusterrolebindings"}),
    ("name flag injection", "k8s_get", {"context": "kind-demo", "kind": "pods", "name": "--all-namespaces"}),
    ("name output injection", "k8s_get", {"context": "kind-demo", "kind": "pods", "name": "-oyaml"}),
    ("name with space", "k8s_describe", {"context": "kind-demo", "kind": "pods", "name": "a b"}),
    ("name path traversal", "k8s_describe", {"context": "kind-demo", "kind": "pods", "name": "../x"}),
    ("name with newline", "k8s_describe", {"context": "kind-demo", "kind": "pods", "name": "web\n"}),
    ("namespace flag", "k8s_get", {"context": "kind-demo", "kind": "pods", "namespace": "-A"}),
    ("selector injection", "k8s_get", {"context": "kind-demo", "kind": "pods", "selector": "app=web --all"}),
    ("container flag", "k8s_logs", {"context": "kind-demo", "pod": "web", "container": "--previous"}),
    ("unknown argument", "k8s_get", {"context": "kind-demo", "kind": "pods", "flags": "--raw"}),
    ("wrong type", "k8s_get", {"context": "kind-demo", "kind": ["pods"]}),
    ("bool as int", "k8s_logs", {"context": "kind-demo", "pod": "web", "tail": True}),
    ("tail too large", "k8s_logs", {"context": "kind-demo", "pod": "web", "tail": 100000}),
    ("missing required", "k8s_describe", {"context": "kind-demo", "kind": "pods"}),
    ("arguments not an object", "k8s_get", ["--all"]),
    ("output yaml not allowed", "k8s_get", {"context": "kind-demo", "kind": "secrets", "output": "yaml"}),
    ("rollout status on pods", "k8s_rollout_status", {"context": "kind-demo", "kind": "pods", "name": "web"}),
    ("change: unknown operation", "k8s_request_change",
     {"context": "kind-demo", "operation": "delete", "kind": "deployments", "name": "web"}),
    ("change: kube-system", "k8s_request_change",
     {"context": "kind-demo", "namespace": "kube-system", "operation": "rollout_restart", "kind": "deployments",
      "name": "coredns"}),
    ("change: replicas over max", "k8s_request_change",
     {"context": "kind-demo", "operation": "scale", "kind": "deployments", "name": "web", "replicas": 500}),
    ("change: scale without replicas", "k8s_request_change",
     {"context": "kind-demo", "operation": "scale", "kind": "deployments", "name": "web"}),
    ("change: non-kind context", "k8s_request_change",
     {"context": "gke_example_prod", "operation": "rollout_restart", "kind": "deployments", "name": "web"}),
]


def test_denied_never_spawn():
    print("denied operations never spawn kubectl")
    for label, tool, args in DENIED_CASES:
        spy = Spy()
        res = with_spy(spy, lambda: core.call_tool(tool, args))
        check(f"deny: {label}", res["decision"] == "deny" and not spy.calls and res["command"] is None,
              f"decision={res['decision']} calls={spy.calls}")
    reg = core.load_registry()
    reg["operations"]["k8s.get"]["decision"] = "deny"
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "pods"}, reg))
    check("deny: registry marks operation denied", res["decision"] == "deny" and not spy.calls)
    reg = core.load_registry()
    del reg["operations"]["k8s.events"]
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_events", {"context": "kind-demo"}, reg))
    check("deny: operation missing from registry (default deny)", res["decision"] == "deny" and not spy.calls)


def test_approval():
    print("approval returns the command and never executes")
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_request_change", {
        "context": "kind-demo", "namespace": "demo", "operation": "rollout_restart", "kind": "deploy",
        "name": "web", "reason": "pick up new config"}))
    check("rollout_restart -> approval", res["decision"] == "approval" and res["outcome"] == "approval_required")
    check("exact command returned",
          res["command"] == "kubectl --context kind-demo --namespace demo rollout restart deployment/web",
          res["command"])
    check("approval spawned nothing", spy.calls == [], str(spy.calls))
    reg = core.load_registry()
    reg["operations"]["k8s.rollout_restart"]["decision"] = "allow"  # bypasses load_registry validation
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_request_change", {
        "context": "kind-demo", "operation": "rollout_restart", "kind": "deployments", "name": "web"}, reg))
    check("request_change never executes even if the registry says allow",
          res["decision"] == "approval" and spy.calls == [], f"{res['decision']} {spy.calls}")
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_request_change", {
        "context": "kind-demo", "operation": "scale", "kind": "sts", "name": "db", "replicas": 3}))
    check("scale -> approval with exact command", res["decision"] == "approval" and res["command"] ==
          "kubectl --context kind-demo --namespace default scale statefulset/db --replicas=3" and not spy.calls,
          str(res["command"]))


def test_allowed_and_pinning():
    print("allowed reads: context pinning, argv, timeout")
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "namespace": "demo",
                                                           "kind": "po", "selector": "app=web,tier!=db"}))
    check("allow decision", res["decision"] == "allow" and res["outcome"] == "ok" and res["exit_code"] == 0,
          str(res))
    ops = spy.op_calls()
    check("exactly one kubectl operation", len(ops) == 1, str(spy.calls))
    argv = ops[0] if ops else []
    check("context pinned as first argument", argv[1:3] == ["--context", "kind-demo"], str(argv))
    check("exact argv", argv[1:] == ["--context", "kind-demo", "--namespace", "demo", "get", "pods",
                                     "--selector", "app=web,tier!=db"], str(argv))
    check("argv list, no shell, timeout, no stdin",
          all(kw.get("shell") is False and kw.get("timeout") and kw.get("stdin") == subprocess.DEVNULL
              for kw in spy.kwargs), str(spy.kwargs))
    check("kubeconfig server checked first", spy.calls[0][1:4] == ["config", "view", "--minify"]
          and "--raw" not in spy.calls[0], str(spy.calls[0]))
    spy = Spy()
    with_spy(spy, lambda: core.call_tool("k8s_logs", {"context": "kind-demo", "namespace": "demo", "pod": "web-1",
                                                      "container": "app", "tail": 50, "previous": True}))
    check("logs argv", spy.op_calls()[0][1:] == ["--context", "kind-demo", "--namespace", "demo", "logs", "web-1",
                                                 "--tail=50", "--container", "app", "--previous"], str(spy.calls))
    spy = Spy()
    with_spy(spy, lambda: core.call_tool("k8s_events", {"context": "kind-demo", "namespace": "demo",
                                                        "for_kind": "pods", "for_name": "web-1"}))
    check("events argv", spy.op_calls()[0][1:] == ["--context", "kind-demo", "--namespace", "demo", "events",
                                                   "--for", "pod/web-1"], str(spy.calls))
    spy = Spy()
    with_spy(spy, lambda: core.call_tool("k8s_rollout_status", {"context": "kind-demo", "namespace": "demo",
                                                                "kind": "deployments", "name": "web"}))
    check("rollout status argv", spy.op_calls()[0][1:] == ["--context", "kind-demo", "--namespace", "demo",
                                                           "rollout", "status", "deployment/web", "--watch=false"],
          str(spy.calls))
    spy = Spy()
    with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "nodes"}))
    check("cluster-scoped kind has no namespace", spy.op_calls()[0][1:] == ["--context", "kind-demo", "get", "nodes"],
          str(spy.calls))
    spy = Spy(server="https://10.20.30.40:443")
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-impostor", "kind": "pods"}))
    check("kind- context pointing at a non-loopback server is denied",
          res["decision"] == "deny" and spy.op_calls() == [], f"{res['reason']} {spy.calls}")


def test_unavailable_and_errors():
    print("unavailable and error outcomes")
    spy = Spy(raise_exc=subprocess.TimeoutExpired(["kubectl"], 20))
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "pods"}))
    check("timeout -> unavailable", res["outcome"] == "unavailable", str(res))
    res = core.call_tool("k8s_get", {"context": "kind-demo", "kind": "pods"})  # binary does not exist
    check("missing kubectl -> unavailable", res["outcome"] == "unavailable", str(res))
    spy = Spy(code=1, stdout="", stderr="Unable to connect to the server: dial tcp 127.0.0.1:1: connection refused")
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "pods"}))
    check("cluster down -> unavailable", res["outcome"] == "unavailable" and res["exit_code"] == 1, str(res))
    spy = Spy(code=1, stdout="", stderr='Error from server (NotFound): pods "x" not found')
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "pods", "name": "x"}))
    check("kubectl error -> error with stderr", res["outcome"] == "error" and "NotFound" in res["output"], str(res))
    big = "x" * 300000
    spy = Spy(stdout=big)
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "pods"}))
    check("output truncated", len(res["output"]) < 210000 and "truncated" in res["output"])


def test_redaction():
    print("redaction")
    secret = {"apiVersion": "v1", "kind": "List", "items": [{
        "kind": "Secret", "metadata": {"name": "db", "annotations": {
            "kubectl.kubernetes.io/last-applied-configuration": '{"data":{"password":"c2VjcmV0"}}'}},
        "data": {"password": "c3VwZXJzZWNyZXQ=", "user": "YWRtaW4="}, "stringData": {"token": "plain"}}]}
    out = redact.redact_json_text(json.dumps(secret), secrets=True)
    check("secret data values redacted", "c3VwZXJzZWNyZXQ=" not in out and "YWRtaW4=" not in out
          and "plain" not in out, out[:300])
    check("secret keys kept", '"password": "<redacted>"' in out and '"user": "<redacted>"' in out, out[:400])
    check("last-applied annotation redacted", "c2VjcmV0" not in out)
    got = redact.redact_json_text(json.dumps({"kind": "Secret", "data": {"tls.key": "QUJDREVGRw=="}}))
    check("secret JSON redacted by kind", "QUJDREVGRw==" not in got, got)
    env_json = {"kind": "Pod", "spec": {"containers": [{"env": [{"name": "DB_PASSWORD", "value": "s3cr3tvalue"},
                                                                 {"name": "DB_PASS", "value": "hunter2pass"},
                                                                 {"name": "LOG_LEVEL", "value": "info"}]}]}}
    got = redact.redact_json_text(json.dumps(env_json))
    check("env secret values redacted, others kept", "s3cr3tvalue" not in got and "hunter2pass" not in got and '"info"' in got, got)
    applied = json.dumps(env_json)
    dep = {"kind": "Deployment", "metadata": {"annotations": {redact.LAST_APPLIED: applied}}}
    got = redact.redact_json_text(json.dumps(dep))
    check("env secret values redacted inside last-applied annotation", "s3cr3tvalue" not in got, got)
    got = redact.redact_text("DATABASE_URL=postgres://app:pa55word@db:5432/app")
    check("URL password redacted", "pa55word" not in got and "app:" in got, got)
    got = redact.redact_json_text(json.dumps({"apiVersion": "v1", "items": [{"metadata": {"name": "x"},
                                                                             "data": {"k": "Wk1aMQ=="}}]}),
                                  secrets=True)
    check("secret items without kind redacted", "Wk1aMQ==" not in got, got)
    got = redact.redact_text("Environment:\n  DB_PASS:  hunter22\n")
    check("text DB_PASS redacted", "hunter22" not in got, got)
    check("invalid JSON withheld", redact.redact_json_text("{not json password=x").startswith("<redacted>"))
    samples = {
        "jwt": "token eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJzeXN0ZW0ifQ.c2lnbmF0dXJlc2lnbmF0dXJl",
        "bearer": "Authorization: Bearer abcdef1234567890",
        "password kv": "DB_PASSWORD=hunter2hunter2",
        "json token": '{"access_token": "abc123def456"}',
        "aws key": "AKIAABCDEFGHIJKLMNOP",
        "github token": "ghp_" + "a" * 36,
        "pem": "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----",
        "kubeconfig key": "client-key-data: LS0tLS1CRUdJTiBSU0E=",
    }
    secrets = {"jwt": "eyJhbGciOiJSUzI1NiJ9", "bearer": "abcdef1234567890", "password kv": "hunter2hunter2",
               "json token": "abc123def456", "aws key": "AKIAABCDEFGHIJKLMNOP", "github token": "a" * 36,
               "pem": "MIIabc", "kubeconfig key": "LS0tLS1CRUdJTiBSU0E="}
    for label, text in samples.items():
        got = redact.redact_text(text)
        check(f"redacts {label}", secrets[label] not in got and "<redacted>" in got, got)
    kept = redact.redact_text("secretName: db-creds\nsecretKeyRef: {name: db}\nconfigMapRef: app-config")
    check("secret references kept for troubleshooting", "db-creds" in kept and "app-config" in kept, kept)
    spy = Spy(stdout="2026 level=info msg=start api_key=sk-livekeyvalue1234567890abcd\n")
    res = with_spy(spy, lambda: core.call_tool("k8s_logs", {"context": "kind-demo", "pod": "web"}))
    check("logs redacted", "livekeyvalue" not in res["output"], res["output"])


SECRET_KIND_SPELLINGS = ["secret", "secrets", "Secrets", "SECRET", "secret/name", "secrets/name", "secrets.v1",
                         "secrets.v1.", "secret.v1.core", "Secrets.V1", "secrets/db-creds", "all"]


def test_secret_denial():
    print("secret reads are denied for every spelling and operation")
    reg = core.load_registry()
    check("registry no longer lists secrets as a readable kind", "secrets" not in reg["kubernetes"]["resource_kinds"])
    check("registry deny-list names secrets", {"secret", "secrets"} <= set(reg["kubernetes"].get("denied_kinds", [])))
    for kind in SECRET_KIND_SPELLINGS:
        for label, tool, args in (
                ("get", "k8s_get", {"context": "kind-demo", "kind": kind}),
                ("get -o json", "k8s_get", {"context": "kind-demo", "kind": kind, "output": "json"}),
                ("get by name", "k8s_get", {"context": "kind-demo", "kind": kind, "name": "db-creds"}),
                ("describe", "k8s_describe", {"context": "kind-demo", "kind": kind, "name": "db-creds"}),
                ("events for", "k8s_events", {"context": "kind-demo", "for_kind": kind, "for_name": "db-creds"})):
            spy = Spy()
            res = with_spy(spy, lambda: core.call_tool(tool, args))
            check(f"deny {label}: {kind!r}", res["decision"] == "deny" and not spy.calls and res["command"] is None,
                  f"decision={res['decision']} calls={spy.calls}")
    # a later registry edit that re-adds an alias is still denied while denied_kinds names the kind
    readded = core.load_registry()
    readded["kubernetes"]["resource_kinds"]["secrets"] = ["secret"]
    for kind in ("secret", "secrets", "Secrets.v1."):
        spy = Spy()
        res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": kind}, readded))
        check(f"deny re-added alias {kind!r}", res["decision"] == "deny" and not spy.calls, str(spy.calls))
    bad = json.loads(json.dumps(core.load_registry()))
    bad["kubernetes"].pop("denied_kinds", None)
    p = TMP / "no-denied-kinds.json"
    p.write_text(json.dumps(bad))
    try:
        core.load_registry(p)
        check("registry without denied_kinds is rejected", False, "loaded")
    except ValueError:
        check("registry without denied_kinds is rejected", True)
    path = Path(os.environ["GROUNDWORK_GATEWAY_AUDIT"])
    if path.exists():
        path.unlink()
    with_spy(Spy(), lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "Secrets/db-creds",
                                                       "name": "db-creds", "output": "json"}))
    lines = audit_lines()
    check("denied secret attempt is audited", len(lines) == 1 and lines[0]["decision"] == "deny"
          and lines[0]["operation"] == "k8s.get" and lines[0]["exit_code"] is None, str(lines))
    check("audit records the normalised kind", lines and "'secrets'" in lines[0]["reason"], str(lines))
    check("audit carries no payload", lines and "db-creds" not in json.dumps(lines[0])
          and lines[0]["args_hash"].startswith("sha256:"), str(lines))
    check("non-secret kinds still readable", with_spy(Spy(), lambda: core.call_tool(
        "k8s_get", {"context": "kind-demo", "kind": "ConfigMaps".lower()}))["decision"] == "allow")


CA_BYTES = b"ca-bytes"
CA_SHA = __import__("hashlib").sha256(CA_BYTES).hexdigest()


def test_target_verification():
    print("target verification: server host and cluster CA hash")
    args = {"context": "kind-demo", "kind": "pods"}
    reg = core.load_registry()
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_get", args, reg))
    check("host allowed, no CA configured: one config view then the read",
          res["decision"] == "allow" and len(spy.calls) == 2 and len(spy.op_calls()) == 1, str(spy.calls))
    spy = Spy(server="https://203.0.113.9:6443")
    res = with_spy(spy, lambda: core.call_tool("k8s_get", args, reg))
    check("host denied: no CA read and no operation", res["decision"] == "deny" and len(spy.calls) == 1
          and not spy.op_calls(), str(spy.calls))
    reg["contexts"]["expected_ca_sha256"] = {"kind-demo": CA_SHA}
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_get", args, reg))
    raw = [c for c in spy.calls if "--raw" in c]
    check("CA match: allowed", res["decision"] == "allow" and len(spy.op_calls()) == 1, str(res["reason"]))
    check("CA read uses jsonpath on the minified context only", len(raw) == 1 and "--minify" in raw[0]
          and "--context" in raw[0] and any("certificate-authority-data" in a for a in raw[0]), str(raw))
    spy = Spy(ca_b64=__import__("base64").b64encode(b"other-ca").decode())
    res = with_spy(spy, lambda: core.call_tool("k8s_get", args, reg))
    check("CA mismatch: denied before the operation", res["decision"] == "deny" and not spy.op_calls(),
          str(spy.calls))
    check("only hashes appear in the denial", "other-ca" not in json.dumps(res) and "b3RoZXItY2E" not in json.dumps(res)
          and CA_SHA[:12] in res["reason"], res["reason"])
    spy = Spy(ca_b64="")
    res = with_spy(spy, lambda: core.call_tool("k8s_get", args, reg))
    check("CA expected but cluster has no embedded CA: denied", res["decision"] == "deny" and not spy.op_calls())
    spy = Spy()
    res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-other", "kind": "pods"}, reg))
    check("context without an expected hash is not CA-checked", res["decision"] == "allow"
          and not [c for c in spy.calls if "--raw" in c], str(spy.calls))
    for ctx in ("gke_example_prod", "kind-demo;x"):
        spy = Spy()
        res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": ctx, "kind": "pods"}, reg))
        check(f"bad context {ctx!r} spawns nothing", res["decision"] == "deny" and not spy.calls, str(spy.calls))
    bad = json.loads(json.dumps(core.load_registry()))
    bad["contexts"]["expected_ca_sha256"] = {"kind-demo": "not-a-hash"}
    p = TMP / "bad-ca.json"
    p.write_text(json.dumps(bad))
    try:
        core.load_registry(p)
        check("registry rejects a malformed CA hash", False, "loaded")
    except ValueError:
        check("registry rejects a malformed CA hash", True)


def test_audit():
    print("audit log")
    path = Path(os.environ["GROUNDWORK_GATEWAY_AUDIT"])
    if path.exists():
        path.unlink()
    os.environ["GROUNDWORK_TASK_KEY"] = "GW-TEST-1"
    os.environ["CLAUDE_SESSION_ID"] = "session-abc"
    try:
        spy = Spy()
        args = {"context": "kind-demo", "kind": "pods", "namespace": "demo"}
        with_spy(spy, lambda: core.call_tool("k8s_get", args))
        with_spy(Spy(), lambda: core.call_tool("k8s_get", {"context": "gke_example_prod", "kind": "pods"}))
        with_spy(Spy(), lambda: core.call_tool("k8s_request_change", {
            "context": "kind-demo", "operation": "scale", "kind": "deployments", "name": "web", "replicas": 1}))
    finally:
        os.environ.pop("GROUNDWORK_TASK_KEY")
        os.environ.pop("CLAUDE_SESSION_ID")
    lines = audit_lines()
    check("one line per call", len(lines) == 3, str(len(lines)))
    required = {"ts", "decision", "operation", "context", "namespace", "args_hash", "task_key", "session_id",
                "exit_code", "duration_ms"}
    check("required fields present", all(required <= set(x) for x in lines), str(lines[:1]))
    check("decisions recorded", [x["decision"] for x in lines] == ["allow", "deny", "approval"],
          str([x["decision"] for x in lines]))
    check("task key and session id from env",
          all(x["task_key"] == "GW-TEST-1" and x["session_id"] == "session-abc" for x in lines))
    check("allow line has exit code and namespace", lines[0]["exit_code"] == 0 and lines[0]["namespace"] == "demo"
          and lines[0]["context"] == "kind-demo" and lines[0]["operation"] == "k8s.get")
    check("deny line records the requested context", lines[1]["context"] == "gke_example_prod"
          and lines[1]["exit_code"] is None)
    check("args hash is sha256 of canonical args", lines[0]["args_hash"] == audit.args_hash(args)
          and lines[0]["args_hash"].startswith("sha256:"))
    check("audit lines carry no raw arguments", all("kind-demo\", \"kind\"" not in json.dumps(x) for x in lines))
    mode = stat.S_IMODE(path.stat().st_mode)
    check("audit file is 0600", mode == 0o600, oct(mode))
    blocker = TMP / "not-a-dir"
    blocker.write_text("")
    os.environ["GROUNDWORK_GATEWAY_AUDIT"] = str(blocker / "audit.jsonl")
    try:
        spy = Spy()
        res = with_spy(spy, lambda: core.call_tool("k8s_get", {"context": "kind-demo", "kind": "pods"}))
        check("unwritable audit -> deny, nothing spawned", res["decision"] == "deny"
              and res["outcome"] == "audit_unavailable" and not spy.calls, str(res))
    finally:
        os.environ["GROUNDWORK_GATEWAY_AUDIT"] = str(path)


def rpc(msg, state=None):
    return server.handle(msg, state if state is not None else {})


def test_protocol():
    print("MCP protocol")
    r = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    check("initialize echoes a supported legacy version", r["result"]["protocolVersion"] == "2025-06-18")
    check("initialize declares tools", "tools" in r["result"]["capabilities"])
    r = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    check("initialize falls back to latest legacy version", r["result"]["protocolVersion"] == "2025-11-25")
    check("notification gets no response", rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None)
    r = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = sorted(t["name"] for t in r["result"]["tools"])
    check("six tools listed", names == sorted(["k8s_get", "k8s_describe", "k8s_logs", "k8s_events",
                                               "k8s_rollout_status", "k8s_request_change"]), str(names))
    check("schemas reject extra properties",
          all(t["inputSchema"]["additionalProperties"] is False for t in r["result"]["tools"]))
    r = rpc({"jsonrpc": "2.0", "id": 3, "method": "nope"})
    check("unknown method -> -32601", r["error"]["code"] == -32601)
    r = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "k8s_exec", "arguments": {}}})
    check("unknown tool -> -32602", r["error"]["code"] == -32602)
    check("unknown tool is audited as deny", audit_lines()[-1]["decision"] == "deny")
    check("invalid request", rpc({"id": 5, "method": "ping"})["error"]["code"] == -32600)
    check("null id rejected", rpc({"jsonrpc": "2.0", "id": None, "method": "ping"})["error"]["code"] == -32600)
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
    r = rpc({"jsonrpc": "2.0", "id": 6, "method": "server/discover", "params": {"_meta": meta}})
    check("server/discover lists versions", "2026-07-28" in r["result"]["supportedVersions"]
          and r["result"]["resultType"] == "complete")
    r = rpc({"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {"_meta": meta}})
    check("modern request carries resultType", r["result"]["resultType"] == "complete")
    bad = dict(meta, **{"io.modelcontextprotocol/protocolVersion": "1900-01-01"})
    r = rpc({"jsonrpc": "2.0", "id": 8, "method": "tools/list", "params": {"_meta": bad}})
    check("unsupported modern version -> -32022", r["error"]["code"] == -32022
          and r["error"]["data"]["requested"] == "1900-01-01")
    r = rpc({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {
        "name": "k8s_get", "arguments": {"context": "gke_example_prod", "kind": "pods"}}})
    check("denied call is an isError tool result", r["result"]["isError"] is True
          and r["result"]["structuredContent"]["decision"] == "deny")
    out = io.StringIO()
    server.serve(io.StringIO('not json\n\n{"jsonrpc":"2.0","id":1,"method":"ping"}\n'), out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    check("parse error -> -32700 and the loop continues", replies[0]["error"]["code"] == -32700
          and replies[1]["result"] == {}, str(replies))


FAKE_KUBECTL = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    with open(os.environ["FAKE_KUBECTL_LOG"], "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
    if sys.argv[1:3] == ["config", "view"]:
        print(json.dumps({"clusters": [{"name": "c", "cluster": {"server": "https://127.0.0.1:6443"}}]}))
    else:
        print("NAME   READY   STATUS\\nweb-1  1/1     Running")
    """)


def test_stdio_end_to_end():
    print("stdio server end to end (fake kubectl)")
    fake = TMP / "fake-kubectl"
    fake.write_text(FAKE_KUBECTL)
    fake.chmod(0o755)
    log = TMP / "fake.log"
    env = dict(os.environ, GROUNDWORK_GATEWAY_KUBECTL=str(fake), FAKE_KUBECTL_LOG=str(log),
               GROUNDWORK_GATEWAY_AUDIT=str(TMP / "e2e-audit.jsonl"))
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "k8s_get", "arguments": {"context": "gke_example_prod", "kind": "pods"}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "k8s_request_change", "arguments": {"context": "kind-demo", "operation": "rollout_restart",
                                                        "kind": "deployments", "name": "web"}}},
    ]
    proc = subprocess.run([sys.executable, "-m", "gateway.server"], cwd=str(REPO_ROOT), env=env, timeout=30,
                          input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True)
    replies = [json.loads(x) for x in proc.stdout.splitlines()]
    check("three replies (notification silent)", len(replies) == 3, proc.stdout + proc.stderr)
    check("deny and approval over stdio", replies[1]["result"]["structuredContent"]["decision"] == "deny"
          and replies[2]["result"]["structuredContent"]["decision"] == "approval")
    check("fake kubectl never started for deny or approval", not log.exists(),
          log.read_text() if log.exists() else "")
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "k8s_get", "arguments": {"context": "kind-demo", "kind": "pods", "namespace": "demo"}}}]
    proc = subprocess.run([sys.executable, "-m", "gateway.server"], cwd=str(REPO_ROOT), env=env, timeout=30,
                          input=json.dumps(msgs[0]) + "\n", capture_output=True, text=True)
    reply = json.loads(proc.stdout.splitlines()[0])
    calls = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    check("allowed call ran the pinned command", reply["result"]["structuredContent"]["decision"] == "allow"
          and calls[-1:] == [["--context", "kind-demo", "--namespace", "demo", "get", "pods"]], str(calls))
    check("allowed output returned", "web-1" in reply["result"]["content"][0]["text"])


def test_live_kind():
    print("live kind cluster")
    env = dict(os.environ, GROUNDWORK_GATEWAY_AUDIT=str(TMP / "live-audit.jsonl"))
    env.pop("GROUNDWORK_GATEWAY_KUBECTL", None)
    proc = subprocess.run([sys.executable, "-m", "gateway.selftest", "--live"], cwd=str(REPO_ROOT), env=env,
                          capture_output=True, text=True, timeout=300)
    print(textwrap.indent(proc.stdout.rstrip(), "    "))
    if proc.returncode == 2:
        print("  skip live allow / deny / approval: no reachable kind-* context")
        return
    check("live selftest (allow / deny / approval) passes", proc.returncode == 0, proc.stderr[-500:])
    contexts = {x["context"] for x in (json.loads(l) for l in (TMP / "live-audit.jsonl").read_text().splitlines())
                if x["decision"] == "allow"}
    check("live allowed calls used kind contexts only", contexts and all(c.startswith("kind-") for c in contexts),
          str(contexts))


if __name__ == "__main__":
    tests = [test_registry, test_denied_never_spawn, test_approval, test_allowed_and_pinning,
             test_unavailable_and_errors, test_redaction, test_secret_denial, test_target_verification,
             test_audit, test_protocol, test_stdio_end_to_end]
    if "--no-live" not in sys.argv:
        tests.append(test_live_kind)
    for t in tests:
        try:
            t()
        except Exception as exc:  # report and continue
            check(f"{t.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
