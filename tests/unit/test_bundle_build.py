"""Tests for wikilib/bundle.py (LR-57): the bundle.json build from bundle/, its refusals, and
the check_layout refusal of a committed stack/release/bundle.json.

Each refusal builds a small tree in a temp folder, so the real bundle/ tree is only read.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

from wikilib import bundle
from wikilib.canonical import sha256_hex

ROOT = Path(__file__).resolve().parents[2]
REAL_BUNDLE = ROOT / "bundle"
INSTALL_RELEASE = ROOT / "stack" / "extensions" / "CimWikiGuard" / "maintenance" / "InstallRelease.php"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_layout", ROOT / "tools" / "ci" / "check_layout.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TreeCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "bundle"
        self.root.mkdir()

    def put(self, rel: str, data: bytes | str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)

    def refused(self, fragment: str) -> None:
        with self.assertRaises(bundle.BundleRefused) as ctx:
            bundle.build_bytes(self.root)
        self.assertIn(fragment, ctx.exception.reason)


class RealBundleTests(unittest.TestCase):
    def test_real_bundle_holds_exactly_the_shipped_pages(self) -> None:
        data = json.loads(bundle.build_bytes(REAL_BUNDLE).decode("utf-8"))
        self.assertEqual(set(data), {"pages"})
        self.assertEqual(set(data["pages"]), {
            "Module:ReviewMark",
            "Module:Provenance",
            "Module:TypeInfobox",
            "Module:Navbox",
            "Template:Reviewed",
            "Template:Provenance",
            "Template:AI-drafted",
            "Template:Infobox/Game system",
            "Template:Infobox/Policy and help",
            "Template:Navbox",
        })
        for title, rel in (("Module:ReviewMark", "Module/ReviewMark.lua"),
                           ("Module:Provenance", "Module/Provenance.lua"),
                           ("Module:TypeInfobox", "Module/TypeInfobox.lua"),
                           ("Module:Navbox", "Module/Navbox.lua"),
                           ("Template:Reviewed", "Template/Reviewed.wikitext"),
                           ("Template:Provenance", "Template/Provenance.wikitext"),
                           ("Template:AI-drafted", "Template/AI-drafted.wikitext"),
                           ("Template:Infobox/Game system", "Template/Infobox/Game_system.wikitext"),
                           ("Template:Infobox/Policy and help", "Template/Infobox/Policy_and_help.wikitext"),
                           ("Template:Navbox", "Template/Navbox.wikitext")):
            self.assertEqual(data["pages"][title], (REAL_BUNDLE / rel).read_bytes().decode("utf-8"))

    def test_building_twice_gives_identical_bytes_and_digest(self) -> None:
        first = bundle.build_bytes(REAL_BUNDLE)
        second = bundle.build_bytes(REAL_BUNDLE)
        self.assertEqual(first, second)
        self.assertEqual(sha256_hex(first), sha256_hex(second))


class BuildTests(TreeCase):
    def test_file_creation_order_does_not_change_bytes(self) -> None:
        self.put("Template/A.wikitext", "a\n")
        self.put("Module/B.lua", "return {}\n")
        self.put("MediaWiki/C.txt", "c\n")
        forward = bundle.build_bytes(self.root)

        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        other = Path(scratch.name) / "bundle"
        for rel, text in (("MediaWiki/C.txt", "c\n"), ("Module/B.lua", "return {}\n"),
                          ("Template/A.wikitext", "a\n")):
            path = other / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        self.assertEqual(forward, bundle.build_bytes(other))

    def test_mapping_covers_each_namespace_and_subpage_directory(self) -> None:
        self.put("Template/Infobox/Ship.wikitext", "t\n")
        self.put("Module/Util.lua", "m\n")
        self.put("MediaWiki/Notice.txt", "n\n")
        pages = json.loads(bundle.build_bytes(self.root))["pages"]
        self.assertEqual(pages, {"Template:Infobox/Ship": "t\n", "Module:Util": "m\n", "MediaWiki:Notice": "n\n"})

    def test_underscore_in_file_name_is_a_space(self) -> None:
        self.put("Template/Ship_Class.wikitext", "x")
        self.assertIn("Template:Ship Class", json.loads(bundle.build_bytes(self.root))["pages"])

    def test_empty_bundle_is_refused_unless_allowed(self) -> None:
        self.refused("holds no pages")
        data = json.loads(bundle.build_bytes(self.root, allow_empty=True))
        self.assertEqual(data, {"pages": {}})

    def test_main_writes_output_and_prints_digest(self) -> None:
        self.put("Template/Reviewed.wikitext", "x")
        out = Path(self.root.parent) / "out" / "bundle.json"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = bundle.main(["build", "--root", str(self.root), "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(out.read_bytes(), bundle.build_bytes(self.root))
        self.assertEqual(buffer.getvalue().strip(), sha256_hex(out.read_bytes()))


class RefusalTests(TreeCase):
    def test_other_top_level_directory_is_refused(self) -> None:
        self.put("Template/A.wikitext", "x")
        self.put("Record/B.wikitext", "x")
        self.refused("bundle/Record: top-level entry is not Template, Module or MediaWiki")

    def test_top_level_file_is_refused(self) -> None:
        self.put("Template/A.wikitext", "x")
        self.put("README.md", "x")
        self.refused("bundle/README.md: top-level entry")

    def test_wrong_extension_is_refused(self) -> None:
        self.put("Template/A.lua", "x")
        self.refused("Template/A.lua: extension is not .wikitext")

    def test_bare_extension_is_refused(self) -> None:
        self.put("Module/.lua", "x")
        self.refused("Module/.lua: extension is not .lua")

    def test_bom_is_refused(self) -> None:
        self.put("Template/A.wikitext", b"\xef\xbb\xbfx")
        self.refused("byte order mark")

    def test_nul_is_refused(self) -> None:
        self.put("Template/A.wikitext", b"x\x00y")
        self.refused("NUL byte")

    def test_crlf_is_refused(self) -> None:
        self.put("Module/A.lua", b"return 1\r\n")
        self.refused("CRLF")

    def test_invalid_utf8_is_refused(self) -> None:
        self.put("Template/A.wikitext", b"\xff\xfe\x80")
        self.refused("invalid UTF-8")

    def test_duplicate_title_after_normalization_is_refused(self) -> None:
        # "_" and " " are different file names that both map to one title.
        self.put("Template/Ship_Class.wikitext", "x")
        self.put("Template/Ship Class.wikitext", "y")
        with self.assertRaises(bundle.BundleRefused) as ctx:
            bundle.build_bytes(self.root)
        self.assertIn("both map to Template:Ship Class", ctx.exception.reason)

    def test_bad_escape_in_file_name_is_refused(self) -> None:
        self.put("Template/Bad%ZZ.wikitext", "x")
        self.refused("file name is not a valid title (path)")

    def test_reserved_character_in_file_name_is_refused(self) -> None:
        self.put("Template/Bad#Title.wikitext", "x")
        self.refused("file name is not a valid title (path)")

    def test_symlink_is_refused(self) -> None:
        target = Path(self.root.parent) / "elsewhere"
        target.mkdir()
        (target / "Linked.wikitext").write_text("x", encoding="utf-8")
        self.root.joinpath("Template").mkdir()
        try:
            os.symlink(target / "Linked.wikitext", self.root / "Template" / "Linked.wikitext")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks need a privilege this host does not grant")
        self.refused("symlink or junction")


class NamespaceAllowlistTests(unittest.TestCase):
    def test_allowlist_matches_install_release(self) -> None:
        text = INSTALL_RELEASE.read_text(encoding="utf-8")
        match = re.search(r"BUNDLE_NAMESPACES = \[([^\]]*)\]", text)
        self.assertIsNotNone(match, "BUNDLE_NAMESPACES not found in InstallRelease.php")
        php = set(re.findall(r"'([^']+)'", match.group(1)))
        self.assertEqual(set(bundle.NAMESPACE_EXTENSIONS), php)


class LayoutRefusalTests(unittest.TestCase):
    def test_committed_bundle_json_is_reported(self) -> None:
        checker = _load_checker()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "stack" / "release"
        target.mkdir(parents=True)
        (target / "bundle.json").write_text("{}\n", encoding="utf-8")
        found = checker.problems(Path(tmp.name))
        self.assertIn(
            "forbidden build output: stack/release/bundle.json (wikilib.bundle build writes it; never commit it)",
            found,
        )


if __name__ == "__main__":
    unittest.main()
