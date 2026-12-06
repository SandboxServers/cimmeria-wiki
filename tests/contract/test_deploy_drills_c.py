"""Scoped Watchtower deploy drills D5 and D7 (WB-19b2 piece C, Issue #41). Needs the throwaway stack. Loopback only.

Run: tools/dev/test.ps1 -Contract -Pattern test_deploy_drills_c.py. Same stack preconditions as
test_deploy_drills.py and test_deploy_drills_b.py: the registry is up and stack.ps1 up -ComposeOverride
stack/release/watchtower.yaml is active. setUpClass builds v1 and v2 and raises when the stack is not set up.
Each drill brings web to its own starting point with sup.ensure_web (which promotes and runs one pass only when
web runs another digest). Each drill writes one evidence record to evidence/p0 ("prototype; does not satisfy
gate 6"). Nothing here touches GHCR or deploy/colo/. D6 (hard-kill recovery) is not in this piece.

- D5 read-only skip. Starts with web on v1. Sets the read-only flag, promotes v2 and runs one pass. The pass must
  skip (exit 75 from pre-update), leave web on v1, leave read-only set and leave deploy-mode absent. Then read-only
  is cleared and one pass runs: web must now run v2. If the fork updated while read-only was set, the record is
  fail with that observation. read-only is cleared in the finally block.
- D7 registry down. Starts with web and :live both on v1 (ensure_web, then promote v1). Stops the loopback
  registry container with docker stop (the volume is kept) and runs one pass: web unchanged and healthy,
  deploy-mode absent, and the registry failure visible in Watchtower's output. The registry is started again by an
  addCleanup, and the drill then runs one more pass with the registry back: nothing changes, because :live still
  names v1 until the next promote.

Order: unittest runs the drills alphabetically (D5 then D7). Each prepares its own state with ensure_web.
"""

from __future__ import annotations

from tests.contract.base import ContractTest
from tests.contract import deploy_drill_support as sup


class DeployDrillsCTest(ContractTest):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.project = cls.stack.project
        sup.require_stack_setup()
        sup.build_releases()

    def setUp(self) -> None:
        self.obs: list[dict] = []

    def _check(self, name: str, expected: object, actual: object) -> bool:
        return sup.observe(self.obs, name, expected, actual)

    def _record(self, name: str, noticed: bool | None, notes: str) -> None:
        text = notes if self.obs else notes + " No observations were recorded; the drill stopped early."
        sup.record_evidence(name, sup.status_for(self.obs), self.obs, human_noticed=noticed, notes=text.strip())

    # D5

    def test_d5_read_only_skip(self) -> None:
        noticed: bool | None = None
        notes = "D5 read-only skip: read-only set, promote v2, one pass; then read-only cleared and one pass."
        try:
            sup.ensure_web("v1", self.project)
            sup.set_flag("read-only")
            log_before = sup.deploy_log()
            promoted = sup.promote("v2")
            self._check("promote v2 exits 0", 0, promoted.returncode)
            done = sup.one_pass(self.project)
            sup.wait_for_post_update_lock(self.project)
            out = sup.pass_log(done)
            flag = sup.read_flag("deploy-mode")
            lines = sup.new_log_lines(log_before)
            notes += f" Skip pass exit code {done.returncode}."
            self._check("Watchtower logged the exit 75 skip", True, "pre-update exit code 75" in out)
            self._check("the pre-update hook logged the read-only skip", True,
                        "read-only is set; update skipped" in out)
            self._check("web still runs v1's digest (update skipped)", sup.version_image_id("v1"),
                        sup.web_digest(self.project))
            self._check("read-only is still set after the pass", True, sup.read_flag("read-only") is not None)
            self._check("deploy-mode is absent", None, flag)
            noticed = sup.visible_to_human(flag, lines)
            sup.reset_flags("read-only")
            done2 = sup.one_pass(self.project)
            sup.wait_for_post_update_lock(self.project)
            notes += f" Clear pass exit code {done2.returncode}."
            self._check("web runs v2's digest after read-only is cleared and one pass runs",
                        sup.version_image_id("v2"), sup.web_digest(self.project))
        finally:
            self._record("deploy-read-only-skip", noticed, notes)
            sup.reset_flags("read-only")

    # D7

    def test_d7_registry_down(self) -> None:
        noticed: bool | None = None
        notes = "D7 registry down: web and :live on v1, loopback registry container stopped, one pass."
        container = sup.registry_container()
        self.addCleanup(sup.registry_start, container)
        try:
            sup.ensure_web("v1", self.project)
            promoted = sup.promote("v1")
            self._check("promote v1 exits 0 (web and :live agree before the stop)", 0, promoted.returncode)
            log_before = sup.deploy_log()
            sup.registry_stop(container)
            done = sup.one_pass(self.project)
            sup.wait_for_post_update_lock(self.project)
            out = sup.pass_log(done)
            flag = sup.read_flag("deploy-mode")
            lines = sup.new_log_lines(log_before)
            notes += f" Pass exit code {done.returncode}; Watchtower named {sup.registry_failure_words(out)}."
            self._check("web runs v1's digest after the pass (unchanged)", sup.version_image_id("v1"),
                        sup.web_digest(self.project))
            self._check("web is healthy", True, sup.web_health())
            self._check("deploy-mode is absent", None, flag)
            self._check("the registry failure appears in Watchtower's output", True,
                        bool(sup.registry_failure_words(out)))
            noticed = sup.visible_to_human(flag, lines)
            sup.registry_start(container)
            done2 = sup.one_pass(self.project)
            sup.wait_for_post_update_lock(self.project)
            notes += f" Pass with the registry back exit code {done2.returncode}."
            self._check("web runs v1's digest with the registry back (nothing changes until a promote)",
                        sup.version_image_id("v1"), sup.web_digest(self.project))
            self._check("deploy-mode is still absent", None, sup.read_flag("deploy-mode"))
            self._check("web is healthy with the registry back", True, sup.web_health())
        finally:
            self._record("deploy-registry-down", noticed, notes)


if __name__ == "__main__":
    import unittest

    unittest.main()
