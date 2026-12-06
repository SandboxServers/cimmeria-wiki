"""Promote check for the release image (contract C10, WB-18a).

problems(manifest, digest, labels) returns one string per broken rule. An empty list means
promote. The checks: the manifest image digest equals the registry digest, and both are
sha256 digests (sha256: then 64 lowercase hex); the bundle, data and source-commit values in
the manifest are non-empty strings and equal the image labels (a missing value on both sides
is a problem, never a match); the needs-update-php label equals the manifest bool as "true"
or "false"; with --repository, the manifest image.repository equals the target repository.

pinned (WB-19a): one problem when pinned is present and is not the JSON boolean true, or when it
is absent and the repository is loopback or not given. A missing pinned with a non-loopback
repository (the CI path, and the signed p0-rc1 manifest) is not a problem here.
--local-only waives the pinned rule, and only that rule, when the repository is given and is
loopback (the IPv4 127/8 block, [::1] or localhost, host taken before the first "/" with the port removed).
local_only with a non-loopback or missing repository is one problem and waives nothing.

WB-17 (CI promote) and release.ps1 promote both call this file. It owns the rules, not the
registry access.

CLI: python tools/release/check_promote.py --manifest F --digest D --labels-json F
Prints one line per problem and a status line. Exit 0 when promote, 1 otherwise.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
from pathlib import Path

LABEL_BUNDLE = "org.cimwiki.bundle.sha256"
LABEL_DATA = "org.cimwiki.data.sha256"
LABEL_NEEDS_UPDATE = "org.cimwiki.needs-update-php"
LABEL_SOURCE_COMMIT = "org.cimwiki.source-commit"

_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")


def _get(obj: object, *path: str) -> object:
    """Return obj[path[0]][path[1]]..., or None when any step is missing."""
    cur = obj
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _is_digest(value: object) -> bool:
    """True for a string of the form sha256:<64 lowercase hex> (the regex ^sha256:[0-9a-f]{64}$)."""
    return isinstance(value, str) and _DIGEST_RE.fullmatch(value) is not None


def _is_text(value: object) -> bool:
    """True for a non-empty string. None, numbers and empty strings are not usable values."""
    return isinstance(value, str) and value != ""


def _check_label(found: list[str], labels: dict, key: str, expected: object, what: str) -> None:
    """Append one problem when the manifest value is unusable or the label differs from it."""
    if not _is_text(expected):
        found.append(f"label {key}: manifest {what} must be a non-empty string, got {expected!r}")
    elif labels.get(key) != expected:
        found.append(f"label {key}: {labels.get(key)!r} != manifest {what} {expected!r}")


def is_loopback(repository: object) -> bool:
    """True when the host of repository is loopback: the IPv4 127/8 block, [::1] or localhost.

    The host is the part before the first "/", with the port removed. Anything unparseable is not loopback.
    """
    if not isinstance(repository, str) or repository == "":
        return False
    authority = repository.split("/", 1)[0]
    if authority.startswith("["):
        if "]" not in authority:
            return False
        host, _, rest = authority[1:].partition("]")
        # After the closing bracket only a port may follow: "[::1]@evil.example" and "[::1]junk" are not loopback.
        if rest and not re.fullmatch(r":\d+", rest):
            return False
    else:
        host = authority.split(":", 1)[0]
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _pinned_problems(manifest: dict, repository: str | None, local_only: bool) -> list[str]:
    """The WB-19a pinned rule and the --local-only waiver. The waiver covers only this rule."""
    found: list[str] = []
    loopback = repository is not None and is_loopback(repository)
    if local_only and not loopback:
        found.append(f"local_only: --local-only needs a loopback repository, got {repository!r}")
    waived = local_only and loopback
    if "pinned" in manifest:
        violated = manifest["pinned"] is not True
        what = f"manifest pinned must be JSON true for promote, got {manifest['pinned']!r}"
    else:
        violated = repository is None or loopback
        what = "manifest has no pinned field, which a local or loopback promote requires"
    if violated and not waived:
        found.append(f"pinned: {what}")
    return found


def problems(manifest: dict, digest: str, labels: dict, repository: str | None = None,
             local_only: bool = False) -> list[str]:
    """Return the promote problems for one manifest, registry digest and image labels.

    When repository is given (the reference promote pushes to), manifest image.repository must equal it.
    local_only waives the pinned rule only when repository is given and is loopback (see is_loopback).
    """
    if not isinstance(manifest, dict):
        return ["manifest is not an object"]
    found: list[str] = []

    if repository is not None:
        manifest_repository = _get(manifest, "image", "repository")
        if manifest_repository != repository:
            found.append(f"repository: manifest image.repository {manifest_repository!r} != target repository {repository!r}")

    if not _is_digest(digest):
        found.append(f"digest: registry digest {digest!r} is not sha256:<64 lowercase hex>")
    manifest_digest = _get(manifest, "image", "digest")
    if not _is_digest(manifest_digest):
        found.append(f"digest: manifest image.digest {manifest_digest!r} is not sha256:<64 lowercase hex>")
    elif manifest_digest != digest:
        found.append(f"digest: manifest image.digest {manifest_digest!r} != registry digest {digest!r}")

    _check_label(found, labels, LABEL_BUNDLE, _get(manifest, "bundle", "sha256"), "bundle sha256")
    _check_label(found, labels, LABEL_DATA, _get(manifest, "data_export", "sha256"), "data_export sha256")

    needs = manifest.get("needs_update_php")
    if not isinstance(needs, bool):
        found.append(f"manifest needs_update_php must be a JSON boolean, got {needs!r}")
    else:
        expected_needs = "true" if needs else "false"
        if labels.get(LABEL_NEEDS_UPDATE) != expected_needs:
            found.append(
                f"label {LABEL_NEEDS_UPDATE}: {labels.get(LABEL_NEEDS_UPDATE)!r} != manifest needs_update_php {expected_needs!r}"
            )

    _check_label(found, labels, LABEL_SOURCE_COMMIT, manifest.get("source_commit"), "source_commit")
    found.extend(_pinned_problems(manifest, repository, local_only))
    return found


def _load_json(path: str) -> object:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python tools/release/check_promote.py")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--labels-json", required=True)
    parser.add_argument("--repository", help="target repository; manifest image.repository must equal it")
    parser.add_argument("--local-only", action="store_true",
                        help="waive the pinned rule for a loopback --repository (WB-19a)")
    args = parser.parse_args(argv)
    try:
        manifest = _load_json(args.manifest)
        labels = _load_json(args.labels_json)
    except (OSError, ValueError) as exc:
        print(f"check_promote status=fail reason={exc}")
        return 1
    if not isinstance(labels, dict):
        print("check_promote status=fail reason=labels must be a JSON object")
        return 1
    found = problems(manifest, args.digest, {str(k): v for k, v in labels.items()}, args.repository,
                     local_only=args.local_only)
    for item in found:
        print(f"check_promote: {item}")
    status = "fail" if found else "pass"
    print(f"check_promote status={status} problems={len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
