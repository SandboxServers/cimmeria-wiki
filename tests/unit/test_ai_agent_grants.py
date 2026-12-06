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


if __name__ == "__main__":
    unittest.main()
