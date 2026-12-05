"""Contract smoke test for the throwaway stack (WB-09). Needs stack.ps1 up.

Run through tools/dev/test.ps1 -Contract -Pattern test_stack_smoke.py. Loopback only.
Test images are generated here in code; nothing is copied from a third party.
"""
import http.cookiejar
import json
import os
import struct
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from pathlib import Path

STACK = Path(__file__).resolve().parents[2] / "stack"
STATE = STACK / "state"
PREFIXES = ("temp", "deleted", "archive", "lockdir")
REQUIRED_NAMESPACES = {3016: "Agent", 3022: "Record", 3024: "Review"}


def make_png() -> bytes:
    """A 1x1 red PNG built in code."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class StackSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack_json = STATE / "stack.json"
        if not stack_json.is_file():
            # tools/dev/test.ps1 -Contract sets CIMWIKI_REQUIRE_STACK=1, so a missing stack is an error there.
            if os.environ.get("CIMWIKI_REQUIRE_STACK") == "1":
                raise RuntimeError("stack is not up: state/stack.json is missing (CIMWIKI_REQUIRE_STACK=1)")
            raise unittest.SkipTest("stack is not up: state/stack.json is missing")
        cls.cfg = load_json(stack_json)
        cls.lock = load_json(STACK / "versions.lock.json")
        cls.wiki_url = cls.cfg["wiki_url"].rstrip("/")
        cls.files_url = cls.cfg["files_url"].rstrip("/")
        for url in (cls.wiki_url, cls.files_url):
            host = urllib.parse.urlsplit(url).hostname
            if host != "127.0.0.1":
                raise AssertionError(f"stack URL is not loopback: {host}")
        cls.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )
        cls.plain = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def api(self, params: dict, data: dict | None = None, files: dict | None = None) -> dict:
        url = self.wiki_url + "/api.php?" + urllib.parse.urlencode({**params, "format": "json"})
        if files is None and data is None:
            body, headers = None, {}
        elif files is None:
            body, headers = urllib.parse.urlencode(data).encode(), {
                "Content-Type": "application/x-www-form-urlencoded"
            }
        else:
            body, headers = multipart(data or {}, files)
        req = urllib.request.Request(url, data=body, headers=headers)
        with self.opener.open(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def fetch(self, url: str):
        """Returns (status, headers, body) without following redirects. Errors are returned, not raised."""
        req = urllib.request.Request(url)
        try:
            with self.plain.open(req, timeout=30) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read()

    def test_siteinfo_reports_pinned_version(self):
        general = self.api({"action": "query", "meta": "siteinfo", "siprop": "general"})["query"]["general"]
        expected = "MediaWiki " + self.lock["mediawiki_version"]
        self.assertEqual(general["generator"], expected)

    def test_required_namespaces_exist_with_names(self):
        spaces = self.api({"action": "query", "meta": "siteinfo", "siprop": "namespaces"})
        spaces = spaces["query"]["namespaces"]
        for nsid, name in REQUIRED_NAMESPACES.items():
            self.assertIn(str(nsid), spaces, f"namespace {nsid} is missing")
            # formatversion 1 (the default here) keeps the namespace name under "*".
            self.assertEqual(spaces[str(nsid)]["*"], name)

    def test_uploaded_png_is_fetchable_from_files_url(self):
        login_name = self.role_login("trusted")
        self.bot_login(login_name, self.role_password("trusted"))
        name = f"P0-smoke-{uuid.uuid4().hex[:12]}.png"
        token = self.api({"action": "query", "meta": "tokens", "type": "csrf"})
        token = token["query"]["tokens"]["csrftoken"]
        result = self.api(
            {"action": "upload"},
            data={"filename": name, "token": token, "ignorewarnings": "1"},
            files={"file": (name, make_png(), "image/png")},
        )
        self.assertEqual(result.get("upload", {}).get("result"), "Success", result)
        info = self.api(
            {"action": "query", "titles": f"File:{name}", "prop": "imageinfo", "iiprop": "url"}
        )
        pages = info["query"]["pages"]
        page = next(iter(pages.values()))
        path = urllib.parse.urlsplit(page["imageinfo"][0]["url"]).path
        self.assertTrue(path.startswith("/images/"), path)

        status, headers, body = self.fetch(self.files_url + path)
        self.assertEqual(status, 200)
        self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

    def test_restricted_prefixes_are_refused_by_files(self):
        for prefix in PREFIXES:
            with self.subTest(prefix=prefix):
                status, _, _ = self.fetch(f"{self.files_url}/images/{prefix}/x")
                self.assertEqual(status, 403)

    # Helpers: accounts come from state/accounts.json written by stack.ps1 accounts.

    def role_login(self, role: str) -> str:
        return load_json(STATE / "accounts.json")[role]["login"]

    def role_password(self, role: str) -> str:
        return load_json(STATE / "accounts.json")[role]["password"]

    def bot_login(self, login_name: str, password: str) -> None:
        token = self.api({"action": "query", "meta": "tokens", "type": "login"})
        token = token["query"]["tokens"]["logintoken"]
        result = self.api(
            {"action": "login"},
            data={"lgname": login_name, "lgpassword": password, "lgtoken": token},
        )
        self.assertEqual(result.get("login", {}).get("result"), "Success")


def multipart(fields: dict, files: dict) -> tuple[bytes, dict]:
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        )
    for key, (filename, content, ctype) in files.items():
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        )
        parts.append(head.encode() + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    return b"".join(parts), headers


if __name__ == "__main__":
    unittest.main()
