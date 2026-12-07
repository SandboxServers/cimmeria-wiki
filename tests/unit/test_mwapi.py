"""Tests for wikilib/mwapi.py (WB-10, contract C8).

A stdlib http.server runs in a thread on 127.0.0.1 and plays api.php. No network, no Docker.
"""

from __future__ import annotations

import hashlib
import json
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from wikilib.mwapi import ApiError, MwApi, _multipart, sha256_text

TOKEN = str.join("", ["t0k3n", "+\\"])


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep test output quiet
        pass

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")

    def _serve(self, method: str) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        params = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        ctype = self.headers.get("Content-Type", "")
        if body and not ctype.startswith("multipart/"):
            params.update(urllib.parse.parse_qsl(body.decode("utf-8"), keep_blank_values=True))
        cookie = self.headers.get("Cookie", "")
        reply, headers = self.server.handler(method, params, cookie)
        self.server.seen.append({
            "method": method, "params": params, "cookie": cookie, "ctype": ctype,
            "agent": self.headers.get("User-Agent", ""), "body": body,
        })
        # A ("Status", "302") pair in headers sets the HTTP status; every other pair is sent as a header.
        status = 200
        for name, value in headers:
            if name == "Status":
                status = int(value)
        payload = json.dumps(reply).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        for name, value in headers:
            if name != "Status":
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)


class FakeWiki:
    """Runs the fake api.php. handler(method, params, cookie) -> (reply dict, [(header, value)])."""

    def __init__(self, handler):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.handler = handler
        self.server.seen = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    @property
    def seen(self) -> list[dict]:
        return self.server.seen


def _login_handler(login_ok: bool = True):
    def handler(method, params, cookie):
        if params.get("meta") == "tokens" and params.get("type") == "login":
            return {"query": {"tokens": {"logintoken": TOKEN}}}, []
        if params.get("action") == "login":
            if login_ok and params.get("lgtoken") == TOKEN:
                return {"login": {"result": "Success"}}, [("Set-Cookie", "session=abc; Path=/")]
            return {"login": {"result": "Failed"}}, []
        return {"query": {"tokens": {"csrftoken": "c-tok"}}}, []

    return handler


