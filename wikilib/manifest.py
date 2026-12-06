"""Release manifest `cimwiki-release/1` (contract C6, WB-08).

build_manifest validates fields and returns the record. canonical_bytes of that record is
what gets hashed and signed. verify_manifest checks the signature over the bytes exactly as
given, then parses them, then validates them. A validation failure after a good signature
still raises ManifestError.

CLI:
  python -m wikilib.manifest build --out <file> --field k=v ...
  python -m wikilib.manifest verify --manifest <f> --sig <f> --pubkey <pem>
The .sig file holds base64 of the raw signature on one line (contract C6).

pinned: true when the image was built from a digest-pinned base; written by `release.ps1 make`;
absent in CI manifests up to and including p0-rc1. When present it must be a JSON boolean. It is
the only optional key; any other extra key is still refused.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import sys
from pathlib import Path

from wikilib.canonical import canonical_bytes, is_hex, key_problem, sha256_hex
from wikilib.signing import SignatureError, TrustConfig, verify_signature

MANIFEST_FIELDS = (
    "release",
    "created_at",
    "source_commit",
    "image",
    "mediawiki",
    "extensions",
    "bundle",
    "data_export",
    "needs_update_php",
)
OPTIONAL_FIELDS = ("pinned",)
JSON_FIELDS = frozenset({"image", "extensions", "bundle", "data_export", "needs_update_php", "pinned"})


class ManifestError(Exception):
    """The manifest fields break contract C6."""


def _non_empty_str(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _check_manifest(obj: object) -> dict:
    # The optional key is set aside before the exact-key check, then type-checked on its own.
    base = {k: v for k, v in obj.items() if k not in OPTIONAL_FIELDS} if isinstance(obj, dict) else obj
    problem = key_problem(base, MANIFEST_FIELDS, "manifest")
    if problem:
        raise ManifestError(problem)
    assert isinstance(obj, dict)
    if "pinned" in obj and not isinstance(obj["pinned"], bool):
        raise ManifestError("pinned must be a JSON boolean when present")
    if not _non_empty_str(obj["release"]):
        raise ManifestError("release must be a non-empty string")
    if not _non_empty_str(obj["created_at"]):
        raise ManifestError("created_at must be a non-empty string")
    if not is_hex(obj["source_commit"], 40):
        raise ManifestError("source_commit must be 40 lowercase hex characters")

    image = obj["image"]
    problem = key_problem(image, ("repository", "digest"), "image")
    if problem:
        raise ManifestError(problem)
    if not _non_empty_str(image["repository"]):
        raise ManifestError("image.repository must be a non-empty string")
    digest = image["digest"]
    if not (isinstance(digest, str) and digest.startswith("sha256:") and is_hex(digest[7:], 64)):
        raise ManifestError("image.digest must be sha256:<64 hex characters>")

    if not _non_empty_str(obj["mediawiki"]):
        raise ManifestError("mediawiki must be a non-empty string")

    extensions = obj["extensions"]
    if not isinstance(extensions, dict):
        raise ManifestError("extensions must be an object of name to commit")
    for name, commit in extensions.items():
        if not _non_empty_str(name):
            raise ManifestError("extension names must be non-empty strings")
        if not is_hex(commit, 40):
            raise ManifestError(f"extensions.{name} must be a 40-hex commit")

    bundle = obj["bundle"]
    problem = key_problem(bundle, ("sha256", "path"), "bundle")
    if problem:
        raise ManifestError(problem)
    if not is_hex(bundle["sha256"], 64):
        raise ManifestError("bundle.sha256 must be 64 lowercase hex characters")
    if not _non_empty_str(bundle["path"]):
        raise ManifestError("bundle.path must be a non-empty string")

    data_export = obj["data_export"]
    problem = key_problem(data_export, ("version", "sha256", "path"), "data_export")
    if problem:
        raise ManifestError(problem)
    if not _non_empty_str(data_export["version"]):
        raise ManifestError("data_export.version must be a non-empty string")
    if not is_hex(data_export["sha256"], 64):
        raise ManifestError("data_export.sha256 must be 64 lowercase hex characters")
    if not _non_empty_str(data_export["path"]):
        raise ManifestError("data_export.path must be a non-empty string")

    if not isinstance(obj["needs_update_php"], bool):
        raise ManifestError("needs_update_php must be a bool")
    return obj


def build_manifest(**fields) -> dict:
    """Validate the fields against contract C6 and return the manifest dict."""
    return _check_manifest(dict(fields))


def verify_manifest(manifest_bytes: bytes, signature: bytes, trust: TrustConfig) -> dict:
    """Verify the signature over manifest_bytes, then parse and validate them."""
    verify_signature(manifest_bytes, signature, trust)
    try:
        obj = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ManifestError("manifest bytes are not UTF-8 JSON") from exc
    return _check_manifest(obj)


def _parse_field(text: str) -> tuple[str, object]:
    key, sep, raw = text.partition("=")
    if not sep or not key:
        raise argparse.ArgumentTypeError(f"--field needs k=v, got {text!r}")
    if key not in JSON_FIELDS:
        return key, raw
    try:
        return key, json.loads(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"--field {key} needs a JSON value") from exc


def _read_signature(path: Path) -> bytes:
    try:
        return base64.b64decode(path.read_text(encoding="ascii").strip(), validate=True)
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise SignatureError("signature file is not base64") from exc


def _cmd_build(args: argparse.Namespace) -> int:
    fields = dict(args.field)
    manifest = build_manifest(**fields)
    data = canonical_bytes(manifest)
    Path(args.out).write_bytes(data)
    print(f"manifest.py status=ok out={args.out} sha256={sha256_hex(data)}")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    manifest_bytes = Path(args.manifest).read_bytes()
    signature = _read_signature(Path(args.sig))
    trust = TrustConfig(kind="ed25519-local", public_key_pem=Path(args.pubkey).read_bytes())
    manifest = verify_manifest(manifest_bytes, signature, trust)
    print(f"manifest.py status=ok release={manifest['release']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m wikilib.manifest")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="write canonical manifest bytes to --out")
    build.add_argument("--out", required=True)
    build.add_argument("--field", action="append", type=_parse_field, default=[],
                       metavar="k=v", help="repeat once per manifest field")

    verify = sub.add_parser("verify", help="verify a manifest against its signature")
    verify.add_argument("--manifest", required=True)
    verify.add_argument("--sig", required=True)
    verify.add_argument("--pubkey", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            return _cmd_build(args)
        return _cmd_verify(args)
    except (ManifestError, SignatureError, OSError) as exc:
        print(f"manifest.py status=fail reason={exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
