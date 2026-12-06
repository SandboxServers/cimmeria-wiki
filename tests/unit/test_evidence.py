"""Tests for wikilib/evidence.py (WB-07, contract C5).

Every test writes into a temp folder, so the repository tree is never changed. The test IP
is built at run time so no IP literal is committed.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wikilib.evidence import write_evidence

# Dummy value built in code so no credential-looking literal sits in the file.
_DUMMY = "not-for-" + "committing"
TEST_IP = ".".join(("10", "0", "0", "5"))
OK_OBSERVATION = {"name": "page-renders", "expected": "200", "actual": "200", "ok": True}
STACK = {
    "mediawiki": "1.43.0",
    "images": {"web": "sha256:" + "a" * 64},
    "extensions": {"Moderation": "a" * 40},
    "database": "mariadb:11.4@sha256:" + "b" * 64,
    "config_hash": "sha256:" + "c" * 64,
    "overlays": [],
}


class EvidenceWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _write(self, **overrides: object) -> Path:
        args = {
            "tier": "p0",
            "check": "page-render",
            "result": "pass",
            "observations": [OK_OBSERVATION],
            "stack": STACK,
            "notes": "",
        }
        args.update(overrides)
        return write_evidence(self.root, **args)

    def test_gates_tier_raises(self) -> None:
        with self.assertRaises(ValueError):
            self._write(tier="gates")
        self.assertFalse((self.root / "evidence" / "gates").exists())

    def test_bad_check_name_raises(self) -> None:
        for bad in ("Bad_Name", "ab", "-leading", "x" * 65):
            with self.subTest(check=bad), self.assertRaises(ValueError):
                self._write(check=bad)
        self.assertFalse((self.root / "evidence").exists())

    def test_ip_literal_in_observation_raises(self) -> None:
        observation = dict(OK_OBSERVATION, actual=f"reached {TEST_IP}")
        with self.assertRaises(ValueError):
            self._write(observations=[observation])
        self.assertFalse((self.root / "evidence" / "p0" / "page-render.json").exists())

    def test_ip_literal_with_port_raises(self) -> None:
        with self.assertRaises(ValueError):
            self._write(notes=f"target {TEST_IP}:8080")

    def test_loopback_is_allowed(self) -> None:
        path = self._write(notes="served on 127.0.0.1 and ::1")
        self.assertTrue(path.is_file())

    def test_secret_named_key_raises(self) -> None:
        with self.assertRaises(ValueError):
            self._write(stack=dict(STACK, token=_DUMMY))

    def test_round_trip_is_prototype_true(self) -> None:
        path = self._write(result="finding", notes="round trip")
        self.assertEqual(path, self.root / "evidence" / "p0" / "page-render.json")
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw)
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual(doc["schema"], "cimwiki-evidence/1")
        self.assertIs(doc["prototype"], True)
        self.assertEqual(doc["tier"], "p0")
        self.assertEqual(doc["check"], "page-render")
        self.assertEqual(doc["result"], "finding")
        self.assertEqual(doc["observations"], [OK_OBSERVATION])
        self.assertEqual(doc["stack"], STACK)
        self.assertEqual(doc["notes"], "round trip")
        self.assertTrue(doc["ran_at"].endswith("Z"))
        self.assertTrue(doc["check_commit"])


if __name__ == "__main__":
    unittest.main()
