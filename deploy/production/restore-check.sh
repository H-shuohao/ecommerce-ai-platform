#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 /var/backups/ecommerce-ai-platform/ai_core-TIMESTAMP.db" >&2
  exit 2
fi

BACKUP_PATH="$1"
docker compose -f docker-compose.production.yml exec -T ai-core \
  python scripts/backup_database.py --verify-only "/app/backups/$(basename "$BACKUP_PATH")"
echo "Backup is readable and passes SQLite quick_check."
