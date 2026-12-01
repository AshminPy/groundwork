"""Gateway authorization and dispatch: registry, input validation, allow / deny / approval, audit.

Every tool call goes through `call_tool`. Nothing is executed unless the registry operation's decision is `allow`,
the input validates, the kind is not on the registry deny-list (Secrets are never readable), the context matches an
allowed pattern, points to an allowed API server host and, when configured, a cluster CA with the expected hash,
and the audit log is writable. Approval decisions return the exact command and never execute it; k8s_request_change can only
return approval or deny.

Residual risks: the API server host check cannot tell a kind cluster from a tunnel to another cluster on a
loopback address, and the kubeconfig can change between the check and the run. If the audit write fails after a
read has run, the result carries `audit_error`.
"""
import hmac
import json
import os
import re
import time
from pathlib import Path

from gateway import audit
from gateway import redact
from gateway.adapters import kubernetes as k8s

ENV_REGISTRY = "GROUNDWORK_GATEWAY_REGISTRY"
REGISTRY_PATH = Path(__file__).resolve().parent / "registry.json"
DECISIONS = ("allow", "deny", "approval")
MAX_STRING = 512
CA_HASH_RE = re.compile(r"[0-9a-f]{64}")
CHANGE_TOOL = "k8s_request_change"  # never executes, whatever the registry says

_STR = {"type": "string", "maxLength": 253}
_CTX = {"type": "string", "maxLength": 253, "description": "kubeconfig context; must match the registry allow list"}
_NS = {"type": "string", "maxLength": 63, "description": "namespace (default: default)"}

TOOL_SPECS = {
    "k8s_get": {
        "operation": "k8s.get",
        "description": "Read-only `kubectl get` on an allowed kind cluster. Secret data is redacted.",
        "properties": {"context": _CTX, "namespace": _NS, "kind": _STR, "name": _STR,
                       "selector": {"type": "string", "maxLength": 512},
                       "all_namespaces": {"type": "boolean"},
                       "output": {"type": "string", "enum": ["", "wide", "name", "json"]}},
        "required": ["kind"],
    },
    "k8s_describe": {
        "operation": "k8s.describe",
        "description": "Read-only `kubectl describe` of one object on an allowed kind cluster.",
        "properties": {"context": _CTX, "namespace": _NS, "kind": _STR, "name": _STR},
        "required": ["kind", "name"],
    },
    "k8s_logs": {
        "operation": "k8s.logs",
        "description": "Read-only `kubectl logs` of one pod on an allowed kind cluster. Token-like strings are redacted.",
        "properties": {"context": _CTX, "namespace": _NS, "pod": _STR, "container": {"type": "string", "maxLength": 63},
                       "tail": {"type": "integer", "minimum": 1, "maximum": 2000}, "previous": {"type": "boolean"}},
        "required": ["pod"],
    },
    "k8s_events": {
        "operation": "k8s.events",
        "description": "Read-only `kubectl events` for a namespace, optionally for one object.",
        "properties": {"context": _CTX, "namespace": _NS, "all_namespaces": {"type": "boolean"},
                       "for_kind": _STR, "for_name": _STR},
        "required": [],
    },
    "k8s_rollout_status": {
        "operation": "k8s.rollout_status",
        "description": "Read-only `kubectl rollout status --watch=false` of a workload.",
        "properties": {"context": _CTX, "namespace": _NS, "kind": _STR, "name": _STR},
        "required": ["kind", "name"],
    },
    "k8s_request_change": {
        "operation": None,
        "description": ("Request a change (rollout_restart or scale). Never executes: returns the exact kubectl "
                        "command for a human to approve and run. Other operations are denied."),
        "properties": {"context": _CTX, "namespace": _NS,
                       "operation": {"type": "string", "enum": ["rollout_restart", "scale"]},
                       "kind": _STR, "name": _STR, "replicas": {"type": "integer", "minimum": 0},
                       "reason": {"type": "string", "maxLength": MAX_STRING}},
        "required": ["operation", "kind", "name"],
    },
}


class Denied(Exception):
    pass


