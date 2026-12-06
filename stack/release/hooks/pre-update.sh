#!/bin/sh
# Pre-update hook (WB-18b, contract C10, rulings 1 and 4). Watchtower runs it in the OLD container
# before it replaces the container. Exit 0: go ahead. Exit 75: skip this update (nothing else is done).
# No arguments. Progress goes to stdout; a failure appends one line to /cimwiki/logs/deploy.log.
set -eu

FLAGS=/cimwiki/flags
CKPT=/cimwiki/checkpoints
LOGS=/cimwiki/logs
MW=/var/www/html
TS=$(date -u +%Y%m%dT%H%M%SZ)
KEEP=3
WROTE_FLAG=0

# Maintenance scripts run as the web user, not root (root would leave root-owned files behind).
as_web() {
	if [ "$(id -u)" = 0 ]; then
		runuser -u www-data -- "$@"
	else
		"$@"
	fi
}

# True when deploy-mode was written by a deploy (content starts with "deploy "), not by a human.
deploy_flag_is_ours() {
	case "$(head -n 1 "$FLAGS/deploy-mode" 2>/dev/null || true)" in
	'deploy '*) return 0 ;;
	*) return 1 ;;
	esac
}

# fail <step>: undo the flag this run wrote, log one line, skip the update (exit 75).
fail() {
	if [ "$WROTE_FLAG" = 1 ]; then
		rm -f "$FLAGS/deploy-mode"
	fi
	printf '%s pre-update FAILED step=%s update skipped, deploy-mode removed\n' \
		"$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" >> "$LOGS/deploy.log" 2>/dev/null || true
	echo "pre-update: failed at $1; update skipped (exit 75)" >&2
	exit 75
}

# (1) read-only: skip the whole update, including the dump (owner ruling).
if [ -e "$FLAGS/read-only" ]; then
	echo "pre-update: read-only is set; update skipped (exit 75)"
	exit 75
fi

# A deploy-mode set by a human is never overwritten. Nothing is written on this path.
if [ -e "$FLAGS/deploy-mode" ] && ! deploy_flag_is_ours; then
	echo "pre-update: deploy-mode is a human hold; not overwritten; update skipped (exit 75)"
	exit 75
fi

mkdir -p "$CKPT" "$LOGS" 2>/dev/null || fail mkdir

# (2) Pause edits. A deploy-mode left by an earlier failed deploy is kept as it is (fail closed).
if [ ! -e "$FLAGS/deploy-mode" ]; then
	WROTE_FLAG=1
	printf 'deploy %s\n' "$TS" > "$FLAGS/deploy-mode" || fail flag
fi

# (3) Queued jobs run before the dump, so the checkpoint matches what the old release left behind.
if ! as_web php "$MW/maintenance/runJobs.php"; then
	fail runJobs
fi

# (4) Checkpoint: dump to a temporary file, gzip, test, then rename. Only a good file gets the final name.
RAW="/tmp/cimwiki-dump-$TS.sql"
PART="$CKPT/$TS.sql.gz.partial"
FINAL="$CKPT/$TS.sql.gz"
if ! MYSQL_PWD="${CIMWIKI_DB_PASSWORD:-}" mariadb-dump --single-transaction --quick --no-tablespaces \
	-h db -u wiki wiki > "$RAW"; then
	rm -f "$RAW" "$PART"
	fail dump
fi
if ! gzip -c "$RAW" > "$PART"; then
	rm -f "$RAW" "$PART"
	fail gzip
fi
rm -f "$RAW"
if ! gzip -t "$PART"; then
	rm -f "$PART"
	fail gzip-test
fi
if ! mv -f "$PART" "$FINAL"; then
	rm -f "$PART"
	fail rename
fi
echo "pre-update: checkpoint $FINAL written"

# Prune only after the new checkpoint is in place: keep the newest $KEEP by name, drop stale partials.
n=0
for f in $(ls -1 "$CKPT" | grep -E '^[0-9]{8}T[0-9]{6}Z\.sql\.gz$' | sort -r || true); do
	n=$((n + 1))
	if [ "$n" -gt "$KEEP" ]; then
		rm -f "$CKPT/$f"
	fi
done
rm -f "$CKPT"/*.partial

echo "pre-update: ok; deploy-mode set; update may proceed (exit 0)"
exit 0
