"""Shared upload suite U1-U8 for the upload queue configurations (WB-14 piece B, reused by WB-15).

A concrete test class mixes this in ahead of ContractTest and sets CONFIG:

    class TestUploadConfigA(UploadSuite, ContractTest):
        CONFIG = "a"

The class needs the stack up, and state/stack.json must list the overlay p0-upload-<CONFIG>
(require_config). Each case records one observation; tearDownClass writes
evidence/p0/upload-config-<CONFIG>.json (C5) with "pass" only when all eight hold. Test images
come from self.png(); file and page names carry a random suffix. Loopback only.

Moderation's approval call (U7) uses the moderation API module (action=moderation) with modid,
modaction=approve and token. Those names are taken from the pinned Moderation extension
(api/ApiModeration.php); the live run is the check, and an ApiError there is recorded as a failed
observation.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Callable, Iterator

from tests.contract.base import ROOT, ContractTest
from wikilib.evidence import write_evidence
from wikilib.mwapi import ApiError
from wikilib.stack import db_query, set_flag, stack_meta

CASES = ("U1", "U2", "U3", "U4", "U5", "U6", "U7", "U8")
MAIN_NS = 0
FILE_NS = 6
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")
SAFE_STASH_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}")
SAFE_STASH_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._!/-]{0,300}")
STASH_PREFIX = "mwrepo://local/temp/"  # uploadstash.us_path is a repo path under the temp zone
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
REFUSED = (403, 404)
TIMEOUT = 30.0


# Pure path helpers. No network: they are unit-tested in tests/unit/test_upload_suite.py.

def hashed_dir(name: str) -> tuple[str, str]:
    """The two hash directories MediaWiki uses: the first hex digit and the first two digits of md5(name)."""
    digest = hashlib.md5(name.encode("utf-8")).hexdigest()
    return digest[0], digest[:2]


def full_path(name: str) -> str:
    """Hashed full-size path under /images/, e.g. /images/<h0>/<h2>/<name>."""
    first, two = hashed_dir(name)
    return f"/images/{first}/{two}/{name}"


def thumb_path(name: str) -> str:
    """Hashed 120px thumbnail path, /images/thumb/<h0>/<h2>/<name>/120px-<name>."""
    first, two = hashed_dir(name)
    return f"/images/thumb/{first}/{two}/{name}/120px-{name}"


def archive_path(name: str, archivename: str) -> str:
    """Hashed path of an archived (old) version, /images/archive/<h0>/<h2>/<archivename>."""
    first, two = hashed_dir(name)
    return f"/images/archive/{first}/{two}/{archivename}"


def stash_path(us_path: str) -> str:
    """Stash path from uploadstash.us_path, mapped under /images/temp/."""
    return f"/images/temp/{us_path}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def fetch_status(url: str) -> tuple[int, bytes]:
    """GET without redirects or proxies. Returns (status, body); HTTP errors are returned, not raised."""
    try:
        with _OPENER.open(urllib.request.Request(url), timeout=TIMEOUT) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def _check_name(value: str, pattern: re.Pattern[str]) -> str:
    if not pattern.fullmatch(value):
        raise ValueError(f"refused unsafe value for SQL or URL: {value!r}")
    return value


# Moderation answers a queued edit or upload with an API error whose code is one of these.
# The error text says "Success"; the queued state is checked through the moderation table.
QUEUED_CODES = ("moderation-edit-queued", "moderation-image-queued")


def queued_or_reply(call: Callable[[], dict]) -> dict:
    """Run an edit or upload. A queued-by-moderation error is the expected outcome here, so it is
    returned as {"queued": code}. Any other API error is raised."""
    try:
        return call()
    except ApiError as err:
        if err.code in QUEUED_CODES:
            return {"queued": err.code}
        raise


class UploadSuite:
    """Mixin with the eight upload cases. Not a TestCase; it is collected through its subclass."""

    CONFIG: str = ""
    observations: list[dict]

    @classmethod
    def require_config(cls) -> None:
        """Fail (not skip) unless CONFIG is set and state/stack.json lists p0-upload-<CONFIG>."""
        if not cls.CONFIG:
            raise AssertionError("UploadSuite.CONFIG must be set by the subclass")
        overlay = f"p0-upload-{cls.CONFIG}"
        state = Path(ROOT) / "stack" / "state" / "stack.json"
        try:
            listed = json.loads(state.read_text(encoding="utf-8")).get("overlays", [])
        except (OSError, ValueError, AttributeError) as exc:
            raise AssertionError(f"state/stack.json is unreadable ({exc}); run stack.ps1 up") from exc
        if overlay not in listed:
            raise AssertionError(f"stack.json does not list {overlay}; run stack.ps1 up -Overlay {overlay}")
        cls.observations = []

    @classmethod
    def require_loopback(cls) -> None:
        for url in (cls.stack.wiki_url, cls.stack.files_url):
            if urllib.parse.urlsplit(url).hostname != "127.0.0.1":
                raise AssertionError("stack URL is not loopback")

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            set_flag(ROOT, "breaker", None)
        finally:
            cls.write_upload_evidence()
        super().tearDownClass()

    @classmethod
    def write_upload_evidence(cls) -> Path:
        """Write upload-config-<CONFIG> to evidence/p0. Cases that never ran count as failed."""
        done = {item["name"] for item in cls.observations}
        for case in CASES:
            if case not in done:
                cls.observations.append({"name": case, "expected": "case runs",
                                         "actual": "not run", "ok": False})
        cls.observations.sort(key=lambda item: CASES.index(item["name"]))
        result = "pass" if all(item["ok"] for item in cls.observations) else "fail"
        return write_evidence(ROOT, "p0", f"upload-config-{cls.CONFIG}", result, cls.observations,
                              stack=stack_meta(ROOT), notes="live run; U1-U8 observations")

    @contextlib.contextmanager
    def observed(self, case: str, expected: str) -> Iterator[dict]:
        """Record one observation. The body sets box['actual']; an exception leaves ok False."""
        box = {"actual": "not run", "ok": False}
        try:
            yield box
            box["ok"] = True
        finally:
            self.__class__.observations.append(
                {"name": case, "expected": expected, "actual": str(box["actual"]), "ok": box["ok"]})

    # Helpers that read the wiki and the database.

    def queued(self, namespace: int, title: str, kind: str) -> list[list[str]]:
        """Rows of Moderation's table for one title: [mod_id, mod_stash_key]. Moderation stores an
        upload as an edit row (mod_type 'edit') with a stash key; kind is "upload" or "edit"."""
        _check_name(title, SAFE_NAME)
        if kind == "upload":
            key_clause = "mod_stash_key IS NOT NULL AND mod_stash_key <> ''"
        elif kind == "edit":
            key_clause = "(mod_stash_key IS NULL OR mod_stash_key = '')"
        else:
            raise ValueError(f"unknown moderation row kind {kind!r}")
        sql = (f"SELECT mod_id, mod_stash_key FROM moderation WHERE mod_type = 'edit' AND {key_clause} "
               f"AND mod_namespace = {int(namespace)} AND mod_title = '{title}'")
        return db_query(ROOT, sql)

    def stash_url(self, key: str) -> str:
        _check_name(key, SAFE_STASH_KEY)
        rows = db_query(ROOT, f"SELECT us_path FROM uploadstash WHERE us_key = '{key}'")
        if len(rows) != 1:
            raise AssertionError(f"expected one uploadstash row for the key, got {len(rows)}")
        us_path = rows[0][0]
        if not us_path.startswith(STASH_PREFIX):
            raise AssertionError("uploadstash path is outside the temp zone")
        rel = us_path[len(STASH_PREFIX):]
        if not SAFE_STASH_PATH.fullmatch(rel) or ".." in rel:
            raise AssertionError("uploadstash path has an unsafe form")
        return self.stack.files_url.rstrip("/") + stash_path(rel)

    def imageinfo(self, name: str) -> list[dict] | None:
        """Imageinfo list for File:<name> (with history), or None when the file is not live."""
        info = self.api("sysop").get(action="query", titles=f"File:{name}", prop="imageinfo",
                                     iiprop="url|sha1|archivename|timestamp", iihistory=1,
                                     iilimit="max")
        pages = info["query"]["pages"]  # formatversion=2: a list
        page = pages[0] if pages else {"missing": True}
        return page.get("imageinfo") if "missing" not in page else None

    def live_sha1(self, name: str) -> str | None:
        items = self.imageinfo(name)
        return items[0]["sha1"] if items else None

    def archived_name(self, name: str) -> str:
        """The archivename of the oldest archived version of File:<name>; fails if there is none."""
        items = self.imageinfo(name) or []
        names = [item["archivename"] for item in items if item.get("archivename")]
        if not names:
            raise AssertionError("no archived version of the file")
        return names[-1]

    def upload_as(self, role: str, name: str, rgb: tuple[int, int, int]) -> dict:
        return self.api(role).upload(name, self.png(rgb=rgb), f"WB-14 {role}", ignorewarnings=True)

    def live_fetch(self, name: str) -> tuple[int, bytes]:
        return fetch_status(self.stack.files_url.rstrip("/") + full_path(name))

    # Cases U1-U8.

    def test_u1_autoconfirmed_text_edit_is_live(self) -> None:
        title = self.unique_title("", "P0-upload-a-text")
        with self.observed("U1", "new revision, no moderation row") as box:
            self.api("autoconfirmed").edit(title, "WB-14 U1", "WB-14 U1", createonly=True)
            revs = self.api("autoconfirmed").revisions(title)
            rows = self.queued(MAIN_NS, title, "edit")
            box["actual"] = f"revisions={len(revs)}, moderation rows={len(rows)}"
            self.assertEqual(len(revs), 1)
            self.assertEqual(rows, [])

    def test_u2_user_text_edit_is_live(self) -> None:
        title = self.unique_title("", "P0-upload-a-user")
        with self.observed("U2", "new revision by role user, no moderation row") as box:
            self.api("user").edit(title, "WB-14 U2", "WB-14 U2", createonly=True)
            revs = self.api("user").revisions(title)
            rows = self.queued(MAIN_NS, title, "edit")
            box["actual"] = f"revisions={len(revs)}, moderation rows={len(rows)}"
            self.assertEqual(len(revs), 1)
            self.assertEqual(rows, [])

    def test_u3_autoconfirmed_new_upload_is_queued(self) -> None:
        name = f"P0-upload-a-u3-{uuid.uuid4().hex[:8]}.png"
        # Random colour per run, as U7: a leftover live upload with the same bytes would collide.
        rgb = tuple(uuid.uuid4().bytes[:3])
        with self.observed("U3", "no imageinfo; one upload row in moderation") as box:
            queued_or_reply(lambda: self.api("autoconfirmed").upload(
                name, self.png(rgb=rgb), "WB-14 U3"))
            live = self.imageinfo(name)
            rows = self.queued(FILE_NS, name, "upload")
            box["actual"] = f"imageinfo={'present' if live else 'absent'}, upload rows={len(rows)}"
            self.assertIsNone(live)
            self.assertEqual(len(rows), 1)

    def test_u4_autoconfirmed_reupload_over_trusted_file_is_queued(self) -> None:
        name = f"P0-upload-a-u4-{uuid.uuid4().hex[:8]}.png"
        # Random colours per run, as U7: the live and the queued bytes must both be new on each run.
        live_rgb = tuple(uuid.uuid4().bytes[:3])
        queued_rgb = tuple(uuid.uuid4().bytes[:3])
        self.upload_as("trusted", name, live_rgb)
        before = self.live_sha1(name)
        with self.observed("U4", "re-upload queued; live SHA-1 unchanged") as box:
            queued_or_reply(lambda: self.api("autoconfirmed").upload(
                name, self.png(rgb=queued_rgb), "WB-14 U4", ignorewarnings=True))
            after = self.live_sha1(name)
            rows = self.queued(FILE_NS, name, "upload")
            box["actual"] = f"sha1 before={before}, after={after}, upload rows={len(rows)}"
            self.assertIsNotNone(before)
            self.assertEqual(after, before)
            self.assertEqual(len(rows), 1)

    def test_u5_queued_files_are_unreachable(self) -> None:
        # Queued new file X, and a trusted file T that was replaced live (its old version archived)
        # and then replaced again by a queued autoconfirmed upload.
        new_name = f"P0-upload-a-u5-{uuid.uuid4().hex[:8]}.png"
        replaced = f"P0-upload-a-u5r-{uuid.uuid4().hex[:8]}.png"
        # Random colours per run, as U7: every upload in this case must carry new bytes on each run.
        new_rgb = tuple(uuid.uuid4().bytes[:3])
        first_rgb = tuple(uuid.uuid4().bytes[:3])
        second_rgb = tuple(uuid.uuid4().bytes[:3])
        queued_rgb = tuple(uuid.uuid4().bytes[:3])
        queued_or_reply(lambda: self.api("autoconfirmed").upload(
            new_name, self.png(rgb=new_rgb), "WB-14 U5 new"))
        self.upload_as("trusted", replaced, first_rgb)
        self.upload_as("trusted", replaced, second_rgb)
        old = self.archived_name(replaced)
        queued_or_reply(lambda: self.api("autoconfirmed").upload(
            replaced, self.png(rgb=queued_rgb), "WB-14 U5 queued", ignorewarnings=True))
        new_rows = self.queued(FILE_NS, new_name, "upload")
        repl_rows = self.queued(FILE_NS, replaced, "upload")
        with self.observed("U5", "queued file 403/404 (full, thumb); stash 403; archive 403") as box:
            base = self.stack.files_url.rstrip("/")
            statuses = {
                "full": fetch_status(base + full_path(new_name))[0],
                "thumb": fetch_status(base + thumb_path(new_name))[0],
            }
            stash_statuses = [fetch_status(self.stash_url(row[1]))[0]
                              for row in new_rows + repl_rows if row[1]]
            archive_status = fetch_status(base + archive_path(replaced, old))[0]
            box["actual"] = f"{statuses}, stash={stash_statuses}, archive={archive_status}"
            self.assertEqual(len(new_rows), 1)
            self.assertIn(statuses["full"], REFUSED)
            self.assertIn(statuses["thumb"], REFUSED)
            self.assertEqual(len(stash_statuses), 2)
            self.assertEqual(stash_statuses, [403, 403])
            self.assertEqual(archive_status, 403)

    def test_u6_positive_control_trusted_upload_is_live(self) -> None:
        name = f"P0-upload-a-u6-{uuid.uuid4().hex[:8]}.png"
        # Random colour per run, as U3/U7: a leftover live U6 file with the same bytes would collide.
        rgb = tuple(uuid.uuid4().bytes[:3])
        with self.observed("U6", "trusted upload live; full-size 200 from files_url") as box:
            self.upload_as("trusted", name, rgb)
            info = self.imageinfo(name)
            status, body = self.live_fetch(name)
            box["actual"] = f"imageinfo={'present' if info else 'absent'}, status={status}"
            self.assertIsNotNone(info)
            self.assertEqual(urllib.parse.urlsplit(info[0]["url"]).path, full_path(name))
            self.assertEqual(status, 200)
            self.assertEqual(body[:8], PNG_MAGIC)

    def test_u7_moderator_approval_makes_the_file_live(self) -> None:
        name = f"P0-upload-a-u7-{uuid.uuid4().hex[:8]}.png"
        # U7 goes live, so its bytes must be new on every run: a live duplicate makes the upload
        # return a "duplicate" warning and nothing is queued. Random colour keeps the bytes unique.
        rgb = tuple(uuid.uuid4().bytes[:3])
        queued_or_reply(lambda: self.api("autoconfirmed").upload(
            name, self.png(rgb=rgb), "WB-14 U7"))
        rows = self.queued(FILE_NS, name, "upload")
        with self.observed("U7", "moderator approval; file 200 from files_url") as box:
            self.assertEqual(len(rows), 1)
            moderator = self.api("moderator")
            moderator.post(action="moderation", modid=rows[0][0], modaction="approve",
                           token=moderator.token("csrf"))
            status, body = self.live_fetch(name)
            box["actual"] = f"status after approval={status}"
            self.assertEqual(status, 200)
            self.assertEqual(body[:8], PNG_MAGIC)

    def test_u8_breaker_flag_moderates_text_edits(self) -> None:
        title = self.unique_title("", "P0-upload-a-breaker")
        with self.observed("U8", "breaker set: user edit queued, no revision") as box:
            set_flag(ROOT, "breaker", "1")
            try:
                queued_or_reply(lambda: self.api("user").edit(title, "WB-14 U8", "WB-14 U8",
                                                          createonly=True))
            finally:
                set_flag(ROOT, "breaker", None)
            revs = self.api("user").revisions(title)
            rows = self.queued(MAIN_NS, title, "edit")
            box["actual"] = f"revisions={len(revs)}, moderation rows={len(rows)}"
            self.assertEqual(revs, [])
            self.assertEqual(len(rows), 1)
