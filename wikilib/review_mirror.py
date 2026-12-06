"""Revision-bound review marks mirrored from the patrol log (WB-13, owner decision D-WB15).

A review mark is a public record that a human moderator or sysop patrolled one exact revision of
a reader page. mirror_once() reads the patrol log and writes each eligible patrol to
Review:<page id> through wikilib.publisher.publish(). The mark is not a publishing gate: the
publisher never reads it, and nothing here approves anything.

eligible() checks six rules in a fixed order and returns the first failing reason. Patroller
groups are read fresh for each entry (F11), so a patroller who lost moderator no longer counts.
Usernames are used for the group lookup only and are never written, returned or logged (D-WB10).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from wikilib.canonical import canonical_bytes, is_hex, is_int
from wikilib.mwapi import ApiError, MwApi, sha256_text
from wikilib.publisher import PublishRefused, publish

CONTENT_NAMESPACES = frozenset({0, 3000, 3002, 3008, 3010, 3012})
REVIEWER_GROUPS = ("sysop", "moderator")  # order decides patroller_role
REVIEW_PREFIX = "Review:"
MARK_KEYS = ("page_id", "title", "rev_id", "rev_sha256", "log_id", "patrolled_at", "patroller_role")
MARK_SUMMARY = "review mark for a patrolled revision"
LOG_PAGE_SIZE = 500


@dataclass(frozen=True)
class Mark:
    page_id: int
    title: str
    rev_id: int
    rev_sha256: str
    log_id: int
    patrolled_at: str
    patroller_role: str

    def to_json(self) -> bytes:
        """The mark as canonical JSON with exactly the seven MARK_KEYS."""
        return canonical_bytes({key: getattr(self, key) for key in MARK_KEYS})


@dataclass
class MirrorRun:
    marks: list[Mark]                # marks written in this run
    skipped: list[tuple[int, str]]   # (log_id, reason)
    last_log_id: int                 # highest log id read, or since_log_id


def review_title(page_id: int) -> str:
    """The Review page that holds the mark for page_id."""
    return f"{REVIEW_PREFIX}{int(page_id)}"


def eligible(entry: dict, patroller_groups: set[str], latest_revid: int | None) -> tuple[bool, str]:
    """Return (True, "ok") or (False, reason) for the first failing rule, in this order."""
    if entry.get("userhidden") or entry.get("actionhidden"):
        return False, "hidden"
    if entry.get("action") != "patrol":
        return False, "action"
    if entry.get("ns") not in CONTENT_NAMESPACES:
        return False, "namespace"
    if latest_revid is None:
        return False, "missing"
    params = entry.get("params") or {}
    if params.get("curid") != latest_revid:
        return False, "not-current"
    if not set(patroller_groups).intersection(REVIEWER_GROUPS):
        return False, "group"
    return True, "ok"


def _newest(api: MwApi, **target) -> tuple[int | None, int | None, str | None]:
    """(page_id, revid, text) of the newest revision of the page named by target, or Nones."""
    reply = api.get(action="query", prop="revisions", rvprop="ids|content", rvslots="main",
                    rvlimit="1", **target)
    pages = reply["query"]["pages"]
    page = pages[0] if pages else {}
    if page.get("missing") or page.get("pageid") is None:
        return None, None, None
    revs = page.get("revisions") or []
    if not revs:
        return None, None, None
    rev = revs[0]
    return int(page["pageid"]), int(rev["revid"]), rev["slots"]["main"]["content"]


def _patroller_groups(api: MwApi, entry: dict) -> set[str]:
    """The patroller's current groups, read fresh (M2). Hidden or unknown users have none."""
    user = entry.get("user")
    if entry.get("userhidden") or not user:
        return set()
    reply = api.get(action="query", list="users", ususers=user, usprop="groups")
    users = reply["query"]["users"]
    if not users or users[0].get("missing") or users[0].get("invalid"):
        return set()
    return set(users[0].get("groups") or [])


