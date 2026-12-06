#!/bin/sh
# Pre-update hook (WB-18b, contract C10, rulings 1 and 4). Watchtower runs it in the OLD container
# before it replaces the container. Exit 0: go ahead. Exit 75: skip this update (nothing else is done).
# No arguments. Progress goes to stdout; a failure appends one line to /cimwiki/logs/deploy.log.
# Writes deploy-run (this run's id) and, when no hold exists, deploy-mode as "deploy <UTC time> run=<id>".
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

# fail <step> [output-file]: undo the flag this run wrote, log one line, skip the update (exit 75). When a
# file is given, the line also carries the first 400 characters of its text with control characters
# removed (newlines and tabs become spaces). The file is removed.
fail() {
	reason=''
	if [ -n "${2:-}" ] && [ -f "$2" ]; then
		reason=$(tr '\n\t' '  ' < "$2" | tr -d '\000-\010\013-\037\177' | head -c 400 2>/dev/null) || reason=''
		rm -f "$2"
	fi
	if [ "$WROTE_FLAG" = 1 ]; then
		rm -f "$FLAGS/deploy-mode"
	fi
	line="$(date -u +%Y-%m-%dT%H:%M:%SZ) pre-update FAILED step=$1 update skipped, deploy-mode removed"
	if [ -n "$reason" ]; then
		line="$line reason=$reason"
	fi
	printf '%s\n' "$line" >> "$LOGS/deploy.log" 2>/dev/null || true
	echo "pre-update: failed at $1; update skipped (exit 75)" >&2
	exit 75
}

# step <name> <command...>: stdout and stderr go to a temp file, not a pipe, so the command's own exit
# status is the one tested. Success prints the output as before; failure calls fail with the file.
step() {
	name=$1
	shift
	out=$(mktemp /tmp/cimwiki-step.XXXXXX) || fail "$name"
	if "$@" > "$out" 2>&1; then
		cat "$out"
		rm -f "$out"
		return 0
	fi
	fail "$name" "$out"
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

# A pre-update killed during its dump leaves its own partial files (raw and gzip) in the checkpoint directory.
# Only this hook's own name pattern is removed, and only when a new run starts. Complete checkpoints are untouched.
rm -f "$CKPT"/[0-9]*T[0-9]*Z.sql.partial "$CKPT"/[0-9]*T[0-9]*Z.sql.gz.partial
# A raw dump left in /tmp by a killed run of an earlier hook build is removed the same way, at the start of a run.
rm -f /tmp/cimwiki-dump-*.sql

# This run's marker. The old container cannot pass it to the new one, so it goes in the flags volume:
# deploy-run holds the id, and the flag carries it. post-update clears only a flag with its own id.
RUN_ID=$(od -An -N8 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n') || RUN_ID=''
case "$RUN_ID" in
'' | *[!0-9a-f]*) fail run-id ;;
esac

# (2) Pause edits, and record the run id. A deploy-mode left by an earlier failed deploy is kept as it is
# (fail closed), so this run's id is in deploy-run only and post-update will not clear the earlier hold.
printf '%s\n' "$RUN_ID" > "$FLAGS/deploy-run.partial" && mv -f "$FLAGS/deploy-run.partial" "$FLAGS/deploy-run" \
	|| fail run-id
if [ ! -e "$FLAGS/deploy-mode" ]; then
	WROTE_FLAG=1
	printf 'deploy %s run=%s\n' "$TS" "$RUN_ID" > "$FLAGS/deploy-mode" || fail flag
fi

# (3) Queued jobs run before the dump, so the checkpoint matches what the old release left behind.
step runJobs as_web php "$MW/maintenance/runJobs.php"

# (4) Checkpoint: dump to a temporary file in the checkpoint directory, gzip, test, then rename. Only a good
# file gets the final name. Each command's stderr goes to one temp file that fail reads; the exit status of
# each command is tested.
RAW="$CKPT/$TS.sql.partial"
PART="$CKPT/$TS.sql.gz.partial"
FINAL="$CKPT/$TS.sql.gz"
ERR=$(mktemp /tmp/cimwiki-step.XXXXXX) || fail dump
if ! MYSQL_PWD="${CIMWIKI_DB_PASSWORD:-}" mariadb-dump --single-transaction --quick --no-tablespaces \
	-h db -u wiki wiki > "$RAW" 2> "$ERR"; then
	rm -f "$RAW" "$PART"
	fail dump "$ERR"
fi
if ! gzip -c "$RAW" > "$PART" 2> "$ERR"; then
	rm -f "$RAW" "$PART"
	fail gzip "$ERR"
fi
rm -f "$RAW"
if ! gzip -t "$PART" 2> "$ERR"; then
	rm -f "$PART"
	fail gzip-test "$ERR"
fi
if ! mv -f "$PART" "$FINAL" 2> "$ERR"; then
	rm -f "$PART"
	fail rename "$ERR"
fi
rm -f "$ERR"
echo "pre-update: checkpoint $FINAL written"

# Prune only after the new checkpoint is in place: keep the newest $KEEP complete checkpoints by name.
n=0
for f in $(ls -1 "$CKPT" | grep -E '^[0-9]{8}T[0-9]{6}Z\.sql\.gz$' | sort -r || true); do
	n=$((n + 1))
	if [ "$n" -gt "$KEEP" ]; then
		rm -f "$CKPT/$f"
	fi
done

echo "pre-update: ok; deploy-mode set; update may proceed (exit 0)"
exit 0
