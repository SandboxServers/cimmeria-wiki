"""Launch-gate check (LR-45).

problems(root, manifest_digest, config_hash) returns one string per failing item.

Launch mode (both expected values given): all 14 evidence/gates/01.json .. 14.json must exist,
each a JSON object with {"gate": N, "prototype": false, "passed": true, "manifest_digest": ...,
"config_hash": ...}; the last two must equal the deployed values given as inputs. A missing
file, a failed gate, a stale digest or a stale config hash is a problem. No other file may sit
in evidence/gates except .gitkeep and README.md.

Structure mode (no expected values): the same per-file checks without the digest comparison,
and missing files are allowed, so the repository-wide lint passes on an empty directory.

The expected values come from --manifest-digest / --config-hash or the environment variables
GATE_MANIFEST_DIGEST / GATE_CONFIG_HASH; they are never stored in this file. Giving only one of
them is a problem. Last line: check_gates status=... problems=N.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

GATES = range(1, 15)
ALLOWED_NAMES = {".gitkeep", "README.md"}


def _gate_problems(path: Path, number: int, digest: str | None, config: str | None) -> list[str]:
    rel = f"evidence/gates/{path.name}"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [f"unparseable: {rel}"]
    if not isinstance(doc, dict):
        return [f"not a JSON object: {rel}"]
    found: list[str] = []
    if doc.get("gate") != number or isinstance(doc.get("gate"), bool):
        found.append(f"gate number does not match file name: {rel}")
    if doc.get("prototype") is not False:
        found.append(f"prototype is not false: {rel}")
    if doc.get("passed") is not True:
        found.append(f"gate did not pass: {rel}")
    for key, expected in (("manifest_digest", digest), ("config_hash", config)):
        value = doc.get(key)
        if not isinstance(value, str) or not value.strip():
            found.append(f"missing {key}: {rel}")
        elif expected is not None and value != expected:
            found.append(f"stale {key}: {rel}")
    return found


def problems(root: Path, manifest_digest: str | None = None, config_hash: str | None = None) -> list[str]:
    base = Path(root) / "evidence" / "gates"
    found: list[str] = []
    given = [v for v in (manifest_digest, config_hash) if v]
    launch = bool(given)
    if launch and len(given) != 2:
        found.append("both the deployed manifest digest and config hash are required")
    digest = manifest_digest or None
    config = config_hash or None
    names = {p.name for p in base.iterdir() if p.is_file()} if base.is_dir() else set()
    for number in GATES:
        name = f"{number:02d}.json"
        if name in names:
            found.extend(_gate_problems(base / name, number, digest, config))
        elif launch:
            found.append(f"missing gate file: evidence/gates/{name}")
    expected_names = {f"{n:02d}.json" for n in GATES}
    for name in sorted(names - expected_names - ALLOWED_NAMES):
        found.append(f"unexpected file: evidence/gates/{name}")
    return found


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest-digest", default=os.environ.get("GATE_MANIFEST_DIGEST", ""))
    parser.add_argument("--config-hash", default=os.environ.get("GATE_CONFIG_HASH", ""))
    parser.add_argument("--root", default=str(root))
    args = parser.parse_args(argv)
    found = problems(Path(args.root), args.manifest_digest.strip(), args.config_hash.strip())
    for item in found:
        print(f"check_gates: {item}")
    status = "fail" if found else "pass"
    print(f"check_gates status={status} problems={len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())