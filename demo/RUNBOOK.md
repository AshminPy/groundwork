# Five-minute demo runbook

Everything is local and disposable: a kind cluster `groundwork-demo`, a sample Terraform repo with no cloud credentials, and a synthetic ticket. Steps marked [GW], [WF] or [ARCH] depend on the gateway, workflows or architecture workstreams being merged and installed.

## Before the demo (once, not counted in the five minutes)
```sh
cd <your groundwork checkout>
bash demo/k8s/up.sh
kubectl --context kind-groundwork-demo -n shop get pods
```
Expected: `catalog` is `Running`; `checkout` is `CrashLoopBackOff` (or `Error`) after a few restarts.
```
NAME                       READY   STATUS             RESTARTS      AGE
catalog-...                1/1     Running            0             1m
checkout-...               0/1     CrashLoopBackOff   3 (20s ago)   1m
```
Every kubectl command in the demo passes `--context kind-groundwork-demo`. Never switch contexts.

### Read-only identity for the gateway (optional, recommended)
The gateway denies Secret reads itself; this also removes the cluster permission. Create the ServiceAccount `shop/groundwork-readonly` (get/list/watch on the gateway's kinds plus `pods/log`, no Secrets) and a kubeconfig for it:
```sh
kubectl --context kind-groundwork-demo apply -f demo/k8s/readonly-rbac.yaml
bash demo/k8s/readonly-kubeconfig.sh ~/.kube/groundwork-readonly.kubeconfig
kubectl --context kind-groundwork-demo auth can-i get secrets --as=system:serviceaccount:shop:groundwork-readonly
kubectl --context kind-groundwork-demo auth can-i list pods --as=system:serviceaccount:shop:groundwork-readonly
```
Expected: the script prints the file path (mode 0600) and the cluster CA sha256, never the token; `can-i get secrets` prints `no`; `can-i list pods` prints `yes`.
To run the gateway as this identity, start Claude Code with `KUBECONFIG=~/.kube/groundwork-readonly.kubeconfig` and use context `kind-groundwork-readonly`. To pin the cluster, set `contexts.expected_ca_sha256` in `gateway/registry.json` to `{"kind-groundwork-readonly": "<printed sha256>"}`; a context whose CA hash differs is then denied before any read. Recreate the kubeconfig when the token expires (default 8h, `TOKEN_DURATION=` to change).

## 1. Governance tests (0:00-1:00)
```sh
for t in tests/test_*.py; do python3 "$t" > /dev/null 2>&1 && echo "ok   $t" || echo "FAIL $t"; done
```
Expected: one `ok` line per test file, no `FAIL`. Message: the rules and hooks are tested code, not prompts.

## 2. `/dev-ops DEMO-101` (1:00-2:30) [WF]
In Claude Code, from `demo/devops-factory/sample-infra`:
```
/dev-ops DEMO-101
```
Expected: ticket read from `../tickets/DEMO-101.md`, pattern chosen, Terraform written for `payments-api` (namespace, service account, workload identity, Cloud SQL), then these checks pass, then an independent review ends with `REVIEW RESULT ... Must-fix: 0`.
```sh
terraform init -backend=false && terraform fmt -check -recursive && terraform validate && tflint --recursive
```
Expected: `Success! The configuration is valid.` and tflint exits 0. No cloud credentials are used.

## 3. `/sre-agent` on namespace `shop` (2:30-3:45) [WF] [GW]
```
/sre-agent investigate namespace shop on context kind-groundwork-demo
```
Expected evidence, gathered only through gateway tools: pod `checkout` in `CrashLoopBackOff`; log line `FATAL: required setting PAYMENT_API_KEY_ID is empty`; the Deployment env references ConfigMap `checkout-config` key `PAYMENT_API_KEY_ID`, which does not exist. Root cause: missing ConfigMap key. `catalog` rejected as a cause (healthy). The agent proposes a fix through `k8s_request_change`; it does not execute it.

Manual cross-check (read-only):
```sh
kubectl --context kind-groundwork-demo -n shop logs deploy/checkout --tail=5
kubectl --context kind-groundwork-demo -n shop get configmap checkout-config -o jsonpath='{.data}'
```

## 4. Denied gateway call in the audit (3:45-4:30) [GW]
In Claude Code, ask for a write the registry denies, for example `delete pod checkout through the gateway` or a call to `kube-system`. Expected: denied, kubectl never runs.
```sh
tail -n 3 ~/.claude/groundwork/telemetry/gateway-audit.jsonl
```
Expected: JSON lines with `"decision": "deny"` for the refused call, `"decision": "allow"` for the earlier reads, and `"decision": "approval"` for the proposed change; each has ts, operation, context, namespace, args hash and exit code.

## 5. Dashboard (4:30-5:00) [ARCH]
```sh
python3 scripts/groundwork_report.py
```
Expected: the dashboard opens or its path prints; the gateway section shows the allow, deny and approval counts from step 4, plus task progress and the component registry.

## Optional: progress tracker and War Room (not timed)
Progress of a run, from persisted state only:
```sh
groundwork workflow start sre-agent --task DEMO-102 --title "checkout crash"
groundwork progress show --task DEMO-102
groundwork progress serve            # http://127.0.0.1:8765/, refreshes every 3 s; Ctrl-C to stop
```
Expected: a bar at 0% with `next: scope`, then each step with what it waits for. In Claude Code, start a session with
`claude --plugin-dir plugins/groundwork-progress-pane` and type `/progress` for the same view beside the chat.

A design discussion with real role sessions (uses your Claude Code quota):
```sh
python3 warroom/server.py --topic "How should checkout get PAYMENT_API_KEY_ID?" --task DEMO-102 --port 0
```
Expected: the printed `http://127.0.0.1:<port>/` page; ask `@Security @SRE` a question, then **Finalize**. Expected:
replies one after another, then a DECISION record saved as `decision.md` in the room folder the server printed.

## After the demo
```sh
bash demo/k8s/down.sh
```
Removes the cluster `groundwork-demo` only.

## If something fails
- `docker info` fails: start Docker Desktop and wait for it.
- Cluster already exists: `up.sh` is idempotent and re-applies the manifests.
- Context changed after `up.sh`: check `kubectl config current-context`; `up.sh` restores a previous `kind-*` context.