def _new_entries(api: MwApi, since_log_id: int) -> list[dict]:
    """Patrol log entries with logid above since_log_id, oldest first (M1). Follows continue."""
    params: dict = {"action": "query", "list": "logevents", "letype": "patrol",
                    "ledir": "newer", "lelimit": str(LOG_PAGE_SIZE)}
    entries: list[dict] = []
    last_token: dict | None = None
    while True:
        reply = api.get(**params)
        entries.extend(reply["query"]["logevents"])
        token = reply.get("continue")
        if token is None:
            break
        if token == last_token:
            raise ApiError("bad-reply", "logevents continue did not advance")
        last_token = token
        params = {**params, **token}
    kept = [entry for entry in entries if int(entry["logid"]) > since_log_id]
    return sorted(kept, key=lambda entry: int(entry["logid"]))


def _build_mark(entry: dict, groups: set[str], rev_id: int, text: str) -> Mark:
    """The mark for an eligible entry (M3). It holds no username."""
    role = next(group for group in REVIEWER_GROUPS if group in groups)
    return Mark(page_id=int(entry["pageid"]), title=str(entry["title"]), rev_id=rev_id,
                rev_sha256=sha256_text(text), log_id=int(entry["logid"]),
                patrolled_at=str(entry["timestamp"]), patroller_role=role)


def _mark_from_obj(obj: object, page_id: int) -> Mark | None:
    """A Mark from parsed JSON, or None when the keys or value types are wrong."""
    if not isinstance(obj, dict) or set(obj) != set(MARK_KEYS):
        return None
    valid = (
        is_int(obj["page_id"]) and obj["page_id"] == page_id,
        isinstance(obj["title"], str),
        is_int(obj["rev_id"]),
        is_hex(obj["rev_sha256"], 64),
        is_int(obj["log_id"]),
        isinstance(obj["patrolled_at"], str),
        obj["patroller_role"] in REVIEWER_GROUPS,
    )
    if not all(valid):
        return None
    return Mark(**{key: obj[key] for key in MARK_KEYS})


def read_mark(api: MwApi, page_id: int) -> Mark | None:
    """The mark on Review:<page id>, or None for a missing page, invalid JSON or wrong keys."""
    _, _, text = _newest(api, titles=review_title(page_id))
    if text is None:
        return None
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    return _mark_from_obj(obj, int(page_id))


def is_reviewed(api: MwApi, title: str) -> bool:
    """True only when a mark exists, its rev_id is the latest revision and its hash matches."""
    page_id, revid, text = _newest(api, titles=title)
    if page_id is None or revid is None or text is None:
        return False
    mark = read_mark(api, page_id)
    return mark is not None and mark.rev_id == revid and mark.rev_sha256 == sha256_text(text)


def _publish_mark(api: MwApi, mark: Mark) -> None:
    """Write the mark through publish() with the Review page's current revision as the base (M4)."""
    title = review_title(mark.page_id)
    base_revid, _ = api.latest(title)
    artifact = mark.to_json()
    publish(api, title, artifact, base_revid,
            expected_sha256=sha256_text(artifact.decode("utf-8")), summary=MARK_SUMMARY)


def _write_mark(api: MwApi, mark: Mark) -> str:
    """Write mark (M5, M6). Return "written", "unchanged" or the skip reason."""
    for _ in range(2):  # one retry after a "base" refusal, re-reading the base each time
        if read_mark(api, mark.page_id) == mark:
            return "unchanged"
        try:
            _publish_mark(api, mark)
            return "written"
        except PublishRefused as err:
            if err.reason != "base":
                return f"publish:{err.reason}"
    return "base"


def mirror_once(api: MwApi, since_log_id: int) -> MirrorRun:
    """Mirror eligible patrols above since_log_id to Review pages. api is the publisher's session."""
    since = int(since_log_id)
    run = MirrorRun(marks=[], skipped=[], last_log_id=since)
    for entry in _new_entries(api, since):
        log_id = int(entry["logid"])
        run.last_log_id = max(run.last_log_id, log_id)
        groups = _patroller_groups(api, entry)
        latest_revid, text = None, None
        if entry.get("pageid") is not None:
            _, latest_revid, text = _newest(api, pageids=str(int(entry["pageid"])))
        ok, reason = eligible(entry, groups, latest_revid)
        if not ok:
            run.skipped.append((log_id, reason))
            continue
        mark = _build_mark(entry, groups, latest_revid, text or "")
        outcome = _write_mark(api, mark)
        if outcome == "written":
            run.marks.append(mark)
        else:
            run.skipped.append((log_id, outcome))
    return run
