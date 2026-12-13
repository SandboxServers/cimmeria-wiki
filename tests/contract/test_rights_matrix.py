"""Contract test for the rights and namespace matrix (WB-12). Needs the stack up.

Run through tools/dev/test.ps1 -Contract -Pattern test_rights_matrix.py. Every attempt is a real
write as a C4 role, compared with the hand-written oracle in rights_expectations.py. A refusal
must leave no revision behind. Accounts are named by role; no username or password is printed
or recorded. Flags are cleared in tearDown.

When stack_meta lists p0-fence-off, only (B) runs, and only for the four bot roles. The
expectation is the fenced policy, so each write the fence would have stopped shows up as
expected refuse and actual allow; those writes are recorded as the core-only finding.
"""

from __future__ import annotations

import unittest
import uuid

from tests.contract.base import ROOT, ContractTest
from tests.contract.rights_expectations import (
    BOT_ROLES, FENCE_OFF_OVERLAY, FORBIDDEN_RIGHTS, REQUIRED_RIGHTS, ROLES, UPLOAD_NAMESPACE,
    expected, expected_in_deploy_mode, namespaces_for,
)
from wikilib.mwapi import ApiError
from wikilib.publisher import PublishRefused, publish
from wikilib.stack import set_flag, stack_meta

NS_PREFIX = {
    0: "", 3000: "Lore", 3004: "Transcript", 3006: "Data", 3014: "Update", 3016: "Agent",
    3018: "Calculator", 3020: "Feedback", 3022: "Record", 3024: "Review", 10: "Template",
    828: "Module", 8: "MediaWiki", 9592: "Bucket",
    # LR-11. The P0 test stack sets $wgMetaNamespace = 'CimWiki' (stack/mediawiki/LocalSettings.php),
    # so namespace 4 is named CimWiki here; production uses Project (owner decision D14).
    4: "CimWiki", 12: "Help",
}
# Role that creates the seed page for a namespace (C3 holders); sysop otherwise.
SEEDERS = {3022: "import-bot", 3016: "publisher", 3024: "publisher", 8: "sync-bot",
           10: "sync-bot", 828: "sync-bot", 3018: "sync-bot"}
SUMMARY = "WB-12 rights matrix"


def _text(ns: int, tag: str) -> str:
    """Page text valid for the namespace content model (JSON in 3024, Lua in 828)."""
    if ns == 9592:  # Bucket schema: each top-level key is a field with type, index and repeated
        return '{"wb12_' + tag[:24] + '": {"type": "TEXT", "index": false, "repeated": false}}'
    if ns == 3024:  # Review (3024) uses the json content model
        return '{"wb12": "' + tag + '"}'
    if ns == 828:
        return 'return {"' + tag + '"}'
    return "WB-12 rights probe " + tag


def _word(allowed: bool) -> str:
    return "allow" if allowed else "refuse"


