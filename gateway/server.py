"""groundwork-gateway: MCP stdio server (stdlib only). Run from the repository root: python3 -m gateway.server

Protocol: dual-era MCP over stdio (newline-delimited JSON-RPC 2.0).
- Modern (stateless, per-request `_meta`): 2026-07-28, including `server/discover`.
  https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning
  https://modelcontextprotocol.io/specification/2026-07-28/server/discover
- Legacy (`initialize` handshake): 2025-11-25, 2025-06-18, 2025-03-26.
  https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle
Implemented methods: initialize, notifications/initialized, ping, server/discover, tools/list, tools/call.
"""
import json
import sys

from gateway import core

SERVER_INFO = {"name": "groundwork-gateway", "version": "0.1.0"}
MODERN_VERSIONS = ("2026-07-28",)
LEGACY_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
SUPPORTED = MODERN_VERSIONS + LEGACY_VERSIONS
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_SERVER = "io.modelcontextprotocol/serverInfo"
INSTRUCTIONS = ("Audited, default-deny Kubernetes access. Read tools run kubectl only against allowed kind "
                "contexts. k8s_request_change never executes; it returns a command that needs human approval.")
MAX_LINE = 1024 * 1024


def _error(msg_id, code, message, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


def _tool_result(res: dict) -> dict:
    if res["decision"] == "approval":
        head = f"APPROVAL REQUIRED. Not executed. After human approval, run:\n{res['command']}"
    elif res["decision"] == "deny":
        head = f"DENIED ({res['outcome']}): {res['reason']}"
    elif res["outcome"] == "unavailable":
        head = f"UNAVAILABLE: {res['reason']}"
    else:
        head = f"{res['outcome'].upper()} (exit {res['exit_code']}): {res['command']}"
    text = head + ("\n\n" + res["output"] if res.get("output") else "")
    structured = {k: res.get(k) for k in ("decision", "outcome", "operation", "tool", "context", "namespace",
                                          "exit_code", "command", "reason", "duration_ms")}
    return {"content": [{"type": "text", "text": text}], "structuredContent": structured,
            "isError": res["decision"] == "deny" or res["outcome"] in ("error", "unavailable")}


def handle(msg, state: dict):
    """Return a response dict, or None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method, msg_id = msg["method"], msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if "id" not in msg:
        return None  # notification (notifications/initialized, notifications/cancelled, ...)
    if msg_id is None or isinstance(msg_id, bool) or not isinstance(msg_id, (str, int)):
        return _error(None, -32600, "Invalid Request: id must be a string or integer")
    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    modern = META_VERSION in meta
    if modern and meta[META_VERSION] not in MODERN_VERSIONS:
        return _error(msg_id, -32022, "Unsupported protocol version",
                      {"supported": list(SUPPORTED), "requested": meta[META_VERSION]})

    def ok(result: dict):
        if modern:
            result = dict(result, resultType="complete")
            result.setdefault("_meta", {})[META_SERVER] = SERVER_INFO
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in LEGACY_VERSIONS else LEGACY_VERSIONS[0]
        state["version"] = version
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}}
    if method == "server/discover":
        return ok({"supportedVersions": list(SUPPORTED), "capabilities": {"tools": {}},
                   "instructions": INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": core.tool_definitions()})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments")
        args = {} if args is None else args
        if not isinstance(name, str) or name not in core.TOOL_SPECS:
            core.call_tool(name, args)  # audited as a denial
            return _error(msg_id, -32602, f"Unknown tool: {name!r}")
        return ok(_tool_result(core.call_tool(name, args)))
    return _error(msg_id, -32601, f"Method not found: {method}")


def serve(stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    state: dict = {}
    for line in stdin:
        if not line.strip():
            continue
        if len(line) > MAX_LINE:
            resp = _error(None, -32600, "Request too large")
        else:
            try:
                msg = json.loads(line)
            except ValueError:
                resp = _error(None, -32700, "Parse error")
            else:
                try:
                    resp = handle(msg, state)
                except Exception as exc:  # never crash the stdio loop
                    resp = _error(msg.get("id") if isinstance(msg, dict) else None, -32603,
                                  f"Internal error: {type(exc).__name__}")
        if resp is not None:
            stdout.write(json.dumps(resp) + "\n")
            stdout.flush()


if __name__ == "__main__":
    serve()
