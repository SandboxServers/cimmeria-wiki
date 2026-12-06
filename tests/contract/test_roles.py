"""Contract test for the C4 test roles (WB-10). Needs the stack up.

Run through tools/dev/test.ps1 -Contract -Pattern test_roles.py. Accounts come from
stack/state/accounts.json; no password is printed.
"""

from __future__ import annotations

import unittest

from tests.contract.base import ContractTest

# Explicit custom groups per C4 role (stack.ps1 creates them with createAndPromote).
C4_GROUPS: dict[str, set[str]] = {
    "user": set(),
    "autoconfirmed": {"p0-autoconfirm"},
    "trusted": {"p0-autoconfirm", "trusted"},
    "moderator": {"p0-autoconfirm", "moderator"},
    "sysop": {"p0-autoconfirm", "sysop"},
    "import-bot": {"import-bot"},
    "sync-bot": {"sync-bot"},
    "publisher": {"ai-agent"},
    "feedback-bot": {"feedback-bot"},
}
HUMAN_ROLES = ("user", "autoconfirmed", "trusted", "moderator", "sysop")
# "autoconfirmed" is autopromoted (APCOND_INGROUPS) and listed in "groups" for
# qualifying accounts, so it is not an explicit C4 custom group.
BUILTIN_GROUPS = {"*", "user", "autoconfirmed"}


class RoleTests(ContractTest):
    def test_every_role_logs_in(self) -> None:
        for role in C4_GROUPS:
            with self.subTest(role=role):
                info = self.api(role).userinfo()
                self.assertNotIn("anon", info)
                self.assertEqual(info["name"], self.stack.accounts[role].username)

    def test_userinfo_groups_match_c4(self) -> None:
        for role, expected in C4_GROUPS.items():
            with self.subTest(role=role):
                groups = set(self.api(role).userinfo()["groups"]) - BUILTIN_GROUPS
                self.assertEqual(groups, expected)

    def test_autoconfirmed_is_implicit_for_human_roles(self) -> None:
        for role in HUMAN_ROLES:
            if role == "user":
                continue
            with self.subTest(role=role):
                implicit = self.api(role).userinfo()["implicitgroups"]
                self.assertIn("autoconfirmed", implicit)

    def test_user_role_is_not_autoconfirmed(self) -> None:
        implicit = self.api("user").userinfo()["implicitgroups"]
        self.assertNotIn("autoconfirmed", implicit)


if __name__ == "__main__":
    unittest.main()
