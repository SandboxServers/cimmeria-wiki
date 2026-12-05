"""Unit tests for the skills folders and the agent-pages lock file (WB-04).

Each folder under .claude/skills/ holds one SKILL.md whose front-matter name equals the folder
name. .claude/agent-pages.lock is JSON with an empty "pages" object at the start.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.unit.test_agents_part1 import parse_front_matter

ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / ".claude" / "skills"
LOCK = ROOT / ".claude" / "agent-pages.lock"


def skill_folders() -> list[Path]:
    """Skill folders: directories under .claude/skills that are not hidden or private."""
    return sorted(
        p for p in SKILLS_DIR.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))
    )


class SkillTests(unittest.TestCase):
    def test_there_is_at_least_one_skill_folder(self) -> None:
        self.assertTrue(skill_folders())

    def test_each_folder_has_a_skill_md_whose_name_equals_the_folder(self) -> None:
        for folder in skill_folders():
            with self.subTest(skill=folder.name):
                skill = folder / "SKILL.md"
                self.assertTrue(skill.is_file(), f"missing {folder.name}/SKILL.md")
                self.assertEqual(parse_front_matter(skill).get("name"), folder.name)


class AgentPagesLockTests(unittest.TestCase):
    def test_lock_file_parses_and_has_empty_pages(self) -> None:
        self.assertTrue(LOCK.is_file(), "missing .claude/agent-pages.lock")
        data = json.loads(LOCK.read_text(encoding="utf-8"))
        self.assertIn("pages", data)
        self.assertEqual(data["pages"], {})


if __name__ == "__main__":
    unittest.main()
