"""Static tests for the build step of stack/release/release.ps1 (WB-18b, local release only).

The script is read as text. The live build is proven by tests/contract/test_release_local.py.
Why the fallback exists: the digest form of the local web image did not build on the WB-18b host
(BuildKit tried docker.io for the index digest), so a failed digest build falls back to the local tag.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "stack" / "release" / "release.ps1"


def _pos(text: str, needle: str) -> int:
    index = text.find(needle)
    if index < 0:
        raise AssertionError(f"missing in release.ps1: {needle!r}")
    return index


class ReleaseBuildStaticTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = RELEASE.read_text(encoding="utf-8")
        start = self.text.index("function Invoke-Build {")
        end = self.text.index("function Get-ReleaseKeys {")
        self.build = self.text[start:end]

    def test_script_is_crlf(self) -> None:
        raw = RELEASE.read_bytes()
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))

    def test_digest_form_is_tried_first(self) -> None:
        first = _pos(self.build, "Invoke-Native 'docker' (Get-BuildArgs $base)")
        self.assertLess(first, _pos(self.build, '$buildFallback = "digest base'))

    def test_fallback_needs_a_failed_pinned_build_and_records_pinned_false(self) -> None:
        guard = _pos(self.build, "if (-not $basePinned) {")
        fallback = _pos(self.build, '$buildFallback = "digest base')
        self.assertLess(guard, fallback)
        retag = self.build.find("$base = $webImage", fallback)
        self.assertGreater(retag, fallback)
        self.assertIn("$basePinned = $false", self.build[retag:retag + 80])
        self.assertIn("base_fallback = $buildFallback", self.text)

    def test_failed_attempts_keep_their_output_in_build_log(self) -> None:
        self.assertIn("$buildLog = Join-Path $dir 'build.log'", self.build)
        self.assertLess(_pos(self.build, "Write-Utf8 $buildLog"), _pos(self.build, "if (-not $basePinned)"))
        self.assertIn("Add-Content -LiteralPath $buildLog", self.build)

    def test_tag_base_failure_still_throws(self) -> None:
        self.assertIn("with the digest and the tag base (output in build.log)", self.build)


if __name__ == "__main__":
    unittest.main()
