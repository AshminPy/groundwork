#!/usr/bin/env bash
# Removes the disposable kind cluster "groundwork-demo".
set -euo pipefail
NAME=groundwork-demo
PREV="$(kubectl config current-context 2>/dev/null || true)"
if kind get clusters 2>/dev/null | grep -qx "$NAME"; then
  echo "deleting kind cluster $NAME"
  kind delete cluster --name "$NAME"
else
  echo "cluster $NAME not present, nothing to do"
fi
echo "current context: $(kubectl config current-context 2>/dev/null || echo '<none>') (was: ${PREV:-<none>})"
