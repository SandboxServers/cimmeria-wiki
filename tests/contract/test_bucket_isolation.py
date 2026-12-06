"""Contract test for WB-16 Bucket write isolation (P1, synthetic prototype). Needs the stack.

Run through tools/dev/test.ps1 -Contract -Pattern test_bucket_isolation.py with the stack up
as `stack.ps1 up -Overlay p1-bucket`. Setup fails unless p1-bucket is listed in
stack/state/stack.json. Cases I1-I10 are observations: a refused or unexpected outcome is
recorded in evidence/p1 as a fail or finding and does not stop the run. Only setup errors raise.
Rows are read with db_query on bucket__ability_record (Bucket's table for ability_record).

Cases I4, I5 and I10 act as MAINT_ROLE, a test-only maintenance group (p1-maint) defined by
stack/overlays/p1-bucket.php. It models a privileged maintenance path that does not exist in
production and is a stack-only fixture; it is reachable only while p1-bucket is active. The
restricted roles (autoconfirmed, moderator, sysop, import-bot) stay refused where I10 asserts it.
"""

from __future__ import annotations

import hashlib
import json
import time
import unittest
import uuid

from tests.contract.base import ROOT, ContractTest
from wikilib.mwapi import ApiError
from wikilib.stack import db_query

P1 = ROOT / "stack" / "p1"
TABLE = "bucket__ability_record"
SCHEMA_TITLE = "Bucket:ability_record"
MODULE_TITLE = "Module:RecordStore"
SETTLE_SECONDS = 8.0
EVIDENCE_CHECK = "bucket-write-isolation"
ROLES_EDIT_RECORD = ("user", "autoconfirmed", "trusted", "moderator", "sysop")
# Test-only maintenance role (p1-maint, stack fixture); see the module docstring.
MAINT_ROLE = "p1-maint"
UNDELETE_REFUSED = ("autoconfirmed", "moderator", "sysop", "import-bot")


def _invoke(ability_id: int) -> str:
    return "{{#invoke:RecordStore|put|id=%d|name=Example %d|tier=1|cooldown=2.5}}" % (ability_id, ability_id)


def _rows(pid: int) -> list[list[str]]:
    sql = (f"SELECT _page_id, _index, id, name, tier, cooldown FROM {TABLE} "
           f"WHERE _page_id = {int(pid)} ORDER BY _index")
    return db_query(ROOT, sql)


def _digest(rows: list[list[str]]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode("utf-8")).hexdigest()


