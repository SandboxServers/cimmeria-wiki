"""Page files for the publisher runner (LR-74, spec sections 2.1 and 2.2).

A page is pages/<Namespace>/<Title>.wiki with a strict sidecar pages/<Namespace>/<Title>.json.
This module reads and checks files only. It makes no network call and never changes text:
publish() normalizes and saves. Every refusal is a PageRefused with a reason code from the
runner's fixed list (spec section 2.5).

Title mapping: in a file name "_" stands for a space, a subpage "/" is a subdirectory, and
":" "?" "*" '"' "<" ">" "|" "%" are written as %3A %3F %2A %22 %3C %3E %7C %25. Any other
percent escape is refused. The directory Main has no prefix and may not hold a colon. Any
other directory must be the namespace of the title.
"""

from __future__ import annotations

import codecs
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from wikilib.mwapi import sha256_text
from wikilib.publisher import PST_MARKERS, _strict_json, normalize

MAX_PAGE_BYTES = 2_097_152
MAX_SIDECAR_BYTES = 65_536
TIERS = ("2009 design", "Client data", "RE finding", "Emulator behaviour", "Seed data")
ALLOWED_KEYS = frozenset({"title", "base_revid", "sources", "expected_sha256"})
REQUIRED_KEYS = frozenset({"title", "base_revid", "sources"})
SOURCE_KEYS = frozenset({"repo", "commit", "path", "tier"})
_DENIED_BASE = ("template", "module", "mediawiki", "record", "user", "file", "image", "category", "special")
DENIED_NAMESPACES = frozenset(x for name in _DENIED_BASE for x in (name, f"{name} talk"))
_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_NS_DIR = re.compile(r"[A-Za-z][A-Za-z_]*")
_SEPARATORS = re.compile(r"[\\/]")
_ESCAPES = {"3A": ":", "3F": "?", "2A": "*", "22": '"', "3C": "<", "3E": ">", "7C": "|", "25": "%"}
_RAW_REFUSED = frozenset(':?*"<>|#[]{}')
_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT (Windows junctions and links)


