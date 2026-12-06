"""Script-only publisher for agent output (WB-11, contract C8, owner decision 2026-12-05).

publish() is the only path from agent output to the wiki. It has no approval step: no approval
record, no signature, no human or CI approval hash. It saves exactly the normalized text it is
given, and it refuses the save when the page changed after base_revid (the stale-base guard).
The SHA-256 in the edit summary is the publisher's own hash of the text it sent. It is not an
approval. expected_sha256 is an optional integrity check of the file the caller hands over.

Order of checks: decode and normalize, pst, hash, retry scan, base, before_save, edit, verify.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from wikilib.mwapi import ApiError, MwApi, sha256_text

PST_MARKERS = ("~~~", "subst:", "safesubst:")
FAULT_TIMEOUT_AFTER_SEND = "timeout-after-send"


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
    saved_revid, saved_text = api.latest(title)
    if saved_revid is None or saved_text is None or sha256_text(saved_text) != digest:
        raise PublishRefused("hash")
    return PublishResult("published", int(saved_revid), digest)
