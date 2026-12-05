"""Tests for tools/ci/check_evidence.py (WB-07, contract C5).

Each test builds a temp tree with evidence/ and checks it with problems(); the real tree is
only read by test_real_root_has_no_problems.
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from wikilib.evidence import write_evidence

ROOT = Path(__file__).resolve().parents[2]
STACK = {
    "mediawiki": "1.43.0",
    "images": {"web": "sha256:" + "a" * 64},
    "extensions": {"Moderation": "a" * 40},
    "database": "mariadb:11.4@sha256:" + "b" * 64,
    "config_hash": "sha256:" + "c" * 64,
    "overlays": [],
}


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "check_evidence", ROOT / "tools" / "ci" / "check_evidence.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _load_checker()


class CheckEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "evidence" / "p0").mkdir(parents=True)
        (self.root / "evidence" / "gates").mkdir(parents=True)

    def _good_p0(self) -> Path:
        return write_evidence(
            self.root, "p0", "good-check", "pass",
            [{"name": "n", "expected": "a", "actual": "a", "ok": True}], STACK, "",
        )

    def _rewrite(self, path: Path, **changes: object) -> None:
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc.update(changes)
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def test_good_p0_file_has_no_problems(self) -> None:
        self._good_p0()
        self.assertEqual(checker.problems(self.root), [])

    def test_p0_file_with_prototype_false_has_one_problem(self) -> None:
        path = self._good_p0()
        self._rewrite(path, prototype=False)
        found = checker.problems(self.root)
        self.assertEqual(len(found), 1, found)
        self.assertIn("prototype", found[0])

    def test_gates_file_with_prototype_true_has_one_problem(self) -> None:
        gate = self.root / "evidence" / "gates" / "release-one.json"
        gate.write_text(
            json.dumps({"prototype": True, "manifest_digest": "sha256:" + "d" * 64}) + "\n",
            encoding="utf-8",
        )
        found = checker.problems(self.root)
        self.assertEqual(len(found), 1, found)
        self.assertIn("prototype", found[0])

    def test_gates_file_without_digest_is_reported(self) -> None:
        gate = self.root / "evidence" / "gates" / "release-two.json"
        gate.write_text(json.dumps({"prototype": False, "manifest_digest": ""}) + "\n",
                        encoding="utf-8")
        found = checker.problems(self.root)
        self.assertEqual(len(found), 1, found)
        self.assertIn("manifest_digest", found[0])

    def test_unexpected_file_is_reported(self) -> None:
        (self.root / "evidence" / "p0" / "notes.txt").write_text("x\n", encoding="utf-8")
        found = checker.problems(self.root)
        self.assertEqual(len(found), 1, found)
        self.assertIn("notes.txt", found[0])

    def test_tier_mismatch_is_reported(self) -> None:
        path = self._good_p0()
        self._rewrite(path, tier="p1")
        found = checker.problems(self.root)
        self.assertEqual(len(found), 1, found)

    def test_real_root_has_no_problems(self) -> None:
        self.assertEqual(checker.problems(ROOT), [])


if __name__ == "__main__":
    unittest.main()
