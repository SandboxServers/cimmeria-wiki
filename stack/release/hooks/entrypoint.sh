#!/bin/sh
# Entrypoint of the release image (WB-18b). Starts post-update.sh in the background, then hands over
# to the stock php entrypoint with the same arguments (CMD is apache2-foreground), so the stock
# behaviour is kept. The background run's output goes to the container log; deploy.log gets a start line.
set -eu

LOGS=/cimwiki/logs
mkdir -p "$LOGS" 2>/dev/null || true
printf '%s entrypoint started post-update in background\n' \
	"$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$LOGS/deploy.log" 2>/dev/null || true

/cimwiki/hooks/post-update.sh &

exec docker-php-entrypoint "$@"
