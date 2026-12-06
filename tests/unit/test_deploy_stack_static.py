"""Static tests for stack.ps1 and compose.yaml as WB-18b left them (contract C10, Issue #30 rulings 1-3).

The files are read as text. Nothing is started: the live checkpoint and restore are proven by
tests/contract/test_deploy_hooks.py on a fresh stack.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STACK_PS1 = ROOT / "stack" / "stack.ps1"
COMPOSE = ROOT / "stack" / "compose.yaml"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class StackPs1Test(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _read(STACK_PS1)

    def test_file_is_crlf(self) -> None:
        raw = STACK_PS1.read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"), "every LF must be part of CRLF")

    def test_validate_set_has_checkpoint_and_restore(self) -> None:
        match = re.search(r"\[ValidateSet\(([^)]*)\)\]", self.text)
        self.assertIsNotNone(match)
        verbs = re.findall(r"'([a-z]+)'", match.group(1))
        self.assertEqual(verbs, ["fetch", "up", "accounts", "status", "down", "checkpoint", "restore"])

    def test_dispatch_routes_both_verbs(self) -> None:
        self.assertIn("'checkpoint' { Invoke-Checkpoint }", self.text)
        self.assertIn("'restore' { Invoke-Restore }", self.text)
        self.assertIn("function Invoke-Checkpoint", self.text)
        self.assertIn("function Invoke-Restore", self.text)

    def test_checkpoint_and_restore_use_the_ruled_file_names(self) -> None:
        self.assertIn("$CheckpointDbName = 'db.sql.gz'", self.text)
        self.assertIn("$CheckpointImagesName = 'images.tar.gz'", self.text)

    def test_restore_stops_web_and_starts_it_again(self) -> None:
        self.assertIn("'stop', 'web'", self.text)
        self.assertIn("'start', 'web'", self.text)

    def test_probe_schema_override_is_gone(self) -> None:
        self.assertNotIn("CIMWIKI_PROBE_SCHEMA", self.text)

    def test_down_composes_every_profile_so_the_bystander_goes(self) -> None:
        start = self.text.index("function Invoke-Down {")
        down = self.text[start:self.text.index("function Assert-StackUp {", start)]
        compose = "Invoke-ComposeRaw @('--profile', '*', 'down', '-v', '--rmi', 'local')"
        self.assertIn(compose, down)
        # The REG_PORT placeholder is set before the compose call and restored after it.
        self.assertLess(down.index("$env:REG_PORT = '1'"), down.index(compose))
        self.assertLess(down.index(compose), down.index("$env:REG_PORT = $savedPort"))

    def test_down_is_refused_with_a_compose_override(self) -> None:
        self.assertIn("if ($ComposeOverride -and $Command -ne 'up') { throw '-ComposeOverride is accepted only with up' }",
                      self.text)


class ComposeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _read(COMPOSE)

    def _web_block(self) -> str:
        start = self.text.index("\n  web:\n")
        end = self.text.index("\n  files:\n", start)
        return self.text[start:end]

    def test_flags_mount_is_writable_for_web(self) -> None:
        web = self._web_block()
        self.assertRegex(web, r"(?m)^\s*-\s*\./state/flags:/cimwiki/flags\s*$")
        self.assertNotRegex(web, r"(?m)^\s*-\s*\./state/flags:/cimwiki/flags:ro")

    def test_checkpoints_and_logs_are_mounted_for_web(self) -> None:
        web = self._web_block()
        self.assertRegex(web, r"(?m)^\s*-\s*\./state/checkpoints:/cimwiki/checkpoints\s*$")
        self.assertRegex(web, r"(?m)^\s*-\s*\./state/logs:/cimwiki/logs\s*$")

    def test_web_has_no_probe_schema_env(self) -> None:
        self.assertNotIn("CIMWIKI_PROBE_SCHEMA", self._web_block())
        self.assertNotIn("CIMWIKI_PROBE_SCHEMA", self.text)

    def test_bot_username_env_names_are_set(self) -> None:
        web = self._web_block()
        self.assertRegex(web, r'(?m)^\s*CIMWIKI_SYNC_BOT_USER: ".+"\s*$')
        self.assertRegex(web, r'(?m)^\s*CIMWIKI_IMPORT_BOT_USER: ".+"\s*$')

    def test_no_secret_values_in_bot_env(self) -> None:
        web = self._web_block()
        for line in web.splitlines():
            if "BOT_USER" in line:
                self.assertNotRegex(line.lower(), r"password|secret|token")


if __name__ == "__main__":
    unittest.main()
