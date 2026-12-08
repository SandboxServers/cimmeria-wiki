"""Static check of the web image build context: every COPY source in stack/mediawiki/Dockerfile.

The context is read from the build, not assumed. image.yml passes `context:` and `file:` to the
web build step (docker/build-push-action), and stack/compose.yaml passes services.web.build.context
and dockerfile. Both must resolve to the same context and Dockerfile. Each COPY source must exist
under that context, be tracked in git, and not be excluded by the context's .dockerignore.

Sources under vendor/ are not committed (stack/vendor/ is gitignored). `stack.ps1 fetch` creates
them from versions.lock.json, so they are checked against that lock, and the fetch step must run
before the build step. Nothing here runs docker or git commands that change the repository.
"""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path
from typing import Callable

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "stack" / "mediawiki" / "Dockerfile"
IMAGE_WORKFLOW = ROOT / ".github" / "workflows" / "image.yml"
COMPOSE = ROOT / "stack" / "compose.yaml"
LOCK = ROOT / "stack" / "versions.lock.json"
DOCKERIGNORE = ROOT / "stack" / ".dockerignore"
FETCH_COMMAND = "stack/stack.ps1 fetch"


def workflow_web_build() -> dict:
    """The web build step of image.yml: its context, Dockerfile, and step indexes."""
    steps = yaml.safe_load(IMAGE_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]
    fetch = [i for i, s in enumerate(steps) if FETCH_COMMAND in str(s.get("run", ""))]
    builds = [
        (i, s["with"])
        for i, s in enumerate(steps)
        if str(s.get("uses", "")).startswith("docker/build-push-action") and "with" in s
        and str(s["with"].get("file", "")) == "stack/mediawiki/Dockerfile"
    ]
    if len(fetch) != 1 or len(builds) != 1:
        raise AssertionError("image.yml must have one fetch step and one web build step for stack/mediawiki/Dockerfile")
    index, with_ = builds[0]
    return {
        "context": (ROOT / str(with_["context"])).resolve(),
        "dockerfile": (ROOT / str(with_["file"])).resolve(),
        "fetch_index": fetch[0],
        "build_index": index,
    }


def compose_web_build() -> dict:
    """The web service build of stack/compose.yaml, resolved from the compose file's directory."""
    build = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["web"]["build"]
    context = (COMPOSE.parent / str(build["context"])).resolve()
    return {"context": context, "dockerfile": (context / str(build["dockerfile"])).resolve()}


