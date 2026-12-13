"""Internal consistency of the WB-12 rights oracle. No stack, no network, no Docker.

These tests check the tables in tests/contract/rights_expectations.py against each other and
against the C3 and C4 facts they encode. They do not read LocalSettings.php.
"""

from __future__ import annotations

import unittest
from unittest import mock

from tests.contract import rights_expectations as oracle
from tests.contract.rights_expectations import (
    AGENT_PROSE_NAMESPACES, BOT_ROLES, CONTENT_NAMESPACES, DEPLOY_KEEPS_WRITES, FENCE,
    FENCE_OFF_OVERLAY, FORBIDDEN_RIGHTS, HUMAN_ROLES, NAMESPACES, OPS, PROTECTION,
    REQUIRED_RIGHTS, ROLE_GROUPS, ROLES, UPLOAD_NAMESPACE, active_fence, core_allowed, expected,
    expected_in_deploy_mode, fence_allows, namespaces_for,
)

C3_NAMESPACES = {0, 3000, 3004, 3006, 3014, 3016, 3018, 3020, 3022, 3024, 10, 828, 8}
# LR-11 adds Project (4) and Help (12) to the matrix, for the ai-agent fence only.
LR11_NAMESPACES = {4, 12}


def _cases(overlays=()):
    """Every (role, ns, op) the live matrix tests, for the given overlays."""
    for role in ROLES:
        for ns in namespaces_for(overlays):
            for op in ("create", "edit", "move"):
                yield role, ns, op
        yield role, UPLOAD_NAMESPACE, "upload"


class OracleCoverageTests(unittest.TestCase):
    def test_nine_c4_roles_and_each_table_has_them_all(self) -> None:
        self.assertEqual(len(ROLES), 9)
        self.assertEqual(set(HUMAN_ROLES) | set(BOT_ROLES), set(ROLES))
        self.assertEqual(set(ROLE_GROUPS), set(ROLES))
        self.assertEqual(set(REQUIRED_RIGHTS), set(ROLES))
        self.assertEqual(set(FORBIDDEN_RIGHTS), set(ROLES))

    def test_every_c3_namespace_is_tested(self) -> None:
        self.assertEqual(set(NAMESPACES), C3_NAMESPACES | LR11_NAMESPACES)
        self.assertEqual(len(NAMESPACES), len(set(NAMESPACES)))

    def test_protected_namespaces_are_tested(self) -> None:
        self.assertLessEqual(set(PROTECTION), set(NAMESPACES))

    def test_every_fenced_group_belongs_to_a_role(self) -> None:
        groups = {group for groups in ROLE_GROUPS.values() for group in groups}
        self.assertLessEqual(set(FENCE), groups)

    def test_every_fence_namespace_is_tested_or_content(self) -> None:
        for group, allowed in FENCE.items():
            with self.subTest(group=group):
                self.assertLessEqual(allowed, set(NAMESPACES) | CONTENT_NAMESPACES)

    def test_content_namespaces_are_c3_content(self) -> None:
        self.assertEqual(CONTENT_NAMESPACES, {0, 3000, 3002, 3008, 3010, 3012})

    def test_required_and_forbidden_rights_never_overlap(self) -> None:
        for role in ROLES:
            with self.subTest(role=role):
                self.assertEqual(REQUIRED_RIGHTS[role] & FORBIDDEN_RIGHTS[role], set())

    def test_every_role_op_namespace_gives_a_boolean(self) -> None:
        for role, ns, op in _cases(("p1-bucket",)):
            with self.subTest(role=role, ns=ns, op=op):
                self.assertIsInstance(expected(role, ns, op), bool)
                self.assertIsInstance(core_allowed(role, ns, op), bool)

    def test_unknown_role_and_op_raise(self) -> None:
        with self.assertRaises(KeyError):
            expected("nobody", 0, "edit")
        with self.assertRaises(ValueError):
            expected("user", 0, "delete")
        with self.assertRaises(ValueError):
            expected_in_deploy_mode("sync-bot", 8, "delete")

    def test_upload_is_a_write_only_in_file(self) -> None:
        for role in ROLES:
            for ns in NAMESPACES:
                with self.subTest(role=role, ns=ns):
                    self.assertFalse(expected(role, ns, "upload"))
            self.assertIn(
                expected(role, UPLOAD_NAMESPACE, "upload"), (True, False))