class LoginTests(unittest.TestCase):
    def test_login_flow_fetches_token_then_posts_login(self):
        with FakeWiki(_login_handler()) as wiki:
            api = MwApi(wiki.url)
            api.login("P0 Trusted@p0", "secret-value")
            self.assertEqual(len(wiki.seen), 2)
            token_call, login_call = wiki.seen
            self.assertEqual(token_call["params"]["meta"], "tokens")
            self.assertEqual(token_call["params"]["type"], "login")
            self.assertEqual(login_call["params"]["action"], "login")
            self.assertEqual(login_call["params"]["lgname"], "P0 Trusted@p0")
            self.assertEqual(login_call["params"]["lgpassword"], "secret-value")
            self.assertEqual(login_call["params"]["lgtoken"], TOKEN)

    def test_session_cookie_is_sent_after_login(self):
        with FakeWiki(_login_handler()) as wiki:
            api = MwApi(wiki.url)
            api.login("P0 Trusted@p0", "secret-value")
            api.token("csrf")
            self.assertIn("session=abc", wiki.seen[-1]["cookie"])

    def test_refused_login_raises_login_failed(self):
        with FakeWiki(_login_handler(login_ok=False)) as wiki:
            with self.assertRaises(ApiError) as caught:
                MwApi(wiki.url).login("P0 Trusted@p0", "wrong")
        self.assertEqual(caught.exception.code, "login-failed")

    def test_unexpected_token_reply_raises_api_error_not_key_error(self):
        def handler(method, params, cookie):
            return {"query": {}}, []

        with FakeWiki(handler) as wiki:
            with self.assertRaises(ApiError) as caught:
                MwApi(wiki.url).login("P0 Trusted@p0", "secret-value")
        self.assertEqual(caught.exception.code, "bad-reply")

    def test_unexpected_login_reply_shape_is_login_failed(self):
        def handler(method, params, cookie):
            if params.get("meta") == "tokens":
                return {"query": {"tokens": {"logintoken": TOKEN}}}, []
            return {"login": "not-an-object"}, []

        with FakeWiki(handler) as wiki:
            with self.assertRaises(ApiError) as caught:
                MwApi(wiki.url).login("P0 Trusted@p0", "secret-value")
        self.assertEqual(caught.exception.code, "login-failed")

    def test_error_reply_raises_with_code_and_info(self):
        def handler(method, params, cookie):
            return {"error": {"code": "badtoken", "info": "Invalid CSRF token."}}, []

        with FakeWiki(handler) as wiki:
            with self.assertRaises(ApiError) as caught:
                MwApi(wiki.url).post(action="edit", title="X", token="bad")
        self.assertEqual(caught.exception.code, "badtoken")
        self.assertEqual(caught.exception.info, "Invalid CSRF token.")
        self.assertEqual(caught.exception.data["code"], "badtoken")

    def test_get_error_reply_raises_api_error(self):
        def handler(method, params, cookie):
            return {"error": {"code": "readapidenied", "info": "Denied."}}, []

        with FakeWiki(handler) as wiki:
            with self.assertRaises(ApiError) as caught:
                MwApi(wiki.url).get(action="query", list="allpages")
        self.assertEqual(caught.exception.code, "readapidenied")

    def test_token_returns_requested_kind(self):
        def handler(method, params, cookie):
            return {"query": {"tokens": {"csrftoken": "c-tok", "patroltoken": "p-tok"}}}, []

        with FakeWiki(handler) as wiki:
            api = MwApi(wiki.url)
            self.assertEqual(api.token(), "c-tok")
            self.assertEqual(api.token("patrol"), "p-tok")
            self.assertEqual(wiki.seen[0]["params"]["type"], "csrf")


class RequestShapeTests(unittest.TestCase):
    def _ok(self, method, params, cookie):
        return {"query": {"tokens": {"csrftoken": "c-tok"}}}, []

    def test_every_request_sends_format_json_and_formatversion_2(self):
        with FakeWiki(self._ok) as wiki:
            api = MwApi(wiki.url)
            api.get(action="query", meta="siteinfo")
            api.post(action="purge", titles="X")
        self.assertEqual(len(wiki.seen), 2)
        for call in wiki.seen:
            with self.subTest(method=call["method"]):
                self.assertEqual(call["params"]["format"], "json")
                self.assertEqual(call["params"]["formatversion"], "2")

    def test_user_agent_is_sent(self):
        with FakeWiki(self._ok) as wiki:
            MwApi(wiki.url, user_agent="cimwiki-test/9").get(action="query")
            MwApi(wiki.url).get(action="query")
        self.assertEqual(wiki.seen[0]["agent"], "cimwiki-test/9")
        self.assertEqual(wiki.seen[1]["agent"], "cimwiki-p0/1")

    def test_timeout_is_passed_to_the_opener(self):
        with FakeWiki(self._ok) as wiki:
            api = MwApi(wiki.url, timeout=7.5)
            with mock.patch.object(api._opener, "open", side_effect=api._opener.open) as opened:
                api.get(action="query")
        self.assertEqual(opened.call_args.kwargs["timeout"], 7.5)

    def test_http_redirect_is_refused_and_not_followed(self):
        def handler(method, params, cookie):
            return {}, [("Status", "302"), ("Location", "http://127.0.0.1:9/elsewhere")]

        with FakeWiki(handler) as wiki:
            with self.assertRaises(ApiError) as caught:
                MwApi(wiki.url).get(action="query")
        self.assertEqual(caught.exception.code, "redirect-refused")
        self.assertEqual(len(wiki.seen), 1)

    def test_multipart_rejects_line_breaks_in_field_names_and_filenames(self):
        for fields, files in (
            ({"bad\r\nX-Evil: 1": "v"}, {}),
            ({'bad"name': "v"}, {}),
            ({}, {"file": ("evil\r\nX-Evil: 1.png", b"data")}),
            ({}, {"fi\nle": ("ok.png", b"data")}),
        ):
            with self.subTest(fields=fields, files=list(files)), self.assertRaises(ValueError):
                _multipart(fields, files)


