"""Tests for wikilib/page_files.py (LR-74, spec sections 2.1, 2.2 and 4 items 1 to 3). No network.

Each test targets one rule, so reverting that rule makes the named test fail.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from wikilib.page_files import (
    DENIED_NAMESPACES,
    PageRefused,
    decode_component,
    encode_component,
    load_page,
    locate,
    read_sidecar,
    title_from_parts,
)

COMMIT = "a" * 40
SOURCE = {"repo": "cimmeria", "commit": COMMIT, "path": "docs/notes.md", "tier": "Emulator behaviour"}
GOOD = {"title": "Project:Contact", "base_revid": None, "sources": []}


class TempPages(unittest.TestCase):
    """A throwaway pages root under a temporary directory."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "pages"
        self.root.mkdir()

    def write(self, rel: str, data: str | bytes) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path


class MappingTest(TempPages):
    def test_round_trip_for_main_namespaced_subpage_spaces_and_escapes(self) -> None:
        cases = {
            "Main/Front_page.wiki": "Front page",
            "Project/Terms_of_use.wiki": "Project:Terms of use",
            "Project/Sub/Page.wiki": "Project:Sub/Page",
            "Main/Why%3F.wiki": "Why?",
            "Main/Ratio_100%25.wiki": "Ratio 100%",
            "Project/Note%3A_x.wiki": "Project:Note: x",
        }
        for rel, want in cases.items():
            with self.subTest(rel=rel):
                self.write(rel, "Text\n")
                _, title = locate(self.root / rel, self.root)
                self.assertEqual(title, want)

    def test_encode_then_decode_restores_each_reserved_character(self) -> None:
        for literal in ("Why?", "100%", "a:b*c", 'q"x', "<a>|", "Note: x"):
            with self.subTest(literal=literal):
                self.assertEqual(decode_component(encode_component(literal)), literal)

    def test_literal_percent_maps_only_through_the_25_escape(self) -> None:
        self.assertEqual(decode_component("100%25"), "100%")
        self.assertEqual(encode_component("100%"), "100%25")