def copy_lines(text: str) -> list[tuple[int, list[str]]]:
    """(line number, COPY sources) for each COPY instruction. Handles continuations and JSON form.

    COPY --from is refused: it reads another stage, not the build context, so this check cannot cover it.
    """
    logical: list[tuple[int, str]] = []
    buffer, start = "", 0
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not buffer and (not line or line.startswith("#")):
            continue
        if not buffer:
            start = number
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        logical.append((start, buffer + line))
        buffer = ""
    if buffer:
        logical.append((start, buffer))

    found: list[tuple[int, list[str]]] = []
    for number, line in logical:
        match = re.match(r"COPY\s+(.*)$", line, re.IGNORECASE)
        if not match:
            continue
        body = match.group(1).strip()
        tokens = json.loads(body) if body.startswith("[") else body.split()
        while tokens and str(tokens[0]).startswith("--"):
            flag = str(tokens.pop(0))
            if flag.lower().startswith("--from"):
                raise ValueError(f"line {number}: COPY --from reads another stage, not the build context")
        if len(tokens) < 2:
            raise ValueError(f"line {number}: COPY needs at least one source and a destination")
        found.append((number, [str(t) for t in tokens[:-1]]))
    return found


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    if pattern.startswith("!"):
        raise ValueError("negated .dockerignore patterns are not supported by this check")
    pat = pattern.strip().lstrip("/")
    out: list[str] = []
    i = 0
    while i < len(pat):
        if pat.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        char = pat[i]
        out.append("[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char))
        i += 1
    return re.compile("".join(out) + r"\Z")


def is_ignored(rel: str, patterns: list[str]) -> bool:
    """Docker excludes a path when it or any parent directory matches a .dockerignore pattern."""
    parts = rel.split("/")
    for pattern in patterns:
        regex = _pattern_regex(pattern)
        if any(regex.match("/".join(parts[:i])) for i in range(1, len(parts) + 1)):
            return True
    return False


def ignore_patterns(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def copy_problems(
    text: str,
    context: Path,
    ignore: list[str],
    fetched: set[str],
    tracked: Callable[[Path], bool],
) -> list[str]:
    """Problems with the COPY sources in text, resolved against context. Empty list means pass."""
    lines = copy_lines(text)
    if not lines:
        return ["no COPY lines found"]
    problems: list[str] = []
    for number, sources in lines:
        for src in sources:
            problems.extend(_source_problems(number, src, context, ignore, fetched, tracked))
    return problems


def _source_problems(
    number: int,
    src: str,
    context: Path,
    ignore: list[str],
    fetched: set[str],
    tracked: Callable[[Path], bool],
) -> list[str]:
    where = f"line {number}: COPY {src}"
    parts = src.replace("\\", "/").strip("/").split("/")
    if ".." in parts or not src.strip():
        return [f"{where}: source must stay inside the build context"]
    if parts[0] == "vendor":
        name = parts[1] if len(parts) > 1 else ""
        if name not in fetched:
            return [f"{where}: vendor/{name} is not in versions.lock.json, so stack.ps1 fetch will not create it"]
        return []
    rel = "/".join(parts)
    matches = sorted(context.glob(rel)) if set(rel) & set("*?[") else [context / rel]
    existing = [m for m in matches if m.exists()]
    if not existing:
        return [f"{where}: not found in the build context"]
    problems: list[str] = []
    for match in existing:
        files = [match] if match.is_file() else sorted(p for p in match.rglob("*") if p.is_file())
        if not files:
            problems.append(f"{where}: directory has no files")
        for path in files:
            name = path.relative_to(context).as_posix()
            if not tracked(path):
                problems.append(f"{where}: {name} is not tracked in git")
            if is_ignored(name, ignore):
                problems.append(f"{where}: {name} is excluded by .dockerignore")
    return problems


def _tracked_paths() -> set[str]:
    out = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True
    ).stdout
    return set(out.splitlines())


class DockerfileContextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.build = workflow_web_build()
        cls.tracked_set = _tracked_paths()
        cls.lock_names = set(json.loads(LOCK.read_text(encoding="utf-8"))["extensions"])

    def _tracked(self, path: Path) -> bool:
        return path.relative_to(ROOT).as_posix() in self.tracked_set

    def test_workflow_and_compose_agree_on_context_and_dockerfile(self) -> None:
        compose = compose_web_build()
        self.assertEqual(self.build["dockerfile"], DOCKERFILE.resolve())
        self.assertEqual(compose["context"], self.build["context"])
        self.assertEqual(compose["dockerfile"], DOCKERFILE.resolve())

    def test_fetch_runs_before_the_web_build(self) -> None:
        self.assertLess(self.build["fetch_index"], self.build["build_index"])

    def test_every_copy_source_exists_is_tracked_and_not_ignored(self) -> None:
        problems = copy_problems(
            DOCKERFILE.read_text(encoding="utf-8"),
            self.build["context"],
            ignore_patterns(DOCKERIGNORE),
            self.lock_names,
            self._tracked,
        )
        self.assertEqual(problems, [])

    def test_copy_lines_parse_continuations_and_json_form(self) -> None:
        text = 'FROM x\nRUN test -d a \\\n && test -d b\nCOPY a/ /dst/\nCOPY ["c d", "/e"]\n'
        self.assertEqual(copy_lines(text), [(4, ["a/"]), (5, ["c d"])])

    def test_copy_from_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            copy_lines("COPY --from=build /x /y\n")

    def test_missing_source_is_reported(self) -> None:
        problems = copy_problems(
            "COPY LocalSettings.missing.php /var/www/html/x\n", self.build["context"], [], set(), lambda p: True
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("not found", problems[0])

    def test_source_relative_to_repo_root_is_reported(self) -> None:
        # The bug this guards: a path written relative to the repo root, not the build context.
        problems = copy_problems(
            "COPY stack/mediawiki/LocalSettings.prod.php /var/www/html/x\n",
            self.build["context"], [], set(), lambda p: True,
        )
        self.assertTrue(problems and "not found" in problems[0])

    def test_dockerignored_source_is_reported(self) -> None:
        problems = copy_problems(
            "COPY mediawiki/LocalSettings.prod.php /var/www/html/x\n",
            self.build["context"], ["mediawiki"], set(), lambda p: True,
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("excluded by .dockerignore", problems[0])

    def test_vendor_source_must_be_in_the_lock(self) -> None:
        text = "COPY vendor/Unknown /var/www/html/extensions/Unknown\n"
        problems = copy_problems(text, self.build["context"], [], {"Moderation"}, lambda p: True)
        self.assertEqual(len(problems), 1)
        self.assertIn("versions.lock.json", problems[0])
        self.assertEqual(
            copy_problems("COPY vendor/Moderation /x\n", self.build["context"], [], {"Moderation"}, lambda p: True),
            [],
        )

    def test_dockerignore_matches_parent_directories(self) -> None:
        self.assertTrue(is_ignored("state/flags/x", ["state"]))
        self.assertTrue(is_ignored("vendor/Bucket/.git/HEAD", ["vendor/*/.git"]))
        self.assertFalse(is_ignored("vendor/Bucket/x", ["vendor/*/.git"]))
        self.assertFalse(is_ignored("extensions/CimWikiGuard/extension.json", ["state", "vendor/*/.git"]))


if __name__ == "__main__":
    unittest.main()
