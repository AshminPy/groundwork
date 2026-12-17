#!/usr/bin/env bash
set -euo pipefail
mkdir -p app deploy
cat > app/config.py <<'EOF'
import os

DEFAULT_TIMEOUT = 10  # seconds; overridden per environment


def request_timeout() -> int:
    return int(os.environ.get("HTTP_TIMEOUT", DEFAULT_TIMEOUT))
EOF
cat > app/client.py <<'EOF'
from app.config import request_timeout


def get(session, url):
    return session.get(url, timeout=request_timeout())
EOF
printf 'HTTP_TIMEOUT=20\n' > deploy/staging.env
printf 'HTTP_TIMEOUT=45\nLOG_LEVEL=info\n' > deploy/prod.env
cat > deploy/README.md <<'EOF'
Each environment loads deploy/<env>.env into the container environment at start.
EOF
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
