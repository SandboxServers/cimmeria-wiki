"""Build bundle.json from bundle/ (LR-57, Path B release glue).

build walks bundle/ and writes canonical_bytes({"pages": {...}}) to the path given with --out,
then prints the SHA-256 of those bytes on stdout. image.yml calls it in the stage step and passes
the printed digest as BUNDLE_SHA256. The output is a build product and is never committed.

Mapping: bundle/Template/<Title>.wikitext -> Template:<Title>, bundle/Module/<Title>.lua ->
Module:<Title>, bundle/MediaWiki/<Title>.txt -> MediaWiki:<Title>. File names use the title
mapping of wikilib.page_files (decode_component); a subpage "/" is a subdirectory. The namespace
allowlist is the one in InstallRelease.php (checked by tests/unit/test_bundle_build.py).

Refused (BundleRefused, exit 1, nothing written): any other top-level entry or extension, a
symlink or junction, a BOM, a NUL, a CR byte (CRLF), invalid UTF-8, two files that map to one
title, and an empty bundle unless --allow-empty.
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path

from wikilib.canonical import canonical_bytes, sha256_hex
from wikilib.page_files import PageRefused, decode_component, normalize_title

NAMESPACE_EXTENSIONS = {"Template": ".wikitext", "Module": ".lua", "MediaWiki": ".txt"}
REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT (junctions and other links on Windows)
BOM = b"\xef\xbb\xbf"
DEFAULT_ROOT = Path(__file__).resolve().parents[1] / "bundle"


class BundleRefused(Exception):
    """A build check failed. reason says which file or rule refused the build."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _is_link(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & REPARSE_POINT)


def _stat_plain(path: Path, rel: str) -> os.stat_result:
    """lstat one entry; a symlink or junction is refused before anything is followed."""
    try:
        st = os.lstat(path)
    except OSError:
        raise BundleRefused(f"{rel}: cannot stat") from None
    if _is_link(st):
        raise BundleRefused(f"{rel}: symlink or junction")
    return st


def _read_text(path: Path, rel: str) -> str:
    raw = path.read_bytes()
    if raw.startswith(BOM):
        raise BundleRefused(f"{rel}: byte order mark")
    if b"\x00" in raw:
        raise BundleRefused(f"{rel}: NUL byte")
    if b"\r" in raw:
        raise BundleRefused(f"{rel}: CRLF or CR line ending")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise BundleRefused(f"{rel}: invalid UTF-8") from None


def _title(ns: str, parts: tuple[str, ...], stem: str, rel: str) -> str:
    try:
        comps = [decode_component(part) for part in (*parts, stem)]
    except PageRefused as err:
        raise BundleRefused(f"{rel}: file name is not a valid title ({err.reason})") from None
    if any(not comp.strip() or any(ord(ch) < 32 for ch in comp) for comp in comps):
        raise BundleRefused(f"{rel}: empty or control character in title")
    return normalize_title(f"{ns}:{'/'.join(comps)}")


def _walk(ns: str, directory: Path, parts: tuple[str, ...], found: list[tuple[str, str, str]]) -> None:
    """Collect (rel, title, text) for every page file below one namespace directory."""
    ext = NAMESPACE_EXTENSIONS[ns]
    with os.scandir(directory) as handle:
        entries = sorted(handle, key=lambda entry: entry.name)
    for entry in entries:
        rel = "/".join((ns, *parts, entry.name))
        path = Path(entry.path)
        st = _stat_plain(path, rel)
        if stat.S_ISDIR(st.st_mode):
            _walk(ns, path, (*parts, entry.name), found)
            continue
        if not stat.S_ISREG(st.st_mode):
            raise BundleRefused(f"{rel}: not a regular file")
        if not entry.name.endswith(ext) or len(entry.name) == len(ext):
            raise BundleRefused(f"{rel}: extension is not {ext}")
        stem = entry.name[: -len(ext)]
        title = _title(ns, parts, stem, rel)
        found.append((rel, title, _read_text(path, rel)))


def collect_pages(root: Path) -> dict[str, str]:
    """Map every page file under root to its title and text. Raises BundleRefused on any refusal."""
    root_st = _stat_plain(root, "bundle")
    if not stat.S_ISDIR(root_st.st_mode):
        raise BundleRefused("bundle: not a directory")
    with os.scandir(root) as handle:
        tops = sorted(handle, key=lambda entry: entry.name)
    for entry in tops:
        if entry.name not in NAMESPACE_EXTENSIONS:
            raise BundleRefused(f"bundle/{entry.name}: top-level entry is not Template, Module or MediaWiki")
        st = _stat_plain(Path(entry.path), f"bundle/{entry.name}")
        if not stat.S_ISDIR(st.st_mode):
            raise BundleRefused(f"bundle/{entry.name}: top-level entry must be a directory")
    found: list[tuple[str, str, str]] = []
    for entry in tops:
        _walk(entry.name, Path(entry.path), (), found)
    pages: dict[str, str] = {}
    origin: dict[str, str] = {}
    for rel, title, text in found:
        if title in pages:
            raise BundleRefused(f"{rel} and {origin[title]} both map to {title}")
        pages[title] = text
        origin[title] = rel
    return pages


def build_bytes(root: Path, allow_empty: bool = False) -> bytes:
    """The bytes of bundle.json for the tree under root."""
    pages = collect_pages(root)
    if not pages and not allow_empty:
        raise BundleRefused("bundle holds no pages (pass --allow-empty for an empty bundle)")
    return canonical_bytes({"pages": pages})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m wikilib.bundle")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="write bundle.json built from bundle/ and print its SHA-256")
    build.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="the bundle directory")
    build.add_argument("--out", type=Path, required=True, help="where to write bundle.json")
    build.add_argument("--allow-empty", action="store_true", help="accept a bundle with no pages")
    args = parser.parse_args(argv)
    try:
        data = build_bytes(args.root, args.allow_empty)
    except BundleRefused as err:
        print(f"bundle build refused: {err.reason}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(sha256_hex(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
