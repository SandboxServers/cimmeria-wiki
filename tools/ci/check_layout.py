"""Layout check for the wiki repository (WB-01, contract C1).

problems(root) returns one string per missing or forbidden item. The command form prints
each problem, then one status line, and exits 1 when there is any problem.

Forbidden: any *.wiki.md file, a .claude folder anywhere below the root (the root
.claude/ is the harness and is required), and a committed stack/release/bundle.json (LR-57). Scans use git ls-files when root is a git
checkout; otherwise a directory walk that skips .git, .venv, stack/vendor and stack/state.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REQUIRED = [
    ".gitattributes",
    ".gitignore",
    "README.md",
    "CLAUDE.md",
    "AGENTS.md",
    "requirements-dev.txt",
    ".claude/settings.json",
    "tools/dev/bootstrap.ps1",
    "tools/dev/test.ps1",
    "tools/ci/check_layout.py",
    "tests/__init__.py",
    "tests/unit/__init__.py",
    "tests/unit/test_layout.py",
    "tests/contract/__init__.py",
    "tests/visual/README.md",
    "evidence/p0/.gitkeep",
    "evidence/p1/.gitkeep",
    "evidence/gates/README.md",
    "wikilib/__init__.py",
    "docs/style/README.md",
    "docs/runbooks/README.md",
    "docs/campaigns/README.md",
]

BUNDLE_OUTPUT = "stack/release/bundle.json"  # written by wikilib.bundle build (LR-57); never committed

WALK_SKIP_NAMES = {".git", ".venv"}
WALK_SKIP_PATHS = {"stack/vendor", "stack/state"}


def _walk(root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        kept = []
        for name in dirnames:
            if name in WALK_SKIP_NAMES:
                continue
            if (rel_dir / name).as_posix() in WALK_SKIP_PATHS:
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            found.append((rel_dir / name).as_posix())
    return sorted(found)


def _scan(root: Path) -> list[str]:
    if (root / ".git").exists():
        try:
            result = subprocess.run(
                ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"],
                capture_output=True,
                check=False,
            )
        except OSError:
            result = None
        if result is not None and result.returncode == 0:
            return sorted(p for p in result.stdout.decode("utf-8").split("\0") if p)
    return _walk(root)


def problems(root: Path) -> list[str]:
    root = Path(root)
    result: list[str] = []
    for rel in REQUIRED:
        if not (root / rel).is_file():
            result.append(f"missing: {rel}")
    for path in _scan(root):
        parts = path.split("/")
        if path.endswith(".wiki.md"):
            result.append(f"forbidden name: {path}")
        if ".claude" in parts[1:]:
            result.append(f"forbidden .claude folder below the root: {path}")
        if path == BUNDLE_OUTPUT:
            result.append(f"forbidden build output: {path} (wikilib.bundle build writes it; never commit it)")
    return result


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    found = problems(root)
    for item in found:
        print(f"layout: {item}")
    status = "fail" if found else "pass"
    print(f"check_layout status={status} problems={len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