class BucketIsolationTests(ContractTest):
    def setUp(self) -> None:
        self.obs: list[dict] = []

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cfg = json.loads((ROOT / "stack" / "state" / "stack.json").read_text(encoding="utf-8"))
        if "p1-bucket" not in cfg.get("overlays", []):
            raise AssertionError("p1-bucket is not active; run stack.ps1 up -Overlay p1-bucket")

    # helpers -------------------------------------------------------------------------------

    def _obs(self, name: str, expected: str, actual: str, ok: bool) -> None:
        self.obs.append({"name": name, "expected": expected, "actual": actual, "ok": bool(ok)})

    def _pid(self, title: str) -> int | None:
        pages = self.api("sysop").get(action="query", titles=title)["query"]["pages"]
        pid = pages[0].get("pageid") if pages else None
        return int(pid) if pid else None

    def _act(self, role: str, **params) -> dict:
        client = self.api(role)
        return client.post(token=client.token("csrf"), **params)

    def _wait_rows(self, pid: int, want: int, timeout: float = 45.0) -> list[list[str]]:
        end = time.monotonic() + timeout
        rows = _rows(pid)
        while len(rows) != want and time.monotonic() < end:
            time.sleep(2.0)
            rows = _rows(pid)
        return rows

    def _settled_rows(self, pid: int) -> list[list[str]]:
        time.sleep(SETTLE_SECONDS)
        return _rows(pid)

    def _refused(self, role: str, title: str, text: str) -> tuple[bool, str]:
        try:
            self.api(role).edit(title, text, "WB-16 synthetic probe")
            return False, "accepted"
        except ApiError as exc:
            return True, exc.code

    # setup and cases -----------------------------------------------------------------------

    def _setup(self) -> None:
        schema = (P1 / "Bucket_ability_record.json").read_text(encoding="utf-8")
        lua = (P1 / "Module_RecordStore.lua").read_text(encoding="utf-8")
        self.api("sync-bot").edit(SCHEMA_TITLE, schema, "WB-16 synthetic schema")
        self.api("sync-bot").edit(MODULE_TITLE, lua, "WB-16 synthetic module")
        for ability_id in (2, 3, 4):
            self.api("import-bot").edit(f"Record:Ability/{ability_id}", _invoke(ability_id),
                                        "WB-16 synthetic record")
        self.original_lua = lua

    def _i1(self) -> None:
        self.api("import-bot").edit("Record:Ability/1", _invoke(1), "WB-16 I1")
        self.pid1 = self._pid("Record:Ability/1")
        rows = self._wait_rows(self.pid1 or 0, 1)
        ok = len(rows) == 1 and rows[0][0] == str(self.pid1)
        self._obs("I1", "one row keyed to the Record page id", f"{len(rows)} rows", ok)

    def _i2(self) -> None:
        title = self.unique_title("", "WB16 Main I2")
        self.api("autoconfirmed").edit(title, _invoke(2), "WB-16 I2")
        self.main2 = self._pid(title)
        rows = self._settled_rows(self.main2 or 0)
        self._obs("I2", "no row for the Main page", f"{len(rows)} rows", self.main2 is not None and not rows)

    def _i3(self) -> None:
        before = _digest(_rows(self.pid1 or 0))
        title = self.unique_title("", "WB16 Transclude I3")
        self.api("autoconfirmed").edit(title, "{{:Record:Ability/1}}", "WB-16 I3")
        self.title3 = title
        self.main3 = self._pid(title)
        rows = self._settled_rows(self.main3 or 0)
        after = _digest(_rows(self.pid1 or 0))
        self._obs("I3", "no row for the transcluding Main page", f"{len(rows)} rows", not rows)
        self._obs("I3", "Record page rows unchanged", "unchanged" if before == after else "changed",
                  before == after)

    def _i4(self) -> None:
        pid2 = self._pid("Record:Ability/2")
        title = self.unique_title("", "WB16 Moved I4")
        self._act(MAINT_ROLE, action="move", **{"from": "Record:Ability/2"}, to=title,
                  noredirect=1, movetalk=0, reason="WB-16 I4")
        rows = self._settled_rows(pid2 or 0)
        self._obs("I4", "no row left under a non-Record page", f"{len(rows)} rows remain", not rows)

    def _i5(self) -> None:
        pid3 = self._pid("Record:Ability/3")
        before = self._wait_rows(pid3 or 0, 1)
        digest = _digest(before)
        self._act(MAINT_ROLE, action="delete", title="Record:Ability/3", reason="WB-16 I5")
        after_delete = self._settled_rows(pid3 or 0)
        self._obs("I5", "rows removed by delete", f"{len(after_delete)} rows", not after_delete)
        self._act(MAINT_ROLE, action="undelete", title="Record:Ability/3", reason="WB-16 I5")
        restored = self._wait_rows(self._pid("Record:Ability/3") or 0, len(before))
        self._obs("I5", "rows identical after undelete", "identical" if _digest(restored) == digest
                  else "differ", _digest(restored) == digest)

    def _i6(self) -> None:
        before = _digest(_rows(self.pid1 or 0))
        self.api("import-bot").edit("Record:Ability/1", _invoke(1), "WB-16 I6 null edit")
        self._act("sysop", action="purge", titles="Record:Ability/1|" + self.title3, forcelinkupdate=1)
        marker = uuid.uuid4().hex[:8]
        self.api("sync-bot").edit(MODULE_TITLE, self.original_lua + f"\n-- WB-16 I6 {marker}\n",
                                  "WB-16 I6 module change")
        rows = self._wait_rows(self.pid1 or 0, 1)
        self._obs("I6", "Record page re-derived to the same row", f"{len(rows)} rows",
                  len(rows) == 1 and _digest(rows) == before)
        main2 = _rows(self.main2 or 0)
        main3 = _rows(self.main3 or 0)
        self._obs("I6", "only Record pages contribute rows", f"Main rows {len(main2)} and {len(main3)}",
                  not main2 and not main3)

    def _i7(self) -> None:
        schema = (P1 / "Bucket_ability_record.json").read_text(encoding="utf-8")
        for role in ("autoconfirmed", "import-bot"):
            refused, code = self._refused(role, SCHEMA_TITLE, schema)
            self._obs("I7", f"{role} refused on schema page", code, refused)
        try:
            self.api("sync-bot").edit(SCHEMA_TITLE, schema, "WB-16 I7 sync-bot")
            self._obs("I7", "sync-bot allowed on schema page", "allowed", True)
        except ApiError as exc:
            self._obs("I7", "sync-bot allowed on schema page", exc.code, False)

    def _i8(self) -> None:
        before = _digest(_rows(self.pid1 or 0))
        for role in ROLES_EDIT_RECORD:
            refused, code = self._refused(role, "Record:Ability/1", "WB-16 I8 refused edit")
            self._obs("I8", f"{role} refused editing Record page", code, refused)
        self._obs("I8", "Record row unchanged", "unchanged" if _digest(_rows(self.pid1 or 0)) == before
                  else "changed", _digest(_rows(self.pid1 or 0)) == before)

    def _i9(self) -> None:
        title = self.unique_title("", "WB16 Main I9")
        self.api("autoconfirmed").edit(title, _invoke(5), "WB-16 I9")
        pid = self._pid(title)
        target = self.unique_title("Record", "Ability/9")
        try:
            self._act("autoconfirmed", action="move", **{"from": title}, to=target, noredirect=1,
                      movetalk=0, reason="WB-16 I9")
            self._obs("I9", "move into Record refused for non-bot", "accepted", False)
        except ApiError as exc:
            self._obs("I9", "move into Record refused for non-bot", exc.code, True)
        rows = self._settled_rows(pid or 0)
        self._obs("I9", "no row written by the refused move", f"{len(rows)} rows", not rows)

    def _i10(self) -> None:
        self._act(MAINT_ROLE, action="delete", title="Record:Ability/4", reason="WB-16 I10")
        for role in UNDELETE_REFUSED:
            try:
                self._act(role, action="undelete", title="Record:Ability/4", reason="WB-16 I10")
                self._obs("I10", f"{role} refused undelete of Record page", "accepted", False)
            except ApiError as exc:
                self._obs("I10", f"{role} refused undelete of Record page", exc.code, True)
        deleted = self._pid("Record:Ability/4") is None
        self._obs("I10", "Record page still deleted", "deleted" if deleted else "exists", deleted)

    def _cleanup(self) -> None:
        for step in (
            lambda: self._act(MAINT_ROLE, action="undelete", title="Record:Ability/4", reason="WB-16 cleanup"),
            lambda: self.api("sync-bot").edit(MODULE_TITLE, self.original_lua, "WB-16 cleanup module"),
        ):
            try:
                step()
            except ApiError:
                pass

    def test_bucket_write_isolation(self) -> None:
        self._setup()
        self.pid1 = None
        self.main2 = None
        self.main3 = None
        self.title3 = ""
        cases = (self._i1, self._i2, self._i3, self._i4, self._i5, self._i6, self._i7,
                 self._i8, self._i9, self._i10)
        for case in cases:
            try:
                case()
            except Exception as exc:  # an unexpected reply is an observation, not a crash
                detail = exc.code if isinstance(exc, ApiError) else type(exc).__name__
                self._obs(case.__name__.strip("_").upper(), "case completes", detail, False)
        self._cleanup()
        result = "pass" if self.obs and all(item["ok"] for item in self.obs) else "fail"
        self.record("p1", EVIDENCE_CHECK, result, self.obs,
                    notes="Synthetic WB-16 prototype. Observations only, not a launch gate.")
        self.assertTrue(self.obs, "no observations were recorded")


if __name__ == "__main__":
    unittest.main()
