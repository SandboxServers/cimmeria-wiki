"""Unit and static checks for the WB-19b1 deploy drill helpers (Issue #41). No Docker, no stack.

Covers the evidence record shape, the status rule, the name allow-list, the human-noticeability field, the
human-visibility helper, and a static scan of the drill files for IP literals other than loopback. The drill
files themselves need the stack and run under tools/dev/test.ps1 -Contract.
"""

from __future__ import annotations

import gzip
import importlib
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
    ROOT / "tests" / "contract" / "test_deploy_drills_b.py",
    ROOT / "tests" / "contract" / "test_deploy_drills_c.py",
    ROOT / "tests" / "contract" / "test_deploy_drills_d.py",
)
B_MODULE = "tests.contract.test_deploy_drills_b"
C_MODULE = "tests.contract.test_deploy_drills_c"
D_MODULE = "tests.contract.test_deploy_drills_d"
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


class DeployDrillsBStaticTest(unittest.TestCase):
    """WB-19b1 piece B (D2-D4): static checks that need no Docker and no stack."""

    def setUp(self) -> None:
        self.module = importlib.import_module(B_MODULE)
        self.text = (ROOT / "tests" / "contract" / "test_deploy_drills_b.py").read_text(encoding="utf-8")

    def test_b_module_names_the_d2_to_d4_drills(self) -> None:
        cls = self.module.DeployDrillsBTest
        for name in ("test_d2_failed_pre_update", "test_d3_failed_post_update", "test_a_d4_rollback"):
            self.assertTrue(callable(getattr(cls, name, None)), name)
        # unittest runs methods in name order; D4 must come first so it sees D1's pre-v2 checkpoint.
        methods = sorted(n for n in dir(cls) if n.startswith("test_"))
        self.assertEqual(methods[0], "test_a_d4_rollback")

    def test_b_helpers_exist_in_the_support_module(self) -> None:
        for name in ("ensure_web", "db_down", "db_up", "hook_mode", "partial_checkpoints", "checkpoint_has_probe",
                     "restore_target", "restore", "push_tampered_live", "PRE_UPDATE_HOOK", "PROBE_TABLE"):
            self.assertTrue(hasattr(sup, name), name)

    def test_b_records_only_its_three_allowed_evidence_names(self) -> None:
        names = set(re.findall(r'_record\("([a-z-]+)"', self.text))
        self.assertEqual(names, {"deploy-failed-pre-update", "deploy-failed-post-update", "deploy-rollback"})
        self.assertTrue(names <= sup.DRILL_EVIDENCE)

    def test_ordering_and_precondition_are_documented(self) -> None:
        doc = self.module.__doc__ or ""
        for phrase in ("alphabetically", "setUpClass", "ensure_web", "restore_target", "finally", "D2", "D3", "D4"):
            self.assertIn(phrase, doc)

    def test_b_evidence_records_pass_only_with_every_observation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("deploy-failed-pre-update", "deploy-failed-post-update", "deploy-rollback"):
                path = sup.record_evidence(name, "fail", _obs(True) + _obs(False), human_noticed=True,
                                           root=root, stack=FAKE_STACK)
                doc = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual((doc["check"], doc["result"], doc["tier"]), (name, "fail", "p0"))
                self.assertIn("human_noticed=yes", doc["notes"])
                with self.assertRaises(ValueError):
                    sup.record_evidence(name, "pass", _obs(True) + _obs(False), human_noticed=True,
                                        root=root, stack=FAKE_STACK)

    def test_checkpoint_probe_detection_reads_the_gzip_dump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with_probe = Path(tmp) / "a.sql.gz"
            without = Path(tmp) / "b.sql.gz"
            with gzip.open(with_probe, "wb") as fh:
                fh.write(b"CREATE TABLE `cimwiki_probe` (id int);\n")
            with gzip.open(without, "wb") as fh:
                fh.write(b"CREATE TABLE `page` (id int);\n")
            self.assertTrue(sup.checkpoint_has_probe(with_probe))
            self.assertFalse(sup.checkpoint_has_probe(without))

    def test_partial_checkpoints_lists_only_partial_files(self) -> None:
        original = sup.CHECKPOINTS
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "20260101T000000Z.sql.gz.partial").write_text("x", encoding="utf-8")
            (folder / "20260101T000001Z.sql.gz").write_text("x", encoding="utf-8")
            try:
                sup.CHECKPOINTS = folder
                self.assertEqual(sup.partial_checkpoints(), ["20260101T000000Z.sql.gz.partial"])
            finally:
                sup.CHECKPOINTS = original

    def test_restore_target_skips_checkpoints_with_the_probe_table(self) -> None:
        original_dir, original_names = sup.CHECKPOINTS, sup.checkpoints
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with gzip.open(folder / "20260101T000000Z.sql.gz", "wb") as fh:
                fh.write(b"CREATE TABLE `page` (id int);\n")
            with gzip.open(folder / "20260102T000000Z.sql.gz", "wb") as fh:
                fh.write(b"CREATE TABLE `cimwiki_probe` (id int);\n")
            try:
                sup.CHECKPOINTS = folder
                sup.checkpoints = lambda: {"20260101T000000Z.sql.gz", "20260102T000000Z.sql.gz"}
                self.assertEqual(sup.restore_target(), folder / "20260101T000000Z.sql.gz")
                sup.checkpoints = lambda: {"20260102T000000Z.sql.gz"}
                with self.assertRaises(RuntimeError):
                    sup.restore_target()
            finally:
                sup.CHECKPOINTS, sup.checkpoints = original_dir, original_names

    def test_tamper_image_is_a_test_only_copy_under_the_gitignored_state_folder(self) -> None:
        self.assertIn(f"FROM {sup.TAMPER_BASE_TAG}", sup.TAMPER_DOCKERFILE)
        self.assertIn("/cimwiki/release/bundle.json", sup.TAMPER_DOCKERFILE)
        self.assertIn("stack/state", str(sup.TAMPER_DIR).replace("\\", "/"))
        self.assertTrue(str(sup.TAMPER_DIR).startswith(str(ROOT)))

    def test_b_file_has_no_gates_folder_and_no_ip_literal(self) -> None:
        self.assertNotIn("evidence/gates", self.text)
        self.assertTrue(set(IPV4_RE.findall(self.text)) <= {"127.0.0.1"})

    def test_d3_records_the_deploy_mode_observation_before_the_fragile_steps(self) -> None:
        """The revert-check reads WHICH observation fails. The 'deploy-mode stays set' observation must be recorded
        from the flag read after the lock wait, independently of the FAILED-line count, and before any later step."""
        body = self.text.split("def test_d3_failed_post_update(", 1)[1].split("\n    def ", 1)[0]
        lock = body.index("sup.wait_for_post_update_lock(self.project)")
        read = body.index('flag = sup.read_flag("deploy-mode")')
        key = body.index("deploy-mode stays set and carries this run's id")
        self.assertLess(lock, read)
        self.assertLess(read, key)
        key_line = body[body.rfind("\n", 0, key) + 1:body.index("\n", key)]
        self.assertNotIn("failed_lines", key_line)
        between = body[read:key]
        for step in ("failed_lines", "_user_edit_outcome", "web_health", "latest(", "checkpoints()"):
            self.assertNotIn(step, between, step)
        for label in ("deploy.log has at least one post-update FAILED line",
                      "deploy.log has one post-update FAILED line (Issue expectation)",
                      "sync-bot wrote no page", "the pre-update dump is kept",
                      "a user edit is refused while held", "reads are served"):
            self.assertGreater(body.index(label), key, label)


