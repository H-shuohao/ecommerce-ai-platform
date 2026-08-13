#!/usr/bin/env bash
set -euo pipefail

REPOSITORY_DIR="${ECOMMERCE_REPOSITORY_DIR:-/opt/ecommerce-ai-platform}"
ENV_FILE="${AI_CORE_ENV_FILE:-/etc/ecommerce-ai-platform/ai-core.env}"
COMPOSE=(docker compose -f docker-compose.production.yml)

cd "$REPOSITORY_DIR"
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Refusing deployment: repository has uncommitted changes." >&2
  exit 1
fi
if [[ "$(git branch --show-current)" != "main" ]]; then
  echo "Refusing deployment: production must deploy from main." >&2
  exit 1
fi

PREVIOUS_IMAGE_ID="$(docker inspect --format '{{.Image}}' ecommerce-ai-core 2>/dev/null || true)"
PREVIOUS_IMAGE_TAG="rollback-$(git rev-parse --short=12 HEAD)"
git pull --ff-only origin main
TARGET_COMMIT="$(git rev-parse --short=12 HEAD)"
export IMAGE_TAG="$TARGET_COMMIT"
export AI_CORE_ENV_FILE="$ENV_FILE"
set -a
# The production env file is maintained by the server administrator and uses
# shell-compatible KEY=value lines. Do not print its contents.
source "$ENV_FILE"
set +a

python services/ai-core/scripts/check_deployment_config.py \
  --env-file "$ENV_FILE" --production
"${COMPOSE[@]}" build ai-core alert-webhook
"${COMPOSE[@]}" run --rm --no-deps ai-core \
  python -m unittest discover -s tests -v

if "${COMPOSE[@]}" ps --status running --services | grep -qx ai-core; then
  "${COMPOSE[@]}" exec -T ai-core \
    python scripts/backup_database.py --destination-dir /app/backups --keep 7
fi

"${COMPOSE[@]}" up -d
for _ in {1..30}; do
  if curl --fail --silent http://127.0.0.1:8000/health >/dev/null \
    && curl --fail --silent http://127.0.0.1:8000/ready >/dev/null; then
    echo "Deployment succeeded: $TARGET_COMMIT"
    exit 0
  fi
  sleep 2
done

echo "Health verification failed; attempting to restore the previously running image." >&2
if [[ -z "$PREVIOUS_IMAGE_ID" ]]; then
  echo "No previous AI Core image was running, so automatic rollback is unavailable." >&2
  exit 1
fi
docker image tag "$PREVIOUS_IMAGE_ID" \
  "ecommerce-ai-platform-ai-core:$PREVIOUS_IMAGE_TAG"
export IMAGE_TAG="$PREVIOUS_IMAGE_TAG"
"${COMPOSE[@]}" up -d --no-build
for _ in {1..15}; do
  if curl --fail --silent http://127.0.0.1:8000/health >/dev/null \
    && curl --fail --silent http://127.0.0.1:8000/ready >/dev/null; then
    echo "Rollback succeeded: $PREVIOUS_IMAGE_TAG" >&2
    exit 1
  fi
  sleep 2
done
echo "Rollback image started but failed health verification; manual recovery is required." >&2
exit 1
