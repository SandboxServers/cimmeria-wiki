"""Unit tests for the agent files, part 1 (WB-02).

Each file in .claude/agents/ opens with front matter between two '---' lines. It is read with
the standard library only (no YAML library). ROSTER is harness-design.md section 3: the 18
agents. The nine files named in this part are checked for shape, roster model and tools.
test_agents_part2.py imports the helpers below and checks the other nine.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = ROOT / ".claude" / "agents"
MODELS = {"haiku", "sonnet", "opus"}

# Roster model per agent (harness-design.md section 3). patrol-assistant's row reads
# "Haiku triage, Sonnet escalation"; the triage model is the one recorded here.
ROSTER = {
    "orchestrator": "sonnet",
    "architect": "opus",
    "page-drafter": "haiku",
    "page-enricher": "sonnet",
    "fact-checker": "sonnet",
    "style-reviewer": "sonnet",
    "page-designer": "sonnet",
    "design-reviewer": "sonnet",
    "data-steward": "haiku",
    "ops": "haiku",
    "infra-dev": "sonnet",
    "upgrade-steward": "sonnet",
    "security-reviewer": "opus",
    "backup-warden": "haiku",
    "patrol-assistant": "haiku",
    "incident-watcher": "sonnet",
    "docs-writer": "sonnet",
    "memory-curator": "sonnet",
}
# Roster rows that say "no shell".
NO_SHELL = {"orchestrator"}
# Roster rows that are read-only; their tools must not include Write or Edit.
READ_ONLY = {"fact-checker", "style-reviewer", "design-reviewer", "security-reviewer"}
SHELL_TOOLS = {"bash", "powershell"}
WRITE_TOOLS = {"write", "edit"}

PART1 = [
    "architect",
    "orchestrator",
    "page-drafter",
    "page-enricher",
    "fact-checker",
    "style-reviewer",
    "page-designer",
    "design-reviewer",
    "data-steward",
]


def parse_front_matter(path: Path) -> dict[str, str]:
    """Return the top-level 'key: value' pairs between the two '---' lines of a file.

    Raises ValueError when the file does not open with '---' or the block is not closed.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"{path.name}: front matter does not open with '---'")
    closing = [i for i in range(1, len(lines)) if lines[i].strip() == "---"]
    if not closing:
        raise ValueError(f"{path.name}: front matter is not closed by '---'")
    fields: dict[str, str] = {}
    for line in lines[1 : closing[0]]:
        key, sep, value = line.partition(":")
        if sep and key and not key[0].isspace():
            fields[key.strip()] = value.strip()
    return fields


def load_agent(name: str) -> dict[str, str]:
    """Front matter of .claude/agents/<name>.md; fails when the file is missing."""
    path = AGENTS_DIR / f"{name}.md"
    if not path.is_file():
        raise AssertionError(f"agent file missing: {path.name}")
    return parse_front_matter(path)


def tool_names(fields: dict[str, str]) -> set[str]:
    """Tool names from the 'tools' field, lower-cased and split on commas."""
    return {tool.strip().lower() for tool in fields.get("tools", "").split(",") if tool.strip()}


class AgentPart1Tests(unittest.TestCase):
    def test_files_exist_and_front_matter_has_the_four_fields(self) -> None:
        for name in PART1:
            with self.subTest(agent=name):
                fields = load_agent(name)
                for key in ("name", "description", "model", "tools"):
                    self.assertIn(key, fields)

    def test_name_equals_file_stem(self) -> None:
        for name in PART1:
            with self.subTest(agent=name):
                self.assertEqual(load_agent(name)["name"], name)

    def test_description_is_non_empty(self) -> None:
        for name in PART1:
            with self.subTest(agent=name):
                self.assertTrue(load_agent(name)["description"], name)

    def test_model_is_haiku_sonnet_or_opus(self) -> None:
        for name in PART1:
            with self.subTest(agent=name):
                self.assertIn(load_agent(name)["model"], MODELS)

    def test_model_matches_roster_for_all_18_agents(self) -> None:
        self.assertEqual(len(ROSTER), 18)
        for name, model in ROSTER.items():
            with self.subTest(agent=name):
                self.assertEqual(load_agent(name)["model"], model)

    def test_no_shell_roster_rows_have_no_bash_or_powershell(self) -> None:
        for name in sorted(NO_SHELL):
            with self.subTest(agent=name):
                self.assertFalse(tool_names(load_agent(name)) & SHELL_TOOLS, name)

    def test_read_only_roster_rows_have_no_write_or_edit(self) -> None:
        for name in sorted(READ_ONLY):
            with self.subTest(agent=name):
                self.assertFalse(tool_names(load_agent(name)) & WRITE_TOOLS, name)


if __name__ == "__main__":
    unittest.main()
