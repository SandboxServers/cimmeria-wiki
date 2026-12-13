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


def _func_body(text: str, signature: str) -> list[str]:
    """Stripped non-comment, non-blank lines of a top-level Lua function body."""
    m = re.search(r"(?ms)^function " + re.escape(signature) + r"\s*$(.*?)^end\s*$", text)
    assert m, signature
    lines = [ln.strip() for ln in m.group(1).splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("--")]


def _whole(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v % 1 == 0


def reviewed_rule(mark: dict | None, current_rev: int | None, current_page: int | None = None) -> bool:
    """Python statement of the Lua rule p.isReviewed, used for the fixture only.

    The Lua itself is unexecuted: no Lua runner exists yet and adding one is a pending infra
    decision. These tests pin the Lua text and the Python statement of the rule, not Lua behaviour.
    """
    if not isinstance(mark, dict) or not isinstance(current_rev, int):
        return False
    rev = mark.get("rev_id")
    if not _whole(rev):
        return False
    if "page_id" in mark and mark["page_id"] is not None:
        pid = mark["page_id"]
        if not _whole(pid) or pid != current_page:
            return False
    return rev == current_rev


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

    def test_is_reviewed_body_is_exact(self):
        # Exact ordered statements: reversing a comparison or adding a true return fails.
        expected = [
            "if type(mark) ~= 'table' or type(currentRevId) ~= 'number' then",
            "return false",
            "end",
            "local rev = mark.rev_id",
            "if type(rev) ~= 'number' or rev % 1 ~= 0 then",
            "return false",
            "end",
            "local pid = mark.page_id",
            "if pid ~= nil then",
            "if type(pid) ~= 'number' or pid % 1 ~= 0 or pid ~= currentPageId then",
            "return false",
            "end",
            "end",
            "return rev == currentRevId",
        ]
        self.assertEqual(_func_body(_lua(), "p.isReviewed(mark, currentRevId, currentPageId)"), expected)

    def test_decode_body_is_exact(self):
        expected = [
            "if type(text) ~= 'string' or text == '' then",
            "return nil",
            "end",
            "local ok, value = pcall(mw.text.jsonDecode, text)",
            "if ok and type(value) == 'table' then",
            "return value",
            "end",
            "return nil",
        ]
        self.assertEqual(_func_body(_lua(), "p.decode(text)"), expected)

    def test_main_defaults_to_unreviewed_and_passes_page_id(self):
        text = _lua()
        self.assertIn("local reviewed = false", text)
        self.assertIn("p.isReviewed(p.decode(text), title.latestRevisionId, title.id)", text)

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
                    self.assertRegex(low, r"\b(not|no|never)\b|\bdoes not\b", line)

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
        self.assertTrue(reviewed_rule(mark, 100, 5))
        self.assertFalse(reviewed_rule(mark, 101, 5))  # stale after a new edit
        self.assertFalse(reviewed_rule(None, 100))
        self.assertFalse(reviewed_rule({"rev_id": "100"}, 100))
        self.assertFalse(reviewed_rule({"rev_id": 100}, None))

    def test_page_id_rule_python(self):
        self.assertFalse(reviewed_rule({"page_id": 6, "rev_id": 100}, 100, 5))  # copied mark
        self.assertFalse(reviewed_rule({"page_id": "5", "rev_id": 100}, 100, 5))
        self.assertFalse(reviewed_rule({"page_id": 5.5, "rev_id": 100}, 100, 5))
        self.assertTrue(reviewed_rule({"rev_id": 100}, 100, 5))  # no page_id: rev_id only
        self.assertTrue(reviewed_rule({"rev_id": 100}, 100))

    def test_page_id_rule_in_lua_text(self):
        text = _lua()
        self.assertIn("pid ~= currentPageId", text)
        self.assertIn("if pid ~= nil then", text)
        self.assertIn("title.id)", text)

    def test_rule_documented_in_lua(self):
        self.assertIn("rev == currentRevId", _lua())

    def test_template_states_trust_assumption(self):
        low = _tpl().lower()
        for needle in ("trust assumption", "page_id", "rev_sha256", "to be verified in a contract run"):
            self.assertIn(needle, low)


if __name__ == "__main__":
    unittest.main()
