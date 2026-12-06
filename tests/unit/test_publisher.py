"""Tests for wikilib/publisher.py (WB-11, contract C8) against a fake MwApi.

Each test targets one rule, so reverting that rule makes the test fail. No network, no Docker.
"""

from __future__ import annotations

import unittest

from wikilib.mwapi import ApiError, sha256_text
from wikilib.publisher import PublishRefused, _strict_equal, _strict_json, publish, normalize

TITLE = "Agent:Sample"
PUBLISHER = "P0 publisher"


class FakeApi:
    """Stands in for MwApi: an in-memory wiki with one account and a call log."""

    def __init__(self, user: str = PUBLISHER):
        self.user = user
        self.pages: dict[str, list[dict]] = {}
        self.models: dict[str, str] = {}  # content model per title; wikitext when unset
        self.next_revid = 100
        self.calls: list[str] = []
        self.edit_args: list[dict] = []
        self.edit_error: ApiError | None = None
        self.rewrite_saved: str | None = None

    def add(self, title: str, text: str, user: str = "human") -> int:
        """Add a revision directly (a human edit, or an earlier publisher save)."""
        self.next_revid += 1
        self.pages.setdefault(title, []).append({"revid": self.next_revid, "user": user, "text": text})
        return self.next_revid

    def userinfo(self) -> dict:
        self.calls.append("userinfo")
        return {"name": self.user, "groups": ["ai-agent"]}

    def latest(self, title: str) -> tuple[int | None, str | None]:
        self.calls.append("latest")
        revs = self.pages.get(title)
        if not revs:
            return None, None
        return revs[-1]["revid"], revs[-1]["text"]

    def revisions(self, title: str, *, newer_than: int | None = None, limit: int = 50) -> list[dict]:
        self.calls.append("revisions")
        revs = list(self.pages.get(title, []))
        if newer_than is not None:
            revs = [rev for rev in revs if rev["revid"] > newer_than][:limit]
        else:
            revs = list(reversed(revs))[:limit]
        model = self.models.get(title, "wikitext")
        return [{**rev, "sha256": sha256_text(rev["text"]),
                 "slots": {"main": {"content": rev["text"], "contentmodel": model}}} for rev in revs]

    def edit(self, title: str, text: str, summary: str, *, baserevid: int | None = None,
             createonly: bool = False, nocreate: bool = False) -> dict:
        self.calls.append("edit")
        self.edit_args.append({"title": title, "text": text, "summary": summary,
                               "baserevid": baserevid, "createonly": createonly})
        if self.edit_error is not None:
            raise self.edit_error
        revs = self.pages.get(title, [])
        if createonly and revs:
            raise ApiError("articleexists")
        if baserevid is not None and revs and revs[-1]["revid"] != baserevid:
            raise ApiError("editconflict")
        saved = self.rewrite_saved if self.rewrite_saved is not None else text
        self.add(title, saved, self.user)
        return {"edit": {"result": "Success"}}

    def edits(self) -> int:
        return self.calls.count("edit")


def _fresh() -> FakeApi:
    api = FakeApi()
    api.add(TITLE, "Old text", user="human")
    return api


