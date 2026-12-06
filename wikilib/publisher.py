"""Script-only publisher for agent output (WB-11, contract C8, owner decision 2026-12-05).

publish() is the only path from agent output to the wiki. It has no sign-off step: no sign-off
record, no signature, no human or CI sign-off hash. It saves exactly the normalized text it is
given, and it refuses the save when the page changed after base_revid (the stale-base guard).
The SHA-256 in the edit summary is the publisher's own hash of the text it sent. It is not a
sign-off. expected_sha256, when given, is an unsigned integrity check of the file the caller
hands over.

Order of checks: decode and normalize, pst, hash, retry scan, base, before_save, edit, verify.

Retry scan: a retry returns already-published when a revision above base was saved by the
publisher's own account and its text hashes to the same SHA-256. The scan matches on user plus
text hash only; it does not read the summary tag or the base of that revision. So if a human later
reverts the page to the same text, a retry returns already-published even though the current
revision is the human's. The scan reads the newest 50 revisions (revisions() limit=50) and keeps
those above base. When more than 50 revisions came after base, an earlier publisher save can fall
outside the newest 50; the retry is then not recognised and it refuses with reason "base".

Post-save verify (WB-11 ruling b): the saved revision's content model decides the comparison.
Every model except json compares the re-read text byte for byte against the sent text (SHA-256).
A json page (the Review namespace, 3024, is CONTENT_MODEL_JSON in LocalSettings.php) compares
semantically, because MediaWiki re-serializes JSON content on save. The comparison is strict:
duplicate object keys, NaN and Infinity are invalid, and values compare by JSON type, so 1, 1.0
and true are three different values. Invalid JSON on either side refuses with "hash". The model is
read from the saved revision (slots.main.contentmodel), never from the title. Wikitext is never
compared semantically.

The guard's post-PST serialize() hash already constrains what is stored: the guard refuses any
ai-agent save whose serialized text is not the tagged text, so the text MediaWiki stores is the
sent text, apart from the model's own re-serialization that this post-save check covers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

from wikilib.mwapi import ApiError, MwApi, sha256_text

PST_MARKERS = ("~~~", "subst:", "safesubst:")
FAULT_TIMEOUT_AFTER_SEND = "timeout-after-send"
CONTENT_MODEL_JSON = "json"  # the model name MediaWiki reports for JSON content


class PublishRefused(Exception):
    """The publisher did not save. reason is "pst", "hash", "base" or "api:<code>"."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class PublishResult:
    status: str  # "published" or "already-published"
    revid: int
    sha256: str


def normalize(text: str) -> str:
    """Convert CRLF to LF, then strip trailing whitespace."""
    return text.replace("\r\n", "\n").rstrip()


def _reject_duplicates(pairs: list[tuple[str, object]]) -> dict:
    """object_pairs_hook: an object with a repeated key is invalid, not last-one-wins."""
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def _reject_constant(name: str) -> None:
    """parse_constant: NaN and Infinity are not JSON."""
    raise ValueError(f"{name} is not JSON")


def _strict_json(text: str) -> object:
    """Parse JSON strictly. Raises ValueError for duplicate keys, NaN, Infinity or invalid text."""
    return json.loads(text, object_pairs_hook=_reject_duplicates, parse_constant=_reject_constant)


def _strict_equal(a: object, b: object) -> bool:
    """Equal values of the same JSON type. 1, 1.0 and true are not equal; key order is ignored."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_strict_equal(a[key], b[key]) for key in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def _same_content(model: str | None, sent: str, stored: str, digest: str) -> bool:
    """Compare the saved text with what was sent. json is semantic; every other model is bytes."""
    if model == CONTENT_MODEL_JSON:
        try:
            return _strict_equal(_strict_json(sent), _strict_json(stored))
        except ValueError:
            return False
    return sha256_text(stored) == digest


def _saved_revision(api: MwApi, title: str) -> tuple[int, str | None, str | None] | None:
    """(revid, text, contentmodel) of the newest revision, or None when the page is missing."""
    newest = api.revisions(title, limit=1)
    if not newest:
        return None
    rev = newest[0]
    slot = (rev.get("slots") or {}).get("main") or {}
    return int(rev["revid"]), slot.get("content"), slot.get("contentmodel")


def _tag(sha256: str, base_revid: int | None) -> str:
    base = "new" if base_revid is None else str(int(base_revid))
    return f"[cimwiki-publish sha256={sha256} base={base}]"


def _retry_scan(api: MwApi, title: str, base_revid: int | None, digest: str) -> PublishResult | None:
    """Return already-published when the publisher's own account saved this text after base."""
    user = api.userinfo()["name"]
    if base_revid is None:
        found = api.revisions(title)
    else:
        found = api.revisions(title, newer_than=base_revid)
    for rev in found:
        if base_revid is not None and int(rev["revid"]) <= base_revid:
            continue
        if rev.get("user") == user and rev.get("sha256") == digest:
            return PublishResult("already-published", int(rev["revid"]), digest)
    return None


def publish(api: MwApi, title: str, artifact: bytes, base_revid: int | None, *,
            expected_sha256: str | None = None, summary: str = "",
            before_save: Callable[[], None] | None = None,
            fault: str | None = None) -> PublishResult:
    """Save artifact as title if the page is still at base_revid (None means a new page).

    Raises ValueError for a non-UTF-8 artifact before any call, and PublishRefused for every
    refusal. A timeout after the edit was sent raises TimeoutError (fault is a test seam).
    """
    text = normalize(artifact.decode("utf-8"))
    if any(marker in text for marker in PST_MARKERS):
        raise PublishRefused("pst")
    digest = sha256_text(text)
    if expected_sha256 is not None and expected_sha256 != digest:
        raise PublishRefused("hash")
    retry = _retry_scan(api, title, base_revid, digest)
    if retry is not None:
        return retry
    latest_revid, _ = api.latest(title)
    if base_revid is None:
        if latest_revid is not None:
            raise PublishRefused("base")
    elif latest_revid != base_revid:
        raise PublishRefused("base")
    if before_save is not None:
        before_save()
    full_summary = f"{summary} {_tag(digest, base_revid)}"
    try:
        if base_revid is None:
            api.edit(title, text, full_summary, createonly=True)
        else:
            api.edit(title, text, full_summary, baserevid=base_revid)
    except ApiError as err:
        raise PublishRefused(f"api:{err.code}") from err
    if fault == FAULT_TIMEOUT_AFTER_SEND:
        raise TimeoutError("publish: simulated timeout after the edit was sent")
    saved = _saved_revision(api, title)
    if saved is None or saved[1] is None or not _same_content(saved[2], text, saved[1], digest):
        raise PublishRefused("hash")
    return PublishResult("published", saved[0], digest)
