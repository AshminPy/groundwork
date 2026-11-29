#!/usr/bin/env bash
# Creates the disposable kind cluster "groundwork-demo" and deploys the shop namespace.
set -euo pipefail
NAME=groundwork-demo
CTX=kind-$NAME
DIR="$(cd "$(dirname "$0")" && pwd)"

PREV="$(kubectl config current-context 2>/dev/null || true)"
echo "previous context: ${PREV:-<none>}"

restore_context() {
  case "$PREV" in
    kind-*)
      if [ "$(kubectl config current-context 2>/dev/null)" != "$PREV" ]; then
        echo "restoring context $PREV"
        kubectl config use-context "$PREV"
      fi ;;
    *)
      echo "previous context '${PREV:-<none>}' is not kind-*, not restoring; current: $(kubectl config current-context 2>/dev/null)" ;;
  esac
}
trap restore_context EXIT

if kind get clusters 2>/dev/null | grep -qx "$NAME"; then
  echo "cluster $NAME already exists"
else
  echo "creating kind cluster $NAME"
  kind create cluster --name "$NAME" --wait 120s
fi

echo "applying manifests to $CTX"
kubectl --context "$CTX" apply -f "$DIR/manifests.yaml"
echo "waiting for catalog (up to 5 min)"
kubectl --context "$CTX" -n shop rollout status deployment/catalog --timeout=300s || echo "catalog not ready yet, continuing"

echo "pods (checkout is expected to crash loop):"
kubectl --context "$CTX" -n shop get pods