class DeployDrillsCStaticTest(unittest.TestCase):
    """WB-19b2 piece C (D5 and D7): static checks that need no Docker and no stack."""

    def setUp(self) -> None:
        self.module = importlib.import_module(C_MODULE)
        self.text = (ROOT / "tests" / "contract" / "test_deploy_drills_c.py").read_text(encoding="utf-8")

    def test_c_module_names_the_d5_and_d7_drills(self) -> None:
        cls = self.module.DeployDrillsCTest
        for name in ("test_d5_read_only_skip", "test_d7_registry_down"):
            self.assertTrue(callable(getattr(cls, name, None)), name)

    def test_c_helpers_exist_in_the_support_module(self) -> None:
        for name in ("set_flag", "pass_log", "registry_project", "registry_container", "registry_stop",
                     "registry_start", "registry_answers", "registry_failure_words", "REGISTRY_FAILURE_WORDS",
                     "REGISTRY_SERVICE"):
            self.assertTrue(hasattr(sup, name), name)

    def test_c_records_only_its_two_allowed_evidence_names(self) -> None:
        names = set(re.findall(r'record_evidence\("([a-z-]+)"|_record\("([a-z-]+)"', self.text))
        flat = {a or b for a, b in names}
        self.assertEqual(flat, {"deploy-read-only-skip", "deploy-registry-down"})
        self.assertTrue(flat <= sup.DRILL_EVIDENCE)

    def test_c_ordering_and_preconditions_are_documented(self) -> None:
        doc = self.module.__doc__ or ""
        for phrase in ("alphabetically", "setUpClass", "ensure_web", "finally", "D5", "D7", "docker stop",
                       "addCleanup"):
            self.assertIn(phrase, doc)

    def test_c_registry_is_stopped_not_removed(self) -> None:
        support = (ROOT / "tests" / "contract" / "deploy_drill_support.py").read_text(encoding="utf-8")
        stop_body = support.split("def registry_stop(", 1)[1].split("\ndef ", 1)[0]
        self.assertIn('["docker", "stop", container]', stop_body)
        self.assertNotIn('"down"', stop_body)
        self.assertNotIn('"-v"', stop_body)
        self.assertIn("addCleanup", self.text)

    def test_c_registry_project_name_follows_release_ps1(self) -> None:
        name = sup.registry_project()
        self.assertTrue(name.startswith("cimwiki-") and name.endswith("-reg"), name)
        self.assertRegex(name, r"^[a-z0-9_-]+$")

    def test_registry_failure_words_match_only_listed_phrases(self) -> None:
        self.assertEqual(sup.registry_failure_words("Get dial tcp: connection refused"),
                         ["connection refused", "dial tcp"])
        self.assertEqual(sup.registry_failure_words("update error in an unrelated step"), [])

    def test_set_flag_writes_under_the_flags_folder(self) -> None:
        original = sup.FLAGS
        with tempfile.TemporaryDirectory() as tmp:
            try:
                sup.FLAGS = Path(tmp) / "flags"
                sup.set_flag("read-only")
                self.assertEqual((sup.FLAGS / "read-only").read_text(encoding="utf-8"), "on\n")
            finally:
                sup.FLAGS = original

    def test_d5_and_d7_evidence_records_pass_only_with_every_observation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("deploy-read-only-skip", "deploy-registry-down"):
                path = sup.record_evidence(name, "fail", _obs(True) + _obs(False), human_noticed=None,
                                           root=root, stack=FAKE_STACK)
                doc = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual((doc["check"], doc["result"], doc["tier"]), (name, "fail", "p0"))
                self.assertIn("human_noticed=unknown", doc["notes"])
                self.assertIn("prototype; does not satisfy gate 6", doc["notes"])
                with self.assertRaises(ValueError):
                    sup.record_evidence(name, "pass", _obs(True) + _obs(False), human_noticed=None,
                                        root=root, stack=FAKE_STACK)

    def test_c_file_has_no_gates_folder_and_no_ip_literal(self) -> None:
        self.assertNotIn("evidence/gates", self.text)
        self.assertTrue(set(IPV4_RE.findall(self.text)) <= {"127.0.0.1"})
        support = (ROOT / "tests" / "contract" / "deploy_drill_support.py").read_text(encoding="utf-8")
        self.assertTrue(set(IPV4_RE.findall(support)) <= {"127.0.0.1"})


