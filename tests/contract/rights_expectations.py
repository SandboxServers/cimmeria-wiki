"""Hand-written rights and namespace oracle for the C3 and C4 matrix (WB-12).

The tables are written from the C3 and C4 text, not derived from
stack/mediawiki/LocalSettings.php, so a wrong setting shows up as a mismatch. Accounts are named
by role only.

Extension is data, not code. An overlay name maps to extra fence entries and extra namespaces
to test. WB-16 adds the p1-bucket overlay like this (D-WB9: 9592 joins the sync-bot fence):

    OVERLAY_FENCE["p1-bucket"] = {"sync-bot": frozenset({9592})}
    OVERLAY_NAMESPACES["p1-bucket"] = frozenset({9592})

Ops: create and edit share one rule; move and upload have their own. Upload is a write only in
File (6). The fence applies to all four ops. The overlay p0-fence-off (FENCE_OFF_OVERLAY) removes
the fence and nothing else, which gives the core-only result.
"""

from __future__ import annotations

from collections.abc import Iterable

FENCE_OFF_OVERLAY = "p0-fence-off"
ROLES = ("user", "autoconfirmed", "trusted", "moderator", "sysop",
         "import-bot", "sync-bot", "publisher", "feedback-bot")
HUMAN_ROLES = ("user", "autoconfirmed", "trusted", "moderator", "sysop")
BOT_ROLES = ("import-bot", "sync-bot", "publisher", "feedback-bot")
NAMESPACES = (0, 3000, 3004, 3006, 3014, 3016, 3018, 3020, 3022, 3024, 10, 828, 8, 4, 12)
UPLOAD_NAMESPACE = 6
OPS = ("create", "edit", "move", "upload")
CONTENT_NAMESPACES = frozenset({0, 3000, 3002, 3008, 3010, 3012})
# LR-11: Project (4) and Help (12) are prose namespaces the ai-agent (publisher) group may write.
AGENT_PROSE_NAMESPACES = frozenset({4, 12})

# Groups of each role (C4). The fence is keyed by group (C3).
ROLE_GROUPS: dict[str, tuple[str, ...]] = {
    "user": (),
    "autoconfirmed": ("p0-autoconfirm",),
    "trusted": ("p0-autoconfirm", "trusted"),
    "moderator": ("p0-autoconfirm", "moderator"),
    "sysop": ("p0-autoconfirm", "sysop"),
    "import-bot": ("import-bot",),
    "sync-bot": ("sync-bot",),
    "publisher": ("ai-agent",),
    "feedback-bot": ("feedback-bot",),
}

# Right needed to create, edit or move in a namespace (C3). Namespaces not listed are open.
PROTECTION: dict[int, str] = {
    8: "editinterface", 10: "editsync", 828: "editsync",
    3004: "editgenerated", 3006: "editgenerated", 3014: "editgenerated",
    3016: "editagentpages", 3018: "editsync", 3022: "editrecord", 3024: "editreview",
}

# Revocations (C3): ai-agent revokes move and upload; import-bot revokes move and upload.
MOVE_REVOKED = frozenset({"import-bot", "publisher"})
UPLOAD_REVOKED = frozenset({"import-bot", "publisher"})

# Fence (D-WB9, C3): namespaces each fenced group may edit, create or move in. Human groups are
# not fenced. Overlays add to this through OVERLAY_FENCE; this base table is never mutated.
FENCE: dict[str, frozenset[int]] = {
    "import-bot": CONTENT_NAMESPACES | {3022},
    "sync-bot": frozenset({8, 10, 828, 3018}),
    "feedback-bot": frozenset({3020}),
    "ai-agent": CONTENT_NAMESPACES | {3016, 3024} | AGENT_PROSE_NAMESPACES,
}
OVERLAY_FENCE: dict[str, dict[str, frozenset[int]]] = {
    "p1-bucket": {"sync-bot": frozenset({9592})},
}
OVERLAY_NAMESPACES: dict[str, frozenset[int]] = {
    "p1-bucket": frozenset({9592}),
}
# p1-bucket (overlays/p1-bucket.php): Bucket schema namespace 9592 needs editbucket, granted to
# sysop and sync-bot only, and its pages cannot be moved (MediaWiki refuses the move from the
# namespace, immobile-source-namespace, for every role). Both are stated here as policy.
OVERLAY_PROTECTION: dict[str, dict[int, str]] = {
    "p1-bucket": {9592: "editbucket"},
}
OVERLAY_GRANTS: dict[str, dict[str, frozenset[str]]] = {
    "p1-bucket": {"sysop": frozenset({"editbucket"}), "sync-bot": frozenset({"editbucket"})},
}
OVERLAY_IMMOBILE: dict[str, frozenset[int]] = {
    "p1-bucket": frozenset({9592}),
}

# D-WB7 deploy mode clears edit, createpage, createtalk, upload, reupload and move for the
# '*', user, autoconfirmed, trusted, moderator, sysop, ai-agent and feedback-bot groups.
# import-bot and sync-bot keep create and edit through their own grants. Their move and upload
# came only from the user group, so those stop too.
DEPLOY_KEEPS_WRITES = frozenset({"import-bot", "sync-bot"})

_HUMAN_REQUIRED = frozenset({"edit", "createpage", "move", "upload"})
_HUMAN_FORBIDDEN = frozenset({
    "editgenerated", "editagentpages", "editsync", "editrecord", "editreview",
    "editinterface", "editsitecss", "editsitejs", "editsitejson",
})