def load_registry(path=None) -> dict:
    path = Path(path or os.environ.get(ENV_REGISTRY) or REGISTRY_PATH)
    reg = json.loads(path.read_text(encoding="utf-8"))
    if reg.get("default_decision") != "deny":
        raise ValueError("registry default_decision must be 'deny'")
    patterns = reg.get("contexts", {}).get("allow_patterns") or []
    for p in patterns:
        if not isinstance(p, str) or not p.startswith("^"):
            raise ValueError(f"context allow pattern must be anchored with '^': {p!r}")
        re.compile(p)
    denied = (reg.get("kubernetes") or {}).get("denied_kinds")
    if not isinstance(denied, list) or not denied or not all(isinstance(k, str) and k for k in denied):
        raise ValueError("registry kubernetes.denied_kinds must be a non-empty list of strings")
    pins = reg.get("contexts", {}).get("expected_ca_sha256") or {}
    if not isinstance(pins, dict) or not all(isinstance(v, str) and CA_HASH_RE.fullmatch(v) for v in pins.values()):
        raise ValueError("contexts.expected_ca_sha256 must map context names to lowercase sha256 hex digests")
    for name, op in (reg.get("operations") or {}).items():
        if op.get("decision") not in DECISIONS:
            raise ValueError(f"operation {name}: invalid decision {op.get('decision')!r}")
        if op.get("tool") == CHANGE_TOOL and op.get("decision") not in ("approval", "deny"):
            raise ValueError(f"operation {name}: {CHANGE_TOOL} operations must be 'approval' or 'deny'")
    return reg