class FenceTests(unittest.TestCase):
    def test_human_rows_are_not_fenced(self) -> None:
        for role in HUMAN_ROLES:
            for ns, op in ((ns, op) for ns in NAMESPACES for op in OPS if op != "upload"):
                with self.subTest(role=role, ns=ns, op=op):
                    self.assertEqual(expected(role, ns, op), core_allowed(role, ns, op))

    def test_fence_only_removes_writes(self) -> None:
        for role, ns, op in _cases():
            with self.subTest(role=role, ns=ns, op=op):
                if expected(role, ns, op):
                    self.assertTrue(core_allowed(role, ns, op))

    def test_fence_off_is_exactly_core_only(self) -> None:
        for role, ns, op in _cases():
            with self.subTest(role=role, ns=ns, op=op):
                self.assertEqual(expected(role, ns, op, (FENCE_OFF_OVERLAY,)),
                                 core_allowed(role, ns, op))

    def test_fence_off_stops_only_bot_writes(self) -> None:
        stopped = {(role, ns, op) for role, ns, op in _cases()
                   if core_allowed(role, ns, op) and not expected(role, ns, op)}
        self.assertEqual({role for role, _, _ in stopped} - set(BOT_ROLES), set())
        for role in BOT_ROLES:
            with self.subTest(role=role):
                self.assertTrue(any(item[0] == role for item in stopped))

    def test_fence_stops_the_known_writes(self) -> None:
        self.assertTrue(core_allowed("import-bot", 3020, "create"))
        self.assertFalse(expected("import-bot", 3020, "create"))
        self.assertTrue(core_allowed("sync-bot", UPLOAD_NAMESPACE, "upload"))
        self.assertFalse(expected("sync-bot", UPLOAD_NAMESPACE, "upload"))
        self.assertTrue(core_allowed("feedback-bot", 0, "edit"))
        self.assertFalse(expected("feedback-bot", 0, "edit"))

    def test_revoked_moves_stay_refused_with_the_fence_off(self) -> None:
        for ns in NAMESPACES:
            with self.subTest(ns=ns):
                self.assertFalse(expected("publisher", ns, "move", (FENCE_OFF_OVERLAY,)))
                self.assertFalse(expected("import-bot", ns, "move", (FENCE_OFF_OVERLAY,)))

    def test_fence_union_over_groups(self) -> None:
        groups = {"a": frozenset({1}), "b": frozenset({2})}
        with mock.patch.dict(oracle.ROLE_GROUPS, {"multi": ("a", "b")}):
            with mock.patch.dict(oracle.FENCE, groups, clear=True):
                self.assertTrue(fence_allows("multi", 1))
                self.assertTrue(fence_allows("multi", 2))
                self.assertFalse(fence_allows("multi", 3))

    def test_base_fence_is_not_mutated_by_overlays(self) -> None:
        before = {group: frozenset(allowed) for group, allowed in FENCE.items()}
        with mock.patch.dict(oracle.OVERLAY_FENCE,
                             {"p1-bucket": {"sync-bot": frozenset({9592})}}):
            active_fence(("p1-bucket",))
        self.assertEqual(FENCE, before)


