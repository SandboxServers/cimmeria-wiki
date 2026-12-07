"""Static test for the ai-agent grants in stack/mediawiki/LocalSettings.php (WB-11b ruling 3).

ai-agent gets noratelimit and never the bot flag. The live burst case (test_ai_label.py case 6)
cannot show the noratelimit grant: LocalSettings sets $wgRateLimits to an empty array when the
server is on loopback, so no rate limit applies there and removing the grant would still pass
live. This unit test is therefore the guard for the grant itself. No stack, no network.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL_SETTINGS = ROOT / "stack" / "mediawiki" / "LocalSettings.php"

NORATELIMIT_GRANT = re.compile(r"^\$wgGroupPermissions\['ai-agent'\]\['noratelimit'\]\s*=\s*true;", re.M)
AI_AGENT_BOT_GRANT = re.compile(r"\$wgGroupPermissions\['ai-agent'\]\['bot'\]")


class AiAgentGrantsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = LOCAL_SETTINGS.read_text(encoding="utf-8")

    def test_ai_agent_has_noratelimit(self) -> None:
        self.assertRegex(self.text, NORATELIMIT_GRANT)

    def test_ai_agent_lacks_bot_flag(self) -> None:
        self.assertNotRegex(self.text, AI_AGENT_BOT_GRANT)


LOAD_VECTOR = re.compile(r"^wfLoadSkin\( 'Vector' \);", re.M)
DEFAULT_VECTOR_2022 = re.compile(r"^\$wgDefaultSkin = 'vector-2022';", re.M)
LOAD_CIMWIKIGUARD = re.compile(r"^wfLoadExtension\( 'CimWikiGuard' \);", re.M)


class BaseSkinTest(unittest.TestCase):
    """Static check: the base LocalSettings loads Vector and defaults to vector-2022 (after the extensions)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = LOCAL_SETTINGS.read_text(encoding="utf-8")

    def test_base_loads_vector(self) -> None:
        self.assertRegex(self.text, LOAD_VECTOR)

    def test_base_defaults_to_vector_2022(self) -> None:
        self.assertRegex(self.text, DEFAULT_VECTOR_2022)

    def test_skin_is_loaded_after_cimwikiguard(self) -> None:
        guard = LOAD_CIMWIKIGUARD.search(self.text)
        vector = LOAD_VECTOR.search(self.text)
        self.assertIsNotNone(guard)
        self.assertIsNotNone(vector)
        self.assertGreater(vector.start(), guard.start())


ARTICLE_PATH = re.compile(r"^\$wgArticlePath = '/\$1';", re.M)


class ArticlePathTest(unittest.TestCase):
    """Static check: pretty URLs. The public proxy rewrites non-file paths to /index.php."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = LOCAL_SETTINGS.read_text(encoding="utf-8")

    def test_article_path_is_pretty(self) -> None:
        self.assertRegex(self.text, ARTICLE_PATH)

    def test_script_path_unchanged(self) -> None:
        self.assertRegex(self.text, re.compile(r"^\$wgScriptPath = '';", re.M))


if __name__ == "__main__":
    unittest.main()