class PublishRefusalTest(unittest.TestCase):
    def test_pst_markers_are_refused_before_any_call(self) -> None:
        for marker in ("~~~", "subst:", "safesubst:"):
            with self.subTest(marker=marker):
                api = _fresh()
                with self.assertRaises(PublishRefused) as caught:
                    publish(api, TITLE, f"text {marker} more".encode("utf-8"), 101)
                self.assertEqual(caught.exception.reason, "pst")
                self.assertEqual(api.calls, [])

    def test_wrong_expected_sha256_is_refused_without_edit(self) -> None:
        api = _fresh()
        with self.assertRaises(PublishRefused) as caught:
            publish(api, TITLE, b"New text", 101, expected_sha256="0" * 64)
        self.assertEqual(caught.exception.reason, "hash")
        self.assertEqual(api.edits(), 0)

    def test_changed_base_is_refused_without_edit(self) -> None:
        api = _fresh()
        api.add(TITLE, "Human text", user="human")
        with self.assertRaises(PublishRefused) as caught:
            publish(api, TITLE, b"New text", 101)
        self.assertEqual(caught.exception.reason, "base")
        self.assertEqual(api.edits(), 0)

    def test_new_page_refused_when_the_page_exists(self) -> None:
        api = _fresh()
        with self.assertRaises(PublishRefused) as caught:
            publish(api, TITLE, b"New text", None)
        self.assertEqual(caught.exception.reason, "base")
        self.assertEqual(api.edits(), 0)

    def test_api_error_becomes_api_reason(self) -> None:
        api = _fresh()
        api.edit_error = ApiError("permissiondenied", "no rights")
        with self.assertRaises(PublishRefused) as caught:
            publish(api, TITLE, b"New text", 101)
        self.assertEqual(caught.exception.reason, "api:permissiondenied")

    def test_saved_text_that_differs_from_the_hash_is_refused(self) -> None:
        api = _fresh()
        api.rewrite_saved = "Merged by the server"
        with self.assertRaises(PublishRefused) as caught:
            publish(api, TITLE, b"New text", 101)
        self.assertEqual(caught.exception.reason, "hash")
        self.assertEqual(api.edits(), 1)


class PublishSaveTest(unittest.TestCase):
    def test_saves_the_normalized_text_and_returns_published(self) -> None:
        api = _fresh()
        result = publish(api, TITLE, b"Hello\r\nworld  \r\n\r\n", 101, summary="WB-11 test")
        self.assertEqual(result.status, "published")
        self.assertEqual(result.sha256, sha256_text("Hello\nworld"))
        self.assertEqual(api.pages[TITLE][-1]["text"], "Hello\nworld")
        self.assertEqual(result.revid, api.pages[TITLE][-1]["revid"])

    def test_expected_sha256_none_publishes(self) -> None:
        api = _fresh()
        result = publish(api, TITLE, b"New text", 101, expected_sha256=None)
        self.assertEqual(result.status, "published")

    def test_matching_expected_sha256_publishes(self) -> None:
        api = _fresh()
        result = publish(api, TITLE, b"New text", 101, expected_sha256=sha256_text("New text"))
        self.assertEqual(result.status, "published")

    def test_summary_tag_carries_the_hash_and_base_new_for_a_new_page(self) -> None:
        api = FakeApi()
        digest = sha256_text("Fresh page")
        publish(api, TITLE, b"Fresh page", None, summary="WB-11")
        self.assertEqual(api.edit_args[0]["summary"], f"WB-11 [cimwiki-publish sha256={digest} base=new]")
        self.assertTrue(api.edit_args[0]["createonly"])
        self.assertIsNone(api.edit_args[0]["baserevid"])

    def test_summary_tag_carries_the_integer_base_for_an_existing_page(self) -> None:
        api = _fresh()
        digest = sha256_text("New text")
        publish(api, TITLE, b"New text", 101, summary="WB-11")
        self.assertEqual(api.edit_args[0]["summary"], f"WB-11 [cimwiki-publish sha256={digest} base=101]")
        self.assertEqual(api.edit_args[0]["baserevid"], 101)
        self.assertFalse(api.edit_args[0]["createonly"])

    def test_before_save_runs_after_the_checks_and_before_the_edit(self) -> None:
        api = _fresh()
        order: list[str] = []
        publish(api, TITLE, b"New text", 101, before_save=lambda: order.append("seam"))
        self.assertEqual(order, ["seam"])
        self.assertLess(api.calls.index("latest"), api.calls.index("edit"))

    def test_normalize_turns_crlf_to_lf_then_strips_the_end(self) -> None:
        self.assertEqual(normalize("a\r\nb \r\n\r\n"), "a\nb")
        self.assertEqual(normalize("a\nb"), "a\nb")