class DeployDrillsDStaticTest(unittest.TestCase):
    """WB-19b2 piece D (D6): static checks that need no Docker and no stack."""

    def setUp(self) -> None:
        self.module = importlib.import_module(D_MODULE)
        self.text = (ROOT / "tests" / "contract" / "test_deploy_drills_d.py").read_text(encoding="utf-8")

    def test_d_module_is_in_the_drill_files(self) -> None:
        self.assertIn(ROOT / "tests" / "contract" / "test_deploy_drills_d.py", DRILL_FILES)

    def test_d_module_names_the_d6_drill(self) -> None:
        cls = self.module.DeployDrillsDTest
        self.assertTrue(callable(getattr(cls, "test_d6_hard_kill_recovery", None)))

    def test_d_module_records_only_the_hard_kill_evidence_name(self) -> None:
        names = set(re.findall(r'_record\("([a-z-]+)"|record_evidence\("([a-z-]+)"', self.text))
        flat = {a or b for a, b in names}
        self.assertEqual(flat, {"deploy-hard-kill"})
        self.assertIn('sup.record_evidence("deploy-hard-kill"', self.text)
        self.assertIn("deploy-hard-kill", sup.DRILL_EVIDENCE)

    def test_d_hard_kill_evidence_record_has_the_required_shape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = sup.record_evidence("deploy-hard-kill", "pass", _obs(True), human_noticed=None,
                                       root=root, stack=FAKE_STACK,
                                       notes="D6 hard-kill recovery: (a) and (b).")
            self.assertEqual(path, root / "evidence" / "p0" / "deploy-hard-kill.json")
            doc = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((doc["check"], doc["tier"], doc["result"]), ("deploy-hard-kill", "p0", "pass"))
            self.assertIs(doc["prototype"], True)
            self.assertIn("prototype; does not satisfy gate 6", doc["notes"])
            self.assertIn("human_noticed=unknown", doc["notes"])
            self.assertFalse((root / "evidence" / "gates").exists())

    def test_d_module_drives_the_documented_hold_and_recovery_commands(self) -> None:
        for phrase in ("db_pause", "docker_kill", "web_up", "_ensure_web_running", "addCleanup",
                       "entrypoint restart line", "restart_line_logged", "deploy-run"):
            self.assertIn(phrase, self.text, phrase)

    def test_d_support_helpers_exist(self) -> None:
        for name in ("wait_for", "one_pass_start", "pass_finish", "stop_pass", "container_state", "image_of",
                     "web_container_id", "running_web_image", "lock_held", "web_tmp_names", "db_pause",
                     "db_unpause", "docker_kill", "web_up", "hold_reached", "flag_run_id", "deploy_run_id",
                     "restart_line_logged", "partial_checkpoints"):
            self.assertTrue(callable(getattr(sup, name, None)), name)

    def test_d_file_has_no_gates_folder_and_no_ip_literal(self) -> None:
        self.assertNotIn("evidence/gates", self.text)
        self.assertTrue(set(IPV4_RE.findall(self.text)) <= {"127.0.0.1"})

    def test_restart_line_matches_only_the_flag_and_run_id(self) -> None:
        original = sup.deploy_log
        try:
            sup.deploy_log = lambda: "old\n2026-12-06T00:00:00Z entrypoint restart during hold flag=deploy " \
                                     "run=ab12 deploy-run=ab12\n"
            self.assertTrue(sup.restart_line_logged("old\n", "ab12"))
            self.assertFalse(sup.restart_line_logged("old\n", "cd34"))
            self.assertFalse(sup.restart_line_logged("old\n", None))
        finally:
            sup.deploy_log = original

    def test_db_unpause_waits_for_healthy_after_unpause(self) -> None:
        import subprocess

        saved = (sup.container_state, sup.health_status, sup._run, sup.time.sleep)
        ran: list[list[str]] = []
        healths = iter(["starting", "unhealthy", "healthy"])
        try:
            sup.container_state = lambda cid: "paused"
            sup.health_status = lambda cid: next(healths)
            sup._run = lambda cmd, timeout=None: (ran.append(cmd), subprocess.CompletedProcess(cmd, 0, "", ""))[1]
            sup.time.sleep = lambda seconds: None
            sup.db_unpause("abc")
        finally:
            sup.container_state, sup.health_status, sup._run, sup.time.sleep = saved
        self.assertEqual(ran, [["docker", "unpause", "abc"]])

    def test_db_unpause_raises_when_db_never_turns_healthy(self) -> None:
        saved = (sup.container_state, sup.health_status, sup.time.sleep)
        try:
            sup.container_state = lambda cid: "running"
            sup.health_status = lambda cid: "starting"
            sup.time.sleep = lambda seconds: None
            with self.assertRaises(RuntimeError):
                sup.db_unpause("abc", timeout=-1)
        finally:
            sup.container_state, sup.health_status, sup.time.sleep = saved

    def test_pass_lines_naming_keeps_only_web_lines_and_caps_them(self) -> None:
        out = "\n".join(["pull ok", "web-1 restart", "abcdef123456789 stopped", "-web- again", "other"] * 3)
        lines = sup.pass_lines_naming(out, "abcdef1234567890ff", limit=4)
        self.assertEqual(len(lines), 4)
        self.assertTrue(all("web" in line or "abcdef123456" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
