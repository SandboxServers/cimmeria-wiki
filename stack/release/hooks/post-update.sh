#!/bin/sh
# Post-update hook (WB-18b, contract C10, rulings 4 and Further rulings). Runs in the NEW container:
# Watchtower runs it after the swap, and entrypoint.sh runs it at every container start. The body runs
# under flock, so the second run waits and then finds nothing new to write.
# Exit 0: release in place, or read-only is set (nothing written). Non-zero: deploy-mode stays set
# (edits paused, reads served), and one line is appended to /cimwiki/logs/deploy.log with the failed
# step and the first 400 characters of that step's own output. No rollback here.
# deploy-mode is cleared only when it carries this run's id (see pre-update.sh and deploy-run).
set -eu

# Serialise the body with flock. The variable stops the re-exec from looping.
if [ "${CIMWIKI_POST_UPDATE_LOCKED:-0}" != 1 ]; then
	CIMWIKI_POST_UPDATE_LOCKED=1
	export CIMWIKI_POST_UPDATE_LOCKED
	exec flock /tmp/cimwiki-post-update.lock sh "$0" "$@"
fi

FLAGS=/cimwiki/flags
LOGS=/cimwiki/logs
MW=/var/www/html

as_web() {
	if [ "$(id -u)" = 0 ]; then
		runuser -u www-data -- "$@"
	else
		"$@"
	fi
}

# This run's id, written by pre-update.sh in the flags volume (deploy-run). Empty when it is missing.
RUN_ID=$(head -n 1 "$FLAGS/deploy-run" 2>/dev/null || true)
case "$RUN_ID" in
'' | *[!0-9a-f]*) RUN_ID='' ;;
esac

# True only when deploy-mode carries this run's marker: "deploy <TS> run=<id>". A hold from an earlier
# failed deploy has another id, so a later success does not clear it.
deploy_flag_is_this_run() {
	[ -n "$RUN_ID" ] || return 1
	case "$(head -n 1 "$FLAGS/deploy-mode" 2>/dev/null || true)" in
	"deploy "*" run=$RUN_ID") return 0 ;;
	*) return 1 ;;
	esac
}

# The run id whose FAILED line was written last. The entrypoint start and the Watchtower label both run
# this hook for the same run id, so the second invocation finds the id here and writes no second line.
# It still fails (exit 1). An empty run id is never recorded, so its lines are written as before.
LOGGED_FAIL="$FLAGS/post-update-logged-run"

failure_logged_for_this_run() {
	[ -n "$RUN_ID" ] || return 1
	[ "$(head -n 1 "$LOGGED_FAIL" 2>/dev/null || true)" = "$RUN_ID" ]
}

# fail <step> [output-file]: deploy-mode is left as it is; one log line with the step and, when a file
# is given, the first 400 characters of its text with control characters removed (newlines and tabs
# become spaces). The file is removed. Non-zero exit so Watchtower notifies. At most one line per run id.
fail() {
	reason=''
	if [ -n "${2:-}" ] && [ -f "$2" ]; then
		reason=$(tr '\n\t' '  ' < "$2" | tr -d '\000-\010\013-\037\177' | head -c 400 2>/dev/null) || reason=''
		rm -f "$2"
	fi
	line="$(date -u +%Y-%m-%dT%H:%M:%SZ) post-update FAILED step=$1 deploy-mode left set"
	if [ -n "$reason" ]; then
		line="$line reason=$reason"
	fi
	if failure_logged_for_this_run; then
		echo "post-update: FAILED at $1; this run's line is already in deploy.log" >&2
	else
		printf '%s\n' "$line" >> "$LOGS/deploy.log" 2>/dev/null || true
		# If this state-file write fails, the marker is not set and a later run of this id logs its line
		# again. That only turns the dedupe off for that run; the failure itself (exit 1) is unchanged.
		if [ -n "$RUN_ID" ]; then
			printf '%s\n' "$RUN_ID" > "$LOGGED_FAIL" 2>/dev/null || true
		fi
		echo "post-update: FAILED at $1; deploy-mode left set (exit 1)" >&2
	fi
	exit 1
}

# step <name> <command...>: the command's stdout and stderr go to a temp file, not a pipe, so its exit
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

# http_ok <url>: true only for an HTTP 200.
http_ok() {
	code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 30 "$1" 2>/dev/null) || code=000
	[ "$code" = 200 ]
}

mkdir -p "$LOGS" 2>/dev/null || true

# (1) read-only: nothing is written and the flag stays (owner ruling: exit 75 skips the whole update).
if [ -e "$FLAGS/read-only" ]; then
	echo "post-update: read-only is set; nothing written; deploy-mode left as it is (exit 0)"
	exit 0
fi

# Wait up to 120 s for the web server. If it still does not answer, the steps below fail on their own.
i=0
until curl -fsS -o /dev/null --max-time 5 http://localhost/api.php 2>/dev/null; do
	i=$((i + 1))
	if [ "$i" -ge 120 ]; then
		echo "post-update: web did not answer within 120 s; continuing" >&2
		printf '%s post-update WARN step=web-wait web did not answer within 120 s; continuing\n' \
			"$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$LOGS/deploy.log" 2>/dev/null || true
		break
	fi
	sleep 1
done

# (2) Schema update. Idempotent, so it always runs.
step update.php as_web php "$MW/maintenance/update.php" --quick

# (3) Release install. InstallRelease checks both baked files against the env hashes before any write.
step install-release as_web php "$MW/maintenance/run.php" CimWikiGuard:InstallRelease

# (4) Health: main page, one API call, and one image from the files service when the colo sets it.
http_ok 'http://localhost/index.php?title=Main_Page' || fail health-main-page
http_ok 'http://localhost/api.php?action=query&meta=siteinfo&format=json' || fail health-api
if [ -n "${CIMWIKI_HEALTH_IMAGE:-}" ]; then
	http_ok "${CIMWIKI_FILES_INTERNAL_URL:-http://files}/images/${CIMWIKI_HEALTH_IMAGE}" || fail health-image
else
	echo "post-update: CIMWIKI_HEALTH_IMAGE unset; image health check skipped"
fi

# (5) Clear the pause only when this run set it. Any other hold (a human's, or one left by an earlier failed
# deploy) is left in place and this run fails.
if [ -e "$FLAGS/deploy-mode" ]; then
	if deploy_flag_is_this_run; then
		rm -f "$FLAGS/deploy-mode"
		echo "post-update: deploy-mode cleared"
	else
		fail deploy-mode-not-this-run
	fi
fi

echo "post-update: release in place (exit 0)"
exit 0
