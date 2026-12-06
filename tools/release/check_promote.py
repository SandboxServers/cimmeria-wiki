"""Promote check for the release image (contract C10, WB-18a).

problems(manifest, digest, labels) returns one string per broken rule. An empty list means
promote. The checks: the manifest image digest equals the registry digest; the bundle and
data sha256 labels equal the manifest; the needs-update-php label equals the manifest bool
as "true" or "false"; the source-commit label equals the manifest source_commit.

WB-17 (CI promote) and release.ps1 promote both call this file. It owns the rules, not the
registry access.

CLI: python tools/release/check_promote.py --manifest F --digest D --labels-json F
Prints one line per problem and a status line. Exit 0 when promote, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LABEL_BUNDLE = "org.cimwiki.bundle.sha256"
LABEL_DATA = "org.cimwiki.data.sha256"
LABEL_NEEDS_UPDATE = "org.cimwiki.needs-update-php"
LABEL_SOURCE_COMMIT = "org.cimwiki.source-commit"


def _get(obj: object, *path: str) -> object:
    """Return obj[path[0]][path[1]]..., or None when any step is missing."""
    cur = obj
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def problems(manifest: dict, digest: str, labels: dict[str, str]) -> list[str]:
    """Return the promote problems for one manifest, registry digest and image labels."""
    if not isinstance(manifest, dict):
        return ["manifest is not an object"]
    found: list[str] = []

    manifest_digest = _get(manifest, "image", "digest")
    if manifest_digest != digest:
        found.append(f"digest: manifest image.digest {manifest_digest!r} != registry digest {digest!r}")

    bundle = _get(manifest, "bundle", "sha256")
    if labels.get(LABEL_BUNDLE) != bundle:
        found.append(f"label {LABEL_BUNDLE}: {labels.get(LABEL_BUNDLE)!r} != manifest bundle sha256 {bundle!r}")

    data = _get(manifest, "data_export", "sha256")
    if labels.get(LABEL_DATA) != data:
        found.append(f"label {LABEL_DATA}: {labels.get(LABEL_DATA)!r} != manifest data_export sha256 {data!r}")

    needs = manifest.get("needs_update_php")
    expected_needs = "true" if needs is True else "false" if needs is False else repr(needs)
    if labels.get(LABEL_NEEDS_UPDATE) != expected_needs:
        found.append(
            f"label {LABEL_NEEDS_UPDATE}: {labels.get(LABEL_NEEDS_UPDATE)!r} != manifest needs_update_php {expected_needs!r}"
        )

    commit = manifest.get("source_commit")
    if labels.get(LABEL_SOURCE_COMMIT) != commit:
        found.append(f"label {LABEL_SOURCE_COMMIT}: {labels.get(LABEL_SOURCE_COMMIT)!r} != manifest source_commit {commit!r}")
    return found


def _load_json(path: str) -> object:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python tools/release/check_promote.py")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--labels-json", required=True)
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
    found = problems(manifest, args.digest, {str(k): str(v) for k, v in labels.items()})
    for item in found:
        print(f"check_promote: {item}")
    status = "fail" if found else "pass"
    print(f"check_promote status={status} problems={len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
