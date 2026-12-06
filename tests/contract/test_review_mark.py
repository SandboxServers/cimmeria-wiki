"""Contract tests for the revision-bound review mark mirror (WB-13). Needs the stack.

Run through tools/dev/test.ps1 -Contract -Pattern test_review_mark.py. Each case creates its own
page, runs mirror_once from the highest patrol log id seen before the case, records one
observation and asserts it. Case 6 (autopatrol) is dropped: $wgLogAutopatrol wrote no autopatrol
log entry on the live MediaWiki 1.47 stack (WB-13 ruling), so rule 2 is covered by the unit test
only. tearDownClass writes the p0 evidence review-mark-mirror. Accounts are named by role only and
no username is written to observations.
"""

from __future__ import annotations

import random
import unittest

from tests.contract.base import ROOT, ContractTest
from wikilib.evidence import write_evidence
from wikilib.mwapi import ApiError, sha256_text
from wikilib.publisher import PublishRefused, publish
from wikilib.review_mirror import MirrorRun, is_reviewed, mirror_once, read_mark, review_title
from wikilib.stack import stack_meta

TAG = "cimwiki-ai"
PROBE_ROLES = ("sysop", "moderator", "import-bot", "sync-bot", "autoconfirmed")
PROBE_FIRST = '{"probe": "wb13-first"}'
PROBE_UNTAGGED = '{"probe": "wb13-untagged"}'


