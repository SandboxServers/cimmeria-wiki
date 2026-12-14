"""Label lint over every page under pages/ (LR-56, Issue #86).

Runs wikilib.label_lint.lint_page on each pages/**/*.wiki with its sidecar. Prints one line per
refusal, "labels: <page>: labels:<code> (<fix note>)", or "labels: <page>: refused <reason>" when the
page or its sidecar cannot be read, then one status line. Exit 1 on any refusal, 0 otherwise. Page
text is never printed. Offline. CI runs every tools/ci/check_*.py, and tools/dev/test.ps1 -Lint does too.
Options: --pages DIR (default <checkout>/pages).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wikilib.label_lint import FIX_NOTES, lint_page  # noqa: E402
from wikilib.page_files import PageRefused, read_page, read_sidecar  # noqa: E402


def lint_tree(pages: Path) -> tuple[list[str], int]:
    """(problem lines, number of pages read) for every .wiki page under pages."""
    problems: list[str] = []
    count = 0
    for wiki in sorted(pages.rglob("*.wiki")):
        count += 1
        shown = wiki.relative_to(pages).as_posix()
        try:
            found = read_page(wiki, pages)
            side = read_sidecar(found.path)
        except PageRefused as err:
            problems.append(f"labels: {shown}: refused {err.reason}")
            continue
        for code in lint_page(side.title, found.text, side.sources):
            problems.append(f"labels: {shown}: labels:{code} ({FIX_NOTES[code]})")
    return problems, count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Label lint over pages/ (LR-56).")
    parser.add_argument("--pages", type=Path, default=ROOT / "pages")
    args = parser.parse_args(argv)
    problems, count = lint_tree(args.pages.resolve())
    for line in problems:
        print(line)
    status = "fail" if problems else "pass"
    print(f"check_labels status={status} pages={count} refusals={len(problems)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
