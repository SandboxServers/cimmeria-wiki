"""Throwaway stack facts for the tests and the harness (WB-10, contract C7).

Reads stack/state written by stack.ps1 (stack.json, accounts.json, .env, overlays-active,
flags). Nothing here starts or stops Docker, except db_query, which runs one read-only
statement through docker compose exec. Loopback only; no secret is returned by stack_meta.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

FLAG_NAMES = ("deploy-mode", "read-only", "breaker")
DB_NAME = "wiki"
DB_ROOT_KEY = "CIMWIKI_DB_ROOT_PASSWORD"
READ_ONLY_SQL = re.compile(r"\s*(select|show)\b", re.IGNORECASE)
# Server-side file access. Whitespace or an inline comment may separate INTO from OUTFILE/DUMPFILE.
FILE_ACCESS_SQL = re.compile(
    r"\binto(?:\s|/\*.*?\*/)+(?:outfile|dumpfile)\b|\bload_file\b",
    re.IGNORECASE | re.DOTALL,
)
ENV_LINE = re.compile(r"^([A-Z0-9_]+)=(.*)$")


@dataclass
class Account:
    role: str
    username: str
    login: str
    password: str


@dataclass
class StackInfo:
    project: str
    wiki_url: str
    files_url: str
    accounts: dict[str, Account]


def _state(root: Path) -> Path:
    return Path(root) / "stack" / "state"


def _read_json(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"{path.name} is missing; run stack.ps1 up (and accounts)")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must hold a JSON object")
    return value


def _lock(root: Path) -> dict:
    return _read_json(Path(root) / "stack" / "versions.lock.json")


def _env(root: Path) -> dict[str, str]:
    path = _state(root) / ".env"
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            match = ENV_LINE.match(line)
            if match:
                values[match.group(1)] = match.group(2)
    return values


def _overlay_files(root: Path) -> list[Path]:
    """Active overlays, sorted by name so the order on disk does not matter."""
    active = _state(root) / "overlays-active"
    if not active.is_dir():
        return []
    return sorted((p for p in active.glob("*.php") if p.is_file()), key=lambda p: p.name)


def load_stack(root: Path) -> StackInfo:
    """Read stack/state/stack.json and accounts.json into a StackInfo."""
    cfg = _read_json(_state(root) / "stack.json")
    raw = _read_json(_state(root) / "accounts.json")
    accounts = {
        role: Account(role=role, username=str(item["username"]), login=str(item["login"]),
                      password=str(item["password"]))
        for role, item in raw.items()
    }
    return StackInfo(
        project=str(cfg["project"]),
        wiki_url=str(cfg["wiki_url"]),
        files_url=str(cfg["files_url"]),
        accounts=accounts,
    )


def _colo_files(root: Path) -> list[Path]:
    """Every regular file under deploy/colo, sorted by its path relative to that folder.

    Empty when the folder does not exist yet.
    """
    colo = Path(root) / "deploy" / "colo"
    if not colo.is_dir():
        return []
    files = (path for path in colo.rglob("*") if path.is_file())
    return sorted(files, key=lambda path: path.relative_to(colo).as_posix())


def config_hash(root: Path) -> str:
    """sha256 over LocalSettings.php, the active overlays (sorted by name), versions.lock.json,
    files/nginx.conf, compose.yaml and mediawiki/Dockerfile. When present, it also covers
    mediawiki/LocalSettings.prod.php and every file under deploy/colo (sorted by path). A file
    that does not exist yet is skipped. Each part is framed by its label and length, so two
    different layouts never hash the same bytes."""
    root = Path(root)
    stack = root / "stack"
    digest = hashlib.sha256()

    def add(label: str, data: bytes) -> None:
        digest.update(label.encode("utf-8") + b"\0" + str(len(data)).encode("ascii") + b"\0" + data)

    add("LocalSettings.php", (stack / "mediawiki" / "LocalSettings.php").read_bytes())
    for path in _overlay_files(root):
        add(f"overlay/{path.name}", path.read_bytes())
    add("versions.lock.json", (stack / "versions.lock.json").read_bytes())
    add("files/nginx.conf", (stack / "files" / "nginx.conf").read_bytes())
    add("compose.yaml", (stack / "compose.yaml").read_bytes())
    add("mediawiki/Dockerfile", (stack / "mediawiki" / "Dockerfile").read_bytes())
    prod = stack / "mediawiki" / "LocalSettings.prod.php"
    if prod.is_file():
        add("mediawiki/LocalSettings.prod.php", prod.read_bytes())
    colo = Path(root) / "deploy" / "colo"
    for path in _colo_files(root):
        add(f"deploy/colo/{path.relative_to(colo).as_posix()}", path.read_bytes())
    return "sha256:" + digest.hexdigest()


def stack_meta(root: Path) -> dict:
    """The "stack" object of contract C5, built from the lock file and the state folder."""
    lock = _lock(root)
    cfg = _read_json(_state(root) / "stack.json")
    web = str(cfg.get("web_image") or _env(root).get("WEB_IMAGE", ""))
    return {
        "mediawiki": str(lock["mediawiki_version"]),
        "images": {
            "web": web,
            "mediawiki": str(lock["mediawiki_image"]),
            "nginx": str(lock["nginx_image"]),
        },
        "extensions": {name: str(item["commit"]) for name, item in lock["extensions"].items()},
        "database": str(lock["mariadb_image"]),
        "config_hash": config_hash(root),
        "overlays": [path.stem for path in _overlay_files(root)],
    }


def db_query(root: Path, sql: str) -> list[list[str]]:
    """Run one SELECT or SHOW in the wiki database and return rows of tab-split columns.

    Refused with ValueError before Docker is called: anything that does not start with SELECT
    or SHOW; any semicolon (so a valid query with a literal semicolon, even inside a string, is
    refused too); any backslash (mariadb client commands such as \\! and \\. and escapes such as
    \\G); any CR or LF; and INTO OUTFILE, INTO DUMPFILE or LOAD_FILE in any case and spacing.
    The mariadb client runs with --skip-named-commands as a second guard.

    The root password is read inside the container, not passed from the host. This is an
    intentional deviation from the C7 wording: the container already holds
    MARIADB_ROOT_PASSWORD, sh -c expands it there, and it never appears in docker argv.
    The SQL reaches sh as a positional argument, not as shell text.
    """
    if not READ_ONLY_SQL.match(sql or ""):
        raise ValueError("db_query accepts only SELECT or SHOW statements")
    if ";" in sql:
        raise ValueError("db_query refuses statements that contain a semicolon")
    if "\\" in sql:
        raise ValueError("db_query refuses backslashes (mariadb client commands and escapes)")
    if "\r" in sql or "\n" in sql:
        raise ValueError("db_query refuses statements with a line break")
    if FILE_ACCESS_SQL.search(sql):
        raise ValueError("db_query refuses INTO OUTFILE, INTO DUMPFILE and LOAD_FILE")
    if not _env(root).get(DB_ROOT_KEY, ""):
        raise RuntimeError(f"{DB_ROOT_KEY} is missing from state/.env; run stack.ps1 up")
    project = str(_read_json(_state(root) / "stack.json")["project"])
    compose = str(Path(root) / "stack" / "compose.yaml")
    script = f'mariadb --skip-named-commands -N -B -u root -p"$MARIADB_ROOT_PASSWORD" {DB_NAME} -e "$1"'
    cmd = [
        "docker", "compose", "-p", project, "-f", compose,
        "exec", "-T", "db", "sh", "-c", script, "db_query", sql,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"db_query failed (exit {result.returncode})")
    return [line.split("\t") for line in result.stdout.splitlines() if line != ""]


def set_flag(root: Path, name: str, value: str | None) -> None:
    """Write state/flags/<name> with value, or remove the flag when value is None."""
    if name not in FLAG_NAMES:
        raise ValueError(f"flag must be one of {FLAG_NAMES}")
    path = _state(root) / "flags" / name
    if value is None:
        path.unlink(missing_ok=True)
        return
    if "\n" in value or "\r" in value:
        raise ValueError("flag value must be one line")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value.encode("utf-8"))
