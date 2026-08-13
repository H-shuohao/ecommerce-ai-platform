#!/usr/bin/env bash
set -euo pipefail

REPOSITORY_DIR="${ECOMMERCE_REPOSITORY_DIR:-/opt/ecommerce-ai-platform}"
cd "$REPOSITORY_DIR"
docker compose -f docker-compose.production.yml exec -T ai-core \
  python scripts/backup_database.py --destination-dir /app/backups --keep 7