class PageRefused(Exception):
    """A local check failed. reason is one of the runner's fixed reason codes."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Sidecar:
    title: str
    base_revid: int | None
    sources: tuple[dict, ...]
    expected_sha256: str | None


@dataclass(frozen=True)
class PageText:
    title: str  # mapped from the path; the sidecar is not read
    path: Path
    raw: bytes
    text: str


@dataclass(frozen=True)
class PageFile:
    title: str  # the sidecar title, as written
    path: Path
    raw: bytes  # the bytes on disk; publish() normalizes them
    sidecar: Sidecar


def normalize_title(title: str) -> str:
    """Compare titles the way MediaWiki does for this purpose: spaces for underscores, single
    spacing, and an upper-case first letter for the namespace and for the title part."""
    text = " ".join(title.replace("_", " ").split())
    if ":" in text:
        ns, rest = text.split(":", 1)
        ns, rest = ns.strip(), rest.strip()
        return f"{ns[:1].upper()}{ns[1:]}:{rest[:1].upper()}{rest[1:]}"
    return text[:1].upper() + text[1:]


def decode_component(name: str) -> str:
    """Decode one file-name component to title text. Only the uppercase escapes above are accepted.

    A raw reserved character (: ? * " < > |) or a MediaWiki-illegal title character (# [ ] {})
    is refused. Those can reach a title only through an escape, and no escape exists for the
    MediaWiki ones, so a raw occurrence is never a page name."""
    if any(ch in _RAW_REFUSED for ch in name):
        raise PageRefused("path")
    out: list[str] = []
    i = 0
    while i < len(name):
        if name[i] == "%":
            code = name[i + 1:i + 3]
            if code not in _ESCAPES:
                raise PageRefused("path")
            out.append(_ESCAPES[code])
            i += 3
        else:
            out.append(name[i])
            i += 1
    return "".join(out).replace("_", " ")


def encode_component(part: str) -> str:
    """Inverse of decode_component for one title part (a literal underscore cannot be kept)."""
    out = part.replace("%", "%25")
    for code, char in _ESCAPES.items():
        if char != "%":
            out = out.replace(char, "%" + code)
    return out.replace(" ", "_")


def is_denied(prefix: str) -> bool:
    """True when the namespace prefix is one the runner never writes (checked before any call)."""
    return prefix.replace("_", " ").strip().lower() in DENIED_NAMESPACES


def title_from_parts(parts: tuple[str, ...]) -> str:
    """Map a path relative to the pages root (namespace directory first) to a title."""
    if len(parts) < 2:
        raise PageRefused("path")
    ns_dir, name = parts[0], parts[-1]
    if not name.endswith(".wiki") or len(name) == len(".wiki"):
        raise PageRefused("path")
    comps = [*parts[1:-1], name[:-len(".wiki")]]
    decoded = [decode_component(comp) for comp in comps]
    if any(not text.strip() or any(ord(ch) < 32 for ch in text) for text in decoded):
        raise PageRefused("path")
    body = "/".join(decoded)
    if ns_dir == "Main":
        if ":" in body:
            raise PageRefused("namespace")
        return body
    if not _NS_DIR.fullmatch(ns_dir):
        raise PageRefused("path")
    prefix = ns_dir.replace("_", " ")
    if is_denied(prefix):
        raise PageRefused("namespace")
    return f"{prefix}:{body}"


def _is_link(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT)


def _inside(page: str | os.PathLike, root: Path) -> tuple[Path, tuple[str, ...]]:
    """The absolute page path and its parts under root. Any ".." component is refused."""
    raw = os.fspath(page)
    if ".." in _SEPARATORS.split(raw):
        raise PageRefused("path")
    abs_root = Path(os.path.abspath(root))
    abs_page = Path(os.path.abspath(raw))
    try:
        rel = abs_page.relative_to(abs_root)
    except ValueError:
        raise PageRefused("path") from None
    if not rel.parts:
        raise PageRefused("path")
    return abs_page, rel.parts


def _refuse_links(root: Path, parts: tuple[str, ...]) -> None:
    """No symlink or junction from the pages root down to the page, the root included."""
    current = root
    for part in ("", *parts):
        if part:
            current = current / part
        try:
            st = os.lstat(current)
        except OSError:
            raise PageRefused("path") from None
        if _is_link(st):
            raise PageRefused("path")


def locate(page: str | os.PathLike, root: Path) -> tuple[Path, str]:
    """Return (absolute path, mapped title) for a page under root, or raise PageRefused."""
    path, parts = _inside(page, root)
    title = title_from_parts(parts)
    _refuse_links(Path(os.path.abspath(root)), parts)
    return path, title


def _read_limited(path: Path, limit: int, reason: str) -> bytes:
    try:
        if os.lstat(path).st_size > limit:
            raise PageRefused(reason)
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        raise PageRefused("path") from None
    if len(data) > limit:
        raise PageRefused(reason)
    return data


def _decode(raw: bytes, reason: str) -> str:
    if raw.startswith(codecs.BOM_UTF8) or b"\x00" in raw:
        raise PageRefused(reason)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise PageRefused(reason) from None


def read_page(page: str | os.PathLike, root: Path) -> PageText:
    """Locate, size-check and decode a page file. Makes no sidecar or network check."""
    path, title = locate(page, root)
    raw = _read_limited(path, MAX_PAGE_BYTES, "size")
    return PageText(title, path, raw, _decode(raw, "encoding"))


def _check_source(src: object) -> None:
    if not isinstance(src, dict) or set(src) != SOURCE_KEYS:
        raise PageRefused("sidecar")
    for key in ("repo", "path"):
        if not isinstance(src[key], str) or not src[key].strip():
            raise PageRefused("sidecar")
    if not isinstance(src["commit"], str) or not _HEX40.fullmatch(src["commit"]):
        raise PageRefused("sidecar")
    if not isinstance(src["tier"], str) or src["tier"] not in TIERS:
        raise PageRefused("sidecar")


def parse_sidecar(obj: object) -> Sidecar:
    """Strict schema: exact keys, no approval or signature fields, base_revid int > 0 or null."""
    if not isinstance(obj, dict):
        raise PageRefused("sidecar")
    keys = set(obj)
    if keys - ALLOWED_KEYS or REQUIRED_KEYS - keys:
        raise PageRefused("sidecar")
    title = obj["title"]
    if not isinstance(title, str) or not title.strip():
        raise PageRefused("sidecar")
    base = obj["base_revid"]
    if base is not None and (type(base) is not int or base < 1):
        raise PageRefused("sidecar")
    sources = obj["sources"]
    if not isinstance(sources, list):
        raise PageRefused("sidecar")
    for src in sources:
        _check_source(src)
    sha = None
    if "expected_sha256" in obj:
        sha = obj["expected_sha256"]
        if not isinstance(sha, str) or not _HEX64.fullmatch(sha):
            raise PageRefused("sidecar")
    return Sidecar(title, base, tuple(sources), sha)


def read_sidecar(page_path: Path) -> Sidecar:
    """Read the sidecar next to a .wiki path: the same name with .json."""
    side = page_path.with_name(page_path.name[:-len(".wiki")] + ".json")
    try:
        st = os.lstat(side)
    except OSError:
        raise PageRefused("sidecar") from None
    if _is_link(st):
        raise PageRefused("path")
    raw = _read_limited(side, MAX_SIDECAR_BYTES, "sidecar")
    try:
        obj = _strict_json(_decode(raw, "sidecar"))
    except (ValueError, RecursionError):
        raise PageRefused("sidecar") from None
    return parse_sidecar(obj)


def text_hash(text: str) -> str:
    """The SHA-256 the publisher uses: of the normalized text (CRLF to LF, then rstrip)."""
    return sha256_text(normalize(text))


def check_content(text: str, expected: str | None) -> None:
    """Offline content checks that publish() would also make: PST markers and the hash."""
    body = normalize(text)
    if any(marker in body for marker in PST_MARKERS):
        raise PageRefused("pst")
    if expected is not None and sha256_text(body) != expected:
        raise PageRefused("hash")


def load_page(page: str | os.PathLike, root: Path) -> PageFile:
    """Every offline check for one page: path, namespace, encoding, sidecar, title, content."""
    found = read_page(page, root)
    side = read_sidecar(found.path)
    if normalize_title(side.title) != normalize_title(found.title):
        raise PageRefused("title")
    check_content(found.text, side.expected_sha256)
    return PageFile(side.title, found.path, found.raw, side)


def check_one(page: str | os.PathLike, root: Path) -> tuple[str, str | None, str | None]:
    """(path as given, sidecar title or None, reason or None) for one page."""
    shown = os.fspath(page)
    try:
        return shown, load_page(page, root).title, None
    except PageRefused as err:
        return shown, None, err.reason


def check_tree(root: Path) -> list[tuple[str, str | None, str | None]]:
    """Check every .wiki page under root and every orphan sidecar. Other files are ignored."""
    root = Path(os.path.abspath(root))
    _refuse_links(root, ())
    results: list[tuple[str, str | None, str | None]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        for name in sorted(dirnames):
            if _is_link(os.lstat(here / name)):
                results.append(((here / name).relative_to(root).as_posix(), None, "path"))
                dirnames.remove(name)
        for name in sorted(filenames):
            full = here / name
            rel = full.relative_to(root).as_posix()
            if name.endswith(".json"):
                wiki = here / (name[:-len(".json")] + ".wiki")
                if _is_link(os.lstat(full)):
                    results.append((rel, None, "path"))
                elif not os.path.lexists(wiki):
                    results.append((rel, None, "sidecar"))
            elif ".wiki" in name:
                results.append(check_one(full, root))
    return sorted(results)
