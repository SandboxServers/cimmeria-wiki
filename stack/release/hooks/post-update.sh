#!/bin/sh
# Post-update hook (WB-18b, contract C10, rulings 4 and Further rulings). Runs in the NEW container:
# Watchtower runs it after the swap, and entrypoint.sh runs it at every container start. The body runs
# under flock, so the second run waits and then finds nothing new to write.
# Exit 0: release in place, or read-only is set (nothing written). Non-zero: deploy-mode stays set
# (edits paused, reads served), and one line is appended to /cimwiki/logs/deploy.log. No rollback here.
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

deploy_flag_is_ours() {
	case "$(head -n 1 "$FLAGS/deploy-mode" 2>/dev/null || true)" in
	'deploy '*) return 0 ;;
	*) return 1 ;;
	esac
}

# fail <step>: deploy-mode is left as it is; one log line; non-zero exit so Watchtower notifies.
fail() {
	printf '%s post-update FAILED step=%s deploy-mode left set\n' \
		"$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" >> "$LOGS/deploy.log" 2>/dev/null || true
	echo "post-update: FAILED at $1; deploy-mode left set (exit 1)" >&2
	exit 1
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
		break
	fi
	sleep 1
done

# (2) Schema update. Idempotent, so it always runs.
if ! as_web php "$MW/maintenance/update.php" --quick; then
	fail update.php
fi

# (3) Release install. InstallRelease checks both baked files against the env hashes before any write.
if ! as_web php "$MW/maintenance/run.php" CimWikiGuard:InstallRelease; then
	fail install-release
fi

# (4) Health: main page, one API call, and one image from the files service when the colo sets it.
http_ok 'http://localhost/index.php?title=Main_Page' || fail health-main-page
http_ok 'http://localhost/api.php?action=query&meta=siteinfo&format=json' || fail health-api
if [ -n "${CIMWIKI_HEALTH_IMAGE:-}" ]; then
	http_ok "${CIMWIKI_FILES_INTERNAL_URL:-http://files}/images/${CIMWIKI_HEALTH_IMAGE}" || fail health-image
else
	echo "post-update: CIMWIKI_HEALTH_IMAGE unset; image health check skipped"
fi

# (5) Clear the pause only when this deploy set it. A human hold is left in place and the run fails.
if [ -e "$FLAGS/deploy-mode" ]; then
	if deploy_flag_is_ours; then
		rm -f "$FLAGS/deploy-mode"
		echo "post-update: deploy-mode cleared"
	else
		fail deploy-mode-human-hold
	fi
fi

echo "post-update: release in place (exit 0)"
exit 0
