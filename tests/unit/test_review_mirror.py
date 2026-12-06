"""Unit tests for wikilib/review_mirror.py (WB-13) against a fake MwApi. No network, no Docker.

Each test targets one rule, so reverting that rule makes the test fail (see the revert checks in
the WB-13 report). publish() is patched in the mirror tests, and the fake's edit() only records
calls, so a write that bypasses publish() is caught by the test.
"""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from wikilib.mwapi import sha256_text
from wikilib.publisher import PublishRefused, PublishResult
from wikilib.review_mirror import (
    MARK_KEYS, Mark, eligible, is_reviewed, mirror_once, read_mark, review_title,
)

TS = "2026-12-05T10:00:00Z"
FIRST_REV = 1001
TEXT = "Alpha text"
USERS = {
    "ReviewerAlpha": ["moderator", "user", "autoconfirmed"],
    "SysopBeta": ["sysop", "moderator", "user", "autoconfirmed"],
    "TrustedGamma": ["trusted", "user", "autoconfirmed"],
    "FormerMod": ["user", "autoconfirmed"],  # lost moderator (F11)
}


class FakeApi:
    """An in-memory wiki: pages by title, a patrol log, users with groups, and a call record."""

    def __init__(self, page_size: int = 500):
        self.pages: dict[str, dict] = {}
        self.by_id: dict[int, str] = {}
        self.logs: list[dict] = []
        self.users: dict[str, list[str]] = dict(USERS)
        self.page_size = page_size
        self.next_revid = 1000
        self.edit_calls: list[str] = []

    def add_page(self, page_id: int, title: str, text: str, ns: int = 0) -> int:
        """Create a page with one revision and return its revid."""
        self.next_revid += 1
        self.pages[title] = {"pageid": page_id, "ns": ns,
                             "revs": [{"revid": self.next_revid, "text": text}]}
        self.by_id[page_id] = title
        return self.next_revid

    def add_rev(self, title: str, text: str) -> int:
        """Save a new revision of an existing page and return its revid."""
        self.next_revid += 1
        self.pages[title]["revs"].append({"revid": self.next_revid, "text": text})
        return self.next_revid

    def set_review(self, page_id: int, mark: Mark) -> None:
        """Store a mark on Review:<page id>."""
        title = review_title(page_id)
        self.add_page(90000 + page_id, title, mark.to_json().decode("utf-8"), ns=3024)

    def get(self, **params) -> dict:
        if params.get("list") == "logevents":
            return self._logevents(params)
        if params.get("list") == "users":
            return self._users(params)
        if params.get("prop") == "revisions":
            return self._revisions(params)
        raise AssertionError(f"unexpected api.get: {sorted(params)}")

    def latest(self, title: str) -> tuple[int | None, str | None]:
        page = self.pages.get(title)
        if page is None:
            return None, None
        rev = page["revs"][-1]
        return rev["revid"], rev["text"]

    def edit(self, *args, **kwargs) -> dict:
        self.edit_calls.append(args[0] if args else kwargs.get("title", ""))
        return {}

    def _logevents(self, params: dict) -> dict:
        start = int(params.get("lecontinue", 0))
        size = min(int(params.get("lelimit", 500)), self.page_size)
        reply: dict = {"query": {"logevents": self.logs[start:start + size]}}
        if start + size < len(self.logs):
            reply["continue"] = {"continue": "-||", "lecontinue": str(start + size)}
        return reply

    def _users(self, params: dict) -> dict:
        name = params["ususers"]
        if name not in self.users:
            return {"query": {"users": [{"name": name, "missing": True}]}}
        return {"query": {"users": [{"name": name, "groups": list(self.users[name])}]}}

    def _revisions(self, params: dict) -> dict:
        title = self.by_id.get(int(params["pageids"])) if "pageids" in params else params["titles"]
        page = self.pages.get(title or "")
        if page is None:
            return {"query": {"pages": [{"title": title or "", "missing": True}]}}
        rev = page["revs"][-1]
        return {"query": {"pages": [{
            "pageid": page["pageid"], "title": title, "ns": page["ns"],
            "revisions": [{"revid": rev["revid"], "slots": {"main": {"content": rev["text"]}}}],
        }]}}


def _patrol(logid: int, rev_id: int, user: str = "ReviewerAlpha", *, page_id: int = 5,
            ns: int = 0, title: str = "Sample Page", action: str = "patrol", **extra) -> dict:
    """A patrol log entry in the shape of the formatversion=2 logevents reply."""
    entry = {"logid": logid, "type": "patrol", "action": action, "ns": ns, "title": title,
             "pageid": page_id, "user": user, "timestamp": TS,
             "params": {"curid": rev_id, "previd": rev_id - 1, "auto": 0}}
    entry.update(extra)
    return entry


def _world(page_size: int = 500) -> FakeApi:
    api = FakeApi(page_size=page_size)
    assert api.add_page(5, "Sample Page", TEXT) == FIRST_REV
    return api


