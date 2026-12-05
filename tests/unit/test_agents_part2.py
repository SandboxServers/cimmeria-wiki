"""Unit tests for the agent files, part 2 (WB-03).

Same shape and source as test_agents_part1.py, for the nine agents listed here, plus the
roster README at .claude/agents/README.md. The helpers come from part 1.
"""

from __future__ import annotations

import re
import unittest

from tests.unit.test_agents_part1 import (
    AGENTS_DIR,
    MODELS,
    NO_SHELL,
    READ_ONLY,
    ROSTER,
    SHELL_TOOLS,
    WRITE_TOOLS,
    load_agent,
    tool_names,
)

PART2 = [
    "ops",
    "infra-dev",
    "upgrade-steward",
    "security-reviewer",
    "backup-warden",
    "patrol-assistant",
    "incident-watcher",
    "docs-writer",
    "memory-curator",
]
# Scripts that are not agents: a script, no model. None may be an agent file name.
SCRIPTS = ["publisher", "sync-bot", "import-bot", "visual-qa"]
# patrol-assistant may only read the queue and write its digest; it never patrols.
PATROL_TOOLS = {"read", "grep", "glob", "write"}
README = AGENTS_DIR / "README.md"
# A table row whose first cell is a backticked name: | `name` | second cell | ...
ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*([^|]*?)\s*\|", re.MULTILINE)


def readme_rows() -> dict[str, str]:
    """Map each backticked first-cell name in README.md to its second cell."""
    return dict(ROW.findall(README.read_text(encoding="utf-8")))


class AgentPart2Tests(unittest.TestCase):
    def test_files_exist_and_front_matter_has_the_four_fields(self) -> None:
        for name in PART2:
            with self.subTest(agent=name):
                fields = load_agent(name)
                for key in ("name", "description", "model", "tools"):
                    self.assertIn(key, fields)

    def test_name_equals_file_stem(self) -> None:
        for name in PART2:
            with self.subTest(agent=name):
                self.assertEqual(load_agent(name)["name"], name)

    def test_description_is_non_empty(self) -> None:
        for name in PART2:
            with self.subTest(agent=name):
                self.assertTrue(load_agent(name)["description"], name)

    def test_model_is_haiku_sonnet_or_opus(self) -> None:
        for name in PART2:
            with self.subTest(agent=name):
                self.assertIn(load_agent(name)["model"], MODELS)

    def test_model_matches_roster(self) -> None:
        for name in PART2:
            with self.subTest(agent=name):
                self.assertEqual(load_agent(name)["model"], ROSTER[name])

    def test_no_shell_roster_rows_have_no_bash_or_powershell(self) -> None:
        for name in sorted(NO_SHELL & set(PART2)):
            with self.subTest(agent=name):
                self.assertFalse(tool_names(load_agent(name)) & SHELL_TOOLS, name)

    def test_read_only_roster_rows_have_no_write_or_edit(self) -> None:
        for name in sorted(READ_ONLY & set(PART2)):
            with self.subTest(agent=name):
                self.assertFalse(tool_names(load_agent(name)) & WRITE_TOOLS, name)

    def test_patrol_assistant_only_reads_and_writes_its_digest(self) -> None:
        self.assertLessEqual(tool_names(load_agent("patrol-assistant")), PATROL_TOOLS)


class RosterReadmeTests(unittest.TestCase):
    def test_every_agent_file_appears_in_the_readme_table(self) -> None:
        rows = readme_rows()
        agent_files = sorted(p.stem for p in AGENTS_DIR.glob("*.md") if p.name != "README.md")
        self.assertTrue(agent_files)
        for name in agent_files:
            with self.subTest(agent=name):
                self.assertIn(name, rows)

    def test_all_18_roster_agents_have_the_roster_model_in_the_readme(self) -> None:
        rows = readme_rows()
        for name, model in ROSTER.items():
            with self.subTest(agent=name):
                self.assertEqual(rows.get(name), model)

    def test_the_four_scripts_are_listed_in_the_readme(self) -> None:
        rows = readme_rows()
        for script in SCRIPTS:
            with self.subTest(script=script):
                self.assertIn(script, rows)

    def test_no_agent_file_is_named_after_a_script(self) -> None:
        stems = {p.stem for p in AGENTS_DIR.glob("*.md")}
        self.assertFalse(stems & set(SCRIPTS), stems & set(SCRIPTS))


if __name__ == "__main__":
    unittest.main()