class PublishRetryTest(unittest.TestCase):
    def test_retry_scan_returns_already_published_without_edit(self) -> None:
        api = _fresh()
        digest = sha256_text("Done text")
        saved = api.add(TITLE, "Done text", user=PUBLISHER)
        result = publish(api, TITLE, b"Done text", 101)
        self.assertEqual(result.status, "already-published")
        self.assertEqual(result.revid, saved)
        self.assertEqual(result.sha256, digest)
        self.assertEqual(api.edits(), 0)

    def test_retry_scan_ignores_a_matching_text_saved_by_another_account(self) -> None:
        api = _fresh()
        api.add(TITLE, "Done text", user="human")
        with self.assertRaises(PublishRefused) as caught:
            publish(api, TITLE, b"Done text", 101)
        self.assertEqual(caught.exception.reason, "base")
        self.assertEqual(api.edits(), 0)

    def test_retry_scan_on_a_new_page_checks_every_revision(self) -> None:
        api = FakeApi()
        saved = api.add(TITLE, "Fresh page", user=PUBLISHER)
        result = publish(api, TITLE, b"Fresh page", None)
        self.assertEqual(result.status, "already-published")
        self.assertEqual(result.revid, saved)
        self.assertEqual(api.edits(), 0)

    def test_timeout_after_send_then_retry_saves_once(self) -> None:
        api = _fresh()
        with self.assertRaises(TimeoutError):
            publish(api, TITLE, b"Once text", 101, fault="timeout-after-send")
        self.assertEqual(api.edits(), 1)
        result = publish(api, TITLE, b"Once text", 101)
        self.assertEqual(result.status, "already-published")
        self.assertEqual(api.edits(), 1)
        self.assertEqual(sum(1 for rev in api.pages[TITLE] if rev["text"] == "Once text"), 1)


class PublishArtifactTest(unittest.TestCase):
    def test_non_utf8_artifact_raises_value_error_before_any_call(self) -> None:
        api = _fresh()
        with self.assertRaises(ValueError):
            publish(api, TITLE, b"\xff\xfe bad", 101)
        self.assertEqual(api.calls, [])


JSON_TITLE = "Review:Sample"
JSON_SENT = '{"a":1,"b":[1,2]}'


def _json_fresh() -> FakeApi:
    api = FakeApi()
    api.add(JSON_TITLE, '{"a": 0}', user="human")
    api.models[JSON_TITLE] = "json"
    return api


def _json_outcome(saved: str, sent: bytes = JSON_SENT.encode("utf-8"), model: str = "json") -> str:
    """Publish sent over a json page whose save stores saved. Returns 'published' or the reason."""
    api = FakeApi()
    api.add(JSON_TITLE, '{"a": 0}', user="human")
    api.models[JSON_TITLE] = model
    api.rewrite_saved = saved
    try:
        return publish(api, JSON_TITLE, sent, 101).status
    except PublishRefused as err:
        return err.reason


