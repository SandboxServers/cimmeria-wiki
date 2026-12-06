"""Scoped Watchtower deploy drills (WB-19b1, Issue #41). Needs the throwaway stack. Loopback only.

Run: tools/dev/test.ps1 -Contract -Pattern test_deploy_drills.py. Preconditions, raised as errors (not
skipped) when one is false: the registry is up, and the stack runs with
stack.ps1 up -ComposeOverride stack/release/watchtower.yaml. setUpClass then builds and makes v1 and v2,
promotes v1 (setup steps 1 and 2), and then leaves web on v1's digest. A rebuild gives v1 a new digest, so web
can still run the digest from an earlier stack up; ensure_web then runs one Watchtower pass (the update path)
and raises unless web runs v1's digest. The shared helpers live in deploy_drill_support.py.

Only D1 (good update) is in this module so far. D2-D7 are added as further classes or methods on the same
helpers. Each drill writes one evidence record to evidence/p0 through wikilib.evidence, and the record
says "prototype; does not satisfy gate 6".
"""

from __future__ import annotations

from tests.contract.base import ContractTest, ROOT
from tests.contract import deploy_drill_support as sup
from wikilib.stack import db_query


class DeployDrillsTest(ContractTest):
    observations: list[dict] = []
    human_noticed: bool | None = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.project = cls.stack.project
        sup.require_stack_setup()
        sup.build_releases()
        promoted = sup.promote("v1")
        if promoted.returncode != 0:
            raise RuntimeError(f"promote v1 failed: {(promoted.stdout + promoted.stderr)[-1000:]}")
        sup.ensure_web("v1", cls.project)
        cls.observations = []
        cls.human_noticed = None

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            if cls.observations:
                sup.record_evidence("deploy-good-update", sup.status_for(cls.observations), cls.observations,
                                    human_noticed=cls.human_noticed,
                                    notes="D1 good update: promote v2, one Watchtower pass.")
        finally:
            super().tearDownClass()

    def setUp(self) -> None:
        sup.wait_for_post_update_lock(self.project)
        sup.reset_flags("read-only", "deploy-mode")

    def _check(self, name: str, expected: object, actual: object) -> bool:
        return sup.observe(type(self).observations, name, expected, actual)

    # D1

    def test_d1_good_update(self) -> None:
        before_checkpoints = sup.checkpoints()
        log_before = sup.deploy_log()
        promoted = sup.promote("v2")
        self._check("promote v2 exits 0", 0, promoted.returncode)
        done = sup.one_pass(self.project)
        self._check("one Watchtower pass exits 0", 0, done.returncode)
        self._check("web runs v2's digest", sup.version_image_id("v2"), sup.web_digest(self.project))
        self._check("cimwiki_probe table exists", 1, len(db_query(ROOT, "SHOW TABLES LIKE 'cimwiki_probe'")))
        flag = sup.read_flag("deploy-mode")
        self._check("deploy-mode is absent after the pass", None, flag)
        self._check("MediaWiki:Cimwiki-release.json names v2", "v2",
                    sup.release_data_version(self.api("sysop")))
        try:
            reply = self.api("user").edit(self.unique_title("", "DeployDrillD1"),
                                          "== D1 ==\nuser edit after the update", "WB-19b1 D1 user edit")
            edited = reply.get("edit", {}).get("result")
        except Exception as exc:  # the refusal is recorded, not raised
            edited = f"error:{type(exc).__name__}"
        self._check("a user edit succeeds after the update", "Success", edited)
        added = sorted(sup.checkpoints() - before_checkpoints)
        self._check("one checkpoint is added by the pass", 1, len(added))
        kept = len(sup.checkpoints())
        self._check("keep-3 holds (at most 3 complete checkpoints)", True, kept <= sup.KEEP)
        self._check("web answers siteinfo after the update", True, sup.web_health())
        new_lines = sup.new_log_lines(log_before)
        self._check("deploy.log has no FAILED line for a good update", 0,
                    sum(" FAILED " in line for line in new_lines))
        type(self).human_noticed = sup.visible_to_human(flag, new_lines)
        failed = [item["name"] for item in type(self).observations if not item["ok"]]
        self.assertEqual(failed, [], "D1 observations that did not match")


if __name__ == "__main__":
    import unittest

    unittest.main()
