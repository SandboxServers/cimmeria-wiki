"""Tests for tools/release/check_promote.py (contract C10, WB-18a).

Each mismatch test changes one field and expects exactly one problem, so reverting that rule
makes its test fail. The CLI tests check exit codes and the status line.
"""

from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIGEST = "sha256:" + "d" * 64
COMMIT = "c" * 40


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "check_promote", ROOT / "tools" / "release" / "check_promote.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _load_checker()


def _manifest() -> dict:
    return {
        "release": "p0-local-v1",
        "created_at": "2026-12-06T10:00:00Z",
        "source_commit": COMMIT,
        "image": {"repository": "127.0.0.1:5000/cimwiki-release", "digest": DIGEST},
        "mediawiki": "1.47.0",
        "extensions": {"Moderation": "a" * 40},
        "bundle": {"sha256": "b" * 64, "path": "bundle.json"},
        "data_export": {"version": "v1", "sha256": "e" * 64, "path": "data-export.json"},
        "needs_update_php": False,
    }


def _labels() -> dict[str, str]:
    return {
        "org.cimwiki.bundle.sha256": "b" * 64,
        "org.cimwiki.data.sha256": "e" * 64,
        "org.cimwiki.data.version": "v1",
        "org.cimwiki.needs-update-php": "false",
        "org.cimwiki.source-commit": COMMIT,
    }


class ProblemsTest(unittest.TestCase):
    def test_matching_set_has_no_problems(self) -> None:
        self.assertEqual(checker.problems(_manifest(), DIGEST, _labels()), [])

    def test_digest_mismatch_is_one_problem(self) -> None:
        other = "sha256:" + "f" * 64
        found = checker.problems(_manifest(), other, _labels())
        self.assertEqual(len(found), 1)
        self.assertIn("digest", found[0])

    def test_bundle_label_mismatch_is_one_problem(self) -> None:
        labels = _labels()
        labels["org.cimwiki.bundle.sha256"] = "0" * 64
        found = checker.problems(_manifest(), DIGEST, labels)
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.bundle.sha256", found[0])

    def test_data_label_mismatch_is_one_problem(self) -> None:
        labels = _labels()
        labels["org.cimwiki.data.sha256"] = "0" * 64
        found = checker.problems(_manifest(), DIGEST, labels)
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.data.sha256", found[0])

    def test_needs_update_mismatch_is_one_problem(self) -> None:
        manifest = _manifest()
        manifest["needs_update_php"] = True
        found = checker.problems(manifest, DIGEST, _labels())
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.needs-update-php", found[0])

    def test_needs_update_true_label_matches_true_manifest(self) -> None:
        manifest = _manifest()
        manifest["needs_update_php"] = True
        labels = _labels()
        labels["org.cimwiki.needs-update-php"] = "true"
        self.assertEqual(checker.problems(manifest, DIGEST, labels), [])

    def test_non_bool_needs_update_is_one_explicit_problem(self) -> None:
        for value in ("true", 1, None):
            with self.subTest(value=value):
                manifest = _manifest()
                manifest["needs_update_php"] = value
                labels = _labels()
                labels["org.cimwiki.needs-update-php"] = "true"
                found = checker.problems(manifest, DIGEST, labels)
                self.assertEqual(len(found), 1)
                self.assertIn("needs_update_php", found[0])
                self.assertIn("boolean", found[0])

    def test_source_commit_mismatch_is_one_problem(self) -> None:
        labels = _labels()
        labels["org.cimwiki.source-commit"] = "9" * 40
        found = checker.problems(_manifest(), DIGEST, labels)
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.source-commit", found[0])

    def test_missing_label_is_a_problem(self) -> None:
        labels = _labels()
        del labels["org.cimwiki.bundle.sha256"]
        found = checker.problems(_manifest(), DIGEST, labels)
        self.assertEqual(len(found), 1)

    def test_repository_match_has_no_problem(self) -> None:
        found = checker.problems(_manifest(), DIGEST, _labels(), repository="127.0.0.1:5000/cimwiki-release")
        self.assertEqual(found, [])

    def test_repository_mismatch_is_one_problem(self) -> None:
        # The manifest names one registry; promote must target another.
        found = checker.problems(_manifest(), DIGEST, _labels(), repository="127.0.0.1:6000/cimwiki-release")
        self.assertEqual(len(found), 1)
        self.assertIn("repository", found[0])

    def test_repository_missing_from_manifest_is_a_problem(self) -> None:
        manifest = _manifest()
        del manifest["image"]["repository"]
        found = checker.problems(manifest, DIGEST, _labels(), repository="127.0.0.1:5000/cimwiki-release")
        self.assertEqual(len(found), 1)
        self.assertIn("repository", found[0])

    def test_non_object_manifest_is_a_problem(self) -> None:
        self.assertEqual(len(checker.problems([], DIGEST, _labels())), 1)

    def test_missing_on_both_sides_is_a_problem(self) -> None:
        # None == None must not pass: the manifest bundle and its label are both absent.
        manifest = _manifest()
        del manifest["bundle"]
        labels = _labels()
        del labels["org.cimwiki.bundle.sha256"]
        found = checker.problems(manifest, DIGEST, labels)
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.bundle.sha256", found[0])

    def test_null_source_commit_on_both_sides_is_a_problem(self) -> None:
        manifest = _manifest()
        manifest["source_commit"] = None
        labels = _labels()
        labels["org.cimwiki.source-commit"] = None
        found = checker.problems(manifest, DIGEST, labels)
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.source-commit", found[0])

    def test_empty_string_label_on_both_sides_is_a_problem(self) -> None:
        manifest = _manifest()
        manifest["data_export"]["sha256"] = ""
        labels = _labels()
        labels["org.cimwiki.data.sha256"] = ""
        found = checker.problems(manifest, DIGEST, labels)
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.data.sha256", found[0])

    def test_non_string_label_value_is_a_problem(self) -> None:
        labels = _labels()
        labels["org.cimwiki.bundle.sha256"] = None
        found = checker.problems(_manifest(), DIGEST, labels)
        self.assertEqual(len(found), 1)
        self.assertIn("org.cimwiki.bundle.sha256", found[0])

    def test_malformed_manifest_digest_is_a_problem(self) -> None:
        manifest = _manifest()
        manifest["image"]["digest"] = "sha256:" + "D" * 64
        found = checker.problems(manifest, "sha256:" + "D" * 64, _labels())
        self.assertTrue(any("is not sha256" in item for item in found), found)

    def test_malformed_registry_digest_is_a_problem(self) -> None:
        bad = "sha256:" + "d" * 63
        manifest = _manifest()
        manifest["image"]["digest"] = bad
        found = checker.problems(manifest, bad, _labels())
        self.assertTrue(any("is not sha256" in item for item in found), found)

    def test_digest_without_prefix_is_a_problem(self) -> None:
        bad = "d" * 64
        manifest = _manifest()
        manifest["image"]["digest"] = bad
        found = checker.problems(manifest, bad, _labels())
        self.assertTrue(found)


