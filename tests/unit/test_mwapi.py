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

from wikilib.mwapi import ApiError, MwApi, sha256_text

TOKEN = "t0k3n+\\"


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
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        if raw:
            params.update(urllib.parse.parse_qsl(raw, keep_blank_values=True))
        cookie = self.headers.get("Cookie", "")
        reply, headers = self.server.handler(method, params, cookie)
        self.server.seen.append({"method": method, "params": params, "cookie": cookie})
        body = json.dumps(reply).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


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

    def test_error_reply_raises_with_code_and_info(self):
        def handler(method, params, cookie):
            return {"error": {"code": "badtoken", "info": "Invalid CSRF token."}}, []

        with FakeWiki(handler) as wiki:
            with self.assertRaises(ApiError) as caught:
                MwApi(wiki.url).post(action="edit", title="X", token="bad")
        self.assertEqual(caught.exception.code, "badtoken")
        self.assertEqual(caught.exception.info, "Invalid CSRF token.")
        self.assertEqual(caught.exception.data["code"], "badtoken")

    def test_token_returns_requested_kind(self):
        def handler(method, params, cookie):
            return {"query": {"tokens": {"csrftoken": "c-tok", "patroltoken": "p-tok"}}}, []

        with FakeWiki(handler) as wiki:
            api = MwApi(wiki.url)
            self.assertEqual(api.token(), "c-tok")
            self.assertEqual(api.token("patrol"), "p-tok")
            self.assertEqual(wiki.seen[0]["params"]["type"], "csrf")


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


if __name__ == "__main__":
    unittest.main()
