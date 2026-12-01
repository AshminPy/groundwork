#!/usr/bin/env bash
# Writes a kubeconfig (mode 0600) to $1 for ServiceAccount shop/groundwork-readonly with context
# kind-groundwork-readonly. The token comes from `kubectl create token` and is written only to the file.
# Env: SRC_CONTEXT (default kind-groundwork-demo, must be kind-*), TOKEN_DURATION (default 8h).
set -euo pipefail
OUT="${1:?usage: readonly-kubeconfig.sh <output-path>}"
SRC_CTX="${SRC_CONTEXT:-kind-groundwork-demo}"
NS=shop
SA=groundwork-readonly
CTX=kind-groundwork-readonly
DURATION="${TOKEN_DURATION:-8h}"

case "$SRC_CTX" in
  kind-*) ;;
  *) echo "source context must be kind-*: $SRC_CTX" >&2; exit 1 ;;
esac

SERVER="$(kubectl config view --minify --context "$SRC_CTX" -o jsonpath='{.clusters[0].cluster.server}')"
CA="$(kubectl config view --raw --minify --context "$SRC_CTX" \
  -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
if [ -z "$SERVER" ] || [ -z "$CA" ]; then
  echo "context $SRC_CTX has no server or embedded cluster CA" >&2
  exit 1
fi

TOKEN="$(kubectl --context "$SRC_CTX" -n "$NS" create token "$SA" --duration="$DURATION")"
if [ -z "$TOKEN" ]; then
  echo "kubectl create token returned no token for $NS/$SA" >&2
  exit 1
fi

umask 077
TMP_OUT="$(mktemp "${OUT}.XXXXXX")"
trap 'rm -f "$TMP_OUT"' EXIT
cat > "$TMP_OUT" <<EOF
apiVersion: v1
kind: Config
clusters:
- name: $CTX
  cluster:
    server: $SERVER
    certificate-authority-data: $CA
users:
- name: $SA
  user:
    token: $TOKEN
contexts:
- name: $CTX
  context:
    cluster: $CTX
    user: $SA
    namespace: $NS
current-context: $CTX
EOF
unset TOKEN
chmod 600 "$TMP_OUT"
mv "$TMP_OUT" "$OUT"
trap - EXIT

if command -v sha256sum >/dev/null 2>&1; then
  CA_SHA="$(printf '%s' "$CA" | base64 --decode | sha256sum | cut -d' ' -f1)"
else
  CA_SHA="$(printf '%s' "$CA" | base64 --decode | shasum -a 256 | cut -d' ' -f1)"
fi
echo "wrote $OUT (context $CTX, namespace $NS, token lifetime $DURATION, mode 0600)"
echo "cluster CA sha256: $CA_SHA"