def _mark(log_id: int = 7, rev_id: int = FIRST_REV, sha: str | None = None,
          role: str = "moderator") -> Mark:
    return Mark(page_id=5, title="Sample Page", rev_id=rev_id,
                rev_sha256=sha or sha256_text(TEXT), log_id=log_id,
                patrolled_at=TS, patroller_role=role)


OK_ENTRY = {"logid": 1, "type": "patrol", "action": "patrol", "ns": 0,
            "params": {"curid": 10}}


class EligibleRuleTests(unittest.TestCase):
    """U1: one test per rule, in the order the rules are checked."""

    def test_rule1_hidden_user_or_action(self):
        self.assertEqual(eligible({**OK_ENTRY, "userhidden": True}, {"moderator"}, 10),
                         (False, "hidden"))
        self.assertEqual(eligible({**OK_ENTRY, "actionhidden": True}, {"moderator"}, 10),
                         (False, "hidden"))
        # hidden is checked before action: an autopatrol entry that is also hidden says hidden
        self.assertEqual(eligible({**OK_ENTRY, "action": "autopatrol", "userhidden": True},
                                  {"moderator"}, 10), (False, "hidden"))

    def test_rule2_action_not_patrol(self):
        self.assertEqual(eligible({**OK_ENTRY, "action": "autopatrol"}, {"sysop"}, 10),
                         (False, "action"))

    def test_rule3_namespace_not_content(self):
        for ns in (3016, 3024, 3020, 1):
            self.assertEqual(eligible({**OK_ENTRY, "ns": ns}, {"sysop"}, 10),
                             (False, "namespace"), ns)
        for ns in (0, 3000, 3002, 3008, 3010, 3012):
            self.assertEqual(eligible({**OK_ENTRY, "ns": ns}, {"sysop"}, 10), (True, "ok"), ns)

    def test_rule4_missing_page(self):
        self.assertEqual(eligible(OK_ENTRY, {"sysop"}, None), (False, "missing"))

    def test_rule5_not_current(self):
        self.assertEqual(eligible(OK_ENTRY, {"sysop"}, 11), (False, "not-current"))
        self.assertEqual(eligible({**OK_ENTRY, "params": {}}, {"sysop"}, 10),
                         (False, "not-current"))

    def test_rule6_group_needs_sysop_or_moderator(self):
        self.assertEqual(eligible(OK_ENTRY, {"trusted", "user", "autoconfirmed"}, 10),
                         (False, "group"))
        self.assertEqual(eligible(OK_ENTRY, set(), 10), (False, "group"))

    def test_ok(self):
        self.assertEqual(eligible(OK_ENTRY, {"moderator"}, 10), (True, "ok"))
        self.assertEqual(eligible(OK_ENTRY, {"sysop", "moderator"}, 10), (True, "ok"))


class MirrorEligibilityTests(unittest.TestCase):
    """U1 at the mirror level: groups are read fresh for each entry (F11)."""

    def test_trusted_patroller_gets_no_mark(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV, "TrustedGamma"))
        with patch("wikilib.review_mirror.publish") as publish:
            run = mirror_once(api, 0)
        self.assertEqual(run.skipped, [(1, "group")])
        self.assertEqual(run.marks, [])
        publish.assert_not_called()

    def test_lost_moderator_no_longer_counts(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV, "FormerMod"))
        with patch("wikilib.review_mirror.publish") as publish:
            run = mirror_once(api, 0)
        self.assertEqual(run.skipped, [(1, "group")])
        publish.assert_not_called()

    def test_namespace_and_not_current_reach_mirror(self):
        api = _world()
        api.add_rev("Sample Page", "Beta text")
        api.logs.append(_patrol(1, FIRST_REV, "ReviewerAlpha"))  # not-current
        api.logs.append(_patrol(2, FIRST_REV + 1, "ReviewerAlpha", ns=3016))  # namespace
        with patch("wikilib.review_mirror.publish") as publish:
            run = mirror_once(api, 0)
        self.assertEqual(run.skipped, [(1, "not-current"), (2, "namespace")])
        publish.assert_not_called()


class MarkShapeTests(unittest.TestCase):
    """U2 and U3: the mark holds seven keys and no username; patroller_role is sysop first."""

    def test_to_json_has_exactly_seven_keys_and_no_username(self):
        data = json.loads(_mark().to_json())
        self.assertEqual(set(data), set(MARK_KEYS))
        self.assertEqual(len(data), 7)
        self.assertNotIn("ReviewerAlpha", _mark().to_json().decode("utf-8"))

    def test_written_mark_holds_no_username(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV, "ReviewerAlpha"))
        with patch("wikilib.review_mirror.publish", return_value=PublishResult("published", 2, "x")) as publish:
            mirror_once(api, 0)
        artifact = publish.call_args.args[2]
        self.assertEqual(set(json.loads(artifact)), set(MARK_KEYS))
        self.assertNotIn(b"ReviewerAlpha", artifact)

    def test_sysop_and_moderator_gives_sysop_role(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV, "SysopBeta"))
        api.logs.append(_patrol(2, FIRST_REV, "ReviewerAlpha"))
        with patch("wikilib.review_mirror.publish", return_value=PublishResult("published", 2, "x")):
            run = mirror_once(api, 0)
        self.assertEqual([mark.patroller_role for mark in run.marks], ["sysop", "moderator"])