class EditTests(unittest.TestCase):
    def _edit_handler(self):
        def handler(method, params, cookie):
            if params.get("meta") == "tokens":
                return {"query": {"tokens": {"csrftoken": "c-tok"}}}, []
            return {"edit": {"result": "Success", "newrevid": 7}}, []

        return handler

    def test_edit_carries_token_and_baserevid(self):
        with FakeWiki(self._edit_handler()) as wiki:
            reply = MwApi(wiki.url).edit("Agent:Note", "body", "summary", baserevid=41)
            sent = wiki.seen[-1]["params"]
        self.assertEqual(reply["edit"]["result"], "Success")
        self.assertEqual(sent["action"], "edit")
        self.assertEqual(sent["token"], "c-tok")
        self.assertEqual(sent["baserevid"], "41")
        self.assertEqual(sent["text"], "body")
        self.assertNotIn("createonly", sent)
        self.assertNotIn("nocreate", sent)

    def test_edit_omits_baserevid_when_not_given(self):
        with FakeWiki(self._edit_handler()) as wiki:
            MwApi(wiki.url).edit("Agent:Note", "body", "summary", createonly=True)
            sent = wiki.seen[-1]["params"]
        self.assertNotIn("baserevid", sent)
        self.assertEqual(sent["createonly"], "1")

    def test_createonly_sets_createonly_and_not_nocreate(self):
        with FakeWiki(self._edit_handler()) as wiki:
            MwApi(wiki.url).edit("Agent:Note", "body", "summary", createonly=True)
            sent = wiki.seen[-1]["params"]
        self.assertEqual(sent["createonly"], "1")
        self.assertNotIn("nocreate", sent)

    def test_nocreate_sets_nocreate_and_not_createonly(self):
        with FakeWiki(self._edit_handler()) as wiki:
            MwApi(wiki.url).edit("Agent:Note", "body", "summary", nocreate=True)
            sent = wiki.seen[-1]["params"]
        self.assertEqual(sent["nocreate"], "1")
        self.assertNotIn("createonly", sent)


