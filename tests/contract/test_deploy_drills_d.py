"""Scoped Watchtower deploy drill D6 hard-kill recovery (WB-19b2 piece D, Issue #41). Needs the throwaway stack.
Loopback only.

Run: tools/dev/test.ps1 -Contract -Pattern test_deploy_drills_d.py. Same stack preconditions as
test_deploy_drills.py, test_deploy_drills_b.py and test_deploy_drills_c.py: the registry is up and
stack.ps1 up -ComposeOverride stack/release/watchtower.yaml is active. setUpClass builds v1 and v2 and raises
when the stack is not set up. Nothing here touches GHCR or deploy/colo/.

D6 has two cases, and one test method runs both so that one evidence record (deploy-hard-kill) covers both.
The holds are deterministic: docker pause of the db container freezes any hook step that needs the database.
Each case ends with docker compose up -d web, as an operator would after a hard kill.

- (a) Pre-update hold. db is paused before the pass starts, so pre-update blocks in runJobs inside the OLD web
  container, after it has written deploy-run and deploy-mode. When the flag and deploy-run show that hold,
  docker kill stops the old web. The state left behind is recorded (flag, deploy-run, the killed container's
  docker facts, digest, checkpoint and temp files). Then db is unpaused (and waited for healthy) and docker
  compose up -d web restarts the web. compose starts the image :live names, which is v2 after the promote, and
  the digest check records which image answered. The flag is cleared once health passes. The killed container is recorded
  with its restart policy and restart count, because the first run showed it still running after the kill.
  Watchtower starts the same container id again when the kill makes its pre-update hook fail (see the notes
  text of case a), so the 'no longer running' observation is a recorded finding, not a harness fault.
- (b) Post-update hold. db is paused once the new checkpoint exists (pre-update has finished), so the swapped
  NEW web blocks in post-update's update.php. When the new web runs v2's digest and the post-update lock is held,
  docker kill stops the new web. Then db is unpaused and docker compose up -d web restarts it. deploy-mode must
  stay set until health passes, then be cleared; deploy-run must still hold the flag's id; deploy.log must carry
  the entrypoint restart line with that id.

Cleanup: db is unpaused by addCleanup and by the case itself, a pass that is still running is killed by
addCleanup, and web is brought back with compose up -d web when it is not running. The registry is never removed
(see test_deploy_drills_c.py).

Order: each case prepares its own state with ensure_web and a flag reset. A case that raises is recorded as an
observation that did not match, so a fail record names the step that stopped. The record is written in finally.
"""

from __future__ import annotations

from tests.contract.base import ContractTest
from tests.contract import deploy_drill_support as sup