class RightsMatrixTests(ContractTest):
    def tearDown(self) -> None:
        set_flag(ROOT, "deploy-mode", None)
        set_flag(ROOT, "read-only", None)
        super().tearDown()

    def _overlays(self) -> tuple[str, ...]:
        return tuple(stack_meta(ROOT)["overlays"])

    def _fence_off(self, overlays: tuple[str, ...]) -> bool:
        return FENCE_OFF_OVERLAY in overlays

    def _policy(self, overlays: tuple[str, ...]) -> tuple[str, ...]:
        """The overlays that set the expected policy; p0-fence-off is left out (fence on)."""
        return tuple(name for name in overlays if name != FENCE_OFF_OVERLAY)

    def _fresh(self, ns: int) -> str:
        """A new page title in ns. Bucket (9592) names allow only letters, digits and single underscores."""
        if ns == 9592:
            return f"{NS_PREFIX[ns]}:Fence_{uuid.uuid4().hex[:8]}"
        return self.unique_title(NS_PREFIX[ns], "Fence")

    def _publish(self, client, title: str, ns: int, base: int | None) -> None:
        """A publisher write goes through publish() (WB-11), never a raw edit."""
        publish(client, title, _text(ns, uuid.uuid4().hex).encode("utf-8"), base, summary=SUMMARY)

    def _seed(self, ns: int) -> str:
        """Create a page in ns as its seeder. Call only with flags clear."""
        title = self._fresh(ns)
        seeder = SEEDERS.get(ns, "sysop")
        if seeder == "publisher":
            self._publish(self.api(seeder), title, ns, None)
        else:
            self.api(seeder).edit(title, _text(ns, uuid.uuid4().hex), SUMMARY, createonly=True)
        return title

    def _revid(self, title: str) -> int | None:
        return self.api("sysop").latest(title)[0]

    def _changed(self, op: str, src: str | None, target: str, before: int | None) -> bool:
        """True when the write left a revision (move: source gone, target present)."""
        if op == "move":
            return self._revid(str(src)) != before or self._revid(target) is not None
        return self._revid(target) != before

    def _attempt(self, role: str, ns: int, op: str, want: bool, src: str | None = None) -> dict:
        """Run one write as role; return one observation. A refusal must leave no revision."""
        client = self.api(role)
        filename = f"Fence-{uuid.uuid4().hex[:8]}.png"
        before: int | None = None
        if op == "upload":
            target = f"File:{filename}"
        elif op == "edit":
            target = str(src)
            before = self._revid(target)
        else:
            target = self._fresh(ns)
            if op == "move":
                before = self._revid(str(src))
        code = ""
        try:
            if op == "create":
                if role == "publisher":
                    self._publish(client, target, ns, None)
                else:
                    client.edit(target, _text(ns, uuid.uuid4().hex), SUMMARY, createonly=True)
            elif op == "edit":
                if role == "publisher":
                    self._publish(client, target, ns, before)
                else:
                    client.edit(target, _text(ns, uuid.uuid4().hex), SUMMARY)
            elif op == "move":
                client.post(action="move", **{"from": src, "to": target},
                            token=client.token("csrf"), noredirect="1")
            else:
                client.upload(filename, self.png(), SUMMARY, ignorewarnings=True)
            allowed = True
        except ApiError as err:
            allowed, code = False, err.code
        except PublishRefused as err:
            allowed, code = False, err.reason
        changed = self._changed(op, src, target, before)
        return {
            "name": f"{role}:{ns}:{op}",
            "expected": _word(want),
            "actual": _word(allowed) + ("" if allowed else f":{code}"),
            "ok": allowed == want and changed == allowed,
        }

    def _mismatches(self, observations: list[dict]) -> list[str]:
        return [item["name"] for item in observations if not item["ok"]]

    def test_userinfo_rights_match_the_grants(self) -> None:
        if self._fence_off(self._overlays()):
            self.skipTest("p0-fence-off run: only (B) for the bot roles")
        for role in ROLES:
            with self.subTest(role=role):
                rights = set(self.api(role).userinfo()["rights"])
                self.assertEqual(REQUIRED_RIGHTS[role] - rights, set())
                self.assertEqual(FORBIDDEN_RIGHTS[role] & rights, set())

    def test_every_attempt_matches_the_oracle(self) -> None:
        overlays = self._overlays()
        fence_off = self._fence_off(overlays)
        policy = self._policy(overlays)
        roles = BOT_ROLES if fence_off else ROLES
        namespaces = namespaces_for(policy)
        edit_seeds = {ns: self._seed(ns) for ns in namespaces}
        observations = []
        for role in roles:
            for ns in namespaces:
                observations.append(self._attempt(
                    role, ns, "create", expected(role, ns, "create", policy)))
                observations.append(self._attempt(
                    role, ns, "edit", expected(role, ns, "edit", policy), edit_seeds[ns]))
                observations.append(self._attempt(
                    role, ns, "move", expected(role, ns, "move", policy), self._seed(ns)))
            observations.append(self._attempt(
                role, UPLOAD_NAMESPACE, "upload",
                expected(role, UPLOAD_NAMESPACE, "upload", policy)))
        bad = self._mismatches(observations)
        if fence_off:
            stopped = [item["name"] for item in observations
                       if item["expected"] == "refuse" and item["actual"] == "allow"]
            over_refused = [item["name"] for item in observations
                            if item["expected"] == "allow" and item["actual"].startswith("refuse")]
            unexplained = [name for name in bad if name not in stopped]
            self.record("p0", "rights-matrix-core-only", "finding", observations,
                        notes="fence off; writes the fence would stop: " + ", ".join(stopped)
                        + "; over-refused (oracle allow, actual refuse): "
                        + (", ".join(over_refused) or "none"))
            self.assertEqual(over_refused, [])
            self.assertEqual(unexplained, [])
            return
        self.record("p0", "rights-matrix", "fail" if bad else "pass", observations,
                    notes=f"mismatches: {len(bad)}")
        self.assertEqual(bad, [])

    def test_deploy_mode_refuses_writers_and_keeps_bots(self) -> None:
        overlays = self._overlays()
        if self._fence_off(overlays):
            self.skipTest("p0-fence-off run: only (B) for the bot roles")
        policy = self._policy(overlays)
        namespaces = namespaces_for(policy)
        seeds = {ns: self._seed(ns) for ns in namespaces}
        set_flag(ROOT, "deploy-mode", "1")
        observations = []
        for role in ROLES:
            for ns in namespaces:
                observations.append(self._attempt(
                    role, ns, "create", expected_in_deploy_mode(role, ns, "create", policy)))
                observations.append(self._attempt(
                    role, ns, "edit", expected_in_deploy_mode(role, ns, "edit", policy),
                    seeds[ns]))
                observations.append(self._attempt(
                    role, ns, "move", expected_in_deploy_mode(role, ns, "move", policy),
                    seeds[ns]))
            observations.append(self._attempt(
                role, UPLOAD_NAMESPACE, "upload",
                expected_in_deploy_mode(role, UPLOAD_NAMESPACE, "upload", policy)))
        bad = self._mismatches(observations)
        self.record("p0", "deploy-mode-rights", "fail" if bad else "pass", observations,
                    notes=f"mismatches: {len(bad)}")
        self.assertEqual(bad, [])

    def test_untagged_publisher_edit_is_refused_by_the_guard(self) -> None:
        """WB-11: an ai-agent edit whose summary has no publish tag is refused; no revision."""
        title = self._seed(0)
        before = self._revid(title)
        with self.assertRaises(ApiError) as caught:
            self.api("publisher").edit(title, _text(0, uuid.uuid4().hex), SUMMARY)
        self.assertEqual(caught.exception.code, "cimwiki-publishguard-refused")
        self.assertEqual(self._revid(title), before)

    def test_read_only_blocks_every_role(self) -> None:
        overlays = self._overlays()
        if self._fence_off(overlays):
            self.skipTest("p0-fence-off run: only (B) for the bot roles")
        namespaces = namespaces_for(self._policy(overlays))
        # Seed pages and log every role in before the flag: MediaWiki refuses both while read-only.
        seeds = {ns: self._seed(ns) for ns in namespaces}
        for role in ROLES:
            self.api(role)
        set_flag(ROOT, "read-only", "WB-12 read-only probe")
        observations = []
        for role in ROLES:
            for ns in namespaces:
                observations.append(self._attempt(role, ns, "create", want=False))
                observations.append(self._attempt(role, ns, "edit", False, seeds[ns]))
                observations.append(self._attempt(role, ns, "move", False, seeds[ns]))
            observations.append(self._attempt(role, UPLOAD_NAMESPACE, "upload", want=False))
        bad = self._mismatches(observations)
        self.record("p0", "read-only-blocks-bots", "fail" if bad else "pass", observations,
                    notes=f"mismatches: {len(bad)}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
