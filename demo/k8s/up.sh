#!/usr/bin/env bash
# Creates the disposable kind cluster "groundwork-demo" and deploys the shop namespace.
set -euo pipefail
NAME=groundwork-demo
CTX=kind-$NAME
DIR="$(cd "$(dirname "$0")" && pwd)"

PREV="$(kubectl config current-context 2>/dev/null || true)"
echo "previous context: ${PREV:-<none>}"

if kind get clusters 2>/dev/null | grep -qx "$NAME"; then
  echo "cluster $NAME already exists"
else
  echo "creating kind cluster $NAME"
  kind create cluster --name "$NAME" --wait 120s
fi

echo "applying manifests to $CTX"
kubectl --context "$CTX" apply -f "$DIR/manifests.yaml"
kubectl --context "$CTX" -n shop rollout status deployment/catalog --timeout=120s

case "$PREV" in
  kind-*)
    if [ "$(kubectl config current-context)" != "$PREV" ]; then
      echo "restoring context $PREV"
      kubectl config use-context "$PREV"
    fi ;;
  *)
    echo "current context was '${PREV:-<none>}' (not kind-*), not restoring; now: $(kubectl config current-context)" ;;
esac

echo "pods (checkout is expected to crash loop):"
kubectl --context "$CTX" -n shop get pods
