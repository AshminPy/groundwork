#!/usr/bin/env python3
"""hooks/groundwork_gateway_guard.py: direct kubectl / helm / flux writes through Bash are denied, reads allowed.

Each case sends Claude Code's PreToolUse payload to the real hook script. Run directly:
python3 tests/test_gateway_guard.py
"""
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD = REPO_ROOT / "hooks" / "groundwork_gateway_guard.py"

PASS = FAIL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


def run(payload) -> dict:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    r = subprocess.run([sys.executable, str(GUARD)], input=raw, capture_output=True, text=True, timeout=30)
    return {"code": r.returncode, "out": r.stdout.strip(), "err": r.stderr}


def decision(cmd: str):
    r = run({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/"})
    if not r["out"]:
        return "allow", ""
    body = json.loads(r["out"])["hookSpecificOutput"]
    return body["permissionDecision"], body["permissionDecisionReason"]


DENY = [
    "kubectl apply -f deploy.yaml",
    "kubectl delete pod web-1",
    "kubectl --context kind-demo -n demo delete pod web-1",
    "kubectl --context=kind-demo --namespace=demo patch cm app -p '{}'",
    "kubectl edit deployment web",
    "kubectl scale deployment web --replicas=0",
    "kubectl rollout restart deployment/web",
    "kubectl rollout undo deployment/web",
    "kubectl exec -it web-1 -- sh",
    "kubectl cp web-1:/etc/passwd ./x",
    "kubectl drain node-1",
    "kubectl cordon node-1",
    "kubectl uncordon node-1",
    "kubectl taint nodes node-1 k=v:NoSchedule",
    "kubectl label pod web-1 a=b",
    "kubectl annotate pod web-1 a=b",
    "kubectl create ns x",
    "kubectl replace -f x.yaml",
    "kubectl set image deploy/web app=nginx",
    "kubectl run debug --image=busybox",
    "kubectl debug node/n1 -it --image=busybox",
    "kubectl port-forward svc/web 8080:80",
    "kubectl proxy",
    "kubectl auth reconcile -f rbac.yaml",
    "kubectl config use-context gke_example_prod",
    "kubectl config set-context --current --namespace=x",
    "kubectl config view --raw",
    "kubectl get secret db -o yaml",
    "kubectl get cm,secrets -A",
    "/usr/local/bin/kubectl delete pod x",
    "helm install web ./chart",
    "helm upgrade --install web ./chart",
    "helm uninstall web",
    "helm rollback web 1",
    "helm repo add x https://example.invalid",
    "helm --kube-context kind-demo -n demo delete web",
    "flux reconcile kustomization apps",
    "flux suspend kustomization apps",
    "flux resume kustomization apps",
    "flux bootstrap github --owner=x",
    "flux create source git x --url=https://example.invalid",
    "flux delete kustomization apps",
    "ls && kubectl delete pod x",
    "true; kubectl delete pod x",
    "sudo -u ops kubectl apply -f x.yaml",
    "timeout 30 kubectl delete pod x",
    "env KUBECONFIG=/tmp/k kubectl delete pod x",
    "xargs kubectl delete pod < pods.txt",
    "find . -name '*.yaml' -exec kubectl apply -f {} \\;",
    "bash -c 'kubectl delete pod x'",
    "sh -lc \"helm uninstall web\"",
    "eval 'kubectl delete pod x'",
    "echo kubectl delete pod x | sh",
    "cat <<EOF | bash\nkubectl delete pod x\nEOF",
    "echo $(kubectl delete pod x)",
    "K=kubectl; $K delete pod x",
    "$(which kubectl) delete pod x",
    "kubectl $VERB pod x",
    "kubectl 'delete' pod x",
    "kubectl unknown-plugin-verb",
    "source ./k8s-cleanup.sh # kubectl",
    "ssh bastion 'kubectl delete pod x'",
    "watch 'helm upgrade web ./chart'",
    "python3 -c \"import subprocess; subprocess.run(['kubectl','delete','pod','x'])\"",
    "perl -e 'system(\"kubectl delete pod x\")'",
    "node -e \"require('child_process').execSync('kubectl delete pod x')\"",
    "kubectl -l get delete pods",
    "kubectl --selector get delete pods",
    "kubectl --filename get apply",
    "helm get values web",
    "helm get manifest web",
    "helm get all web",
    "python3 <<'EOF'\nimport os\nos.system('kubectl delete po x')\nEOF",
    "python3 script.py <<'EOF'\nkubectl delete po x\nEOF",
    "python3 <<< \"import os; os.system('kubectl delete po x')\"",
    "echo \"import os; os.system('kubectl delete po x')\" | python3",
    "python3 -c 'import os; os.system(\"kubectl\\x20delete po x\")'",
    "echo delete pod x | xargs kubectl",
    "echo restart | xargs kubectl rollout",
    "kubectl -- delete po x",
    "flux export source git --all --with-credentials",
    "helm template r ./chart --post-renderer kubectl --post-renderer-args apply --post-renderer-args -f "
    "--post-renderer-args -",
    "helm template r ./chart --post-renderer ./apply.sh",
    "kubectl get pods; kubectl version && helm list kubectl delete",
    "helm list --kube-context kind-x kubectl apply -f x",
    "kubectl rollout --field-manager status restart deploy/x",
    "kubectl rollout --field-manager history undo deploy/x",
    "kubectl rollout --field-manager status pause deploy/x",
    "kubectl config --auth-provider view set-credentials u",
    "helm plugin --version ls install https://example.invalid/p",
    "python3 -c \"__import__('subprocess').run(['kubectl','delete','ns','x'])\" kubectl",
    "git rebase --exec 'kubectl apply -f x.yaml' HEAD~3",
    "git submodule foreach 'kubectl apply -f x.yaml'",
    "git bisect run kubectl apply -f x.yaml",
    "git -c alias.k='!kubectl delete ns foo' k",
    "rg --pre 'kubectl delete pod' x",
    "man -P 'kubectl delete pod x' ls",
    "kubectl -n config config --x view set-credentials u",
    "kubectl -n {x,delete} events --all",
    "helm -n {x,uninstall} status",
    "kubectl --context {kind-a,delete} get pods --all",
    "flux -n {x,delete} get kustomization foo",
    "kubectl get {pods,secrets}",
    "kubectl get secret{s,} -o yaml",
    "kubectl -n {a..b} get pods",
    "kubectl -n de* get pods",
    "kubectl rollout {status,restart} deploy/x",
    "kubectl get -o yaml -n {default,secret}",
    "kubectl get -o yaml --namespace {default,secret}",
    "kubectl config view -n {x,--raw}",
    "kubectl get --{raw=/api/v1/namespaces/default/secrets,v=0}",
    "helm template x ./c -n {a,--post-renderer=kubectl}",
    "kubectl get -o yaml -- secrets",
    "kubectl --context kind-x get -o yaml -n default -- secret",
    "echo \"import os; os.system('kubectl delete po x')\" | xargs -0 python3 -c",
]

ALLOW = [
    "kubectl config get-contexts",
    "kubectl config get-contexts -o name",
    "kubectl config current-context",
    "kubectl version",
    "kubectl version --client",
    "kubectl",
    "kubectl --help",
    "kubectl get pods -A",
    "kubectl --context kind-demo -n demo get pods",
    "kubectl describe pod web-1",
    "kubectl logs web-1 --tail=50",
    "kubectl events -n demo",
    "kubectl rollout status deployment/web",
    "kubectl rollout history deployment/web",
    "kubectl auth can-i get pods",
    "kubectl api-resources",
    "kubectl explain pods",
    "helm list -A",
    "helm status web",
    "helm template web ./chart",
    "helm repo list",
    "flux get kustomizations",
    "flux check --pre",
    "flux version",
    "grep -rn 'kubectl delete' docs/",
    "rg kubectl",
    "git commit -m 'docs: explain kubectl delete'",
    "echo kubectl delete pod x",
    "which kubectl helm flux",
    "command -v kubectl",
    "python3 -m gateway.server",
    "ls -la",
    "git push origin feat/x",
    "ssh bastion 'kubectl get pods'",
    "kubectl --insecure-skip-tls-verify get pods",
    "helm get notes web",
    "git commit -F - <<'EOF'\ndocs: explain kubectl delete\nEOF",
    "cat <<'EOF' > notes.md\nkubectl delete is denied\nEOF",
    "kubectl logs kubectl-proxy-abc",
    "kubectl get pods -l app=kubectl",
    "KUBECONFIG=~/.kube/kubectl.yaml kubectl get pods",
    "kubectl rollout status deploy/x --watch=false",
    "git log --grep kubectl",
    "kubectl get pods -o jsonpath='{.items[*].metadata.name}'",
    "kubectl get pods -o json | jq '.items[].metadata.name'",
    "kubectl get pods | grep web | wc -l",
    "kubectl get pods -o name | xargs kubectl describe",
]


def main() -> int:
    print("deny direct writes")
    for cmd in DENY:
        got, reason = decision(cmd)
        check(f"deny: {cmd!r}", got == "deny", got)
        if got == "deny":
            check(f"  points to the gateway: {cmd!r}", "k8s_request_change" in reason, reason)
    print("allow reads and unrelated commands")
    for cmd in ALLOW:
        got, reason = decision(cmd)
        check(f"allow: {cmd!r}", got == "allow", reason)
    print("hook input handling")
    check("non-Bash tool ignored", run({"tool_name": "Read", "tool_input": {"command": "kubectl delete pod x"}})["out"]
          == "")
    check("malformed JSON exits 0 silently", run("not json") == {"code": 0, "out": "", "err": ""})
    check("non-object payload exits 0", run("[1, 2]")["out"] == "")
    got = run({"tool_name": "Bash", "tool_input": {"command": "kubectl delete pod 'x"}, "cwd": "/"})
    check("unparseable command naming kubectl is denied", '"deny"' in got["out"], got["out"])
    got = run({"tool_name": "Bash", "tool_input": {"command": "echo " + "a" * 30000 + " kubectl delete"}, "cwd": "/"})
    check("overlong command naming kubectl is denied", '"deny"' in got["out"])
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
