#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts docs
cat > docs/CONVENTIONS.md <<'EOF'
# Conventions
- Operational scripts live in scripts/ and are named <verb>-<noun>.sh in kebab case.
- Every script starts with `set -euo pipefail` and reads configuration from environment variables only.
- The backup bucket is $BACKUP_BUCKET; never hard-code it.
EOF
cat > scripts/restore-db.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
gsutil cp "gs://${BACKUP_BUCKET}/${1:?backup name}" - | psql "${DATABASE_URL:?}"
EOF
chmod +x scripts/restore-db.sh
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
