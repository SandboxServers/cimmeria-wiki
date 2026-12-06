"""MediaWiki action API client for the throwaway stack (WB-10, contract C8).

Stdlib only. Every request carries format=json and formatversion=2. Cookies live in an
http.cookiejar.CookieJar, and no proxy is used (the stack is on loopback). Replies that
carry "error" raise ApiError, for GET and POST alike. Uploads are sent as multipart/form-data.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.cookiejar import CookieJar

API_PATH = "/api.php"
REVISION_PROPS = "ids|user|content|timestamp"


class ApiError(Exception):
    """An API error reply, or a login refusal. code is the API error code."""

    def __init__(self, code: str, info: str = "", data: dict | None = None):
        super().__init__(f"{code}: {info}" if info else code)
        self.code = code
        self.info = info
        self.data = data or {}


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """Turns every HTTP redirect (301, 302, 303, 307, 308) into an ApiError instead of following it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ApiError("redirect-refused", f"HTTP {code} redirect was not followed")


def sha256_text(text: str) -> str:
    """Return the hex sha256 of the UTF-8 bytes of text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _header_text(text: str, what: str, forbid: str = "") -> str:
    """Reject CR, LF and NUL (and any char in forbid) so a value cannot end a multipart header."""
    if any(ch in text for ch in "\r\n\x00" + forbid):
        raise ValueError(f"multipart {what} must not contain CR, LF, NUL or {forbid or 'control'} characters")
    return text


def _multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in fields.items():
        name = _header_text(key, "field name", forbid='"')
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    for key, (filename, content) in files.items():
        name = _header_text(key, "field name", forbid='"')
        filename = _header_text(filename, "filename")
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        safe = filename.replace('"', "%22")
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{safe}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        )
        parts.append(head.encode("utf-8") + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class MwApi:
    """A small client for one wiki's api.php. Call login() before any write."""

    def __init__(self, wiki_url: str, user_agent: str = "cimwiki-p0/1", timeout: float = 30.0):
        self.api_url = wiki_url.rstrip("/") + API_PATH
        self.user_agent = user_agent
        self.timeout = timeout
        self.cookies = CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.cookies),
            _RefuseRedirect(),
        )

    # Transport

    def _send(self, method: str, params: dict, files: dict | None = None) -> dict:
        base = {"format": "json", "formatversion": "2"}
        headers = {"User-Agent": self.user_agent}
        if method == "GET":
            url = self.api_url + "?" + urllib.parse.urlencode({**base, **params})
            body = None
        else:
            url = self.api_url + "?" + urllib.parse.urlencode(base)
            if files:
                body, ctype = _multipart(params, files)
                headers["Content-Type"] = ctype
            else:
                body = urllib.parse.urlencode(params).encode("utf-8")
                headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as err:
            raw = err.read()
            reply = _parse(raw)
            if reply is None or "error" not in reply:
                raise ApiError(f"http-{err.code}", "HTTP error without an API reply") from None
        else:
            reply = _parse(raw)
            if reply is None:
                raise ApiError("bad-reply", "reply is not a JSON object")
        if "error" in reply:
            err = reply["error"] if isinstance(reply["error"], dict) else {}
            raise ApiError(str(err.get("code", "unknown")), str(err.get("info", "")), err)
        return reply

    def get(self, **params) -> dict:
        """GET api.php with params. Raises ApiError on an error reply."""
        return self._send("GET", params)

    def post(self, **params) -> dict:
        """POST api.php with params as form fields. Raises ApiError on an error reply."""
        return self._send("POST", params)

    def _post_files(self, params: dict, files: dict) -> dict:
        return self._send("POST", params, files)

    # Session and tokens

    def login(self, login: str, password: str) -> None:
        """Log in with a bot password (login is name@appid). Raises ApiError("login-failed")."""
        token = _reply_text(self.get(action="query", meta="tokens", type="login"),
                            "query", "tokens", "logintoken")
        reply = self.post(action="login", lgname=login, lgpassword=password, lgtoken=token)
        login_reply = reply.get("login")
        result = login_reply.get("result") if isinstance(login_reply, dict) else None
        if result != "Success":
            raise ApiError("login-failed", f"login result {result}")

    def token(self, kind: str = "csrf") -> str:
        """Return a fresh token of the given kind (csrf, patrol, ...)."""
        reply = self.get(action="query", meta="tokens", type=kind)
        return _reply_text(reply, "query", "tokens", f"{kind}token")

    # Pages

    def edit(self, title: str, text: str, summary: str, *, baserevid: int | None = None,
             createonly: bool = False, nocreate: bool = False) -> dict:
        """Edit a page. baserevid, createonly and nocreate are sent only when given."""
        params: dict = {
            "action": "edit",
            "title": title,
            "text": text,
            "summary": summary,
            "token": self.token("csrf"),
        }
        if baserevid is not None:
            params["baserevid"] = str(int(baserevid))
        if createonly:
            params["createonly"] = "1"
        if nocreate:
            params["nocreate"] = "1"
        return self.post(**params)

    def latest(self, title: str) -> tuple[int | None, str | None]:
        """Return (revid, text) of the current revision, or (None, None) when the page is missing."""
        reply = self.get(action="query", prop="revisions", titles=title,
                         rvprop="ids|content", rvslots="main")
        pages = reply["query"]["pages"]
        page = pages[0] if pages else {}
        if page.get("missing") or not page.get("revisions"):
            return None, None
        rev = page["revisions"][0]
        return int(rev["revid"]), rev["slots"]["main"]["content"]

    def revisions(self, title: str, *, newer_than: int | None = None, limit: int = 50) -> list[dict]:
        """Return revisions of title with ids, user, timestamp, content and sha256 of the text.

        Without newer_than the newest revisions come first. With newer_than, only revisions with
        a revid above it are returned, oldest first. The request is always newest-first with
        rvlimit, and the filter runs client-side: rvstartid=newer_than+1 names a revid that may
        not exist, and MediaWiki answers that with badid_rvstartid. When more than limit revisions
        are above newer_than, only the newest limit of them come back.
        """
        params = {
            "action": "query",
            "prop": "revisions",
            "titles": title,
            "rvprop": REVISION_PROPS,
            "rvslots": "main",
            "rvlimit": str(int(limit)),
        }
        pages = self.get(**params)["query"]["pages"]
        page = pages[0] if pages else {}
        items = []
        for rev in page.get("revisions", []):
            text = rev["slots"]["main"]["content"]
            items.append({**rev, "sha256": sha256_text(text)})
        if newer_than is None:
            return items
        kept = [item for item in items if int(item["revid"]) > int(newer_than)]
        return list(reversed(kept))

    # Account, uploads, patrol, logs

    def userinfo(self) -> dict:
        """Return the userinfo object with groups, implicitgroups and rights."""
        return self.get(action="query", meta="userinfo",
                        uiprop="groups|implicitgroups|rights")["query"]["userinfo"]

    def upload(self, filename: str, data: bytes, comment: str, *, ignorewarnings: bool = False) -> dict:
        """Upload a file from memory. Returns the upload reply."""
        fields = {
            "action": "upload",
            "filename": filename,
            "comment": comment,
            "token": self.token("csrf"),
        }
        if ignorewarnings:
            fields["ignorewarnings"] = "1"
        return self._post_files(fields, {"file": (filename, data)})

    def patrol(self, revid: int) -> dict:
        """Mark a revision as patrolled."""
        return self.post(action="patrol", revid=str(int(revid)), token=self.token("patrol"))

    def logevents(self, letype: str, **params) -> list[dict]:
        """Return the logevents list for one log type."""
        reply = self.get(action="query", list="logevents", letype=letype, **params)
        return list(reply["query"]["logevents"])


def _reply_text(reply: dict, *path: str) -> str:
    """Return the non-empty string at path in an API reply, or raise ApiError("bad-reply")."""
    node: object = reply
    for key in path:
        if not isinstance(node, dict) or key not in node:
            raise ApiError("bad-reply", f"reply has no {'/'.join(path)}")
        node = node[key]
    if not isinstance(node, str) or not node:
        raise ApiError("bad-reply", f"{'/'.join(path)} is not a token string")
    return node


def _parse(raw: bytes) -> dict | None:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None