class JsonPostSaveTest(unittest.TestCase):
    """WB-11 ruling b: JSON pages compare semantically after save, wikitext stays byte-exact."""

    def test_json_equal_with_different_whitespace_and_key_order_passes(self) -> None:
        api = _json_fresh()
        api.rewrite_saved = '{\n  "b": [1, 2],\n  "a": 1\n}'
        result = publish(api, JSON_TITLE, JSON_SENT.encode("utf-8"), 101)
        self.assertEqual(result.status, "published")
        self.assertEqual(api.edits(), 1)
        self.assertEqual(api.pages[JSON_TITLE][-1]["text"], api.rewrite_saved)

    def test_json_with_different_values_is_refused(self) -> None:
        api = _json_fresh()
        api.rewrite_saved = '{"a":2,"b":[1,2]}'
        with self.assertRaises(PublishRefused) as caught:
            publish(api, JSON_TITLE, JSON_SENT.encode("utf-8"), 101)
        self.assertEqual(caught.exception.reason, "hash")
        self.assertEqual(api.edits(), 1)

    def test_json_sent_text_that_is_not_json_is_refused_after_save(self) -> None:
        api = _json_fresh()
        api.rewrite_saved = "not json at all"
        with self.assertRaises(PublishRefused) as caught:
            publish(api, JSON_TITLE, b"not json", 101)
        self.assertEqual(caught.exception.reason, "hash")

    def test_wikitext_whitespace_difference_is_refused_bytewise(self) -> None:
        api = FakeApi()
        api.add(TITLE, "Old text", user="human")
        api.rewrite_saved = '{ "a": 1 }'
        with self.assertRaises(PublishRefused) as caught:
            publish(api, TITLE, b'{"a":1}', 101)
        self.assertEqual(caught.exception.reason, "hash")
        self.assertEqual(api.edits(), 1)

    def test_content_model_decides_not_the_title(self) -> None:
        api = FakeApi()
        api.add(TITLE, "Old text", user="human")
        api.models[TITLE] = "json"
        api.rewrite_saved = '{\n "a": 1 \n}'
        result = publish(api, TITLE, b'{"a":1}', 101)
        self.assertEqual(result.status, "published")
        api = FakeApi()
        api.add(JSON_TITLE, "Old text", user="human")
        api.models[JSON_TITLE] = "wikitext"
        api.rewrite_saved = '{\n "a": 1 \n}'
        with self.assertRaises(PublishRefused) as caught:
            publish(api, JSON_TITLE, b'{"a":1}', 101)
        self.assertEqual(caught.exception.reason, "hash")

    def test_missing_content_model_is_compared_bytewise(self) -> None:
        api = FakeApi()
        api.add(JSON_TITLE, "Old text", user="human")
        api.models[JSON_TITLE] = None
        api.rewrite_saved = '{\n "a": 1 \n}'
        with self.assertRaises(PublishRefused) as caught:
            publish(api, JSON_TITLE, b'{"a":1}', 101)
        self.assertEqual(caught.exception.reason, "hash")

    def test_json_duplicate_key_in_the_saved_text_is_refused(self) -> None:
        self.assertEqual(_json_outcome('{"a":1,"a":1}'), "hash")

    def test_json_duplicate_key_in_the_sent_text_is_refused(self) -> None:
        self.assertEqual(_json_outcome('{"a":1}', sent=b'{"a":1,"a":1}'), "hash")

    def test_json_nan_and_infinity_are_refused(self) -> None:
        self.assertEqual(_json_outcome('{"a":NaN}', sent=b'{"a":NaN}'), "hash")
        self.assertEqual(_json_outcome('{"a":Infinity}', sent=b'{"a":Infinity}'), "hash")

    def test_json_number_and_boolean_are_different_values(self) -> None:
        self.assertEqual(_json_outcome('{"a":1.0}', sent=b'{"a":1}'), "hash")
        self.assertEqual(_json_outcome('{"a":true}', sent=b'{"a":1}'), "hash")
        self.assertEqual(_json_outcome('{"a":1}', sent=b'{"a":true}'), "hash")
        self.assertEqual(_json_outcome('{"a":[1]}', sent=b'{"a":[true]}'), "hash")
        self.assertEqual(_json_outcome('{"a":0}', sent=b'{"a":false}'), "hash")

    def test_json_same_values_with_other_whitespace_and_order_are_published(self) -> None:
        self.assertEqual(_json_outcome('{"b":1.0,"a":[true,null]}', sent=b'{"a":[true,null],"b":1.0}'),
                         "published")

    def test_strict_equal_compares_nested_values_by_type(self) -> None:
        self.assertFalse(_strict_equal([1, {"x": 1}], [True, {"x": 1}]))
        self.assertTrue(_strict_equal([1, {"x": [1.5]}], [1, {"x": [1.5]}]))
        self.assertFalse(_strict_equal({"a": 1}, {"a": 1, "b": 1}))

    def test_strict_json_raises_on_duplicates_and_constants(self) -> None:
        for text in ('{"a":1,"a":2}', "NaN", "[Infinity]", "-Infinity"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    _strict_json(text)
        self.assertEqual(_strict_json('{"a":[1,{"b":null}]}'), {"a": [1, {"b": None}]})


if __name__ == "__main__":
    unittest.main()
