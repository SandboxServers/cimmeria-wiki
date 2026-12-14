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

    def test_registry_down_without_registry_env_still_composes_down(self) -> None:
        start = self.text.index("function Invoke-RegistryDown {")
        down = self.text[start:self.text.index("function Invoke-Build {")]
        # No registry.env: the project is still composed down, with REG_PORT set for that process only.
        self.assertIn("if (Test-Path -LiteralPath $RegEnvPath -PathType Leaf) {", down)
        self.assertIn("'-p', $RegProject, '-f', $RegCompose, 'down', '-v'", down)
        self.assertNotIn("nothing to compose down", down)
        compose = "'-f', $RegCompose, 'down', '-v'"
        self.assertLess(_pos(down, "$env:REG_PORT = '1'"), _pos(down, compose))
        self.assertLess(_pos(down, compose), _pos(down, "$env:REG_PORT = $savedPort"))
        self.assertIn("throw \"docker compose down failed for the registry", down)


class ReleasePinnedStaticTest(unittest.TestCase):
    """WB-19a: make copies pinned from build.json; promote waives the pinned rule only with -LocalOnly."""

    def setUp(self) -> None:
        self.text = RELEASE.read_text(encoding="utf-8")
        self.make = self.text[self.text.index("function Invoke-Make {"):self.text.index("function Invoke-Promote {")]
        self.promote = self.text[self.text.index("function Invoke-Promote {"):self.text.index("try {\n    if ($Command")]

    def test_make_copies_pinned_from_build_json(self) -> None:
        self.assertIn('"pinned=$(([string]$build.pinned).ToLowerInvariant())"', self.make)
        self.assertIn("$build.pinned -isnot [bool]", self.make)
        # The throw comes before the manifest build, so no manifest is written.
        self.assertLess(_pos(self.make, "$build.pinned -isnot [bool]"), _pos(self.make, "$argv = @('-m', 'wikilib.manifest'"))

    def test_local_only_is_a_switch_on_the_script(self) -> None:
        self.assertIn("[switch]$LocalOnly", self.text)

    def test_promote_adds_local_only_only_inside_the_branch_after_loopback_check(self) -> None:
        self.assertEqual(self.text.count("--local-only"), 1)
        branch = _pos(self.promote, "if ($LocalOnly) {")
        loopback = _pos(self.promote, "-notmatch '^(127")
        add = _pos(self.promote, "$checkArgs += '--local-only'")
        self.assertLess(branch, loopback)
        self.assertLess(loopback, add)
        self.assertIn("throw \"promote refused for ${Version}: -LocalOnly needs a loopback target", self.promote)
        self.assertLess(add, _pos(self.promote, "$checked = Invoke-Py $checkArgs"))

    def test_promote_without_local_only_never_passes_the_flag(self) -> None:
        self.assertNotIn("--local-only", self.text[:self.text.index("function Invoke-Promote {")])
        self.assertNotIn("$checkArgs += '--local-only'", self.promote[:self.promote.index("if ($LocalOnly) {")])


IMAGE_WORKFLOW = ROOT / ".github" / "workflows" / "image.yml"


class ImageBundleStaticTest(unittest.TestCase):
    """LR-57: image.yml builds bundle.json with wikilib.bundle and never reads a committed copy."""

    def setUp(self) -> None:
        self.text = IMAGE_WORKFLOW.read_text(encoding="utf-8")
        start = self.text.index("- name: Stage release layer")
        self.stage = self.text[start:self.text.index("- name: Build and push release layer by digest")]

    def test_stage_step_calls_the_bundle_build(self) -> None:
        self.assertEqual(self.text.count("wikilib.bundle build"), 1)
        self.assertIn('bundle_sha=$(PYTHONPATH=. python3 -m wikilib.bundle build --out "$stage/bundle.json")', self.stage)

    def test_workflow_never_reads_a_committed_bundle(self) -> None:
        self.assertNotIn("stack/release/bundle.json", self.text)
        self.assertNotIn("canonical_bytes({\"pages\"", self.text)

    def test_printed_digest_is_passed_as_bundle_sha256(self) -> None:
        self.assertIn('echo "bundle_sha=$bundle_sha"', self.stage)
        self.assertIn("BUNDLE_SHA256=${{ steps.stage.outputs.bundle_sha }}", self.text)


if __name__ == "__main__":
    unittest.main()