class RevisionTests(unittest.TestCase):
    def test_revisions_request_and_sha256(self):
        text = "héllo wiki"
        rev = {
            "revid": 12,
            "parentid": 11,
            "user": "P0 Sync bot",
            "timestamp": "2026-12-05T00:00:00Z",
            "slots": {"main": {"contentmodel": "wikitext", "content": text}},
        }

        def handler(method, params, cookie):
            return {"query": {"pages": [{"pageid": 3, "title": "Agent:Note", "revisions": [rev]}]}}, []

        with FakeWiki(handler) as wiki:
            items = MwApi(wiki.url).revisions("Agent:Note")
            sent = wiki.seen[-1]["params"]
        self.assertEqual(sent["rvprop"], "ids|user|content|timestamp")
        self.assertEqual(sent["rvslots"], "main")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["revid"], 12)
        self.assertEqual(items[0]["user"], "P0 Sync bot")
        self.assertEqual(items[0]["sha256"], hashlib.sha256(text.encode("utf-8")).hexdigest())
        self.assertEqual(items[0]["sha256"], sha256_text(text))

    def test_revisions_limit_is_sent_and_no_direction(self):
        def handler(method, params, cookie):
            return {"query": {"pages": [{"title": "Agent:Note", "revisions": []}]}}, []

        with FakeWiki(handler) as wiki:
            items = MwApi(wiki.url).revisions("Agent:Note", limit=5)
            sent = wiki.seen[-1]["params"]
        self.assertEqual(items, [])
        self.assertEqual(sent["rvlimit"], "5")
        self.assertNotIn("rvdir", sent)
        self.assertNotIn("rvstartid", sent)

    def test_revisions_newer_than_sends_no_rvstartid_and_filters_client_side(self):
        def rev(revid):
            return {"revid": revid, "slots": {"main": {"contentmodel": "wikitext", "content": f"r{revid}"}}}

        # MediaWiki answers newest first; 12 and 11 are above 10, so only they are kept.
        newest_first = [rev(12), rev(11), rev(10), rev(9)]

        def handler(method, params, cookie):
            return {"query": {"pages": [{"title": "Agent:Note", "revisions": newest_first}]}}, []

        with FakeWiki(handler) as wiki:
            items = MwApi(wiki.url).revisions("Agent:Note", newer_than=10)
            sent = wiki.seen[-1]["params"]
        self.assertNotIn("rvstartid", sent)
        self.assertNotIn("rvdir", sent)
        self.assertEqual(sent["rvlimit"], "50")
        self.assertEqual([item["revid"] for item in items], [11, 12])
        self.assertEqual(items[0]["sha256"], sha256_text("r11"))

    def test_latest_returns_revid_and_text_or_none_for_missing(self):
        def handler(method, params, cookie):
            if params.get("titles") == "Agent:Gone":
                return {"query": {"pages": [{"title": "Agent:Gone", "missing": True}]}}, []
            rev = {"revid": 5, "slots": {"main": {"content": "current"}}}
            return {"query": {"pages": [{"title": "Agent:Here", "revisions": [rev]}]}}, []

        with FakeWiki(handler) as wiki:
            api = MwApi(wiki.url)
            self.assertEqual(api.latest("Agent:Here"), (5, "current"))
            self.assertEqual(api.latest("Agent:Gone"), (None, None))


class UploadPatrolTests(unittest.TestCase):
    def _handler(self, method, params, cookie):
        if params.get("meta") == "tokens" and params.get("type") == "patrol":
            return {"query": {"tokens": {"patroltoken": "p-tok"}}}, []
        if params.get("meta") == "tokens":
            return {"query": {"tokens": {"csrftoken": "c-tok"}}}, []
        # Multipart bodies are not parsed into params, so anything that is not a patrol is the upload.
        if params.get("action") == "patrol":
            return {"patrol": {"rcid": 1}}, []
        return {"upload": {"result": "Success"}}, []

    def test_upload_sends_multipart_with_file_and_token(self):
        data = b"\x89PNG\r\n\x1a\nbinary"
        with FakeWiki(self._handler) as wiki:
            reply = MwApi(wiki.url).upload("note.png", data, "a comment")
            sent = wiki.seen[-1]
        self.assertEqual(reply["upload"]["result"], "Success")
        self.assertTrue(sent["ctype"].startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="action"\r\n\r\nupload', sent["body"])
        self.assertIn(b'name="token"\r\n\r\nc-tok', sent["body"])
        self.assertIn(b'name="file"; filename="note.png"', sent["body"])
        self.assertIn(data, sent["body"])
        self.assertNotIn(b"ignorewarnings", sent["body"])

    def test_upload_ignorewarnings_is_sent_when_asked(self):
        with FakeWiki(self._handler) as wiki:
            MwApi(wiki.url).upload("note.png", b"x", "c", ignorewarnings=True)
            sent = wiki.seen[-1]
        self.assertIn(b'name="ignorewarnings"\r\n\r\n1', sent["body"])

    def test_patrol_sends_revid_and_patrol_token(self):
        with FakeWiki(self._handler) as wiki:
            reply = MwApi(wiki.url).patrol(42)
            sent = wiki.seen[-1]["params"]
            token_call = wiki.seen[-2]["params"]
        self.assertEqual(reply["patrol"]["rcid"], 1)
        self.assertEqual(token_call["type"], "patrol")
        self.assertEqual(sent["action"], "patrol")
        self.assertEqual(sent["revid"], "42")
        self.assertEqual(sent["token"], "p-tok")


if __name__ == "__main__":
    unittest.main()
