"""Unit tests for the three session hooks and the hook commands in .claude/settings.json (WB-05).

Each hook runs as a subprocess under pwsh with a JSON payload on stdin, as Claude Code runs it.
Refusal is exit code 2; the stderr text names the guard. Hook commands are run under sh with
the hook file missing; each must exit 0 (fail-open). Temp folders stand in for the project root.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".claude" / "hooks"
SETTINGS = ROOT / ".claude" / "settings.json"
PAYLOAD_TIMEOUT = 60
RESUME_LINES = 40


def run_hook(hook: str, payload: dict, project_dir: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project_dir))
    return subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(HOOKS / hook)],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env=env,
        timeout=PAYLOAD_TIMEOUT,
    )


def shell_payload(command: str) -> dict:
    return {"tool_name": "PowerShell", "tool_input": {"command": command}}


def write_payload(file_path: str, agent_type: str | None = None) -> dict:
    payload: dict = {"tool_name": "Write", "tool_input": {"file_path": file_path}}
    if agent_type is not None:
        payload["agent_type"] = agent_type
    return payload


def find_sh() -> str | None:
    """sh on PATH, or the sh.exe that ships with Git for Windows next to git."""
    found = shutil.which("sh")
    if found:
        return found
    git = shutil.which("git")
    if git:
        candidate = Path(git).resolve().parents[1] / "bin" / "sh.exe"
        if candidate.is_file():
            return str(candidate)
    return None


class ShellGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)

    def test_get_content_is_refused(self) -> None:
        result = run_hook("shell_guard.ps1", shell_payload("Get-Content x.txt"), self.project)
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_git_status_is_allowed(self) -> None:
        result = run_hook("shell_guard.ps1", shell_payload("git status"), self.project)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_python_unittest_is_refused(self) -> None:
        result = run_hook("shell_guard.ps1", shell_payload("python -m unittest"), self.project)
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_git_stash_is_refused(self) -> None:
        result = run_hook("shell_guard.ps1", shell_payload("git stash"), self.project)
        self.assertEqual(result.returncode, 2, result.stderr)


class OrchestratorGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)

    def test_orchestrator_write_to_tools_is_refused(self) -> None:
        result = run_hook(
            "orchestrator_guard.ps1", write_payload("tools/x.py", "orchestrator"), self.project
        )
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_orchestrator_write_to_campaign_doc_is_refused(self) -> None:
        # Campaigns and packets live on GitHub Issues; the orchestrator writes only .claude/state/**.
        result = run_hook(
            "orchestrator_guard.ps1",
            write_payload("docs/campaigns/a/README.md", "orchestrator"),
            self.project,
        )
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_orchestrator_write_to_state_card_is_allowed(self) -> None:
        result = run_hook(
            "orchestrator_guard.ps1",
            write_payload(".claude/state/RESUME.md", "orchestrator"),
            self.project,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_non_orchestrator_write_is_allowed(self) -> None:
        result = run_hook(
            "orchestrator_guard.ps1", write_payload("tools/x.py", "page-drafter"), self.project
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class ResumeCardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.state = self.project / ".claude" / "state"
        self.state.mkdir(parents=True)

    def test_prints_forty_lines_from_a_fifty_line_card(self) -> None:
        card = "\n".join(f"line {n}" for n in range(1, 51)) + "\n"
        (self.state / "RESUME.md").write_bytes(card.encode("utf-8"))
        result = run_hook("resume_card.ps1", {}, self.project)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout.decode("utf-8"))
        lines = out["hookSpecificOutput"]["additionalContext"].splitlines()
        self.assertTrue(lines[0].startswith("Context was compacted"), lines[0])
        body = lines[1:]
        self.assertEqual(len(body), RESUME_LINES)
        self.assertEqual(body[0], "line 1")
        self.assertEqual(body[-1], f"line {RESUME_LINES}")

    def test_prints_nothing_without_a_card(self) -> None:
        result = run_hook("resume_card.ps1", {}, self.project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), b"")


class HookCommandTests(unittest.TestCase):
    def test_each_settings_hook_command_exits_0_under_sh_with_hook_file_missing(self) -> None:
        sh = find_sh()
        self.assertIsNotNone(sh, "sh not found on PATH or beside git; hook commands cannot run")
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        commands = [
            hook["command"]
            for event in settings["hooks"].values()
            for group in event
            for hook in group["hooks"]
        ]
        self.assertTrue(commands)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # The project folder exists but has no .claude/hooks, so every hook file is missing.
        project = Path(tmp.name).as_posix()
        env = dict(os.environ, CLAUDE_PROJECT_DIR=project)
        for command in commands:
            with self.subTest(command=command):
                match = re.search(r"hooks/([\w.-]+\.ps1)", command)
                self.assertIsNotNone(match, "command names no hook file")
                result = subprocess.run(
                    [sh, "-c", command],
                    input=b"{}",
                    capture_output=True,
                    env=env,
                    timeout=PAYLOAD_TIMEOUT,
                )
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