class RefusalTest(TempPages):
    def test_dot_dot_traversal_is_refused(self) -> None:
        self.write("Project/Contact.wiki", "Text\n")
        with self.assertRaises(PageRefused) as caught:
            locate(os.path.join(str(self.root), "Project", "..", "Main", "X.wiki"), self.root)
        self.assertEqual(caught.exception.reason, "path")

    def test_absolute_path_outside_pages_is_refused(self) -> None:
        outside = self.tmp / "Project" / "Contact.wiki"
        outside.parent.mkdir()
        outside.write_text("Text\n", encoding="utf-8")
        with self.assertRaises(PageRefused) as caught:
            locate(outside, self.root)
        self.assertEqual(caught.exception.reason, "path")

    def test_symlinked_file_is_refused(self) -> None:
        self.write("Project/Real.wiki", "Text\n")
        link = self.root / "Project" / "Link.wiki"
        try:
            os.symlink(self.root / "Project" / "Real.wiki", link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(PageRefused) as caught:
            locate(link, self.root)
        self.assertEqual(caught.exception.reason, "path")

    def test_symlinked_directory_is_refused(self) -> None:
        self.write("Other/X.wiki", "Text\n")
        try:
            os.symlink(self.root / "Other", self.root / "Project", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(PageRefused) as caught:
            locate(self.root / "Project" / "X.wiki", self.root)
        self.assertEqual(caught.exception.reason, "path")

    def test_wiki_md_name_is_refused(self) -> None:
        self.write("Project/Foo.wiki.md", "Text\n")
        with self.assertRaises(PageRefused) as caught:
            locate(self.root / "Project" / "Foo.wiki.md", self.root)
        self.assertEqual(caught.exception.reason, "path")

    def test_stray_percent_escape_is_refused(self) -> None:
        for name in ("A%41.wiki", "100%.wiki", "A%2G.wiki"):
            with self.subTest(name=name):
                with self.assertRaises(PageRefused) as caught:
                    title_from_parts(("Main", name))
                self.assertEqual(caught.exception.reason, "path")

    def test_lowercase_percent_escape_is_refused(self) -> None:
        for name in ("Why%3f.wiki", "Note%3a.wiki", "A%2a.wiki"):
            with self.subTest(name=name):
                with self.assertRaises(PageRefused) as caught:
                    title_from_parts(("Main", name))
                self.assertEqual(caught.exception.reason, "path")
        with self.assertRaises(PageRefused):
            decode_component("%25%3a")

    def test_raw_reserved_characters_are_refused(self) -> None:
        for name in ('a:b.wiki', "why?.wiki", "a*b.wiki", 'q"x.wiki', "<a>.wiki", "a|b.wiki"):
            with self.subTest(name=name):
                with self.assertRaises(PageRefused) as caught:
                    title_from_parts(("Main", name))
                self.assertEqual(caught.exception.reason, "path")

    def test_mediawiki_illegal_title_characters_are_refused(self) -> None:
        for name in ("a#b.wiki", "a[b.wiki", "a]b.wiki", "a{b.wiki", "a}b.wiki", "a%23b.wiki"):
            with self.subTest(name=name):
                with self.assertRaises(PageRefused) as caught:
                    title_from_parts(("Project", name))
                self.assertEqual(caught.exception.reason, "path")

    def test_colon_under_main_is_refused_as_namespace(self) -> None:
        with self.assertRaises(PageRefused) as caught:
            title_from_parts(("Main", "Project%3AX.wiki"))
        self.assertEqual(caught.exception.reason, "namespace")

    def test_every_denylisted_namespace_is_refused(self) -> None:
        self.assertIn("template talk", DENIED_NAMESPACES)
        for name in sorted(DENIED_NAMESPACES):
            with self.subTest(namespace=name):
                with self.assertRaises(PageRefused) as caught:
                    title_from_parts((name.replace(" ", "_"), "X.wiki"))
                self.assertEqual(caught.exception.reason, "namespace")


class SidecarTest(TempPages):
    def _refused(self, text: str) -> str:
        page = self.write("Project/Contact.wiki", "Text\n")
        self.write("Project/Contact.json", text)
        with self.assertRaises(PageRefused) as caught:
            read_sidecar(page)
        return caught.exception.reason

    def _with(self, **changes: object) -> str:
        return json.dumps({**GOOD, **changes})

    def test_valid_sidecar_parses_with_sources_and_hash(self) -> None:
        sha = "b" * 64
        page = self.write("Project/Contact.wiki", "Text\n")
        self.write("Project/Contact.json", json.dumps({
            "title": "Project:Contact", "base_revid": 101, "sources": [SOURCE], "expected_sha256": sha}))
        side = read_sidecar(page)
        self.assertEqual((side.base_revid, side.expected_sha256), (101, sha))
        self.assertEqual(side.sources[0]["tier"], "Emulator behaviour")

    def test_unknown_approval_keys_are_refused_by_schema(self) -> None:
        for key in ("approved", "approval", "signature", "reviewer"):
            with self.subTest(key=key):
                self.assertEqual(self._refused(self._with(**{key: True})), "sidecar")

    def test_duplicate_key_is_refused(self) -> None:
        text = '{"title": "Project:Contact", "title": "Project:Contact", "base_revid": null, "sources": []}'
        self.assertEqual(self._refused(text), "sidecar")

    def test_nan_is_refused(self) -> None:
        text = '{"title": "Project:Contact", "base_revid": NaN, "sources": []}'
        self.assertEqual(self._refused(text), "sidecar")

    def test_bad_base_revid_values_are_refused(self) -> None:
        for value in (0, -1, "5", 1.5, True):
            with self.subTest(value=value):
                self.assertEqual(self._refused(self._with(base_revid=value)), "sidecar")

    def test_bad_expected_sha256_is_refused(self) -> None:
        for value in ("A" * 64, "a" * 63):
            with self.subTest(value=value):
                self.assertEqual(self._refused(self._with(expected_sha256=value)), "sidecar")

    def test_bad_tier_is_refused(self) -> None:
        source = {**SOURCE, "tier": "Official canon"}
        self.assertEqual(self._refused(self._with(sources=[source])), "sidecar")

    def test_commit_not_40_hex_is_refused(self) -> None:
        for value in ("a" * 39, "G" * 40):
            with self.subTest(value=value):
                source = {**SOURCE, "commit": value}
                self.assertEqual(self._refused(self._with(sources=[source])), "sidecar")

    def test_missing_required_key_is_refused(self) -> None:
        self.assertEqual(self._refused('{"title": "Project:Contact", "base_revid": null}'), "sidecar")


class TitleCheckTest(TempPages):
    def test_sidecar_title_must_match_the_mapped_path(self) -> None:
        self.write("Project/Contact.wiki", "Text\n")
        self.write("Project/Contact.json", json.dumps({**GOOD, "title": "Project:Other"}))
        with self.assertRaises(PageRefused) as caught:
            load_page(self.root / "Project" / "Contact.wiki", self.root)
        self.assertEqual(caught.exception.reason, "title")

    def test_namespace_directory_that_does_not_match_the_title_is_refused(self) -> None:
        self.write("Project/Contact.wiki", "Text\n")
        self.write("Project/Contact.json", json.dumps({**GOOD, "title": "Agent:Contact"}))
        with self.assertRaises(PageRefused) as caught:
            load_page(self.root / "Project" / "Contact.wiki", self.root)
        self.assertEqual(caught.exception.reason, "title")

    def test_underscore_and_first_letter_case_are_not_a_mismatch(self) -> None:
        self.write("Project/Terms_of_use.wiki", "Text\n")
        self.write("Project/Terms_of_use.json", json.dumps({**GOOD, "title": "project:Terms of use"}))
        page = load_page(self.root / "Project" / "Terms_of_use.wiki", self.root)
        self.assertEqual(page.title, "project:Terms of use")


if __name__ == "__main__":
    unittest.main()
