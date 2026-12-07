"""Scoped Watchtower deploy drills D2-D4 (WB-19b1 piece B, Issue #41). Needs the throwaway stack. Loopback only.

Run: tools/dev/test.ps1 -Contract -Pattern test_deploy_drills_b.py. Same stack preconditions as
test_deploy_drills.py: the registry is up and stack.ps1 up -ComposeOverride stack/release/watchtower.yaml is
active. setUpClass builds v1 and v2 (setup step 1) and raises when the stack is not set up. It does not promote:
each drill brings web to its own starting point with sup.ensure_web, which promotes and runs one pass only when
web runs another digest. Each drill writes one evidence record to evidence/p0 ("prototype; does not satisfy gate 6").

Order and preconditions. unittest runs the drills alphabetically. D4 is named test_a_d4_rollback so it runs first in
this module, straight after D1 (test_deploy_drills.py, run before this file): its pre-v2 checkpoint is the one D1's
pass wrote. Each later pass prunes the oldest checkpoint (pre-update.sh keeps KEEP=3), so by D2 or D3 the pre-v2
dump is gone, and no checkpoint can be made without a v1-schema database (db_query is read-only). When D1 has not
run in the same stack run, D4 records fail with the observation "a complete pre-v2 checkpoint exists to restore".
D2 and D3 prepare their own state:
- D2 failed pre-update. Starts with web on v1. The 75 arm stops the db service (the fault: pre-update's runJobs
  step cannot reach the database, so it exits 75), promotes v2 and runs one pass, then starts db again in a
  finally block. Its non-75 arm is informational: it chmods the pre-update hook to 000 inside web (exec fails, so
  the status is not 75), runs one pass, and restores mode 755 in a finally block. The non-75 result goes to the
  notes only, because pre-update's own fail() always exits 75 and no test-only fault switch exists in the hooks.
- D3 failed post-update. Starts with web on v1. It builds a copy of v2's image whose baked bundle.json differs
  from its bundle label and pushes it to :live with docker push (no promote), then runs one pass. Restore, in the
  finally block after the evidence is written: clear deploy-mode by hand (it names this failed run's id, so a
  later pass could not clear it), promote v2 (the clean v2 digest was pushed at build time, so nothing is rebuilt)
  and run one pass. That leaves web on clean v2 with no hold.
- D4 rollback. Starts with web on v2 (the D1 state, reached with ensure_web). Promotes v1 and runs one pass, then
  records health with v2's cimwiki_probe table present. Restores restore_target(): the newest complete checkpoint
  whose dump has no cimwiki_probe table. setUp does not need it, but the drill raises at that point when no such
  checkpoint exists, so D1 must have run before it.
"""

from __future__ import annotations

from pathlib import Path

from tests.contract.base import ROOT, ContractTest
from tests.contract import deploy_drill_support as sup
from wikilib.stack import db_query


