"""Contract run of the upload suite for configuration (b) (WB-15). Needs the stack up with p0-upload-b.

Run through tools/dev/test.ps1 -Contract -Pattern test_upload_config_b.py. setUpClass fails
(not skips) unless state/stack.json lists the overlay p0-upload-b. Writes evidence/p0 only.

U1-U8 come from the shared UploadSuite mixin (same cases as configuration (a)). U9 is specific to
(b): an autoconfirmed text edit of an existing File: description page. Under (b) that page is in
NS_FILE, which Moderation moderates, so the edit is expected to queue. Its result is recorded
whatever it is; the expectation is the one the overlay comment states.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from tests.contract.base import ROOT, ContractTest
from tests.contract.upload_suite import CASES, FILE_NS, UploadSuite, queued_or_reply
from wikilib.evidence import write_evidence
from wikilib.stack import stack_meta

U9 = "U9"
ORDER = CASES + (U9,)


class TestUploadConfigB(UploadSuite, ContractTest):
    CONFIG = "b"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.require_loopback()
        cls.require_config()

    @classmethod
    def write_upload_evidence(cls) -> Path:
        """The shared writer, with U9 sorted after U1-U8 (the shared CASES tuple holds U1-U8 only)."""
        done = {item["name"] for item in cls.observations}
        for case in ORDER:
            if case not in done:
                cls.observations.append({"name": case, "expected": "case runs",
                                         "actual": "not run", "ok": False})
        cls.observations.sort(key=lambda item: ORDER.index(item["name"]))
        result = "pass" if all(item["ok"] for item in cls.observations) else "fail"
        return write_evidence(ROOT, "p0", f"upload-config-{cls.CONFIG}", result, cls.observations,
                              stack=stack_meta(ROOT), notes="live run; U1-U9 observations")

    def test_u9_autoconfirmed_file_description_edit_is_queued(self) -> None:
        name = f"P0-upload-b-u9-{uuid.uuid4().hex[:8]}.png"
        self.upload_as("trusted", name, (120, 60, 0))
        page = f"File:{name}"
        api = self.api("autoconfirmed")
        with self.observed(U9, "description edit by autoconfirmed queued (moderation row, "
                               "latest revision unchanged)") as box:
            revid_before, _ = api.latest(page)
            queued_or_reply(lambda: api.edit(page, "WB-15 U9 description", "WB-15 U9",
                                             baserevid=revid_before))
            revid_after, _ = api.latest(page)
            rows = self.queued(FILE_NS, name, "edit")
            box["actual"] = f"latest revid before={revid_before}, after={revid_after}, " \
                            f"moderation rows={len(rows)}"
            self.assertIsNotNone(revid_before)
            self.assertEqual(revid_after, revid_before)
            self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    import unittest

    unittest.main()
