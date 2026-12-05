"""Evidence check (WB-07, contract C5).

problems(root) returns one string per failing item:
- every evidence/p0/*.json and evidence/p1/*.json parses, has schema cimwiki-evidence/1,
  prototype true, tier equal to its folder, check equal to its file stem, and passes the
  IP and secret-key scan from wikilib.evidence;
- every evidence/gates/*.json has prototype false and a non-empty manifest_digest;
- no other file is allowed under evidence/, except .gitkeep and README.md.

The command form prints each problem, then one status line, and exits 1 on any problem.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wikilib.evidence import SCHEMA, TIERS, scan_document  # noqa: E402

ALLOWED_NAMES = {".gitkeep", "README.md"}


def _read_object(path: Path, rel: str) -> tuple[dict | None, list[str]]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, [f"unparseable: {rel}"]
    if not isinstance(doc, dict):
        return None, [f"not a JSON object: {rel}"]
    return doc, []


def _prototype_problems(path: Path, rel: str, folder: str) -> list[str]:
    doc, found = _read_object(path, rel)
    if doc is None:
        return found
    if doc.get("schema") != SCHEMA:
        found.append(f"bad schema: {rel}")
    if doc.get("prototype") is not True:
        found.append(f"prototype is not true: {rel}")
    if doc.get("tier") != folder:
        found.append(f"tier does not match folder: {rel}")
    if doc.get("check") != path.stem:
        found.append(f"check does not match file name: {rel}")
    found.extend(f"{rel}: {item}" for item in scan_document(doc))
    return found


def _gate_problems(path: Path, rel: str) -> list[str]:
    doc, found = _read_object(path, rel)
    if doc is None:
        return found
    if doc.get("prototype") is not False:
        found.append(f"gate file prototype is not false: {rel}")
    digest = doc.get("manifest_digest")
    if not isinstance(digest, str) or not digest.strip():
        found.append(f"gate file has no manifest_digest: {rel}")
    return found


def problems(root: Path) -> list[str]:
    root = Path(root)
    base = root / "evidence"
    found: list[str] = []
    if not base.is_dir():
        return found
    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.name in ALLOWED_NAMES:
            continue
        rel = path.relative_to(root).as_posix()
        parent = path.parent.relative_to(base).as_posix()
        if path.suffix == ".json" and parent in TIERS:
            found.extend(_prototype_problems(path, rel, parent))
        elif path.suffix == ".json" and parent == "gates":
            found.extend(_gate_problems(path, rel))
        else:
            found.append(f"unexpected file: {rel}")
    return found


def main() -> int:
    found = problems(ROOT)
    for item in found:
        print(f"check_evidence: {item}")
    status = "fail" if found else "pass"
    print(f"check_evidence status={status} problems={len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
