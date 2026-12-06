"""Contract tests for the cimwiki-ai change tag on ai-agent edits (WB-11b). Needs the stack.

Run through tools/dev/test.ps1 -Contract -Pattern test_ai_label.py. Every ai-agent revision is
tagged by the software (CimWikiGuard\\AiEditTag); nobody adds or removes the tag by hand. ai-agent
has no rate cap (noratelimit) and no bot flag, so its edits stay in recent changes.

Each case is one test method and records one observation. tearDownClass writes the p0 evidence
ai-edit-label with pass when every case passed, otherwise fail. Accounts are named by role only.
"""

from __future__ import annotations

import json
import time
import unittest

from tests.contract.base import ROOT, ContractTest
from wikilib.evidence import write_evidence
from wikilib.mwapi import ApiError
from wikilib.publisher import publish
from wikilib.stack import stack_meta

TAG = "cimwiki-ai"
BURST_EDITS = 30
BURST_LIMIT_SECONDS = 60.0


def _tags_of_revision(api, revid: int) -> list[str]:
    reply = api.get(action="query", prop="revisions", revids=str(revid), rvprop="tags")
    rev = reply["query"]["pages"][0]["revisions"][0]
    return list(rev.get("tags", []))


def _recent_revids_with_tag(api) -> set[int]:
    reply = api.get(action="query", list="recentchanges", rctag=TAG, rcprop="ids|tags",
                    rclimit="500")
    return {int(item["revid"]) for item in reply["query"]["recentchanges"]}


def _tag_refused(call) -> tuple[bool, str]:
    """Whether a tag request is refused, and the reason read from the reply.

    Core answers a refused tag change with HTTP 200 and status "failure" in the tag result, so
    an ApiError alone is not enough to read a refusal. The reason is kept for the evidence.
    """
    try:
        reply = call()
    except ApiError as err:
        return True, f"api:{err.code}"
    for item in reply.get("tag", []):
        if item.get("status") == "failure":
            return True, "reply:" + json.dumps(item, sort_keys=True)[:300]
    return False, "accepted"


