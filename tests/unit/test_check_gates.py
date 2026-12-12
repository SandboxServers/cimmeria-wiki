"""Tests for tools/ci/check_gates.py (LR-45)."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIGEST = "sha256:" + "a" * 64
CONFIG = "sha256:" + "c" * 64


def _load():
    spec = importlib.util.spec_from_file_location("check_gates", ROOT / "tools" / "ci" / "check_gates.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _load()


class CheckGatesTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.gates = self.root / "evidence" / "gates"
        self.gates.mkdir(parents=True)

    def _write(self, n: int, **changes: object) -> None:
        doc = {"gate": n, "prototype": False, "passed": True,
               "manifest_digest": DIGEST, "config_hash": CONFIG}
        doc.update(changes)
        (self.gates / f"{n:02d}.json").write_text(json.dumps(doc), encoding="utf-8")

    def _all(self) -> None:
        for n in range(1, 15):
            self._write(n)

    def test_empty_dir_is_red_in_launch_mode(self) -> None:
        found = checker.problems(self.root, DIGEST, CONFIG)
        self.assertEqual(len(found), 14, found)

    def test_empty_dir_passes_structure_mode(self) -> None:
        self.assertEqual(checker.problems(self.root), [])

    def test_fixture_set_is_green(self) -> None:
        self._all()
        self.assertEqual(checker.problems(self.root, DIGEST, CONFIG), [])

    def test_stale_digest_is_red(self) -> None:
        self._all()
        self._write(7, manifest_digest="sha256:" + "b" * 64)
        found = checker.problems(self.root, DIGEST, CONFIG)
        self.assertEqual(len(found), 1, found)
        self.assertIn("stale manifest_digest", found[0])

    def test_stale_config_hash_is_red(self) -> None:
        self._all()
        self._write(2, config_hash="sha256:" + "d" * 64)
        self.assertIn("stale config_hash", checker.problems(self.root, DIGEST, CONFIG)[0])

    def test_failed_gate_prototype_and_wrong_number(self) -> None:
        self._all()
        self._write(3, passed=False)
        self._write(4, prototype=True)
        self._write(5, gate=6)
        self.assertEqual(len(checker.problems(self.root, DIGEST, CONFIG)), 3)

    def test_missing_file_and_unexpected_file(self) -> None:
        self._all()
        (self.gates / "14.json").unlink()
        (self.gates / "15.json").write_text("{}", encoding="utf-8")
        found = checker.problems(self.root, DIGEST, CONFIG)
        self.assertEqual(len(found), 2, found)

    def test_only_one_expected_value_is_red(self) -> None:
        self._all()
        self.assertTrue(checker.problems(self.root, DIGEST, ""))

    def test_unparseable_is_red(self) -> None:
        (self.gates / "01.json").write_text("{", encoding="utf-8")
        self.assertEqual(len(checker.problems(self.root)), 1)

    def test_main_exit_codes(self) -> None:
        self._all()
        base = ["--root", str(self.root)]
        self.assertEqual(checker.main(base + ["--manifest-digest", DIGEST, "--config-hash", CONFIG]), 0)
        self.assertEqual(checker.main(base + ["--manifest-digest", "x", "--config-hash", CONFIG]), 1)

    def test_real_root_empty_is_red_in_launch_mode(self) -> None:
        self.assertTrue(checker.problems(ROOT, DIGEST, CONFIG))


if __name__ == "__main__":
    unittest.main()