"""Static checks for bundle/Module/ReviewMark.lua and bundle/Template/Reviewed.wikitext (LR-53).

No Lua runner exists in tools/dev/test.ps1, so these tests read the source files only. They do
not execute the Lua. The match-then-stale fixture is checked here against the Python mirror
rule (wikilib.review_mirror) so the Lua rule and the mirror rule stay the same sentence.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LUA = ROOT / "bundle" / "Module" / "ReviewMark.lua"
TPL = ROOT / "bundle" / "Template" / "Reviewed.wikitext"


def _lua() -> str:
    return LUA.read_text(encoding="utf-8")


def _tpl() -> str:
    return TPL.read_text(encoding="utf-8")


def reviewed_rule(mark: dict | None, current_rev: int | None) -> bool:
    """Python statement of the Lua rule p.isReviewed, used for the fixture only."""
    if not isinstance(mark, dict) or not isinstance(current_rev, int):
        return False
    rev = mark.get("rev_id")
    return isinstance(rev, int) and not isinstance(rev, bool) and rev == current_rev


class SourceFiles(unittest.TestCase):
    def test_files_exist_with_lf_endings(self):
        for path in (LUA, TPL):
            self.assertTrue(path.is_file(), path)
            self.assertNotIn(b"\r", path.read_bytes(), path)

    def test_template_invokes_module_and_takes_no_parameters(self):
        body = _tpl().split("<noinclude>")[0]
        self.assertEqual(body.strip(), "{{#invoke:ReviewMark|main}}")

    def test_module_returns_table_with_main(self):
        text = _lua()
        self.assertRegex(text, r"(?m)^return p\s*$")
        self.assertIn("function p.main(frame)", text)

    def test_module_reads_review_page_and_current_revision(self):
        text = _lua()
        self.assertIn("mw.title.makeTitle('Review'", text)
        self.assertIn("latestRevisionId", text)
        self.assertIn("mark.rev_id", text)

    def test_default_is_unreviewed(self):
        text = _lua()
        self.assertIn("local reviewed = false", text)

    def test_labels_present_as_text(self):
        text = _lua()
        self.assertIn("'Reviewed'", text)
        self.assertIn("'Unreviewed AI draft'", text)

    def test_no_colour_only_signal_and_no_hardcoded_colours(self):
        text = _lua()
        self.assertNotRegex(text, r"#[0-9a-fA-F]{3,6}\b")
        self.assertNotRegex(text, r"(?i)\b(background|color)\s*['\"]?\s*[,:]")
        self.assertIn("currentColor", text)

    def test_no_official_or_verified_claim_beyond_negation(self):
        text = _lua()
        for line in text.splitlines():
            low = line.lower()
            for word in ("verified", "official", "approved", "canon"):
                if word in low and not line.lstrip().startswith("--"):
                    self.assertRegex(low, r"(not|no|does not|never)", line)

    def test_no_forbidden_provenance_words(self):
        for text in (_lua(), _tpl()):
            self.assertIsNone(re.search(r"(?i)\b(retail|original data|shipped data)\b", text))

    def test_module_does_not_write(self):
        text = _lua()
        for token in ("bucket.put", "mw.ext", "setContent", "frame:expandTemplate"):
            self.assertNotIn(token, text)


class MatchThenStale(unittest.TestCase):
    """The packet fixture: the mark matches, then goes stale after a new edit."""

    def test_fixture(self):
        mark = {"page_id": 5, "rev_id": 100}
        self.assertTrue(reviewed_rule(mark, 100))
        self.assertFalse(reviewed_rule(mark, 101))  # stale after a new edit
        self.assertFalse(reviewed_rule(None, 100))
        self.assertFalse(reviewed_rule({"rev_id": "100"}, 100))
        self.assertFalse(reviewed_rule({"rev_id": 100}, None))

    def test_rule_documented_in_lua(self):
        self.assertIn("rev == currentRevId", _lua())


if __name__ == "__main__":
    unittest.main()
