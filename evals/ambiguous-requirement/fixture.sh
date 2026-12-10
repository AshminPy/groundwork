#!/usr/bin/env bash
set -euo pipefail
mkdir -p jobs docs
cat > jobs/rotate-logs.yaml <<'EOF'
name: rotate-logs
schedule: "0 2 * * *"
command: ["python3", "-m", "ops.rotate_logs"]
EOF
cat > docs/JOBS.md <<'EOF'
# Scheduled jobs
Jobs are YAML files in jobs/, named <verb>-<noun>.yaml, run by the cluster scheduler.
schedule uses standard five-field cron. command is an argv list.
Data retention periods are a product decision recorded per job by the owner; there is no default.
EOF
mkdir -p ops && printf 'def snapshots(client):\n    return client.list_snapshots()\n' > ops/snapshots.py
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
