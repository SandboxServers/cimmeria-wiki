"""Offline checks for the shared upload suite (WB-14 piece B). No stack, no network, no Docker.

The contract cases themselves run only against the stack (tests/contract/). These tests cover the
pure path helpers, the overlay gate in require_config, the evidence roll-up and the case list.
Each one fails if the matching code in tests/contract/upload_suite.py is reverted or changed.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.contract import upload_suite as suite
from tests.contract.upload_suite import CASES, UploadSuite

SUITE_FILE = Path(suite.__file__)
IPV4 = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")


class HashedPathTests(unittest.TestCase):
    NAME = "P0-upload-a-u5-0a1b2c3d.png"

    def test_hashed_dir_is_the_md5_prefix(self) -> None:
        digest = hashlib.md5(self.NAME.encode("utf-8")).hexdigest()
        self.assertEqual(suite.hashed_dir(self.NAME), (digest[0], digest[:2]))

    def test_full_size_path(self) -> None:
        first, two = suite.hashed_dir(self.NAME)
        self.assertEqual(suite.full_path(self.NAME), f"/images/{first}/{two}/{self.NAME}")

    def test_thumbnail_path_uses_the_120px_name(self) -> None:
        first, two = suite.hashed_dir(self.NAME)
        expected = f"/images/thumb/{first}/{two}/{self.NAME}/120px-{self.NAME}"
        self.assertEqual(suite.thumb_path(self.NAME), expected)

    def test_archive_path_is_under_images_archive(self) -> None:
        path = suite.archive_path(self.NAME, "20260101000000!" + self.NAME)
        self.assertTrue(path.startswith("/images/archive/"), path)
        self.assertTrue(path.endswith("!" + self.NAME), path)

    def test_stash_path_is_under_images_temp(self) -> None:
        self.assertEqual(suite.stash_path("a/ab/abc.png"), "/images/temp/a/ab/abc.png")


class UnsafeValueTests(unittest.TestCase):
    def test_sql_and_url_metacharacters_are_refused(self) -> None:
        for value in ("x';DROP", "a b", "x\\y", "../etc", "q\"", ""):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    suite._check_name(value, suite.SAFE_NAME)

    def test_plain_name_is_accepted(self) -> None:
        self.assertEqual(suite._check_name("P0-upload-a-x.png", suite.SAFE_NAME), "P0-upload-a-x.png")


class CaseListTests(unittest.TestCase):
    def test_cases_are_u1_to_u8(self) -> None:
        self.assertEqual(CASES, tuple(f"U{n}" for n in range(1, 9)))

    def test_each_case_has_a_test_method(self) -> None:
        names = [n for n in dir(UploadSuite) if n.startswith("test_u")]
        for number in range(1, 9):
            with self.subTest(case=number):
                self.assertTrue(any(n.startswith(f"test_u{number}_") for n in names), names)

    def test_suite_file_holds_no_literal_address(self) -> None:
        text = SUITE_FILE.read_text(encoding="utf-8")
        hits = [m for m in IPV4.findall(text) if m != "127.0.0.1"]
        self.assertEqual(hits, [])


class RequireConfigTests(unittest.TestCase):
    def _root(self, overlays: list[str] | None) -> Path:
        root = Path(tempfile.mkdtemp())
        state = root / "stack" / "state"
        state.mkdir(parents=True)
        body = {"project": "x", "wiki_url": "http://127.0.0.1/", "files_url": "http://127.0.0.1/"}
        if overlays is not None:
            body["overlays"] = overlays
        (state / "stack.json").write_text(json.dumps(body), encoding="utf-8")
        return root

    def _config(self, cls_config: str) -> type:
        return type("Config", (UploadSuite,), {"CONFIG": cls_config})

    def test_fails_when_the_overlay_is_not_listed(self) -> None:
        root = self._root(["p0-upload-b"])
        with mock.patch.object(suite, "ROOT", root):
            with self.assertRaises(AssertionError):
                self._config("a").require_config()

    def test_fails_when_stack_json_is_missing(self) -> None:
        root = Path(tempfile.mkdtemp())
        with mock.patch.object(suite, "ROOT", root):
            with self.assertRaises(AssertionError):
                self._config("a").require_config()

    def test_passes_when_the_overlay_is_listed(self) -> None:
        root = self._root(["p0-upload-a"])
        with mock.patch.object(suite, "ROOT", root):
            self._config("a").require_config()

    def test_empty_config_is_refused(self) -> None:
        with self.assertRaises(AssertionError):
            self._config("").require_config()


class EvidenceRollUpTests(unittest.TestCase):
    def _run(self, observations: list[dict]) -> dict:
        captured: dict = {}

        def fake_write(root, tier, check, result, obs, **kwargs):  # noqa: ANN001
            captured.update(tier=tier, check=check, result=result, observations=obs)
            return Path("unused")

        cls = type("Config", (UploadSuite,), {"CONFIG": "a", "observations": list(observations)})
        with mock.patch.object(suite, "write_evidence", side_effect=fake_write), \
                mock.patch.object(suite, "stack_meta", return_value={}):
            cls.write_upload_evidence()
        return captured

    def test_all_eight_passing_gives_pass(self) -> None:
        obs = [{"name": c, "expected": "e", "actual": "a", "ok": True} for c in CASES]
        out = self._run(obs)
        self.assertEqual(out["result"], "pass")
        self.assertEqual(out["check"], "upload-config-a")
        self.assertEqual(out["tier"], "p0")

    def test_a_missing_case_gives_fail(self) -> None:
        obs = [{"name": c, "expected": "e", "actual": "a", "ok": True} for c in CASES[:7]]
        out = self._run(obs)
        self.assertEqual(out["result"], "fail")
        self.assertEqual([o["name"] for o in out["observations"]], list(CASES))
        self.assertFalse(out["observations"][-1]["ok"])

    def test_one_failing_case_gives_fail(self) -> None:
        obs = [{"name": c, "expected": "e", "actual": "a", "ok": c != "U5"} for c in CASES]
        self.assertEqual(self._run(obs)["result"], "fail")


if __name__ == "__main__":
    unittest.main()
