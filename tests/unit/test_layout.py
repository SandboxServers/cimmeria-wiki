"""Tests for tools/ci/check_layout.py (WB-01).

Each test copies the repository (without .git, .venv or __pycache__) into a temp folder,
so the copy is scanned by directory walk and the real tree is never changed.
"""

from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "check_layout", ROOT / "tools" / "ci" / "check_layout.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _load_checker()
IGNORE = shutil.ignore_patterns(".git", ".venv", "__pycache__")


class LayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.copy = Path(tmp.name) / "wiki"
        shutil.copytree(ROOT, self.copy, ignore=IGNORE)

    def test_real_root_has_no_problems(self) -> None:
        self.assertEqual(checker.problems(ROOT), [])

    def test_copy_without_claude_md_reports_one_problem(self) -> None:
        (self.copy / "CLAUDE.md").rename(self.copy / "CLAUDE.md.bak")
        found = checker.problems(self.copy)
        self.assertEqual(len(found), 1, found)
        self.assertIn("CLAUDE.md", found[0])

    def test_claude_md_inside_venv_is_ignored(self) -> None:
        nested = self.copy / ".venv" / "x"
        nested.mkdir(parents=True)
        (nested / "CLAUDE.md").write_text("not a rule file\n", encoding="utf-8")
        self.assertEqual(checker.problems(self.copy), [])

    def test_nested_claude_folder_is_reported(self) -> None:
        nested = self.copy / "docs" / ".claude"
        nested.mkdir(parents=True)
        (nested / "settings.json").write_text("{}\n", encoding="utf-8")
        found = checker.problems(self.copy)
        self.assertTrue(any(".claude" in item for item in found), found)

    def test_wiki_md_file_is_reported(self) -> None:
        (self.copy / "docs" / "style" / "house.wiki.md").write_text("x\n", encoding="utf-8")
        found = checker.problems(self.copy)
        self.assertEqual(found, ["forbidden name: docs/style/house.wiki.md"])


if __name__ == "__main__":
    unittest.main()
