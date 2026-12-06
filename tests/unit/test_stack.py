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

from wikilib.stack import config_hash, db_query, load_stack, set_flag, stack_meta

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

    def test_local_settings_and_lock_changes_change_hash(self) -> None:
        self.assertNotEqual(self._changed("stack/mediawiki/LocalSettings.php", "<?php\n"), self.base)
        self.assertNotEqual(self._changed("stack/versions.lock.json", "{}\n"), self.base)

    def test_overlay_order_on_disk_does_not_change_hash(self) -> None:
        first = Path(tempfile.mkdtemp())
        second = Path(tempfile.mkdtemp())
        self.addCleanup(_remove_tree, first)
        self.addCleanup(_remove_tree, second)
        build_tree(first, overlays=[("alpha", "A\n"), ("beta", "B\n")])
        build_tree(second, overlays=[("beta", "B\n"), ("alpha", "A\n")])
        self.assertEqual(config_hash(first), config_hash(second))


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
            "trusted": {"username": "P0 Trusted", "login": "P0 Trusted@p0", "password": "pw-trusted"},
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

    def test_set_flag_refuses_unknown_name(self) -> None:
        with self.assertRaises(ValueError):
            set_flag(self.root, "maintenance", "on")

    def test_db_query_refuses_writes_before_docker(self) -> None:
        for sql in ("DELETE FROM page", "  delete from page", "UPDATE user SET user_name = 'x'", "DROP TABLE page"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                db_query(self.root, sql)

    def test_db_query_refuses_semicolons_before_docker(self) -> None:
        for sql in ("SELECT 1;", "SELECT 1; DROP TABLE page", "SELECT 'a;b'"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                db_query(self.root, sql)

    def test_db_query_keeps_root_password_out_of_argv(self) -> None:
        _write(self.root / "stack" / "state" / ".env", "CIMWIKI_DB_ROOT_PASSWORD=pw-root-secret\n")
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="1\n", stderr="")
        with mock.patch("wikilib.stack.subprocess.run", return_value=completed) as run:
            rows = db_query(self.root, "SELECT 1")
        argv = run.call_args.args[0]
        self.assertEqual(rows, [["1"]])
        self.assertFalse(any("pw-root-secret" in part for part in argv))
        self.assertIn("sh", argv)
        self.assertIn("MARIADB_ROOT_PASSWORD", " ".join(argv))
        self.assertEqual(argv[-1], "SELECT 1")


def _remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