class AiLabelTest(ContractTest):
    observations: list[dict] = []

    @classmethod
    def tearDownClass(cls) -> None:
        passed = bool(cls.observations) and all(item["ok"] for item in cls.observations)
        write_evidence(ROOT, "p0", "ai-edit-label", "pass" if passed else "fail",
                       cls.observations, stack=stack_meta(ROOT),
                       notes="WB-11b cimwiki-ai tag; prototype result, not a launch gate")
        super().tearDownClass()

    def _observe(self, name: str, expected: str, actual: str, ok: bool) -> None:
        self.observations.append({"name": name, "expected": expected, "actual": actual, "ok": ok})

    def _publish_new(self, title: str, text: str) -> int:
        result = publish(self.api("publisher"), title, text.encode("utf-8"), None,
                         summary="WB-11b ai label")
        return result.revid

    def test_2_page_creation_by_publisher_is_tagged(self) -> None:
        title = self.unique_title("Agent", "AiLabelCreate")
        revid = self._publish_new(title, "== Created ==\nby the publisher")
        tags = _tags_of_revision(self.api("sysop"), revid)
        ok = TAG in tags
        self._observe("case 2 creation tagged", TAG, ",".join(tags), ok)
        self.assertIn(TAG, tags)

    def test_1_publisher_edit_is_tagged_in_revision_and_recent_changes(self) -> None:
        title = self.unique_title("Agent", "AiLabelEdit")
        first = self._publish_new(title, "== First ==\nrevision one")
        second = publish(self.api("publisher"), title, b"== First ==\nrevision two", first,
                         summary="WB-11b ai label edit").revid
        tags = _tags_of_revision(self.api("sysop"), second)
        in_recent = second in _recent_revids_with_tag(self.api("sysop"))
        self._observe("case 1 edit tag on revision", TAG, ",".join(tags), TAG in tags)
        self._observe("case 1 edit in recentchanges by tag", "true", str(in_recent).lower(),
                      in_recent)
        self.assertIn(TAG, tags)
        self.assertTrue(in_recent)

    def test_3_trusted_edit_is_not_tagged(self) -> None:
        title = self.unique_title("", "AiLabelHuman")
        reply = self.api("trusted").edit(title, "== Human ==\ntrusted text", "WB-11b human")
        revid = int(reply["edit"]["newrevid"])
        tags = _tags_of_revision(self.api("sysop"), revid)
        self._observe("case 3 trusted edit untagged", "no " + TAG, ",".join(tags),
                      TAG not in tags)
        self.assertNotIn(TAG, tags)

    def test_4_sysop_cannot_remove_tag_from_publisher_revision(self) -> None:
        """Regression guard for core and rights, not for a software hook (WB-11b ruling).

        MediaWiki core refuses a hand-removal of a revision tag (tags-update-remove-not-allowed-one)
        and ai-agent lacks applychangetags. This case fails if core or the rights change lets the
        tag be removed by hand.
        """
        title = self.unique_title("Agent", "AiLabelRemove")
        revid = self._publish_new(title, "== Remove ==\ntag removal probe")
        sysop = self.api("sysop")
        refused, reason = _tag_refused(lambda: sysop.post(action="tag", revid=str(revid),
                                                          remove=TAG, token=sysop.token("csrf")))
        still = TAG in _tags_of_revision(sysop, revid)
        self._observe("case 4 sysop remove refused", "refused, tag kept",
                      f"refused={refused} tag_kept={still} reason={reason}", refused and still)
        self.assertTrue(refused)
        self.assertTrue(still)

    def test_5_publisher_cannot_add_tag_to_trusted_revision(self) -> None:
        """Regression guard for core and rights, not for a software hook (WB-11b ruling).

        MediaWiki core refuses a hand-add of the tag (api:badtags) and ai-agent lacks
        applychangetags. This case fails if core or the rights change lets the tag be added by hand.
        """
        title = self.unique_title("", "AiLabelAdd")
        reply = self.api("trusted").edit(title, "== Add ==\nhuman text", "WB-11b human add")
        revid = int(reply["edit"]["newrevid"])
        publisher = self.api("publisher")
        refused, reason = _tag_refused(lambda: publisher.post(action="tag", revid=str(revid),
                                                              add=TAG, token=publisher.token("csrf")))
        tags = _tags_of_revision(self.api("sysop"), revid)
        self._observe("case 5 publisher add refused", "refused, no tag",
                      f"refused={refused} tags={','.join(tags)} reason={reason}", refused and TAG not in tags)
        self.assertTrue(refused)
        self.assertNotIn(TAG, tags)

    def test_6_publisher_burst_has_no_rate_limit(self) -> None:
        title = self.unique_title("Agent", "AiLabelBurst")
        api = self.api("publisher")
        start = time.monotonic()
        errors: list[str] = []
        base: int | None = None
        for index in range(BURST_EDITS):
            try:
                result = publish(api, title, f"== Burst ==\nedit {index}".encode("utf-8"), base,
                                 summary=f"WB-11b burst {index}")
                base = result.revid
            except ApiError as err:
                errors.append(err.code)
        elapsed = time.monotonic() - start
        ok = not errors and elapsed < BURST_LIMIT_SECONDS
        self._observe("case 6 30 edits in under 60 s", "0 errors, under 60 s",
                      f"errors={','.join(errors) or 'none'} seconds={elapsed:.1f}", ok)
        self.assertEqual(errors, [])
        self.assertLess(elapsed, BURST_LIMIT_SECONDS)

    def test_8_tag_is_active_in_tag_list(self) -> None:
        """ChangeTagsListActive (AiEditTag): with the hook removed the tag stays defined but not active.

        Live check (WB-11b): after an ai-agent edit the tag reported active=false without the hook,
        so the hook is needed and this case fails when it is reverted.
        """
        reply = self.api("sysop").get(action="query", list="tags", tgprop="active|defined")
        item = next((tag for tag in reply["query"]["tags"] if tag.get("name") == TAG), {})
        active = bool(item.get("active"))
        self._observe("case 8 tag active in list=tags", "active", f"active={active}", active)
        self.assertTrue(active)

    def test_7_publisher_userinfo_lacks_bot(self) -> None:
        info = self.api("publisher").userinfo()
        rights = set(info.get("rights", []))
        groups = set(info.get("groups", []))
        ok = "bot" not in rights and "bot" not in groups
        self._observe("case 7 publisher has no bot", "bot absent",
                      f"bot_in_rights={'bot' in rights} bot_in_groups={'bot' in groups}", ok)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