class CliTest(unittest.TestCase):
    def _run(self, manifest: dict, digest: str, labels: dict) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "m.json").write_text(json.dumps(manifest), encoding="utf-8")
            (root / "l.json").write_text(json.dumps(labels), encoding="utf-8")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = checker.main(["--manifest", str(root / "m.json"), "--digest", digest,
                                     "--labels-json", str(root / "l.json")])
            return code, buffer.getvalue()

    def test_cli_passes_with_matching_inputs(self) -> None:
        code, out = self._run(_manifest(), DIGEST, _labels())
        self.assertEqual(code, 0)
        self.assertIn("check_promote status=pass problems=0", out)

    def test_cli_repository_mismatch_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "m.json").write_text(json.dumps(_manifest()), encoding="utf-8")
            (root / "l.json").write_text(json.dumps(_labels()), encoding="utf-8")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = checker.main(["--manifest", str(root / "m.json"), "--digest", DIGEST,
                                     "--labels-json", str(root / "l.json"),
                                     "--repository", "127.0.0.1:6000/cimwiki-release"])
        self.assertEqual(code, 1)
        self.assertIn("check_promote status=fail problems=1", buffer.getvalue())

    def test_cli_fails_with_one_listed_problem(self) -> None:
        labels = _labels()
        labels["org.cimwiki.source-commit"] = "9" * 40
        code, out = self._run(_manifest(), DIGEST, labels)
        self.assertEqual(code, 1)
        self.assertIn("check_promote status=fail problems=1", out)


if __name__ == "__main__":
    unittest.main()
