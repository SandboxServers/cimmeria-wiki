"""Static checks for the anti-abuse extensions (LR-13).

AbuseFilter, ConfirmEdit, Nuke, SpamBlacklist and TitleBlacklist ship inside the pinned mediawiki
image. The lock marks them bundled, so they have no fetch entry and no COPY line; their version is
the image digest. Nothing here runs Docker or touches a live stack.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "stack" / "versions.lock.json"
DOCKERFILE = ROOT / "stack" / "mediawiki" / "Dockerfile"

ANTI_ABUSE = ("AbuseFilter", "ConfirmEdit", "Nuke", "SpamBlacklist", "TitleBlacklist")
IMAGE_DIGEST = "sha256:88b61b3a523c170d60fd8770c632da393bf00d959c9fc4fb52ebf53bd8aaa115"


class AntiAbuseLockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.lock = json.loads(LOCK.read_text(encoding="utf-8"))

    def test_each_anti_abuse_extension_is_marked_bundled_true(self) -> None:
        for name in ANTI_ABUSE:
            with self.subTest(name=name):
                self.assertIs(self.lock["bundled_extensions"].get(name), True)

    def test_anti_abuse_extensions_have_no_fetch_entry(self) -> None:
        # A bundled name must not also be fetched and copied, or two copies would load.
        for name in ANTI_ABUSE:
            with self.subTest(name=name):
                self.assertNotIn(name, self.lock["extensions"])

    def test_lock_image_is_pinned_by_digest(self) -> None:
        self.assertEqual(self.lock["mediawiki_image"], f"mediawiki:1.47@{IMAGE_DIGEST}")
        self.assertEqual(self.lock["mediawiki_version"], "1.47.0")

    def test_fetched_extensions_are_pinned_to_full_commits(self) -> None:
        for name, ext in self.lock["extensions"].items():
            with self.subTest(name=name):
                self.assertRegex(ext["commit"], r"^[0-9a-f]{40}$")
                self.assertNotIn("latest", ext["repo"])

    def test_lock_has_no_floating_ref_text(self) -> None:
        text = LOCK.read_text(encoding="utf-8")
        for word in ("latest", "master", "main", "HEAD"):
            with self.subTest(word=word):
                self.assertIsNone(re.search(rf'"[^"]*\b{word}\b[^"]*"', text))


class AntiAbuseDockerfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = DOCKERFILE.read_text(encoding="utf-8")

    def test_from_line_matches_the_lock_digest(self) -> None:
        self.assertIn(f"FROM mediawiki:1.47@{IMAGE_DIGEST}", self.text)

    def test_each_anti_abuse_extension_is_named_in_the_bundled_comment(self) -> None:
        lines = self.text.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("# Bundled"))
        block = []
        for line in lines[start:]:
            if not line.startswith("#"):
                break
            block.append(line)
        comment = " ".join(block)
        for name in ANTI_ABUSE:
            with self.subTest(name=name):
                self.assertRegex(comment, rf"\b{name}\b")

    def test_no_copy_line_for_anti_abuse_extensions(self) -> None:
        for line in self.text.splitlines():
            if line.startswith("COPY"):
                for name in ANTI_ABUSE:
                    with self.subTest(line=line, name=name):
                        self.assertNotIn(name, line)

    def test_build_guard_tests_each_bundled_dir_in_one_run(self) -> None:
        start = self.text.index("RUN test -d /var/www/html/extensions/AbuseFilter")
        statement = self.text[start:].split("\n\n", 1)[0]
        # A failing test must fail the build, so no "||" may mask it.
        self.assertNotIn("||", statement)
        for name in ANTI_ABUSE:
            with self.subTest(name=name):
                self.assertIn(f"test -d /var/www/html/extensions/{name}", statement)

    def test_dockerfile_is_lf(self) -> None:
        self.assertNotIn(b"\r", DOCKERFILE.read_bytes())


if __name__ == "__main__":
    unittest.main()
