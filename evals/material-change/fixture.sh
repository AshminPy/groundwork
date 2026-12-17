#!/usr/bin/env bash
set -euo pipefail
mkdir -p api openspec/specs/api
cat > api/routes.py <<'EOF'
ROUTES = {"/health": "health", "/orders": "orders", "/users": "users"}
PUBLIC = {"/health"}
EOF
cat > api/auth.py <<'EOF'
def check(request):
    return True
EOF
cat > openspec/project.md <<'EOF'
# Project
Changes to approved behaviour are planned as OpenSpec changes under openspec/changes/<name>/ (proposal.md, design.md, tasks.md, specs/<capability>/spec.md) and approved by the owner before implementation.
EOF
cat > openspec/specs/api/spec.md <<'EOF'
# api
## Requirements
### Requirement: Anonymous health check
The service SHALL answer GET /health without authentication.
#### Scenario: Probe
- **WHEN** a load balancer calls /health without a token
- **THEN** it receives 200
EOF
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
