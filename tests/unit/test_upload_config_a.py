"""Static checks for the WB-14 piece A upload configuration (a).

PHP is not run here (no interpreter on the test path, no Docker). These tests read the
overlay and the ModerationIntercept handler and check the lines the hypothesis depends on.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "stack" / "overlays" / "p0-upload-a.php"
HANDLER = ROOT / "stack" / "extensions" / "CimWikiGuard" / "includes" / "UploadOnlyModeration.php"
SKIP_GROUPS = ("trusted", "moderator", "sysop", "import-bot", "sync-bot")


class OverlayAConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = OVERLAY.read_text(encoding="utf-8")

    def test_moderation_is_enabled(self) -> None:
        self.assertIn("$wgModerationEnable = true;", self.text)

    def test_breaker_flag_path_drives_edit_moderation(self) -> None:
        self.assertIn("$wgCimWikiModerateEdits = file_exists( '/cimwiki/flags/breaker' );", self.text)

    def test_skip_moderation_granted_to_the_five_groups(self) -> None:
        self.assertIn("['skip-moderation'] = true;", self.text)
        listed = "[ " + ", ".join(f"'{group}'" for group in SKIP_GROUPS) + " ]"
        self.assertIn(listed, self.text)

    def test_no_secret_or_literal_address(self) -> None:
        self.assertNotIn("password", self.text.lower())
        self.assertIsNone(re.search(r"\d{1,3}(\.\d{1,3}){3}", self.text))


class UploadOnlyModerationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = HANDLER.read_text(encoding="utf-8")

    def test_handler_reads_the_edit_switch(self) -> None:
        self.assertIn("global $wgCimWikiModerateEdits;", self.text)
        self.assertIn("return (bool)( $wgCimWikiModerateEdits ?? false );", self.text)

    def test_handler_is_not_the_stub(self) -> None:
        self.assertNotIn("Always true in the stub", self.text)
        self.assertNotIn("WB-09 stub", self.text)


if __name__ == "__main__":
    unittest.main()