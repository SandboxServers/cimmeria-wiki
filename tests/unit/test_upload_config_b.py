"""Static checks for the WB-15 upload configuration (b).

PHP is not run here (no interpreter on the test path, no Docker). These tests read the overlay,
the README register and the contract test, and check the lines configuration (b) depends on.
Reverting the overlay to configuration (a), or deleting it, fails these tests.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "stack" / "overlays" / "p0-upload-b.php"
README = ROOT / "stack" / "overlays" / "README.md"
CONTRACT = ROOT / "tests" / "contract" / "test_upload_config_b.py"
SKIP_GROUPS = ("trusted", "moderator", "sysop", "import-bot", "sync-bot")
SCOPE_LINE = "$wgModerationOnlyInNamespaces = file_exists( '/cimwiki/flags/breaker' ) ? [] : [ NS_FILE ];"


class OverlayBConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = OVERLAY.read_text(encoding="utf-8")

    def test_moderation_is_enabled(self) -> None:
        self.assertIn("$wgModerationEnable = true;", self.text)

    def test_moderation_is_scoped_to_file_namespace_with_breaker_widening(self) -> None:
        self.assertIn(SCOPE_LINE, self.text)

    def test_handler_switch_is_on_for_every_request(self) -> None:
        self.assertIn("$wgCimWikiModerateEdits = true;", self.text)
        self.assertNotIn("file_exists( '/cimwiki/flags/breaker' );\n", self.text)

    def test_skip_moderation_granted_to_the_five_groups(self) -> None:
        self.assertIn("['skip-moderation'] = true;", self.text)
        listed = "[ " + ", ".join(f"'{group}'" for group in SKIP_GROUPS) + " ]"
        self.assertIn(listed, self.text)

    def test_basic_grant_carries_moderation_for_u7(self) -> None:
        self.assertIn("$wgGrantPermissions['basic']['moderation'] = true;", self.text)

    def test_no_secret_or_literal_address(self) -> None:
        self.assertNotIn("password", self.text.lower())
        self.assertIsNone(re.search(r"\d{1,3}(\.\d{1,3}){3}", self.text))


class OverlayBRegisterTests(unittest.TestCase):
    def test_readme_registers_the_overlay(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^p0-upload-b\.php: WB-15 ")


class ContractBTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = CONTRACT.read_text(encoding="utf-8")

    def test_config_is_b_and_reuses_the_shared_suite(self) -> None:
        self.assertIn('CONFIG = "b"', self.text)
        self.assertIn("UploadSuite, ContractTest", self.text)

    def test_u9_case_is_present(self) -> None:
        self.assertIn("def test_u9_", self.text)


if __name__ == "__main__":
    unittest.main()
