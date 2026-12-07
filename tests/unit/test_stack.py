"""Tests for wikilib/stack.py (WB-10, contract C7).

Each test builds a small stack/ tree in a temp folder. No Docker is started: db_query refuses
writes before it reaches docker, which is the only path these tests exercise.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wikilib.stack import _overlay_files, config_hash, db_query, load_stack, set_flag, stack_meta

# Dummy value built in code so no credential-looking literal sits in the file.
_DUMMY_VALUE = "pw-root-" + "secret"

LOCK = {
    "mediawiki_image": "mediawiki:1.47@sha256:" + "a" * 64,
    "mediawiki_version": "1.47.0",
    "mariadb_image": "mariadb:11.4",
    "nginx_image": "nginx:1.27-alpine",
    "extensions": {"Moderation": {"repo": "https://example.invalid/x", "commit": "b" * 40}},
}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def build_tree(root: Path, overlays: list[tuple[str, str]] | None = None) -> Path:
    """Write the hashed files and the active overlays under root/stack."""
    stack = root / "stack"
    _write(stack / "mediawiki" / "LocalSettings.php", "<?php // settings\n")
    _write(stack / "mediawiki" / "Dockerfile", "FROM mediawiki\n")
    _write(stack / "files" / "nginx.conf", "server { listen 127.0.0.1:80; }\n")
    _write(stack / "compose.yaml", "services: {}\n")
    _write(stack / "versions.lock.json", json.dumps(LOCK, indent=2) + "\n")
    for name, body in overlays or []:
        _write(stack / "state" / "overlays-active" / f"{name}.php", body)
    return root


class ConfigHashTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        build_tree(self.root, overlays=[("moderation", "<?php // m\n")])
        self.base = config_hash(self.root)

    def _changed(self, rel: str, text: str) -> str:
        _write(self.root / rel, text)
        return config_hash(self.root)

    def test_hash_has_sha256_prefix(self) -> None:
        self.assertTrue(self.base.startswith("sha256:"))
        self.assertEqual(len(self.base), len("sha256:") + 64)

    def test_hash_is_stable_when_nothing_changes(self) -> None:
        self.assertEqual(config_hash(self.root), self.base)

    def test_active_overlay_change_changes_hash(self) -> None:
        changed = self._changed("stack/state/overlays-active/moderation.php", "<?php // other\n")
        self.assertNotEqual(changed, self.base)

    def test_nginx_conf_change_changes_hash(self) -> None:
        self.assertNotEqual(self._changed("stack/files/nginx.conf", "server {}\n"), self.base)

    def test_compose_change_changes_hash(self) -> None:
        self.assertNotEqual(self._changed("stack/compose.yaml", "services: {db: {}}\n"), self.base)

    def test_dockerfile_change_changes_hash(self) -> None:
        self.assertNotEqual(self._changed("stack/mediawiki/Dockerfile", "FROM other\n"), self.base)

    def test_prod_settings_file_is_covered_once_it_exists(self) -> None:
        # Absent at setUp, so the first write adds it; a second write must change the hash again.
        added = self._changed("stack/mediawiki/LocalSettings.prod.php", "<?php // prod\n")
        self.assertNotEqual(added, self.base)
        self.assertNotEqual(self._changed("stack/mediawiki/LocalSettings.prod.php", "<?php // x\n"), added)

    def test_colo_files_are_covered_by_the_hash(self) -> None:
        for rel in ("deploy/colo/compose.yaml", "deploy/colo/nginx.conf",
                    "deploy/colo/logrotate/cimwiki", "deploy/colo/README.md"):
            with self.subTest(rel=rel):
                self.assertNotEqual(self._changed(rel, "one\n"), self.base)
        changed = self._changed("deploy/colo/logrotate/cimwiki", "two\n")
        self.assertNotEqual(changed, self.base)

    def test_colo_hash_is_stable_when_colo_files_do_not_change(self) -> None:
        self._changed("deploy/colo/nginx.conf", "server {}\n")
        with_colo = config_hash(self.root)
        self.assertEqual(config_hash(self.root), with_colo)
        self.assertEqual(self._changed("deploy/colo/nginx.conf", "server {}\n"), with_colo)

    def test_local_settings_and_lock_changes_change_hash(self) -> None:
        self.assertNotEqual(self._changed("stack/mediawiki/LocalSettings.php", "<?php\n"), self.base)
        self.assertNotEqual(self._changed("stack/versions.lock.json", "{}\n"), self.base)

    def test_overlay_listing_is_sorted_by_name(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(_remove_tree, root)
        build_tree(root, overlays=[("alpha", "A\n"), ("beta", "B\n"), ("gamma", "G\n")])
        active = root / "stack" / "state" / "overlays-active"
        # The directory listing comes back unsorted; _overlay_files must still sort by name.
        unsorted = [active / "gamma.php", active / "alpha.php", active / "beta.php"]
        with mock.patch.object(Path, "glob", return_value=unsorted):
            names = [path.name for path in _overlay_files(root)]
        self.assertEqual(names, ["alpha.php", "beta.php", "gamma.php"])

    def test_overlay_order_on_disk_does_not_change_hash(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(_remove_tree, root)
        build_tree(root, overlays=[("alpha", "A\n"), ("beta", "B\n"), ("gamma", "G\n")])
        active = root / "stack" / "state" / "overlays-active"
        in_name_order = config_hash(root)
        unsorted = [active / "gamma.php", active / "alpha.php", active / "beta.php"]
        with mock.patch.object(Path, "glob", return_value=unsorted):
            self.assertEqual(config_hash(root), in_name_order)

    def test_non_php_and_inactive_overlay_files_are_ignored(self) -> None:
        state = self.root / "stack" / "state"
        self.assertEqual([path.name for path in _overlay_files(self.root)], ["moderation.php"])
        self.assertEqual(self._changed("stack/state/overlays-active/readme.txt", "notes\n"), self.base)
        self.assertEqual(self._changed("stack/state/overlays-active/moderation.php.bak", "old\n"), self.base)
        self.assertEqual(self._changed("stack/state/overlays-inactive/retired.php", "<?php // retired\n"), self.base)
        _write(state / "overlays-active" / "folder.php" / "inner.txt", "not a file overlay\n")
        self.assertEqual(config_hash(self.root), self.base)
        self.assertEqual([path.name for path in _overlay_files(self.root)], ["moderation.php"])


class StackStateTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = build_tree(Path(tmp.name), overlays=[("moderation", "<?php\n")])
        state = self.root / "stack" / "state"
        _write(state / "stack.json", json.dumps({
            "project": "cimwiki-test",
            "wiki_url": "http://127.0.0.1:8080",
            "files_url": "http://127.0.0.1:8081",
        }))
        _write(state / "accounts.json", json.dumps({
            "trusted": {"username": "P0 Trusted", "login": "P0 Trusted@p0", "password": str.join("-", ["pw", "trusted"])},
        }))

    def test_load_stack_reads_urls_and_accounts(self) -> None:
        info = load_stack(self.root)
        self.assertEqual(info.project, "cimwiki-test")
        self.assertEqual(info.wiki_url, "http://127.0.0.1:8080")
        self.assertEqual(info.files_url, "http://127.0.0.1:8081")
        account = info.accounts["trusted"]
        self.assertEqual((account.role, account.username, account.login), ("trusted", "P0 Trusted", "P0 Trusted@p0"))
        self.assertEqual(account.password, "pw-trusted")

    def test_stack_meta_has_contract_fields(self) -> None:
        meta = stack_meta(self.root)
        self.assertEqual(meta["mediawiki"], "1.47.0")
        self.assertEqual(meta["database"], "mariadb:11.4")
        self.assertEqual(meta["extensions"], {"Moderation": "b" * 40})
        self.assertEqual(meta["overlays"], ["moderation"])
        self.assertEqual(meta["config_hash"], config_hash(self.root))

    def test_set_flag_writes_and_removes(self) -> None:
        flag = self.root / "stack" / "state" / "flags" / "read-only"
        set_flag(self.root, "read-only", "on")
        self.assertEqual(flag.read_text(encoding="utf-8"), "on")
        set_flag(self.root, "read-only", None)
        self.assertFalse(flag.exists())
        set_flag(self.root, "read-only", None)  # removing an absent flag is not an error

    def test_set_flag_writes_and_removes_breaker(self) -> None:
        flag = self.root / "stack" / "state" / "flags" / "breaker"
        set_flag(self.root, "breaker", "1")
        self.assertEqual(flag.read_text(encoding="utf-8"), "1")
        set_flag(self.root, "breaker", None)
        self.assertFalse(flag.exists())

    def test_set_flag_refuses_unknown_name(self) -> None:
        with self.assertRaises(ValueError):
            set_flag(self.root, "maintenance", "on")
        with self.assertRaises(ValueError):
            set_flag(self.root, "breakers", "1")

    def test_db_query_refuses_writes_before_docker(self) -> None:
        for sql in ("DELETE FROM page", "  delete from page", "UPDATE user SET user_name = 'x'", "DROP TABLE page"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                db_query(self.root, sql)

    def test_db_query_refuses_semicolons_before_docker(self) -> None:
        for sql in ("SELECT 1;", "SELECT 1; DROP TABLE page", "SELECT 'a;b'"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                db_query(self.root, sql)

    def test_db_query_refuses_backslash_commands_before_docker(self) -> None:
        for sql in ("SELECT 1 \\! id", "SELECT 1\\G", "SELECT 1 \\. /etc/passwd", "SHOW TABLES \\s"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                db_query(self.root, sql)

    def test_db_query_refuses_line_breaks_before_docker(self) -> None:
        for sql in ("SELECT 1\nFROM page", "SELECT 1\r\nFROM page", "SELECT 1\rFROM page"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                db_query(self.root, sql)

    def test_db_query_refuses_file_access_before_docker(self) -> None:
        for sql in (
            "SELECT 1 INTO OUTFILE '/tmp/x'",
            "SELECT 1 into   outfile 'x'",
            "SELECT 1 INTO\tDUMPFILE 'x'",
            "SELECT 1 INTO/**/OUTFILE 'x'",
            "SELECT LOAD_FILE('/etc/passwd')",
            "select load_file ('x')",
            "SELECT load_file`x`",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                db_query(self.root, sql)

    def test_db_query_keeps_root_password_out_of_argv(self) -> None:
        _write(self.root / "stack" / "state" / ".env", "CIMWIKI_DB_ROOT_PASSWORD" + "=" + _DUMMY_VALUE + "\n")
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="1\n", stderr="")
        with mock.patch("wikilib.stack.subprocess.run", return_value=completed) as run:
            rows = db_query(self.root, "SELECT 1")
        argv = run.call_args.args[0]
        self.assertEqual(rows, [["1"]])
        self.assertFalse(any(_DUMMY_VALUE in part for part in argv))
        self.assertIn("sh", argv)
        self.assertIn("MARIADB_ROOT_PASSWORD", " ".join(argv))
        self.assertIn("--skip-named-commands", " ".join(argv))
        self.assertEqual(argv[-1], "SELECT 1")

    def test_stack_meta_raises_when_stack_json_is_missing(self) -> None:
        (self.root / "stack" / "state" / "stack.json").unlink()
        with self.assertRaises(FileNotFoundError):
            stack_meta(self.root)


def _remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
