"""Static tests for the in-image deploy hooks, the entrypoint and Dockerfile.release (WB-18b, contract C10).

Nothing runs here: the scripts are read as text and the order of their steps is checked by position.
The live behaviour (exit 75, dump, install, health) is proven by tests/contract/test_deploy_hooks.py.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "stack" / "release" / "hooks"
PRE = HOOKS / "pre-update.sh"
POST = HOOKS / "post-update.sh"
ENTRY = HOOKS / "entrypoint.sh"
INSTALL = ROOT / "stack" / "extensions" / "CimWikiGuard" / "maintenance" / "InstallRelease.php"
DOCKERFILE = ROOT / "stack" / "release" / "Dockerfile.release"
NUMERIC_FORMS = ROOT / "tests" / "fixtures" / "release" / "numeric-forms.json"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _pos(text: str, needle: str) -> int:
    """Index of the first needle; fails the test when it is missing."""
    index = text.find(needle)
    if index < 0:
        raise AssertionError(f"missing in script: {needle!r}")
    return index


class HookFilesTest(unittest.TestCase):
    def test_hook_scripts_are_lf_posix_sh(self) -> None:
        for path in (PRE, POST, ENTRY):
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw, f"{path.name} must be LF")
            self.assertTrue(_read(path).startswith("#!/bin/sh\n"), path.name)
            self.assertIn("set -eu", _read(path), path.name)

    def test_entrypoint_starts_post_update_then_execs_stock_entrypoint(self) -> None:
        text = _read(ENTRY)
        self.assertIn("/cimwiki/hooks/post-update.sh &", text)
        self.assertRegex(text, r'exec docker-php-entrypoint "\$@"')
        self.assertLess(_pos(text, "post-update.sh &"), _pos(text, "exec docker-php-entrypoint"))

    def test_entrypoint_clears_stale_failure_marker_before_post_update(self) -> None:
        # Each container start clears the FAILED marker of an earlier start, before the hook is launched.
        text = _read(ENTRY)
        clear = 'rm -f "$FLAGS/post-update-logged-run"'
        self.assertIn(clear, text)
        self.assertLess(_pos(text, "FLAGS=/cimwiki/flags"), _pos(text, clear))
        self.assertLess(_pos(text, clear), _pos(text, "post-update.sh &"))

    def test_entrypoint_logs_restart_during_hold_before_post_update(self) -> None:
        # WB-19a step 2: a start while deploy-mode exists writes one line, before post-update starts.
        text = _read(ENTRY)
        self.assertIn('if [ -e "$FLAGS/deploy-mode" ]; then', text)
        self.assertLess(_pos(text, 'if [ -e "$FLAGS/deploy-mode" ]; then'), _pos(text, "restart during hold"))
        self.assertLess(_pos(text, "restart during hold"), _pos(text, "post-update.sh &"))
        self.assertIn("entrypoint restart during hold flag=human", text)
        # Best effort: the deploy-mode line ends with the same "|| true" guard as the start line.
        self.assertRegex(text, r'restart during hold flag=deploy run=%s deploy-run=%s\\n\' \\\n\t\t\t"\$NOW" "\$FID" "\$DID" >> "\$LOGS/deploy\.log" 2>/dev/null \|\| true')
        # Only hex ids reach the log: both ids go through the hex check, and the log arguments are never the flag text.
        self.assertIn("*[!0-9a-f]*) printf '%s' '-' ;;", text)
        self.assertRegex(text, r'FID=\$\(hex_or_dash "\$\{MODE##\*\' run=\'\}"\)')
        self.assertRegex(text, r'DID=\$\(hex_or_dash "\$DRUN"\)')
        self.assertNotRegex(text, r'"\$MODE"\s*(>>|\\)')
        self.assertNotIn('"$NOW" "$MODE"', text)


class PreUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _read(PRE)

    def test_read_only_exits_75_before_any_write(self) -> None:
        # Ruling: read-only skips the whole update, the dump included, and writes nothing.
        self.assertRegex(self.text, r'\[ -e "\$FLAGS/read-only" \]; then\s+echo[^\n]*\s+exit 75')
        guard = _pos(self.text, '"$FLAGS/read-only"')
        self.assertLess(guard, _pos(self.text, 'mkdir -p "$CKPT"'))
        self.assertLess(guard, _pos(self.text, '> "$FLAGS/deploy-mode"'))
        self.assertLess(guard, _pos(self.text, "mariadb-dump"))

    def test_human_deploy_mode_is_never_overwritten(self) -> None:
        self.assertIn("deploy_flag_is_ours() {", self.text)
        self.assertIn("'deploy '*) return 0 ;;", self.text)
        self.assertRegex(self.text, r'\[ -e "\$FLAGS/deploy-mode" \] && ! deploy_flag_is_ours; then')
        self.assertLess(_pos(self.text, "! deploy_flag_is_ours"), _pos(self.text, '> "$FLAGS/deploy-mode"'))
        # The flag is written only when none exists, so an earlier failed deploy is kept as it is.
        self.assertRegex(self.text, r'if \[ ! -e "\$FLAGS/deploy-mode" \]; then')

    def test_run_id_is_written_for_every_run_before_the_flag(self) -> None:
        # The id is written even when an earlier hold is kept, so post-update never reads an older run's id.
        self.assertIn('RUN_ID=$(od -An -N8 -tx1 /dev/urandom', self.text)
        run_file = _pos(self.text, 'mv -f "$FLAGS/deploy-run.partial" "$FLAGS/deploy-run"')
        self.assertLess(run_file, _pos(self.text, 'if [ ! -e "$FLAGS/deploy-mode" ]; then'))
        self.assertIn("printf 'deploy %s run=%s\\n' \"$TS\" \"$RUN_ID\" > \"$FLAGS/deploy-mode\"", self.text)

    def test_dump_is_partial_then_tested_then_renamed_then_pruned(self) -> None:
        partial = _pos(self.text, 'PART="$CKPT/$TS.sql.gz.partial"')
        dump = _pos(self.text, "mariadb-dump")
        test = _pos(self.text, 'gzip -t "$PART"')
        rename = _pos(self.text, 'mv -f "$PART" "$FINAL"')
        prune = _pos(self.text, "# Prune only after")
        self.assertLess(partial, dump)
        self.assertLess(dump, test)
        self.assertLess(test, rename)
        self.assertLess(rename, prune)

    def test_keeps_the_newest_three_and_drops_stale_partials(self) -> None:
        self.assertRegex(self.text, r"(?m)^KEEP=3$")
        self.assertIn('if [ "$n" -gt "$KEEP" ]; then', self.text)
        self.assertIn("grep -E '^[0-9]{8}T[0-9]{6}Z\\.sql\\.gz$'", self.text)

    def test_stale_partial_dumps_are_removed_at_start_and_the_raw_dump_stays_in_checkpoints(self) -> None:
        # WB-19a step 3: a killed run's partial files go at the start of the next run, matched on this hook's
        # own name pattern only. The raw dump is in the checkpoint directory, and a raw dump left in /tmp by an
        # older build is removed at the same start-of-run point, before any step can fail.
        clean = _pos(self.text, 'rm -f "$CKPT"/[0-9]*T[0-9]*Z.sql.partial')
        tmp_clean = _pos(self.text, "rm -f /tmp/cimwiki-dump-*.sql")
        self.assertLess(_pos(self.text, "mkdir -p \"$CKPT\""), clean)
        self.assertLess(clean, tmp_clean)
        self.assertLess(tmp_clean, _pos(self.text, "RUN_ID=$(od"))
        self.assertLess(tmp_clean, _pos(self.text, "mariadb-dump"))
        self.assertIn('RAW="$CKPT/$TS.sql.partial"', self.text)
        self.assertNotIn('RAW="/tmp/', self.text)
        self.assertEqual(self.text.count("/tmp/cimwiki-dump"), 1)
        self.assertNotRegex(self.text, r'rm -f "\$CKPT"/\*\.partial')

    def test_dump_flags_and_timestamp_name(self) -> None:
        self.assertIn("mariadb-dump --single-transaction --quick --no-tablespaces", self.text)
        self.assertIn("-h db -u wiki wiki", self.text)
        self.assertIn("TS=$(date -u +%Y%m%dT%H%M%SZ)", self.text)

    def test_failure_removes_the_flag_this_run_wrote(self) -> None:
        self.assertRegex(self.text, r'if \[ "\$WROTE_FLAG" = 1 \]; then\s+rm -f "\$FLAGS/deploy-mode"')
        self.assertIn("exit 75", self.text)

    def test_failure_line_carries_step_and_first_400_characters_of_output(self) -> None:
        self.assertIn("step() {", self.text)
        self.assertIn("out=$(mktemp /tmp/cimwiki-step.XXXXXX)", self.text)
        self.assertIn('if "$@" > "$out" 2>&1; then', self.text)
        self.assertIn("step runJobs as_web php", self.text)
        # The dump and the gzip steps keep their stderr in one temp file that fail() reads.
        self.assertIn('ERR=$(mktemp /tmp/cimwiki-step.XXXXXX)', self.text)
        self.assertIn('-h db -u wiki wiki > "$RAW" 2> "$ERR"', self.text)
        self.assertIn('fail dump "$ERR"', self.text)
        self.assertIn('fail gzip-test "$ERR"', self.text)
        self.assertIn("head -c 400", self.text)
        self.assertIn("tr -d '\\000-\\010\\013-\\037\\177'", self.text)
        self.assertIn("reason=$reason", self.text)
        self.assertNotRegex(self.text, r"\|\s*(mariadb-dump|gzip|as_web|php|sh)\b")


class PostUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _read(POST)

    def test_body_runs_under_flock(self) -> None:
        self.assertIn("exec flock /tmp/cimwiki-post-update.lock sh", self.text)
        self.assertIn('CIMWIKI_POST_UPDATE_LOCKED', self.text)
        self.assertLess(_pos(self.text, "exec flock"), _pos(self.text, "update.php\" --quick"))

    def test_read_only_exits_0_without_writing(self) -> None:
        self.assertRegex(self.text, r'\[ -e "\$FLAGS/read-only" \]; then\s+echo[^\n]*\s+exit 0')
        guard = _pos(self.text, '"$FLAGS/read-only"')
        self.assertLess(guard, _pos(self.text, "update.php\" --quick"))
        self.assertLess(guard, _pos(self.text, "CimWikiGuard:InstallRelease"))

    def test_waits_for_web_then_runs_steps_in_order(self) -> None:
        self.assertIn("http://localhost/api.php", self.text)
        self.assertIn("-ge 120", self.text)
        # A timeout is logged as one deploy.log line; the run still continues to the steps.
        self.assertIn("post-update WARN step=web-wait", self.text)
        self.assertIn('"$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$LOGS/deploy.log"', self.text)
        order = [
            _pos(self.text, "update.php\" --quick"),
            _pos(self.text, "CimWikiGuard:InstallRelease"),
            _pos(self.text, "health-main-page"),
            _pos(self.text, "deploy-mode cleared"),
        ]
        self.assertEqual(order, sorted(order))

    def test_deploy_mode_cleared_only_when_it_carries_this_runs_id(self) -> None:
        self.assertIn("deploy_flag_is_this_run() {", self.text)
        clear = _pos(self.text, 'rm -f "$FLAGS/deploy-mode"')
        self.assertLess(_pos(self.text, "if deploy_flag_is_this_run; then"), clear)
        self.assertIn("fail deploy-mode-not-this-run", self.text)

    def test_a_plain_deploy_prefix_is_not_enough_to_clear(self) -> None:
        # An earlier failed deploy also starts "deploy ", so the prefix alone must never clear the hold.
        self.assertNotIn("deploy_flag_is_ours", self.text)
        self.assertNotIn("'deploy '*) return 0", self.text)
        self.assertIn('"deploy "*" run=$RUN_ID") return 0', self.text)
        self.assertIn('RUN_ID=$(head -n 1 "$FLAGS/deploy-run"', self.text)
        self.assertIn("'' | *[!0-9a-f]*) RUN_ID='' ;;", self.text)

    def test_failure_leaves_flag_logs_one_line_and_exits_1(self) -> None:
        self.assertIn("deploy-mode left set", self.text)
        self.assertIn('>> "$LOGS/deploy.log"', self.text)
        # fail() never clears the flag: the body of fail() has no rm of deploy-mode.
        fail_body = re.search(r"fail\(\) \{([\s\S]*?)\n\}", self.text)
        self.assertIsNotNone(fail_body)
        self.assertNotIn('rm -f "$FLAGS/deploy-mode"', fail_body.group(1))
        self.assertIn("exit 1", fail_body.group(1))

    def test_failure_line_carries_step_and_first_400_characters_of_output(self) -> None:
        self.assertIn("step() {", self.text)
        # The step's output goes to a temp file, not a pipe, and fail() reads that file.
        self.assertIn("out=$(mktemp /tmp/cimwiki-step.XXXXXX)", self.text)
        self.assertIn('if "$@" > "$out" 2>&1; then', self.text)
        self.assertIn('fail "$name" "$out"', self.text)
        self.assertIn("head -c 400", self.text)
        self.assertIn("tr -d '\\000-\\010\\013-\\037\\177'", self.text)
        self.assertIn('reason=$(tr', self.text)
        self.assertIn("reason=$reason", self.text)
        # The steps that matter run through step() with their name.
        self.assertIn('step update.php as_web php "$MW/maintenance/update.php" --quick', self.text)
        self.assertIn('step install-release as_web php "$MW/maintenance/run.php" CimWikiGuard:InstallRelease', self.text)
        # No pipe anywhere in the hook feeds a step, so a failing command's status is never swallowed.
        self.assertNotRegex(self.text, r"\|\s*(as_web|php|sh)\b")


FAILED_MARK = "post-update FAILED"
# Stubs prepended to a copy of post-update.sh: the web wait passes at once, id reports a non-root user,
# and the schema step fails. The copy's paths point at a temp directory. CIMWIKI_POST_UPDATE_LOCKED=1 skips flock.
STUB_PREAMBLE = (
    "id() { echo 1000; }\n"
    "curl() { return 0; }\n"
    "php() { echo 'php stub: schema update refused'; return 1; }\n"
)


class PostUpdateDedupeTest(unittest.TestCase):
    """One deploy.log FAILED line per run id (the entrypoint start and the Watchtower label both run the hook).

    The static test pins the code. The run test executes a copy of the hook with POSIX sh on a failing fixture,
    so it runs only where sh is on PATH (Git Bash, Linux); elsewhere it is skipped and the static test stands.
    """

    def setUp(self) -> None:
        self.text = _read(POST)
        self.sh = shutil.which("sh") or ""

    def test_failed_line_is_written_only_when_the_run_id_differs(self) -> None:
        self.assertIn('LOGGED_FAIL="$FLAGS/post-update-logged-run"', self.text)
        self.assertIn('[ "$(head -n 1 "$LOGGED_FAIL" 2>/dev/null || true)" = "$RUN_ID" ]', self.text)
        self.assertLess(_pos(self.text, 'LOGGED_FAIL="$FLAGS'), _pos(self.text, "fail() {"))
        self.assertLess(_pos(self.text, "RUN_ID=$(head"), _pos(self.text, "fail() {"))
        fail_body = re.search(r"fail\(\) \{([\s\S]*?)\n\}", self.text)
        self.assertIsNotNone(fail_body)
        body = fail_body.group(1)
        # The line is written in the else branch only; the state file names the run after the line.
        self.assertRegex(body, r'if failure_logged_for_this_run; then[\s\S]*?else\s+printf \'%s\\n\' "\$line" >> "\$LOGS/deploy\.log"')
        self.assertRegex(body, r'if \[ -n "\$RUN_ID" \]; then\s+printf \'%s\\n\' "\$RUN_ID" > "\$LOGGED_FAIL"')
        # A failure still exits 1 whether or not its line was written.
        self.assertIn("exit 1", body)
        self.assertLess(_pos(body, "failure_logged_for_this_run"), _pos(body, "exit 1"))
        # The empty-id guard: no run id, no dedupe.
        helper = re.search(r"failure_logged_for_this_run\(\) \{([\s\S]*?)\n\}", self.text)
        self.assertIsNotNone(helper)
        self.assertIn('[ -n "$RUN_ID" ] || return 1', helper.group(1))

    def _run_fixture(self, flags: Path, logs: Path, script_dir: Path) -> subprocess.CompletedProcess:
        text = self.text.replace("FLAGS=/cimwiki/flags", f"FLAGS={flags.as_posix()}", 1)
        text = text.replace("LOGS=/cimwiki/logs", f"LOGS={logs.as_posix()}", 1)
        text = text.replace("set -eu\n", "set -eu\n" + STUB_PREAMBLE, 1)
        self.assertIn(f"FLAGS={flags.as_posix()}", text)
        self.assertIn(f"LOGS={logs.as_posix()}", text)
        script = script_dir / "post-update-copy.sh"
        script.write_bytes(text.encode("utf-8"))
        env = dict(os.environ, CIMWIKI_POST_UPDATE_LOCKED="1")
        return subprocess.run([self.sh, script.as_posix()], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60, env=env)

    def _failed_lines(self, logs: Path) -> list[str]:
        path = logs / "deploy.log"
        return [x for x in path.read_text(encoding="utf-8").splitlines() if FAILED_MARK in x] if path.exists() else []

    def test_two_invocations_for_one_failing_run_write_one_line(self) -> None:
        if not self.sh:
            self.skipTest("no POSIX sh on PATH; the static test pins the dedupe code")
        run_id = "0123456789abcdef"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            flags, logs = base / "flags", base / "logs"
            flags.mkdir()
            logs.mkdir()
            (flags / "deploy-run").write_text(run_id + "\n", encoding="utf-8")
            (flags / "deploy-mode").write_text(f"deploy 20260101T000000Z run={run_id}\n", encoding="utf-8")
            first = self._run_fixture(flags, logs, base)
            second = self._run_fixture(flags, logs, base)
            self.assertEqual((first.returncode, second.returncode), (1, 1), second.stderr)
            self.assertEqual(len(self._failed_lines(logs)), 1)
            self.assertIn("step=update.php", self._failed_lines(logs)[0])
            self.assertIn("already in deploy.log", second.stderr)
            self.assertEqual((flags / "deploy-mode").read_text(encoding="utf-8"),
                             f"deploy 20260101T000000Z run={run_id}\n")
            # A later run with its own id is a new failure and gets its own line.
            (flags / "deploy-run").write_text("fedcba9876543210\n", encoding="utf-8")
            third = self._run_fixture(flags, logs, base)
            self.assertEqual(third.returncode, 1)
            self.assertEqual(len(self._failed_lines(logs)), 2)
            self.assertEqual((flags / "post-update-logged-run").read_text(encoding="utf-8"),
                             "fedcba9876543210\n")

    def test_no_run_id_is_never_deduplicated(self) -> None:
        if not self.sh:
            self.skipTest("no POSIX sh on PATH; the static test pins the dedupe code")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            flags, logs = base / "flags", base / "logs"
            flags.mkdir()
            logs.mkdir()
            for _ in range(2):
                self.assertEqual(self._run_fixture(flags, logs, base).returncode, 1)
            self.assertEqual(len(self._failed_lines(logs)), 2)
            self.assertFalse((flags / "post-update-logged-run").exists())

    def _run_entrypoint(self, flags: Path, logs: Path, script_dir: Path) -> subprocess.CompletedProcess:
        """A copy of entrypoint.sh with the paths moved to a temp directory, the background hook replaced by
        true and the stock php entrypoint replaced by exit 0. Only the marker clearing is under test here."""
        text = _read(ENTRY)
        text = text.replace("FLAGS=/cimwiki/flags", f"FLAGS={flags.as_posix()}", 1)
        text = text.replace("LOGS=/cimwiki/logs", f"LOGS={logs.as_posix()}", 1)
        text = text.replace("/cimwiki/hooks/post-update.sh &", "true &", 1)
        text = text.replace('exec docker-php-entrypoint "$@"', "exit 0", 1)
        self.assertNotIn("/cimwiki/", text)
        script = script_dir / "entrypoint-copy.sh"
        script.write_bytes(text.encode("utf-8"))
        return subprocess.run([self.sh, script.as_posix()], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)

    def test_a_new_container_start_clears_the_marker_so_the_next_failure_is_logged(self) -> None:
        if not self.sh:
            self.skipTest("no POSIX sh on PATH; the static test pins the entrypoint's clearing line")
        run_id = "0123456789abcdef"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            flags, logs = base / "flags", base / "logs"
            flags.mkdir()
            logs.mkdir()
            (flags / "deploy-run").write_text(run_id + "\n", encoding="utf-8")
            (flags / "deploy-mode").write_text(f"deploy 20260101T000000Z run={run_id}\n", encoding="utf-8")
            # First start: the hook fails and logs its line for this run id.
            self.assertEqual(self._run_fixture(flags, logs, base).returncode, 1)
            self.assertEqual(len(self._failed_lines(logs)), 1)
            self.assertTrue((flags / "post-update-logged-run").exists())
            # A restart during the same hold (same run id) clears the marker before the hook runs.
            restart = self._run_entrypoint(flags, logs, base)
            self.assertEqual(restart.returncode, 0, restart.stderr)
            self.assertFalse((flags / "post-update-logged-run").exists())
            # The next failure of that run is logged again, once, and the marker is set again.
            self.assertEqual(self._run_fixture(flags, logs, base).returncode, 1)
            self.assertEqual(len(self._failed_lines(logs)), 2)
            self.assertEqual(self._run_fixture(flags, logs, base).returncode, 1)
            self.assertEqual(len(self._failed_lines(logs)), 2)


class InstallReleaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _read(INSTALL)

    def test_returns_class_name_for_run_php(self) -> None:
        self.assertIn("return InstallRelease::class;", self.text)

    def test_header_says_only_a_preflight_refusal_writes_nothing(self) -> None:
        header = self.text.split("require_once", 1)[0]
        self.assertIn("so a preflight refusal writes nothing", header)
        self.assertNotIn("so a refusal writes nothing", header)
        self.assertIn("leaves the pages saved before it in place", header)

    def test_save_is_confirmed_by_reading_back_not_by_a_method_1_47_lacks(self) -> None:
        # MediaWiki 1.47 has no PageUpdater::wasSaved(); calling it failed every install.
        self.assertNotIn("wasSaved", self.text)
        self.assertIn("newFromTitle( $title )->getContent();", self.text)
        self.assertIn("!self::same( $after->getText(), $new )", self.text)

    def test_comparisons_use_the_pre_save_transformed_content(self) -> None:
        # MediaWiki re-encodes the JSON release page on save, so the stored text is compared as decoded JSON.
        # MediaWiki 1.47 has no Content::preSaveTransform(), so the comparison is done here.
        self.assertIn("function same(", self.text)
        self.assertIn("is_array( $x ) || is_object( $x )", self.text)
        self.assertIn("self::canonical( $x ) === self::canonical( $y )", self.text)
        self.assertIn("self::same( $existing->getText(), $new )", self.text)
        self.assertIn("!self::same( $after->getText(), $new )", self.text)
        self.assertNotIn("preSaveTransform", self.text)
        self.assertNotIn("$existing->equals", self.text)

    def test_json_comparison_is_strict_not_loose(self) -> None:
        # PHP loose == treats "1e3" and "1000", and 0 and false, as equal, so a changed page could look installed.
        code = self.text.split("private static function same(", 1)[1]
        self.assertNotRegex(code, r"\$[xy]\s*==")
        self.assertNotRegex(code, r"\$[xy]\s*!=")
        self.assertIn("ksort( $vars, SORT_STRING )", self.text)
        self.assertIn("private static function canonical( $value ): string", self.text)

    def test_empty_object_is_not_decoded_as_an_array(self) -> None:
        # WB-19a step 4: objects stay stdClass so {} re-encodes as {} and never equals [].
        code = self.text.split("private static function same(", 1)[1].split("private static function canonical(", 1)[0]
        self.assertIn("$x = json_decode( $a );", code)
        self.assertIn("$y = json_decode( $b );", code)
        self.assertNotIn("json_decode( $a, true )", self.text)
        self.assertNotIn("json_decode( $b, true )", self.text)
        self.assertIn("$out = new stdClass();", self.text)

    def test_integral_floats_compare_as_ints_within_the_int64_range(self) -> None:
        # WB-19a step 5 rule: 1.0 equals 1 and -0.0 equals 0; the cut-off is the 64-bit int range.
        self.assertIn("is_float( $value ) && floor( $value ) === $value", self.text)
        self.assertIn("$value >= (float)PHP_INT_MIN && $value < (float)PHP_INT_MAX", self.text)
        self.assertNotIn("9.2e18", self.text)
        self.assertIn("return (int)$value;", self.text)
        # The cast must sit in the integral-float branch, not somewhere else in normal(): without it, 1e18 and
        # 1000000000000000000 differ (the contract test large-int-vs-float pins this in the image).
        self.assertRegex(self.text, r"PHP_INT_MAX \) \{\s*return \(int\)\$value;")


class NumericFormsFixtureTest(unittest.TestCase):
    """The synthetic fixture for the numeric-form rule (WB-19a step 5). Read as data, never installed here."""

    def setUp(self) -> None:
        self.data = json.loads(_read(NUMERIC_FORMS))

    def test_fixture_is_marked_synthetic_and_has_the_install_shape(self) -> None:
        self.assertIn("Synthetic", self.data["note"])
        self.assertIn("Not seed data", self.data["note"])
        self.assertIsInstance(self.data["version"], str)
        self.assertIsInstance(self.data["records"], dict)

    def test_every_title_is_in_the_record_namespace(self) -> None:
        for title in self.data["records"]:
            self.assertTrue(title.startswith("Record:Synthetic numeric form "), title)

    def test_fixture_covers_each_listed_form(self) -> None:
        texts = set(self.data["records"].values())
        for form in ('{"v":1.0}', '{"v":1}', '{"v":-0.0}', '{"v":1e3}', '{"v":1e18}', '{"v":0.1}',
                     '{"v":9007199254740993}', "{}", "[]"):
            self.assertIn(form, texts)

    def test_every_text_is_a_json_string_that_parses(self) -> None:
        for title, text in self.data["records"].items():
            self.assertIsInstance(text, str, title)
            json.loads(text)


class DockerfileReleaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _read(DOCKERFILE)

    def test_labels_keep_their_names(self) -> None:
        for label in (
            "org.cimwiki.bundle.sha256=",
            "org.cimwiki.data.sha256=",
            "org.cimwiki.data.version=",
            "org.cimwiki.needs-update-php=",
            "org.cimwiki.source-commit=",
        ):
            self.assertIn(label, self.text)

    def test_env_carries_the_label_values_inside_the_image(self) -> None:
        for key in (
            "CIMWIKI_BUNDLE_SHA256=${BUNDLE_SHA256}",
            "CIMWIKI_DATA_SHA256=${DATA_SHA256}",
            "CIMWIKI_DATA_VERSION=${DATA_VERSION}",
            "CIMWIKI_SOURCE_COMMIT=${SOURCE_COMMIT}",
            "CIMWIKI_NEEDS_UPDATE_PHP=${NEEDS_UPDATE_PHP}",
        ):
            self.assertIn(key, self.text)

    def test_watchtower_lifecycle_hooks_and_timeouts_in_minutes(self) -> None:
        self.assertIn("com.centurylinklabs.watchtower.lifecycle.pre-update=/cimwiki/hooks/pre-update.sh", self.text)
        self.assertIn("com.centurylinklabs.watchtower.lifecycle.post-update=/cimwiki/hooks/post-update.sh", self.text)
        self.assertIn("com.centurylinklabs.watchtower.lifecycle.pre-update-timeout=5", self.text)
        self.assertIn("com.centurylinklabs.watchtower.lifecycle.post-update-timeout=5", self.text)

    def test_entrypoint_wrapper_and_cmd_are_restated(self) -> None:
        self.assertIn('ENTRYPOINT ["/cimwiki/hooks/entrypoint.sh"]', self.text)
        self.assertIn('CMD ["apache2-foreground"]', self.text)

    def test_paths_are_created_and_hooks_copied(self) -> None:
        self.assertIn("COPY hooks/ /cimwiki/hooks/", self.text)
        self.assertIn("mkdir -p /cimwiki/flags /cimwiki/checkpoints /cimwiki/logs", self.text)
        self.assertIn("chmod 0755 /cimwiki/hooks/*.sh", self.text)

    def test_tools_are_installed_only_when_missing(self) -> None:
        self.assertIn("command -v mariadb-dump", self.text)
        self.assertIn("command -v curl", self.text)
        self.assertIn("mariadb-client curl", self.text)


if __name__ == "__main__":
    unittest.main()
