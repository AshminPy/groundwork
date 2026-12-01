"""Gateway self-test over the real MCP stdio server.

  python3 -m gateway.selftest          deny and approval checks (no cluster needed, kubectl is never run)
  python3 -m gateway.selftest --live   also an allowed read against a reachable kind context

Context choice for --live: GROUNDWORK_GATEWAY_CONTEXT if set, else kind-groundwork-demo, else any other kind-*
context that answers. Exit code 0 = all checks passed, 1 = a check failed, 2 = live check skipped (no reachable
kind context).
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PREFERRED = "kind-groundwork-demo"
DENIED_CONTEXT = "gke_example-project_us-central1_example-prod"


class Client:
    def __init__(self):
        self.proc = subprocess.Popen([sys.executable, "-m", "gateway.server"], cwd=str(REPO_ROOT),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.next_id = 0

    def request(self, method, params=None):
        self.next_id += 1
        msg = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def notify(self, method):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.proc.stdin.flush()

    def call(self, name, arguments):
        resp = self.request("tools/call", {"name": name, "arguments": arguments})
        return resp["result"]["structuredContent"], resp["result"]["content"][0]["text"]

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)


def kind_contexts():
    try:
        out = subprocess.run(["kubectl", "config", "get-contexts", "-o", "name"], capture_output=True, text=True,
                             timeout=10, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    names = [n.strip() for n in out.splitlines() if re.match(r"^kind-", n.strip())]
    preferred = os.environ.get("GROUNDWORK_GATEWAY_CONTEXT") or PREFERRED
    return sorted(names, key=lambda n: (n != preferred, n))


def main(argv) -> int:
    live = "--live" in argv
    failures = []
    client = Client()

    def check(label, condition, detail):
        print(f"  {'ok  ' if condition else 'FAIL'} {label}: {detail}")
        if not condition:
            failures.append(label)

    init = client.request("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                         "clientInfo": {"name": "gateway-selftest", "version": "1"}})
    client.notify("notifications/initialized")
    check("initialize", init.get("result", {}).get("protocolVersion") == "2025-11-25",
          init.get("result", {}).get("protocolVersion"))

    res, _ = client.call("k8s_get", {"context": DENIED_CONTEXT, "kind": "pods", "namespace": "default"})
    check("deny non-kind context", res["decision"] == "deny" and res["command"] is None, res["reason"])
    res, _ = client.call("k8s_get", {"context": "kind-groundwork-demo", "kind": "secrets", "namespace": "default"})
    check("deny secret read", res["decision"] == "deny" and res["command"] is None, res["reason"])
    res, _ = client.call("k8s_request_change", {"context": "kind-groundwork-demo", "namespace": "default",
                                                "operation": "rollout_restart", "kind": "deployment",
                                                "name": "demo-app"})
    check("approval returns command, not executed", res["decision"] == "approval" and res["exit_code"] is None,
          res["command"])

    status = 0
    if live:
        chosen, last = None, "no kind-* context in the kubeconfig"
        for ctx in kind_contexts():
            res, text = client.call("k8s_get", {"context": ctx, "kind": "namespaces"})
            if res["decision"] == "allow" and res["outcome"] == "ok":
                chosen = ctx
                break
            last = f"{ctx}: {res['outcome']}: {res['reason'] or text[:200]}"
        if chosen is None:
            print(f"  SKIP live allow: no reachable kind context ({last})")
            status = 2
        else:
            for _ in range(3):  # a loaded local kind API server can drop a single request
                res, text = client.call("k8s_get", {"context": chosen, "kind": "pods", "namespace": "kube-system"})
                if res["outcome"] != "unavailable":
                    break
            check(f"allow read on {chosen}", res["decision"] == "allow" and res["outcome"] == "ok"
                  and res["exit_code"] == 0, res["command"])
            print("\n".join("       " + line for line in text.splitlines()[:6]))
    client.close()
    if failures:
        print(f"FAILED: {', '.join(failures)}")
        return 1
    print("selftest passed" + (" (live check skipped)" if status == 2 else ""))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