class IsReviewedTests(unittest.TestCase):
    """U4 and U5: a mark counts only for the same rev_id and the same rev_sha256."""

    def test_same_rev_id_different_sha_is_not_reviewed(self):
        api = _world()
        api.set_review(5, _mark(sha=sha256_text("other text")))
        self.assertFalse(is_reviewed(api, "Sample Page"))
        api.set_review(5, _mark())  # positive control: the right hash is reviewed
        self.assertTrue(is_reviewed(api, "Sample Page"))

    def test_same_sha_different_rev_id_is_not_reviewed(self):
        api = _world()
        old_rev = FIRST_REV
        api.add_rev("Sample Page", TEXT)  # same text, later revision
        api.set_review(5, _mark(rev_id=old_rev))
        self.assertFalse(is_reviewed(api, "Sample Page"))
        api.set_review(5, _mark(rev_id=old_rev + 1))  # positive control
        self.assertTrue(is_reviewed(api, "Sample Page"))

    def test_read_mark_rejects_wrong_keys(self):
        api = _world()
        api.add_page(90005, "Review:5", json.dumps({"page_id": 5}), ns=3024)
        self.assertIsNone(read_mark(api, 5))


class MirrorWriteTests(unittest.TestCase):
    """U6 to U9: writes go through publish(), equal marks are skipped, retries, last_log_id."""

    def test_writes_through_publish_not_api_edit(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV))
        with patch("wikilib.review_mirror.publish",
                   return_value=PublishResult("published", 2, "x")) as publish:
            run = mirror_once(api, 0)
        publish.assert_called_once()
        self.assertIs(publish.call_args.args[0], api)
        self.assertEqual(publish.call_args.args[1], "Review:5")
        self.assertIsNone(publish.call_args.args[3])  # new Review page, no base
        self.assertEqual(api.edit_calls, [])
        self.assertEqual(len(run.marks), 1)

    def test_equal_existing_mark_is_skipped(self):
        api = _world()
        api.logs.append(_patrol(7, FIRST_REV))
        api.set_review(5, _mark(log_id=7))
        with patch("wikilib.review_mirror.publish") as publish:
            run = mirror_once(api, 0)
        publish.assert_not_called()
        self.assertEqual(run.marks, [])
        self.assertEqual(run.skipped, [(7, "unchanged")])

    def test_base_refusal_retries_once_then_writes(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV))
        ok = PublishResult("published", 2, "x")
        with patch("wikilib.review_mirror.publish",
                   side_effect=[PublishRefused("base"), ok]) as publish:
            run = mirror_once(api, 0)
        self.assertEqual(publish.call_count, 2)
        self.assertEqual(len(run.marks), 1)
        self.assertEqual(run.skipped, [])

    def test_base_refusal_twice_is_skipped(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV))
        with patch("wikilib.review_mirror.publish",
                   side_effect=[PublishRefused("base"), PublishRefused("base")]) as publish:
            run = mirror_once(api, 0)
        self.assertEqual(publish.call_count, 2)
        self.assertEqual(run.marks, [])
        self.assertEqual(run.skipped, [(1, "base")])

    def test_other_refusal_is_recorded_with_reason(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV))
        with patch("wikilib.review_mirror.publish", side_effect=PublishRefused("hash")) as publish:
            run = mirror_once(api, 0)
        self.assertEqual(publish.call_count, 1)
        self.assertEqual(run.skipped, [(1, "publish:hash")])

    def test_last_log_id_is_highest_read_and_old_entries_ignored(self):
        api = _world(page_size=2)  # forces paging through continue
        for logid in range(1, 6):
            api.logs.append(_patrol(logid, FIRST_REV))
        with patch("wikilib.review_mirror.publish",
                   return_value=PublishResult("published", 2, "x")):
            run = mirror_once(api, 2)
        self.assertEqual(run.last_log_id, 5)
        self.assertEqual([mark.log_id for mark in run.marks], [3, 4, 5])
        self.assertEqual(run.skipped, [])

    def test_nothing_new_keeps_since_log_id(self):
        api = _world()
        api.logs.append(_patrol(1, FIRST_REV))
        with patch("wikilib.review_mirror.publish") as publish:
            run = mirror_once(api, 4)
        publish.assert_not_called()
        self.assertEqual(run.last_log_id, 4)
        self.assertEqual(run.marks, [])
        self.assertEqual(run.skipped, [])

    def test_ineligible_entry_still_moves_last_log_id(self):
        api = _world()
        api.logs.append(_patrol(6, FIRST_REV, "ReviewerAlpha", action="autopatrol"))
        with patch("wikilib.review_mirror.publish") as publish:
            run = mirror_once(api, 0)
        publish.assert_not_called()
        self.assertEqual(run.skipped, [(6, "action")])
        self.assertEqual(run.last_log_id, 6)


class ReviewTitleTests(unittest.TestCase):
    def test_review_title_uses_page_id(self):
        self.assertEqual(review_title(5), "Review:5")


if __name__ == "__main__":
    unittest.main()
