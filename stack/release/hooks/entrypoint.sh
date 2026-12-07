#!/bin/sh
# Entrypoint of the release image (WB-18b). Starts post-update.sh in the background, then hands over
# to the stock php entrypoint with the same arguments (CMD is apache2-foreground), so the stock
# behaviour is kept. The background run's output goes to the container log; deploy.log gets a start line.
set -eu

LOGS=/cimwiki/logs
FLAGS=/cimwiki/flags
mkdir -p "$LOGS" 2>/dev/null || true
printf '%s entrypoint started post-update in background\n' \
	"$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$LOGS/deploy.log" 2>/dev/null || true

# A start while a hold is set is logged once more, so a restart during a hold can be told from a normal start.
# Only hex run ids are written ('-' otherwise). The human flag's text is never copied. Best effort.
hex_or_dash() {
	case "$1" in
	''|*[!0-9a-f]*) printf '%s' '-' ;;
	*) printf '%s' "$1" ;;
	esac
}
if [ -e "$FLAGS/deploy-mode" ]; then
	MODE=$(head -n 1 "$FLAGS/deploy-mode" 2>/dev/null || true)
	NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
	case "$MODE" in
	'deploy '*)
		FID=-
		case "$MODE" in *' run='*) FID=$(hex_or_dash "${MODE##*' run='}") ;; esac
		DRUN=$(head -n 1 "$FLAGS/deploy-run" 2>/dev/null || true)
		DID=$(hex_or_dash "$DRUN")
		printf '%s entrypoint restart during hold flag=deploy run=%s deploy-run=%s\n' \
			"$NOW" "$FID" "$DID" >> "$LOGS/deploy.log" 2>/dev/null || true
		;;
	*)
		printf '%s entrypoint restart during hold flag=human\n' "$NOW" >> "$LOGS/deploy.log" 2>/dev/null || true
		;;
	esac
fi

# A FAILED marker from an earlier start names a run whose line is already logged. This start may be the same run
# (a restart during a hold keeps its id), so the marker is cleared here, before the hook starts. The two runs
# this start makes (this background one and the Watchtower label one) then still dedupe against each other.
rm -f "$FLAGS/post-update-logged-run" 2>/dev/null || true

/cimwiki/hooks/post-update.sh &

exec docker-php-entrypoint "$@"