# ai-agent revokes these (C3); import-bot revokes move, delete and upload.
AI_AGENT_REVOKED = frozenset({
    "move", "delete", "block", "protect", "editinterface", "editsitecss", "editsitejs",
    "autopatrol", "rollback", "upload", "applychangetags",
})

# Rights the userinfo of each role must list through its bot password (C3, C4).
REQUIRED_RIGHTS: dict[str, frozenset[str]] = {
    "user": _HUMAN_REQUIRED,
    "autoconfirmed": _HUMAN_REQUIRED,
    "trusted": _HUMAN_REQUIRED,
    "moderator": _HUMAN_REQUIRED,
    "sysop": _HUMAN_REQUIRED | {"editgenerated", "editagentpages", "editsync", "editinterface"},
    "import-bot": frozenset({"edit", "createpage", "editrecord"}),
    "sync-bot": frozenset({"edit", "createpage", "editsync", "editinterface",
                           "editsitecss", "editsitejson"}),
    "publisher": frozenset({"edit", "createpage", "editagentpages", "editreview", "noratelimit"}),
    "feedback-bot": frozenset({"edit", "createpage"}),
}

# Rights the userinfo of each role must not list (C3).
FORBIDDEN_RIGHTS: dict[str, frozenset[str]] = {
    "user": _HUMAN_FORBIDDEN,
    "autoconfirmed": _HUMAN_FORBIDDEN,
    "trusted": _HUMAN_FORBIDDEN,
    "moderator": _HUMAN_FORBIDDEN,
    "sysop": frozenset({"editrecord", "editreview"}),
    "import-bot": frozenset({"move", "delete", "upload", "editreview", "editsync",
                             "editgenerated", "editagentpages"}),
    "sync-bot": frozenset({"editrecord", "editreview", "editagentpages", "editgenerated",
                           "editsitejs"}),
    "publisher": AI_AGENT_REVOKED | frozenset({"editrecord", "editsync", "editgenerated", "bot"}),
    "feedback-bot": frozenset({"editrecord", "editreview", "editagentpages", "editsync",
                               "editgenerated", "editinterface", "editsitecss", "editsitejs",
                               "editsitejson"}),
}


def namespaces_for(overlays: Iterable[str] = ()) -> tuple[int, ...]:
    """NAMESPACES plus the namespaces that the active overlays add, sorted."""
    extra: set[int] = set()
    for name in overlays:
        extra |= OVERLAY_NAMESPACES.get(name, frozenset())
    return tuple(sorted(set(NAMESPACES) | extra))


def active_fence(overlays: Iterable[str] = ()) -> dict[str, frozenset[int]]:
    """FENCE with the entries of each active overlay added. Returns a new dict."""
    fence = dict(FENCE)
    for name in sorted(set(overlays)):
        for group, extra in OVERLAY_FENCE.get(name, {}).items():
            fence[group] = fence.get(group, frozenset()) | extra
    return fence


def _check(role: str, op: str) -> None:
    if role not in ROLE_GROUPS:
        raise KeyError(f"unknown role: {role}")
    if op not in OPS:
        raise ValueError(f"unknown op: {op}")


def _overlay_map(table: dict, overlays: Iterable[str]) -> dict:
    """Merge the per-overlay entries of table for the active overlays (sets are unioned)."""
    merged: dict = {}
    for name in sorted(set(overlays)):
        for key, value in table.get(name, {}).items():
            merged[key] = (merged.get(key, frozenset()) | value
                           if isinstance(value, frozenset) else value)
    return merged


def _protection_ok(role: str, ns: int, overlays: Iterable[str] = ()) -> bool:
    right = _overlay_map(OVERLAY_PROTECTION, overlays).get(ns, PROTECTION.get(ns))
    if right is None:
        return True
    granted = set(REQUIRED_RIGHTS[role]) | set(_overlay_map(OVERLAY_GRANTS, overlays).get(role, ()))
    return right in granted


def core_allowed(role: str, ns: int, op: str, overlays: Iterable[str] = ()) -> bool:
    """Core rights and namespace protection alone, with the fence off (the core-only variant)."""
    _check(role, op)
    overlays = tuple(overlays)
    if op == "upload":
        return ns == UPLOAD_NAMESPACE and role not in UPLOAD_REVOKED
    if op == "move" and role in MOVE_REVOKED:
        return False
    immobile = frozenset().union(*(OVERLAY_IMMOBILE.get(name, frozenset()) for name in overlays))
    if op == "move" and ns in immobile:
        return False
    return _protection_ok(role, ns, overlays)


def fence_allows(role: str, ns: int, overlays: Iterable[str] = ()) -> bool:
    """True when no fenced group of the role excludes ns. The allowed set is the union (D-WB9)."""
    fence = active_fence(overlays)
    fenced = [fence[group] for group in ROLE_GROUPS[role] if group in fence]
    return not fenced or any(ns in allowed for allowed in fenced)


def expected(role: str, ns: int, op: str, overlays: Iterable[str] = ()) -> bool:
    """True when role may perform op in ns with every flag clear (the baseline).

    The fence applies unless FENCE_OFF_OVERLAY is among overlays.
    """
    overlays = tuple(overlays)
    if not core_allowed(role, ns, op, overlays):
        return False
    if FENCE_OFF_OVERLAY in overlays:
        return True
    return fence_allows(role, ns, overlays)


def expected_in_deploy_mode(role: str, ns: int, op: str, overlays: Iterable[str] = ()) -> bool:
    """True when role may perform op with the deploy-mode flag set (D-WB7)."""
    _check(role, op)
    if role not in DEPLOY_KEEPS_WRITES or op not in ("create", "edit"):
        return False
    return expected(role, ns, op, overlays)
