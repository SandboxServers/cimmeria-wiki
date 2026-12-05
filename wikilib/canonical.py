"""Canonical bytes and digests for signed records (contract C6, WB-08).

canonical_bytes is the single serialisation that gets hashed and signed. Key order in the
input dict never changes the output. The helpers below are shared by manifest.py and
approval.py so both apply the same field rules.
"""

from __future__ import annotations

import hashlib
import json
import re


def canonical_bytes(obj) -> bytes:
    """Serialise obj as sorted-key, compact, UTF-8 JSON (contract C6)."""
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")


def sha256_hex(data: bytes) -> str:
    """Lowercase hex SHA-256 of data."""
    return hashlib.sha256(data).hexdigest()


def is_hex(value: object, length: int) -> bool:
    """True when value is a lowercase hex string of exactly length characters."""
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{%d}" % length, value) is not None


def is_int(value: object) -> bool:
    """True for an int that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def key_problem(obj: object, keys: tuple[str, ...], name: str) -> str | None:
    """Return a message when obj is not a dict with exactly the given keys, else None."""
    if not isinstance(obj, dict):
        return f"{name} must be an object"
    missing = [key for key in keys if key not in obj]
    if missing:
        return f"{name} is missing: {', '.join(missing)}"
    extra = sorted(set(obj) - set(keys))
    if extra:
        return f"{name} has unexpected keys: {', '.join(extra)}"
    return None
