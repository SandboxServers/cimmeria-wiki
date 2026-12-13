"""Static check: the $wgCimWikiFence arrays in both LocalSettings files match the oracle (LR-11).

Project (4) and Help (12) are added to the ai-agent (publisher) fence only. The test stack and the
production settings must carry the same fence as tests/contract/rights_expectations.py. No stack,
no network, no Docker.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.contract.rights_expectations import FENCE

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = (
    ROOT / "stack" / "mediawiki" / "LocalSettings.php",
    ROOT / "stack" / "mediawiki" / "LocalSettings.prod.php",
)
FENCED_GROUP = re.compile(
    r"^\t'(import-bot|sync-bot|feedback-bot|ai-agent)' => \[ ([0-9, ]+) \],$", re.M
)


def _parse_fence(text: str) -> dict[str, frozenset[int]]:
    found: dict[str, frozenset[int]] = {}
    for group, body in FENCED_GROUP.findall(text):
        found[group] = frozenset(int(item) for item in body.split(",") if item.strip())
    return found


class FenceSettingsTest(unittest.TestCase):
    def test_each_settings_file_has_every_fenced_group_once(self) -> None:
        for path in SETTINGS:
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(len(FENCED_GROUP.findall(text)), 4)
                self.assertEqual(set(_parse_fence(text)), set(FENCE))

    def test_settings_fence_matches_the_oracle(self) -> None:
        for path in SETTINGS:
            with self.subTest(path=path.name):
                parsed = _parse_fence(path.read_text(encoding="utf-8"))
                for group, allowed in FENCE.items():
                    self.assertEqual(parsed[group], allowed, group)

    def test_ai_agent_fence_adds_project_and_help(self) -> None:
        for path in SETTINGS:
            with self.subTest(path=path.name):
                parsed = _parse_fence(path.read_text(encoding="utf-8"))
                self.assertLessEqual({4, 12}, parsed["ai-agent"])

    def test_no_other_fence_gains_project_or_help(self) -> None:
        for path in SETTINGS:
            with self.subTest(path=path.name):
                parsed = _parse_fence(path.read_text(encoding="utf-8"))
                for group in ("import-bot", "sync-bot", "feedback-bot"):
                    self.assertFalse({4, 12} & parsed[group], group)

    def test_templates_modules_and_mediawiki_stay_out_of_the_agent_fence(self) -> None:
        for path in SETTINGS:
            with self.subTest(path=path.name):
                parsed = _parse_fence(path.read_text(encoding="utf-8"))
                self.assertFalse({8, 10, 828} & parsed["ai-agent"])


if __name__ == "__main__":
    unittest.main()
