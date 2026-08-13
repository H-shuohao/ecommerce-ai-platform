#!/usr/bin/env bash
set -euo pipefail

REPOSITORY_DIR="${1:-/opt/ecommerce-ai-platform}"
CRON_FILE=/etc/cron.d/ecommerce-ai-platform-backup
printf '30 3 * * * root ECOMMERCE_REPOSITORY_DIR=%s %s/deploy/production/backup.sh >> /var/log/ecommerce-ai-platform-backup.log 2>&1\n' \
  "$REPOSITORY_DIR" "$REPOSITORY_DIR" | sudo tee "$CRON_FILE" >/dev/null
sudo chmod 644 "$CRON_FILE"
echo "Installed daily 03:30 SQLite backup schedule: $CRON_FILE"