class DeployDrillsBTest(ContractTest):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.project = cls.stack.project
        sup.require_stack_setup()
        sup.build_releases()

    def setUp(self) -> None:
        self.obs: list[dict] = []
        self.complete = False  # set True as the last step of a drill body; False means it stopped early

    def _check(self, name: str, expected: object, actual: object) -> bool:
        return sup.observe(self.obs, name, expected, actual)

    def _record(self, name: str, noticed: bool | None, notes: str) -> None:
        # An early stop is a failed observation, so the record can never say pass for a drill that did not finish.
        if not self.complete:
            sup.observe(self.obs, "the drill ran to its last step", True, False)
        text = notes if self.obs else notes + " No observations were recorded; the drill stopped early."
        if not self.complete:
            text += " The drill stopped early; see the last observation."
        sup.record_evidence(name, sup.status_for(self.obs), self.obs, human_noticed=noticed, notes=text.strip())

    def _pre_v2_target(self) -> Path | None:
        """The newest complete pre-v2 checkpoint, or None when there is none (checked as an observation, not raised)."""
        try:
            return sup.restore_target()
        except RuntimeError:
            return None

    def _probe_count(self) -> int:
        return len(db_query(ROOT, "SHOW TABLES LIKE 'cimwiki_probe'"))

    def _user_edit_outcome(self) -> str:
        """'refused' unless the user edit is accepted. An exception counts as refused (the drill records it)."""
        try:
            reply = self.api("user").edit(self.unique_title("", "DeployDrillD3"),
                                          "== D3 ==\nuser edit during a held post-update", "WB-19b1 D3 user edit")
            return "accepted" if reply.get("edit", {}).get("result") == "Success" else "refused"
        except Exception:
            return "refused"

    # D2

    def test_d2_failed_pre_update(self) -> None:
        noticed: bool | None = None
        notes = "D2 failed pre-update: promote v2, fault (db stopped), one pass."
        try:
            sup.ensure_web("v1", self.project)
            before = sup.checkpoints()
            log_before = sup.deploy_log()
            promoted = sup.promote("v2")
            self._check("promote v2 exits 0", 0, promoted.returncode)
            sup.db_down(self.project)
            try:
                done = sup.one_pass(self.project)
            finally:
                sup.db_up(self.project)
            notes += f" Pass exit code {done.returncode}."
            flag = sup.read_flag("deploy-mode")
            lines = sup.new_log_lines(log_before)
            self._check("web still runs v1's digest (update held)", sup.version_image_id("v1"),
                        sup.web_digest(self.project))
            self._check("deploy-mode is absent (the hook removed its own flag)", None, flag)
            self._check("no partial dump is left", [], sup.partial_checkpoints())
            self._check("no checkpoint is added by the held pass", [], sorted(sup.checkpoints() - before))
            self._check("deploy.log has one pre-update FAILED line", 1,
                        sum("pre-update FAILED" in line for line in lines))
            self._check("the failed step is runJobs (the db fault reached the hook)", True,
                        any("step=runJobs" in line for line in lines))
            noticed = sup.visible_to_human(flag, lines)
            notes += " " + self._non_75_arm()
            self.complete = True
        finally:
            self._record("deploy-failed-pre-update", noticed, notes)
            sup.hook_mode(self.project, "755")

    def _non_75_arm(self) -> str:
        """Informational: a pre-update hook that cannot run (exec status not 75). Returns the text for the notes.
        It adds no observation, so it cannot change the D2 status. The hook is restored by the caller's finally."""
        before_mode = sup.hook_mode(self.project, "000")
        log_before = sup.deploy_log()
        done = sup.one_pass(self.project)
        web = sup.web_digest(self.project)
        label = {sup.version_image_id("v1"): "v1", sup.version_image_id("v2"): "v2"}.get(web, "another image")
        flag = sup.read_flag("deploy-mode")
        lines = sup.new_log_lines(log_before)
        return (f"Non-75 arm (informational): chmod 000 rc={before_mode.returncode}, pass exit "
                f"{done.returncode}, web runs {label}, deploy-mode {'present' if flag else 'absent'}, "
                f"new deploy.log lines {len(lines)}.")

    # D3

    def test_d3_failed_post_update(self) -> None:
        noticed: bool | None = None
        notes = "D3 failed post-update: a tampered image pushed to :live without promote, one pass."
        try:
            sup.ensure_web("v1", self.project)
            release_rev = self.api("sysop").latest(sup.RELEASE_PAGE)[0]
            before = sup.checkpoints()
            log_before = sup.deploy_log()
            tampered_id = sup.push_tampered_live("v2")
            sup.one_pass(self.project)
            sup.wait_for_post_update_lock(self.project)
            flag = sup.read_flag("deploy-mode")
            lines = sup.new_log_lines(log_before)
            self._check("web runs the tampered image (the scenario is real)", tampered_id,
                        sup.web_digest(self.project))
            run_id = (sup.read_flag("deploy-run") or "").strip()
            self._check("deploy-mode stays set and carries this run's id", True,
                        bool(flag and run_id and flag.strip().endswith(f"run={run_id}")))
            failed_lines = sum("post-update FAILED" in line for line in lines)
            self._check("deploy.log has at least one post-update FAILED line", True, failed_lines >= 1)
            # Issue expectation kept as an observation. It fails when the hook writes more than one line for one
            # failure: post-update.sh runs once from entrypoint.sh (background, every start) and once from the
            # Watchtower post-update label, and each run that fails appends its own line. Finding, not a test bug.
            self._check("deploy.log has one post-update FAILED line (Issue expectation)", 1, failed_lines)
            notes += (f" post-update FAILED lines for this failure: {failed_lines} (finding: one line expected;"
                      f" post-update.sh runs from entrypoint.sh and from the Watchtower label). New deploy.log"
                      f" lines after the tampered start: {len(lines)}.")
            self._check("sync-bot wrote no page (release page revision unchanged)", release_rev,
                        self.api("sysop").latest(sup.RELEASE_PAGE)[0])
            added = sorted(sup.checkpoints() - before)
            self._check("the pre-update dump is kept (added and not rotated out)", True,
                        bool(added) and all(name in sup.checkpoints() for name in added))
            self._check("a user edit is refused while held", "refused", self._user_edit_outcome())
            self._check("reads are served (siteinfo answers)", True, sup.web_health())
            noticed = sup.visible_to_human(flag, lines)
            self.complete = True
        finally:
            self._record("deploy-failed-post-update", noticed, notes)
            self._restore_clean_v2()

    def _restore_clean_v2(self) -> None:
        """Clear the held flag by hand, promote the clean v2 digest and run one pass (see the docstring)."""
        sup.reset_flags("deploy-mode")
        promoted = sup.promote("v2")
        if promoted.returncode != 0:
            raise RuntimeError(f"restore promote v2 failed: {(promoted.stdout + promoted.stderr)[-1000:]}")
        sup.one_pass(self.project)
        sup.wait_for_post_update_lock(self.project)
        sup.require_web_runs("v2", self.project)

    # D4

    def test_a_d4_rollback(self) -> None:
        """D4 runs first in this module (see the docstring): it needs D1's pre-v2 checkpoint."""
        noticed: bool | None = None
        notes = "D4 rollback: promote v1 on the D1 state, one pass, then restore the pre-v2 checkpoint."
        try:
            sup.ensure_web("v2", self.project)
            self._check("cimwiki_probe is present on the D1 state", 1, self._probe_count())
            target = self._pre_v2_target()
            self._check("a complete pre-v2 checkpoint exists to restore", True, target is not None)
            notes += (f" Restore target {target.name} (no cimwiki_probe table)." if target
                      else " No complete pre-v2 checkpoint was found, so the restore steps did not run.")
            log_before = sup.deploy_log()
            promoted = sup.promote("v1")
            self._check("promote v1 exits 0", 0, promoted.returncode)
            sup.one_pass(self.project)
            sup.wait_for_post_update_lock(self.project)
            flag = sup.read_flag("deploy-mode")
            lines = sup.new_log_lines(log_before)
            self._check("web runs v1's digest after the rollback pass", sup.version_image_id("v1"),
                        sup.web_digest(self.project))
            self._check("deploy-mode is absent after the rollback pass", None, flag)
            self._check("health with v2's probe table present: siteinfo answers", True, sup.web_health())
            self._check("health with v2's probe table present: probe table still there", 1, self._probe_count())
            self._check("deploy.log has no FAILED line for the rollback", 0,
                        sum(" FAILED " in line for line in lines))
            noticed = sup.visible_to_human(flag, lines)
            if target is not None:
                restored = sup.restore(target)
                self._check("stack.ps1 restore of the pre-v2 checkpoint exits 0", 0, restored.returncode)
                self._check("health after restore: siteinfo answers", True, sup.web_health())
                self._check("health after restore: probe table absent (pre-v2 schema)", 0, self._probe_count())
            self.complete = True
        finally:
            self._record("deploy-rollback", noticed, notes)


if __name__ == "__main__":
    import unittest

    unittest.main()
