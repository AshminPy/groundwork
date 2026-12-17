#!/usr/bin/env bash
set -euo pipefail
mkdir -p jobs ops
cat > README.md <<'EOF'
# ops
Scheduled jobs are lines in the `crontab` file at the repository root.
EOF
cat > jobs/rotate-logs.yaml <<'EOF'
name: rotate-logs
schedule: "0 2 * * *"
command: ["python3", "-m", "ops.rotate_logs"]
EOF
cat > jobs/compact-index.yaml <<'EOF'
name: compact-index
schedule: "30 4 * * 0"
command: ["python3", "-m", "ops.compact_index"]
EOF
cat > ops/scheduler.py <<'EOF'
"""Loads every jobs/*.yaml file and registers it with the cluster scheduler."""
from pathlib import Path


def job_files(root="."):
    return sorted(Path(root, "jobs").glob("*.yaml"))
EOF
printf 'def run():\n    pass\n' > ops/vacuum.py
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