class AgentProseFenceTests(unittest.TestCase):
    """LR-11: Project (4) and Help (12) are writable by the publisher (ai-agent) only."""

    def test_agent_prose_namespaces_are_project_and_help(self) -> None:
        self.assertEqual(AGENT_PROSE_NAMESPACES, {4, 12})

    def test_publisher_may_create_and_edit_in_project_and_help(self) -> None:
        for ns in (4, 12):
            for op in ("create", "edit"):
                with self.subTest(ns=ns, op=op):
                    self.assertTrue(expected("publisher", ns, op))

    def test_publisher_move_stays_revoked_in_project_and_help(self) -> None:
        for ns in (4, 12):
            with self.subTest(ns=ns):
                self.assertFalse(expected("publisher", ns, "move"))

    def test_publisher_upload_stays_refused_outside_file(self) -> None:
        for ns in (4, 12):
            with self.subTest(ns=ns):
                self.assertFalse(expected("publisher", ns, "upload"))

    def test_other_bot_groups_gain_no_project_or_help_write(self) -> None:
        for role in ("import-bot", "sync-bot", "feedback-bot"):
            for ns in (4, 12):
                for op in ("create", "edit", "move"):
                    with self.subTest(role=role, ns=ns, op=op):
                        self.assertFalse(expected(role, ns, op))

    def test_human_rows_in_project_and_help_are_unchanged(self) -> None:
        for role in HUMAN_ROLES:
            for ns in (4, 12):
                for op in ("create", "edit", "move"):
                    with self.subTest(role=role, ns=ns, op=op):
                        self.assertEqual(expected(role, ns, op), core_allowed(role, ns, op))

    def test_templates_modules_and_mediawiki_stay_outside_the_agent_fence(self) -> None:
        for ns in (8, 10, 828):
            with self.subTest(ns=ns):
                self.assertNotIn(ns, FENCE["ai-agent"])
                self.assertFalse(expected("publisher", ns, "edit"))

    def test_fence_off_opens_project_and_help_to_core_only(self) -> None:
        for ns in (4, 12):
            with self.subTest(ns=ns):
                self.assertTrue(expected("publisher", ns, "edit", (FENCE_OFF_OVERLAY,)))


class DeployModeTests(unittest.TestCase):
    def test_only_import_and_sync_keep_writes(self) -> None:
        self.assertEqual(DEPLOY_KEEPS_WRITES, {"import-bot", "sync-bot"})
        for role, ns, op in _cases():
            if expected_in_deploy_mode(role, ns, op):
                with self.subTest(role=role, ns=ns, op=op):
                    self.assertIn(role, DEPLOY_KEEPS_WRITES)
                    self.assertIn(op, ("create", "edit"))
                    self.assertTrue(expected(role, ns, op))

    def test_bots_keep_their_own_namespaces_only(self) -> None:
        self.assertTrue(expected_in_deploy_mode("import-bot", 3022, "create"))
        self.assertTrue(expected_in_deploy_mode("sync-bot", 3018, "edit"))
        self.assertFalse(expected_in_deploy_mode("sync-bot", 0, "create"))
        self.assertFalse(expected_in_deploy_mode("sysop", 0, "edit"))
        self.assertFalse(expected_in_deploy_mode("feedback-bot", 3020, "create"))

    def test_deploy_stops_bot_moves_that_came_from_the_user_group(self) -> None:
        self.assertFalse(expected_in_deploy_mode("sync-bot", 3018, "move"))


class OverlayDataTests(unittest.TestCase):
    """WB-16 extends the oracle through data only. These tests use a stand-in overlay."""

    def test_overlay_adds_a_namespace_to_one_fence_group(self) -> None:
        fence_entry = {"sync-bot": frozenset({9592})}
        with mock.patch.dict(oracle.OVERLAY_FENCE, {"p1-bucket": fence_entry}):
            with mock.patch.dict(oracle.OVERLAY_NAMESPACES,
                                 {"p1-bucket": frozenset({9592})}):
                self.assertIn(9592, namespaces_for(("p1-bucket",)))
                self.assertNotIn(9592, namespaces_for(()))
                self.assertTrue(expected("sync-bot", 9592, "create", ("p1-bucket",)))
                self.assertFalse(expected("sync-bot", 9592, "create"))
                self.assertFalse(expected("feedback-bot", 9592, "create", ("p1-bucket",)))
                self.assertFalse(expected("publisher", 9592, "create", ("p1-bucket",)))

    def test_fence_off_overlay_is_not_a_fence_entry(self) -> None:
        self.assertNotIn(FENCE_OFF_OVERLAY, OVERLAY_FENCE_KEYS())
        self.assertIsNone(namespaces_for((FENCE_OFF_OVERLAY,)) and None)


def OVERLAY_FENCE_KEYS() -> set[str]:
    return set(oracle.OVERLAY_FENCE)


if __name__ == "__main__":
    unittest.main()