class ReviewMarkTest(ContractTest):
    observations: list[dict] = []

    @classmethod
    def tearDownClass(cls) -> None:
        passed = bool(cls.observations) and all(item["ok"] for item in cls.observations)
        write_evidence(ROOT, "p0", "review-mark-mirror", "pass" if passed else "fail",
                       cls.observations, stack=stack_meta(ROOT),
                       notes="WB-13 revision-bound review mark; prototype result, not a launch "
                             "gate; marks need a patrol inside $wgRCMaxAge; case 6 dropped "
                             "because $wgLogAutopatrol wrote no autopatrol log entry")
        super().tearDownClass()

    # helpers

    def _observe(self, name: str, expected: str, actual: str, ok: bool) -> None:
        self.observations.append({"name": name, "expected": expected, "actual": actual,
                                  "ok": bool(ok)})

    def _page_id(self, title: str) -> int:
        pages = self.api("sysop").get(action="query", titles=title)["query"]["pages"]
        return int(pages[0]["pageid"])

    def _user_edit(self, title: str, text: str, role: str = "user") -> int:
        reply = self.api(role).edit(title, text, "WB-13 contract edit")
        return int(reply["edit"]["newrevid"])

    def _publisher_new(self, title: str, text: str) -> int:
        result = publish(self.api("publisher"), title, text.encode("utf-8"), None,
                         summary="WB-13 contract publish")
        return result.revid

    def _newest_log_id(self) -> int:
        rows = self.api("publisher").logevents("patrol", lelimit="1")
        return int(rows[0]["logid"]) if rows else 0

    def _review_revid(self, page_id: int) -> int | None:
        return self.api("sysop").latest(review_title(page_id))[0]

    def _text(self, title: str) -> str:
        return self.api("sysop").latest(title)[1] or ""

    def _mirror(self, since: int) -> MirrorRun:
        return mirror_once(self.api("publisher"), since)

    def _check_mark(self, name: str, run: MirrorRun, title: str, page_id: int, revid: int,
                    role: str) -> None:
        publisher = self.api("publisher")
        mark = read_mark(publisher, page_id)
        reviewed = is_reviewed(publisher, title)
        role_seen = mark.patroller_role if mark else None
        rev_match = mark is not None and mark.rev_id == revid
        hash_match = mark is not None and mark.rev_sha256 == sha256_text(self._text(title))
        ok = len(run.marks) == 1 and rev_match and hash_match and role_seen == role and reviewed
        self._observe(name, f"one mark for rev {revid}, role {role}, is_reviewed true",
                      f"marks={len(run.marks)} rev_match={rev_match} hash_match={hash_match} "
                      f"role={role_seen} reviewed={reviewed}", ok)
        self.assertTrue(ok, name)

    def _skip_case(self, name: str, reason: str, run: MirrorRun, page_id: int,
                   before: int | None) -> None:
        after = self._review_revid(page_id)
        reasons = [item for _, item in run.skipped]
        ok = reason in reasons and not run.marks and after == before
        self._observe(name, f"skip {reason}, no Review write",
                      f"skipped={','.join(reasons) or 'none'} marks={len(run.marks)} "
                      f"review_written={after != before}", ok)
        self.assertTrue(ok, name)

    # cases

    def test_1_moderator_patrol_gives_mark(self) -> None:
        title = self.unique_title("", "ReviewMarkModerator")
        revid = self._user_edit(title, "== Mod ==\nuser text")
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("moderator").patrol(revid)
        run = self._mirror(since)
        self._check_mark("case 1 moderator patrol gives mark", run, title, page_id, revid,
                         "moderator")

    def test_2_sysop_patrol_gives_mark(self) -> None:
        title = self.unique_title("", "ReviewMarkSysop")
        revid = self._user_edit(title, "== Sysop ==\nuser text")
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("sysop").patrol(revid)
        run = self._mirror(since)
        self._check_mark("case 2 sysop patrol gives mark", run, title, page_id, revid, "sysop")

    def test_3_trusted_patrol_gives_no_mark(self) -> None:
        title = self.unique_title("", "ReviewMarkTrusted")
        revid = self._user_edit(title, "== Trusted ==\nuser text")
        page_id = self._page_id(title)
        before = self._review_revid(page_id)
        since = self._newest_log_id()
        self.api("trusted").patrol(revid)
        run = self._mirror(since)
        self._skip_case("case 3 trusted patrol gives no mark", "group", run, page_id, before)

    def test_4_patrol_of_old_revision_gives_no_mark(self) -> None:
        title = self.unique_title("", "ReviewMarkOld")
        first = self._user_edit(title, "== Old ==\nrevision one")
        self._user_edit(title, "== Old ==\nrevision two")
        page_id = self._page_id(title)
        before = self._review_revid(page_id)
        since = self._newest_log_id()
        self.api("moderator").patrol(first)
        run = self._mirror(since)
        self._skip_case("case 4 old revision patrol gives no mark", "not-current", run, page_id,
                        before)

    def test_5_later_edit_makes_mark_stale(self) -> None:
        title = self.unique_title("", "ReviewMarkStale")
        revid = self._user_edit(title, "== Stale ==\nreviewed text")
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("moderator").patrol(revid)
        self._mirror(since)
        mark_revid = self._review_revid(page_id)
        self._user_edit(title, "== Stale ==\nlater text")
        run = self._mirror(since)
        reviewed = is_reviewed(self.api("publisher"), title)
        after = self._review_revid(page_id)
        reasons = [item for _, item in run.skipped]
        ok = (not reviewed and not run.marks and "not-current" in reasons
              and after == mark_revid)
        self._observe("case 5 later edit makes mark stale",
                      "is_reviewed false, no write, Review revision unchanged",
                      f"reviewed={reviewed} marks={len(run.marks)} "
                      f"skipped={','.join(reasons) or 'none'} unchanged={after == mark_revid}", ok)
        self.assertTrue(ok)

    def test_7_only_publisher_writes_review_pages(self) -> None:
        title = review_title(random.randint(10**8, 10**9))
        outcomes: list[str] = []
        for role in PROBE_ROLES:
            try:
                self.api(role).edit(title, PROBE_FIRST, "WB-13 probe")
                outcomes.append(f"{role}:accepted")
            except ApiError:
                outcomes.append(f"{role}:refused")
        publisher = self.api("publisher")
        try:
            result = publish(publisher, title, PROBE_FIRST.encode("utf-8"), None,
                             summary="WB-13 probe publish")
            publish_status = result.status
            revid = result.revid
        except PublishRefused as err:
            publish_status = f"refused:{err.reason}"
            revid = self._review_revid(int(title.split(":")[1])) or 0
        try:
            publisher.edit(title, PROBE_UNTAGGED, "WB-13 untagged probe", baserevid=revid)
            untagged = "accepted"
        except ApiError as err:
            untagged = f"refused:{err.code}"
        ok = (all(item.endswith(":refused") for item in outcomes)
              and publish_status == "published" and untagged.startswith("refused"))
        self._observe("case 7 only publisher writes Review",
                      "every other role refused, publish() published, untagged edit refused",
                      f"{' '.join(outcomes)} publish={publish_status} untagged={untagged}", ok)
        self.assertTrue(ok)

    def test_8_mark_revision_carries_ai_tag(self) -> None:
        title = self.unique_title("", "ReviewMarkTag")
        revid = self._user_edit(title, "== Tag ==\nuser text")
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("moderator").patrol(revid)
        self._mirror(since)
        reply = self.api("sysop").get(action="query", prop="revisions",
                                      titles=review_title(page_id), rvprop="ids|tags",
                                      rvlimit="1")
        rev = reply["query"]["pages"][0]["revisions"][0]
        tags = list(rev.get("tags", []))
        ok = TAG in tags
        self._observe("case 8 mark revision tagged", TAG, ",".join(tags), ok)
        self.assertIn(TAG, tags)

    def test_9_re_review_gives_new_mark_chained_to_previous(self) -> None:
        title = self.unique_title("", "ReviewMarkRereview")
        first = self._user_edit(title, "== Re ==\nfirst text")
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("moderator").patrol(first)
        self._mirror(since)
        prior = self._review_revid(page_id)
        second = self._user_edit(title, "== Re ==\nsecond text")
        since = self._newest_log_id()
        self.api("moderator").patrol(second)
        run = self._mirror(since)
        reply = self.api("sysop").get(action="query", prop="revisions",
                                      titles=review_title(page_id), rvprop="ids", rvlimit="2")
        revs = reply["query"]["pages"][0]["revisions"]
        chained = (len(revs) == 2 and int(revs[1]["revid"]) == prior
                   and int(revs[0]["parentid"]) == prior)
        newest = int(revs[0]["revid"]) if revs else None
        self._observe("case 9 one new Review revision based on previous", "chained to previous",
                      f"chained={chained} new_revid_differs={newest != prior}", chained)
        self.assertTrue(chained)
        self._check_mark("case 9 re-review gives new mark", run, title, page_id, second,
                         "moderator")

    def test_10_restored_text_is_not_reviewed(self) -> None:
        title = self.unique_title("", "ReviewMarkRestore")
        text_a = "== Restore ==\nsame text"
        first = self._user_edit(title, text_a)
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("moderator").patrol(first)
        self._mirror(since)
        self._user_edit(title, "== Restore ==\nchanged text")
        self._user_edit(title, text_a)
        reviewed = is_reviewed(self.api("publisher"), title)
        mark = read_mark(self.api("publisher"), page_id)
        mark_rev = mark.rev_id if mark else None
        ok = not reviewed and mark_rev == first
        self._observe("case 10 restored text is not reviewed",
                      f"is_reviewed false, mark still on rev {first}",
                      f"reviewed={reviewed} mark_rev={mark_rev}", ok)
        self.assertTrue(ok)

    def test_11_publisher_edit_patrolled_by_moderator_gets_mark(self) -> None:
        title = self.unique_title("", "ReviewMarkAiMain")
        revid = self._publisher_new(title, "== AI ==\npublisher text")
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("moderator").patrol(revid)
        run = self._mirror(since)
        self._check_mark("case 11 AI edit reviewed by a human gets mark", run, title, page_id,
                         revid, "moderator")

    def test_12_agent_namespace_gets_no_mark(self) -> None:
        title = self.unique_title("Agent", "ReviewMarkAgent")
        revid = self._publisher_new(title, "== Agent ==\npublisher text")
        page_id = self._page_id(title)
        before = self._review_revid(page_id)
        since = self._newest_log_id()
        # Live MediaWiki 1.47 refuses a moderator patrol in Agent: (protectednamespace), so the
        # sysop account, which holds editagentpages, makes the patrol. The namespace rule is the
        # only reason the mark is refused.
        self.api("sysop").patrol(revid)
        run = self._mirror(since)
        self._skip_case("case 12 Agent namespace gets no mark", "namespace", run, page_id,
                        before)

    def test_13_rerun_over_same_log_range_writes_nothing(self) -> None:
        title = self.unique_title("", "ReviewMarkRerun")
        revid = self._user_edit(title, "== Rerun ==\nuser text")
        page_id = self._page_id(title)
        since = self._newest_log_id()
        self.api("moderator").patrol(revid)
        first = self._mirror(since)
        after_first = self._review_revid(page_id)
        second = self._mirror(since)
        after_second = self._review_revid(page_id)
        reasons = [item for _, item in second.skipped]
        ok = (len(first.marks) == 1 and not second.marks and after_first is not None
              and after_second == after_first and "unchanged" in reasons)
        self._observe("case 13 rerun writes nothing",
                      "first run one mark, second run no Review revision",
                      f"first={len(first.marks)} second={len(second.marks)} "
                      f"skipped={','.join(reasons) or 'none'} same_revision={after_first == after_second}",
                      ok)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
