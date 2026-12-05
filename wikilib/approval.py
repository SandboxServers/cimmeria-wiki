"""Publisher approval record `cimwiki-approval/1` (harness-design 5.1, contract C6, WB-08).

build_approval validates fields and returns the record. verify_approval verifies the
signature over the bytes as given, then parses and validates them. Packet approvals are not
this record (D-WB3, hash-only) and are out of this module's scope.
"""

from __future__ import annotations

import json

from wikilib.canonical import is_hex, is_int, key_problem
from wikilib.signing import TrustConfig, verify_signature

APPROVAL_FIELDS = (
    "repository",
    "commit",
    "artifact_sha256",
    "destination",
    "base_revid",
    "verdicts",
    "policy_version",
)


class ApprovalError(Exception):
    """The approval record breaks contract C6."""


def _non_empty_str(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _check_approval(obj: object) -> dict:
    problem = key_problem(obj, APPROVAL_FIELDS, "approval")
    if problem:
        raise ApprovalError(problem)
    assert isinstance(obj, dict)
    if not _non_empty_str(obj["repository"]):
        raise ApprovalError("repository must be a non-empty string")
    if not is_hex(obj["commit"], 40):
        raise ApprovalError("commit must be 40 lowercase hex characters")
    if not is_hex(obj["artifact_sha256"], 64):
        raise ApprovalError("artifact_sha256 must be 64 lowercase hex characters")

    destination = obj["destination"]
    problem = key_problem(destination, ("title", "page_id"), "destination")
    if problem:
        raise ApprovalError(problem)
    if not _non_empty_str(destination["title"]):
        raise ApprovalError("destination.title must be a non-empty string")
    if destination["page_id"] is not None and not is_int(destination["page_id"]):
        raise ApprovalError("destination.page_id must be an int or null")

    if obj["base_revid"] is not None and not is_int(obj["base_revid"]):
        raise ApprovalError("base_revid must be an int, or null for a new page")

    verdicts = obj["verdicts"]
    if not isinstance(verdicts, list) or not verdicts:
        raise ApprovalError("verdicts must be a non-empty list")
    for entry in verdicts:
        problem = key_problem(entry, ("reviewer", "verdict"), "verdict entry")
        if problem:
            raise ApprovalError(problem)
        if not _non_empty_str(entry["reviewer"]):
            raise ApprovalError("verdict reviewer must be a non-empty string")
        if entry["verdict"] != "approve":
            raise ApprovalError("every verdict must be approve")

    if not _non_empty_str(obj["policy_version"]):
        raise ApprovalError("policy_version must be a non-empty string")
    return obj


def build_approval(**fields) -> dict:
    """Validate the fields against contract C6 and return the approval dict."""
    return _check_approval(dict(fields))


def verify_approval(record_bytes: bytes, signature: bytes, trust: TrustConfig) -> dict:
    """Verify the signature over record_bytes, then parse and validate them."""
    verify_signature(record_bytes, signature, trust)
    try:
        obj = json.loads(record_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ApprovalError("approval bytes are not UTF-8 JSON") from exc
    return _check_approval(obj)