def tool_definitions() -> list:
    tools = []
    for name, spec in TOOL_SPECS.items():
        read_only = name != "k8s_request_change"
        tools.append({
            "name": name,
            "description": spec["description"],
            "inputSchema": {"type": "object", "properties": spec["properties"], "required": spec["required"],
                            "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True,
                            "openWorldHint": False} if read_only else
                           {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
        })
    return tools


# ---- input validation ---------------------------------------------------------------------------------------

def _check_types(tool: str, args: dict) -> None:
    spec = TOOL_SPECS[tool]
    props = spec["properties"]
    unknown = sorted(set(args) - set(props))
    if unknown:
        raise k8s.ValidationError(f"unknown argument(s): {', '.join(unknown)}")
    for key in spec["required"]:
        if key not in args:
            raise k8s.ValidationError(f"missing required argument: {key}")
    for key, value in args.items():
        t = props[key]["type"]
        if t == "string" and not isinstance(value, str):
            raise k8s.ValidationError(f"{key} must be a string")
        if t == "boolean" and not isinstance(value, bool):
            raise k8s.ValidationError(f"{key} must be a boolean")
        if t == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            raise k8s.ValidationError(f"{key} must be an integer")
        if t == "string" and len(value) > props[key].get("maxLength", MAX_STRING):
            raise k8s.ValidationError(f"{key} is too long")
        if t == "string" and "enum" in props[key] and value not in props[key]["enum"]:
            raise k8s.ValidationError(f"{key} must be one of {props[key]['enum']}")


def _match(regex, value: str, what: str) -> str:
    if not regex.fullmatch(value):
        raise k8s.ValidationError(f"invalid {what}: {value!r}")
    return value


def _normalise_kind(value: str) -> list:
    """Lower-case each comma-separated part and drop any `/name` and `.version.group` suffix."""
    return [part.strip().split("/")[0].split(".")[0] for part in value.lower().split(",")]


def _kind(reg: dict, value: str, allowed=None) -> str:
    kinds = reg["kubernetes"]["resource_kinds"]
    denied = {_normalise_kind(d)[0] for d in reg["kubernetes"]["denied_kinds"]}
    for part in _normalise_kind(value):
        if part in denied:
            raise Denied(f"resource kind {part!r} is denied by the registry")
    low = value.lower()
    canonical = next((k for k, aliases in kinds.items() if low == k or low in aliases), None)
    if canonical is None:
        raise Denied(f"resource kind {value!r} is not in the registry allow list")
    if allowed is not None and canonical not in allowed:
        raise Denied(f"resource kind {canonical!r} is not allowed for this operation")
    return canonical


def _singular(reg: dict, canonical: str) -> str:
    aliases = reg["kubernetes"]["resource_kinds"][canonical]
    return aliases[0] if aliases else canonical


def _context(reg: dict, args: dict) -> str:
    ctx = args.get("context") or reg["contexts"].get("default") or ""
    if not k8s.CONTEXT_CHARS_RE.fullmatch(ctx):
        raise Denied(f"context {ctx!r} is not a valid context name")
    if not any(re.match(p, ctx) for p in reg["contexts"]["allow_patterns"]):
        raise Denied(f"context {ctx!r} is not allowed (allowed patterns: {reg['contexts']['allow_patterns']})")
    return ctx


def _verify_target(reg: dict, ctx: str, timeout: int) -> None:
    """Deny unless the context's API server host is allowed and, when a hash is configured for the context, its
    cluster CA matches. Each check runs only if the previous one passed."""
    host = k8s.context_server_host(ctx, min(timeout, 10))
    allowed_hosts = [h.lower() for h in reg["contexts"].get("allowed_server_hosts", [])]
    if host not in allowed_hosts:
        raise Denied(f"context {ctx!r} points to API server host {host!r}, which is not allowed")
    expected = (reg["contexts"].get("expected_ca_sha256") or {}).get(ctx)
    if expected:
        actual = k8s.context_ca_sha256(ctx, min(timeout, 10))
        if not actual or not hmac.compare_digest(actual, expected):
            raise Denied(f"context {ctx!r} cluster CA hash {actual[:12] or '<none>'} does not match the expected "
                         f"{expected[:12]}")


def _namespace(args: dict):
    ns = args.get("namespace", "default")
    return _match(k8s.LABEL_RE, ns, "namespace")


# ---- per-tool argv builders: return (operation, argv, namespace, output_kind) -----------------------------

def _build(reg: dict, tool: str, args: dict, ctx: str):
    kcfg = reg["kubernetes"]
    if tool == "k8s_get":
        kind = _kind(reg, args["kind"])
        all_ns = bool(args.get("all_namespaces", False))
        cluster_scoped = kind in kcfg.get("cluster_scoped_kinds", [])
        ns = None if (cluster_scoped or all_ns) else _namespace(args)
        if all_ns and "name" in args:
            raise k8s.ValidationError("name and all_namespaces cannot be combined")
        argv = k8s.base(ctx, ns, all_ns and not cluster_scoped) + ["get", kind]
        if "name" in args:
            argv.append(_match(k8s.NAME_RE, args["name"], "name"))
        if args.get("selector"):
            argv += ["--selector", _match(k8s.SELECTOR_RE, args["selector"], "selector")]
        output = args.get("output", "")
        if output not in kcfg["output_formats"]:
            raise k8s.ValidationError(f"output must be one of {kcfg['output_formats']}")
        if output:
            argv += ["--output", output]
        return "k8s.get", argv, ns, ("json" if output == "json" else "text")
    if tool == "k8s_describe":
        kind = _kind(reg, args["kind"])
        ns = None if kind in kcfg.get("cluster_scoped_kinds", []) else _namespace(args)
        argv = k8s.base(ctx, ns) + ["describe", kind, _match(k8s.NAME_RE, args["name"], "name")]
        return "k8s.describe", argv, ns, "text"
    if tool == "k8s_logs":
        ns = _namespace(args)
        tail = args.get("tail", 200)
        if not 1 <= tail <= int(reg["limits"].get("max_log_lines", 2000)):
            raise k8s.ValidationError("tail is out of range")
        argv = k8s.base(ctx, ns) + ["logs", _match(k8s.NAME_RE, args["pod"], "pod"), f"--tail={tail}"]
        if "container" in args:
            argv += ["--container", _match(k8s.LABEL_RE, args["container"], "container")]
        if args.get("previous"):
            argv.append("--previous")
        return "k8s.logs", argv, ns, "text"
    if tool == "k8s_events":
        all_ns = bool(args.get("all_namespaces", False))
        ns = None if all_ns else _namespace(args)
        argv = k8s.base(ctx, ns, all_ns) + ["events"]
        if ("for_kind" in args) != ("for_name" in args):
            raise k8s.ValidationError("for_kind and for_name must be given together")
        if "for_kind" in args:
            kind = _kind(reg, args["for_kind"])
            argv += ["--for", f"{_singular(reg, kind)}/{_match(k8s.NAME_RE, args['for_name'], 'for_name')}"]
        return "k8s.events", argv, ns, "text"
    if tool == "k8s_rollout_status":
        op = reg["operations"].get("k8s.rollout_status", {})
        kind = _kind(reg, args["kind"], op.get("kinds"))
        ns = _namespace(args)
        name = _match(k8s.NAME_RE, args["name"], "name")
        argv = k8s.base(ctx, ns) + ["rollout", "status", f"{_singular(reg, kind)}/{name}", "--watch=false"]
        return "k8s.rollout_status", argv, ns, "text"
    if tool == "k8s_request_change":
        operation = "k8s." + args["operation"]
        op = reg["operations"].get(operation)
        if op is None or op.get("tool") != "k8s_request_change":
            raise Denied(f"operation {operation!r} is not in the registry")
        kind = _kind(reg, args["kind"], op.get("kinds"))
        ns = _namespace(args)
        if ns in kcfg.get("write_namespace_denylist", []):
            raise Denied(f"changes in namespace {ns!r} are denied")
        name = _match(k8s.NAME_RE, args["name"], "name")
        target = f"{_singular(reg, kind)}/{name}"
        if operation == "k8s.rollout_restart":
            if "replicas" in args:
                raise k8s.ValidationError("replicas is only valid for scale")
            argv = k8s.base(ctx, ns) + ["rollout", "restart", target]
        elif operation == "k8s.scale":
            if "replicas" not in args:
                raise k8s.ValidationError("scale requires replicas")
            replicas = args["replicas"]
            if not 0 <= replicas <= int(op.get("max_replicas", 20)):
                raise Denied(f"replicas {replicas} is outside the allowed range 0..{op.get('max_replicas', 20)}")
            argv = k8s.base(ctx, ns) + ["scale", target, f"--replicas={replicas}"]
        else:
            raise Denied(f"operation {operation!r} has no command builder")
        return operation, argv, ns, "text"
    raise Denied(f"unknown tool {tool!r}")


def _limit(text: str, reg: dict) -> str:
    cap = int(reg["limits"].get("max_output_bytes", 200000))
    data = text.encode("utf-8", "replace")
    if len(data) <= cap:
        return text
    return data[:cap].decode("utf-8", "ignore") + f"\n... [truncated at {cap} bytes]"


# ---- entry point ------------------------------------------------------------------------------------------

def call_tool(tool, args, reg=None) -> dict:
    """Authorize, validate, maybe execute, audit. Returns a result dict; never raises for policy outcomes."""
    start = time.monotonic()
    result = {"tool": tool if isinstance(tool, str) else repr(tool), "operation": None, "decision": "deny",
              "outcome": "denied", "context": None, "namespace": None, "exit_code": None, "command": None,
              "output": "", "reason": ""}
    try:
        reg = reg or load_registry()
        if not isinstance(tool, str) or tool not in TOOL_SPECS:
            raise Denied(f"unknown tool {tool!r}")
        result["operation"] = TOOL_SPECS[tool]["operation"]
        if not isinstance(args, dict):
            raise k8s.ValidationError("arguments must be an object")
        _check_types(tool, args)
        result["context"] = (args.get("context") or reg["contexts"].get("default") or "")[:253]
        ctx = _context(reg, args)
        result["context"] = ctx
        operation, argv, ns, output_kind = _build(reg, tool, args, ctx)
        result.update(operation=operation, namespace=ns)
        op = reg.get("operations", {}).get(operation)
        decision = op.get("decision") if op else reg.get("default_decision", "deny")
        if decision not in DECISIONS:
            decision = "deny"
        if decision == "deny":
            raise Denied(f"operation {operation!r} is denied by the registry")
        if tool == CHANGE_TOOL:
            decision = "approval"
        audit.ensure_writable()
        result["command"] = k8s.display(argv)
        if decision == "approval":
            result.update(decision="approval", outcome="approval_required",
                          reason="Human approval required. The command was not executed.")
            return result
        timeout = int(reg["limits"].get("timeout_seconds", 20))
        _verify_target(reg, ctx, timeout)
        result["decision"] = "allow"
        code, out, err = k8s.run(argv, timeout)
        result["exit_code"] = code
        if code != 0 and k8s.is_unreachable(err):
            raise k8s.Unavailable(redact.redact_text(err.strip())[:2000])
        cap = int(reg["limits"].get("max_output_bytes", 200000))
        if output_kind != "json" and len(out) > 2 * cap:
            out = out[:2 * cap]  # bound redaction work; the final cap is applied after redaction
        if output_kind == "json":
            text = redact.redact_json_text(out, secrets=(tool == "k8s_get" and args.get("kind", "").lower() in
                                                         ("secret", "secrets"))) if out.strip() else ""
        else:
            text = redact.redact_text(out)
        if code != 0:
            text = (text + "\n" if text else "") + redact.redact_text(err)
        result.update(outcome="ok" if code == 0 else "error", output=_limit(text, reg))
    except Denied as exc:
        result.update(decision="deny", outcome="denied", reason=str(exc), command=None)
    except k8s.ValidationError as exc:
        result.update(decision="deny", outcome="invalid_input", reason=str(exc), command=None)
    except k8s.Unavailable as exc:
        result.update(outcome="unavailable", reason=str(exc))
    except OSError as exc:
        result.update(decision="deny", outcome="audit_unavailable", command=None,
                      reason=f"audit log is not writable, nothing was executed: {exc}")
    except Exception as exc:  # fail closed on any internal fault
        result.update(decision="deny", outcome="internal_error", command=None,
                      reason=f"gateway error, nothing further was executed: {type(exc).__name__}")
    finally:
        result["duration_ms"] = int((time.monotonic() - start) * 1000)
        try:
            audit.record(tool=result["tool"], operation=result["operation"], decision=result["decision"],
                         outcome=result["outcome"], context=result["context"], namespace=result["namespace"],
                         args=args, exit_code=result["exit_code"], duration_ms=result["duration_ms"],
                         reason=result["reason"][:300])
        except OSError as exc:
            result["audit_error"] = str(exc)
    return result