class DeployDrillsDTest(ContractTest):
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

    def _record(self, noticed: bool | None, notes: str) -> None:
        text = notes if self.obs else notes + " No observations were recorded; the drill stopped early."
        sup.record_evidence("deploy-hard-kill", sup.status_for(self.obs), self.obs, human_noticed=noticed,
                            notes=text.strip())

    def _run_case(self, label: str, case) -> dict | None:
        """Run one case. An exception is one failed observation, so the record says where the case stopped."""
        try:
            return case()
        except Exception as exc:  # recorded as a failed observation; the test then goes on to the record
            self._check(f"{label}: case ran without an error", "no error",
                        type(exc).__name__ + ": " + str(exc)[:200])
            return None

    def _ensure_web_running(self) -> None:
        """Cleanup: bring web back with compose up -d web when no web container is running."""
        if sup.running_web_image(self.project) is None:
            sup.web_up(self.project)

    def test_d6_hard_kill_recovery(self) -> None:
        notes = "D6 hard-kill recovery: (a) old web killed in the pre-update hold, (b) new web killed in post-update."
        results: list[dict | None] = []
        self.addCleanup(self._ensure_web_running)
        try:
            results.append(self._run_case("a", self._case_a))
            results.append(self._run_case("b", self._case_b))
        finally:
            flags = [r["noticed"] for r in results if r is not None]
            noticed = all(flags) if len(flags) == 2 else None
            notes += " " + " ".join(r["notes"] for r in results if r is not None)
            self._record(noticed, notes)

    def _pass_start(self) -> object:
        """Start one Watchtower pass that the case may kill around; it is stopped by cleanup if still running."""
        proc = sup.one_pass_start(self.project)
        self.addCleanup(sup.stop_pass, proc)
        return proc

    # Case (a): the old web is killed during pre-update.

    def _case_a(self) -> dict:
        project = self.project
        sup.ensure_web("v1", project)
        sup.reset_flags("read-only", "deploy-mode")
        sup.wait_for_post_update_lock(project)
        v1 = sup.version_image_id("v1")
        v2_digest = sup.version_image_id("v2")
        log_before = sup.deploy_log()
        self._check("a: promote v2 exits 0", 0, sup.promote("v2").returncode)
        old = sup.web_container_id(project)
        self._check("a: the old web runs v1's digest before the pass", v1, sup.web_digest(project))
        db = sup.db_pause(project)
        self.addCleanup(sup.db_unpause, db)
        proc = self._pass_start()
        held = sup.wait_for(sup.hold_reached, timeout=600)
        self._check("a: pre-update hold reached (deploy-mode and deploy-run carry one id)", True, held)
        if not held:
            raise RuntimeError("pre-update hold was not reached within 600 s")
        run_id = sup.flag_run_id(sup.read_flag("deploy-mode"))
        sup.docker_kill(old)
        facts_at_kill = sup.container_facts(old)
        rc, out = sup.pass_finish(proc, timeout=600)
        flag_after = sup.read_flag("deploy-mode")
        lines = sup.new_log_lines(log_before)
        facts_after = sup.container_facts(old)
        named = sup.pass_lines_naming(out, old)
        self._check("a: the killed old web is no longer running", True, sup.container_state(old) != "running")
        self._check("a: deploy-mode is left set by the kill with the same run id", True,
                    run_id is not None and sup.flag_run_id(flag_after) == run_id)
        self._check("a: the killed container still runs v1's digest (no swap happened)", v1, sup.image_of(old))
        partial = sup.partial_checkpoints()
        noticed = sup.visible_to_human(flag_after, lines)
        state = (f"a: pass exit code {rc}; run={run_id}; deploy-run={sup.deploy_run_id()}; "
                 f"deploy-mode after kill={flag_after!r}; partial checkpoints={partial}; "
                 f"killed container at kill={facts_at_kill}; after pass={facts_after}; "
                 f"digest={sup.image_of(old)}; pass lines naming it={named}. "
                 "Restart cause: Watchtower, not this harness (the harness sends only docker kill and docker compose up -d web). "
                 "The pass stops the old web for restart, runs its pre-update hook inside it, and the kill makes that hook "
                 "exit 137; Watchtower then logs 'Pre-update command failed' and 'Starting container by ID' for the same "
                 "container id, so the old web runs again with v1's digest. The observation 'the killed old web is no longer "
                 "running' is expected to fail on that account, and the record keeps it as a finding. "
                 "Human steps (runbook line for a hard-killed pre-update hold): check deploy-mode and deploy-run; "
                 "when no post-update lock is held, run docker compose up -d web; clear deploy-mode by hand only "
                 "after health passes; remove a *.partial checkpoint only after confirming no pre-update is running.")
        sup.db_unpause(db)
        self._check("a: compose up -d web exits 0", 0, sup.web_up(project).returncode)
        recovered = sup.wait_for(lambda: sup.web_health() and not sup.lock_held(project), timeout=900)
        self._check("a: web recovers and answers health after the restart", True, recovered)
        self._check("a: deploy-mode is cleared once health passes", None, sup.read_flag("deploy-mode"))
        self._check("a: deploy.log has the restart line for this run id", True,
                    sup.restart_line_logged(log_before, run_id))
        # compose up -d web starts the image that the :live tag names now, which is v2 after promote("v2").
        # The spec records this state (WB-19b D6(a)); the expectation is what compose does, not a held update.
        self._check("a: web runs the image :live names after recovery (v2 after promote)", v2_digest,
                    sup.web_digest(project))
        tmp = sup.web_tmp_names(project)
        return {"noticed": noticed, "notes": state + f" After restart: /tmp cimwiki files={tmp}."}

    # Case (b): the new web is killed during post-update.

    def _case_b(self) -> dict:
        project = self.project
        sup.ensure_web("v1", project)
        sup.reset_flags("read-only", "deploy-mode")
        sup.wait_for_post_update_lock(project)
        v2 = sup.version_image_id("v2")
        log_before = sup.deploy_log()
        self._check("b: promote v2 exits 0", 0, sup.promote("v2").returncode)
        before = sup.checkpoints()
        proc = self._pass_start()
        dumped = sup.wait_for(lambda: bool(sup.checkpoints() - before), timeout=900)
        self._check("b: pre-update wrote its checkpoint before the hold", True, dumped)
        db = sup.db_pause(project)
        self.addCleanup(sup.db_unpause, db)
        held = sup.wait_for(lambda: sup.running_web_image(project) == v2 and sup.lock_held(project), timeout=900)
        self._check("b: the new web runs v2's digest with post-update holding the lock", True, held)
        if not held:
            raise RuntimeError("post-update hold was not reached within 900 s")
        run_id = sup.flag_run_id(sup.read_flag("deploy-mode"))
        self._check("b: deploy-mode carries a run id before the kill", True, run_id is not None)
        sup.docker_kill(sup.web_container_id(project))
        rc, _ = sup.pass_finish(proc, timeout=600)
        flag_after = sup.read_flag("deploy-mode")
        self._check("b: deploy-mode is still set after the kill with the same run id", True,
                    run_id is not None and sup.flag_run_id(flag_after) == run_id)
        noticed = sup.visible_to_human(flag_after, sup.new_log_lines(log_before))
        state = f"b: pass exit code {rc}; run={run_id}; deploy-run={sup.deploy_run_id()}."
        sup.db_unpause(db)
        self._check("b: compose up -d web exits 0", 0, sup.web_up(project).returncode)
        self._check("b: deploy-mode is still set right after the restart (before health passes)", True,
                    sup.read_flag("deploy-mode") is not None)
        recovered = sup.wait_for(lambda: sup.web_health() and not sup.lock_held(project), timeout=900)
        self._check("b: web recovers and answers health after the restart", True, recovered)
        self._check("b: deploy-mode is cleared once health passes", None, sup.read_flag("deploy-mode"))
        self._check("b: deploy-run still holds the flag's run id", run_id, sup.deploy_run_id())
        self._check("b: deploy.log has the entrypoint restart line for this run id", True,
                    sup.restart_line_logged(log_before, run_id))
        self._check("b: web runs v2's digest after recovery", v2, sup.web_digest(project))
        return {"noticed": noticed, "notes": state}


if __name__ == "__main__":
    import unittest

    unittest.main()
