"""Unit and static checks for the WB-19b1 deploy drill helpers (Issue #41). No Docker, no stack.

Covers the evidence record shape, the status rule, the name allow-list, the human-noticeability field, the
human-visibility helper, and a static scan of the drill files for IP literals other than loopback. The drill
files themselves need the stack and run under tools/dev/test.ps1 -Contract.
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from tests.contract.base import ROOT
from tests.contract import deploy_drill_support as sup

DRILL_FILES = (
    ROOT / "tests" / "contract" / "deploy_drill_support.py",
    ROOT / "tests" / "contract" / "test_deploy_drills.py",
)
IPV4_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
EXPECTED_NAMES = {
    "deploy-good-update", "deploy-failed-pre-update", "deploy-failed-post-update", "deploy-rollback",
    "deploy-read-only-skip", "deploy-hard-kill", "deploy-registry-down",
}
FAKE_STACK = {"mediawiki": "1.0", "images": {}, "project": "test-only"}


def _obs(ok: bool = True) -> list[dict]:
    store: list[dict] = []
    sup.observe(store, "sample check", "expected-value", "expected-value" if ok else "other")
    return store


class DeployDrillSupportStaticTest(unittest.TestCase):
    def test_seven_drill_names_are_allowed(self) -> None:
        self.assertEqual(set(sup.DRILL_EVIDENCE), EXPECTED_NAMES)

    def test_observe_appends_the_four_evidence_keys(self) -> None:
        store = _obs(True)
        self.assertEqual(set(store[0]), {"name", "expected", "actual", "ok"})
        self.assertIs(store[0]["ok"], True)
        self.assertEqual(store[0]["expected"], "expected-value")

    def test_status_is_pass_only_when_every_observation_matched(self) -> None:
        self.assertEqual(sup.status_for(_obs(True)), "pass")
        self.assertEqual(sup.status_for(_obs(True) + _obs(False)), "fail")
        self.assertEqual(sup.status_for([]), "fail")

    def test_record_evidence_writes_a_prototype_p0_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = sup.record_evidence("deploy-good-update", "pass", _obs(True), human_noticed=False,
                                       root=root, stack=FAKE_STACK)
            self.assertEqual(path, root / "evidence" / "p0" / "deploy-good-update.json")
            doc = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(doc["schema"], "cimwiki-evidence/1")
            self.assertEqual(doc["tier"], "p0")
            self.assertEqual(doc["check"], "deploy-good-update")
            self.assertIs(doc["prototype"], True)
            self.assertEqual(doc["result"], "pass")
            self.assertIn("prototype; does not satisfy gate 6", doc["notes"])
            self.assertIn("human_noticed=no", doc["notes"])
            self.assertEqual(doc["stack"], FAKE_STACK)
            self.assertEqual(len(doc["observations"]), 1)
            self.assertFalse((root / "evidence" / "gates").exists())

    def test_human_noticeability_is_written_as_yes_no_or_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for flag, word in ((True, "yes"), (False, "no"), (None, "unknown")):
                path = sup.record_evidence("deploy-hard-kill", "pass", _obs(True), human_noticed=flag,
                                           root=root, stack=FAKE_STACK)
                notes = json.loads(path.read_text(encoding="utf-8"))["notes"]
                self.assertIn(f"human_noticed={word}", notes)

    def test_a_fail_status_needs_a_failed_observation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                sup.record_evidence("deploy-good-update", "pass", _obs(True) + _obs(False),
                                    human_noticed=False, root=root, stack=FAKE_STACK)
            path = sup.record_evidence("deploy-good-update", "fail", _obs(True) + _obs(False),
                                       human_noticed=False, root=root, stack=FAKE_STACK)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["result"], "fail")

    def test_empty_observations_are_a_fail_not_a_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                sup.record_evidence("deploy-good-update", "pass", [], human_noticed=False,
                                    root=root, stack=FAKE_STACK)
            path = sup.record_evidence("deploy-good-update", "fail", [], human_noticed=False,
                                       root=root, stack=FAKE_STACK)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["result"], "fail")

    def test_unknown_drill_name_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            sup.record_evidence("deploy-other", "pass", _obs(True), human_noticed=False,
                                root=Path(tmp), stack=FAKE_STACK)

    def test_ip_literal_in_notes_is_refused_by_the_evidence_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            sup.record_evidence("deploy-good-update", "pass", _obs(True), human_noticed=False,
                                root=Path(tmp), stack=FAKE_STACK,
                                notes="reached " + ".".join(["10", "0", "0", "1"]))

    def test_loopback_is_the_only_address_in_the_drill_files(self) -> None:
        for path in DRILL_FILES:
            literals = set(IPV4_RE.findall(path.read_text(encoding="utf-8")))
            self.assertTrue(literals <= {"127.0.0.1"}, f"{path.name} holds {sorted(literals)}")

    def test_drill_files_never_name_the_gates_folder(self) -> None:
        for path in DRILL_FILES:
            self.assertNotIn("evidence/gates", path.read_text(encoding="utf-8"), path.name)

    def test_human_visibility_rule(self) -> None:
        self.assertTrue(sup.visible_to_human("deploy 2026-12-06T00:00:00Z run=x\n", []))
        self.assertTrue(sup.visible_to_human(None, ["2026 pre-update FAILED step=dump update skipped"]))
        self.assertTrue(sup.visible_to_human(None, ["2026 post-update WARN step=web-wait"]))
        self.assertFalse(sup.visible_to_human(None, []))
        self.assertFalse(sup.visible_to_human(None, ["2026 entrypoint restart during hold flag=human"]))

    def test_new_log_lines_helper_returns_only_the_tail(self) -> None:
        original = sup.deploy_log
        try:
            sup.deploy_log = lambda: "old line\nnew line\n"
            self.assertEqual(sup.new_log_lines("old line\n"), ["new line"])
            self.assertEqual(sup.new_log_lines("gone\n"), ["old line", "new line"])
        finally:
            sup.deploy_log = original

    def test_setup_and_helper_names_exist(self) -> None:
        for name in ("build_releases", "promote", "stack_up", "one_pass", "read_flag", "deploy_log",
                     "web_digest", "web_health", "record_evidence", "status_for", "require_stack_setup",
                     "require_web_runs", "wait_for_post_update_lock"):
            self.assertTrue(callable(getattr(sup, name, None)), name)

    def test_stack_up_passes_an_absolute_override_path(self) -> None:
        self.assertTrue(sup.OVERRIDE_ABS.is_absolute())
        self.assertEqual(sup.OVERRIDE_ABS, ROOT / "stack" / "release" / "watchtower.yaml")


if __name__ == "__main__":
    unittest.main()
