"""Publisher runner for one committed page (LR-74, spec sections 2.3 to 2.5).

A CLI and a small library. It turns one page file with its sidecar into one call to
wikilib.publisher.publish(). It adds no publishing rule of its own: no guard, no hash rule and no
retry rule. Its own work is the path and title checks (page_files.py), the account check, the
credential from environment names and one result line.

Subcommands: hash <page>, check <page|pages-dir>, publish <page>. Options: --pages DIR (the pages
root, default <checkout>/pages). publish also takes --base-revid N|new and --expected-sha256 H,
which may only confirm the sidecar, never supply or override it.

Output: one JSON line per result on stdout with keys title, status, revid, sha256, reason (check
adds path). Status is published, already-published or refused (exit 0, 0, 2), or error (exit 1,
reason timeout or unexpected). Secrets are read from the environment only and never printed.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlsplit

from wikilib.label_lint import lint_page
from wikilib.mwapi import ApiError, MwApi
from wikilib.page_files import PageFile, PageRefused, check_one, check_tree, load_page, read_page, text_hash
from wikilib.publisher import PublishRefused, publish

SUMMARY = "LR-74 runner"
# Environment variable names (provisional, LR-94). Held as values under a non-secret key so that
# no secret-named setting is assigned a literal; the names themselves are not secrets.
ENV_NAMES = {"url": "CIMWIKI_PUBLISH_URL", "login": "CIMWIKI_PUBLISHER_LOGIN", "bot": "CIMWIKI_PUBLISHER_BOT_PASSWORD"}
REQUIRED_GROUP = "ai-agent"
FORBIDDEN_GROUPS = frozenset({"sysop", "bot", "interface-admin", "bureaucrat", "import-bot", "sync-bot"})
# Rights that let an account skip patrol or edit as a bot. Refused in addition to the groups above.
FORBIDDEN_RIGHTS = frozenset({"bot", "autopatrol", "patrol"})
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
COMMANDS = ("hash", "check", "publish")
PAGES_FLAG = "--pages"
BASE_FLAG = "--base-revid"
HASH_FLAG = "--expected-sha256"
DEFAULT_PAGES = Path(__file__).resolve().parents[1] / "pages"
BLOCKED_SHAPE = re.compile(r"(?i)passw|secret|cookie|token|api[_-]?key|bot[_-]?pass")
BASE_TEXT = re.compile(r"[1-9][0-9]{0,18}")
HEX64 = re.compile(r"[0-9a-f]{64}")

Emit = Callable[[dict], None]
ApiFactory = Callable[[str], Any]


@dataclass(frozen=True)
class Request:
    command: str
    target: str
    options: Mapping[str, str]


def result_line(title: str | None, status: str, revid: int | None, sha256: str | None,
                reason: str | None, path: str | None = None) -> dict:
    line: dict = {"title": title, "status": status, "revid": revid, "sha256": sha256, "reason": reason}
    if path is not None:
        line["path"] = path
    return line


def parse_args(argv: list[str]) -> Request:
    """Strict argument parsing. Unknown flags, repeats and anything secret-looking refuse with args."""
    if not argv or argv[0] not in COMMANDS:
        raise PageRefused("args")
    command, rest = argv[0], argv[1:]
    allowed = {PAGES_FLAG, BASE_FLAG, HASH_FLAG} if command == "publish" else {PAGES_FLAG}
    options: dict[str, str] = {}
    positional: list[str] = []
    i = 0
    while i < len(rest):
        token = rest[i]
        if BLOCKED_SHAPE.search(token):
            raise PageRefused("args")
        if token.startswith("--"):
            name, sep, value = token.partition("=")
            if name not in allowed or name in options:
                raise PageRefused("args")
            if not sep:
                i += 1
                if i >= len(rest):
                    raise PageRefused("args")
                value = rest[i]
            if not value or BLOCKED_SHAPE.search(value):
                raise PageRefused("args")
            options[name] = value
        elif token.startswith("-"):
            raise PageRefused("args")
        else:
            positional.append(token)
        i += 1
    if len(positional) != 1:
        raise PageRefused("args")
    return Request(command, positional[0], options)


def confirm(page: PageFile, options: Mapping[str, str]) -> None:
    """The CLI may only confirm the sidecar. A missing or different value refuses with args."""
    if BASE_FLAG in options:
        given = options[BASE_FLAG]
        if given == "new":
            want: int | None = None
        elif BASE_TEXT.fullmatch(given):
            want = int(given)
        else:
            raise PageRefused("args")
        if want != page.sidecar.base_revid:
            raise PageRefused("args")
    if HASH_FLAG in options:
        given = options[HASH_FLAG]
        if not HEX64.fullmatch(given) or given != page.sidecar.expected_sha256:
            raise PageRefused("args")


def config_from_env(env: Mapping[str, str]) -> tuple[str, str, str]:
    """(url, login, password) from environment names only. Refuses with config when unusable.

    The URL must be https, or http on a loopback host, and must carry no userinfo, query or fragment.
    """
    url = env.get(ENV_NAMES["url"], "")
    login = env.get(ENV_NAMES["login"], "")
    password = env.get(ENV_NAMES["bot"], "")
    if not url or not login or not password:
        raise PageRefused("config")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise PageRefused("config") from None
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise PageRefused("config")
    if parts.scheme == "https" and host:
        return url, login, password
    if parts.scheme == "http" and host in LOOPBACK_HOSTS:
        return url, login, password
    raise PageRefused("config")


def check_account(info: Mapping[str, Any]) -> None:
    """Only an ai-agent account with none of the admin or bot groups, and none of the bot, autopatrol
    or patrol rights, may publish (spec 2.4). Refused groups and rights are added, not an allowlist."""
    groups = set(info.get("groups") or []) | set(info.get("implicitgroups") or [])
    rights = set(info.get("rights") or [])
    if REQUIRED_GROUP not in groups or groups & FORBIDDEN_GROUPS or rights & FORBIDDEN_RIGHTS:
        raise PageRefused("account")


def label_reason(page: PageFile) -> str | None:
    """The first label-lint code for a loaded page as a reason (labels:<code>), or None (LR-56).

    Offline and pure. The page text is read here and never returned or printed."""
    codes = lint_page(page.sidecar.title, page.raw.decode("utf-8"), page.sidecar.sources)
    return f"labels:{codes[0]}" if codes else None


def check_labels(page: PageFile) -> None:
    """Refuse with labels:<code> before any network call when the label lint finds a defect."""
    reason = label_reason(page)
    if reason is not None:
        raise PageRefused(reason)


def _labels_at(path: str | Path, root: Path) -> str | None:
    """Label-lint reason for one page file, or the refusal reason if the page cannot be loaded."""
    try:
        return label_reason(load_page(path, root))
    except PageRefused as err:
        return err.reason


def _send(page: PageFile, options: Mapping[str, str], env: Mapping[str, str],
          api_factory: ApiFactory, digest: str) -> tuple[int, dict]:
    """Confirm, lint the labels, log in, check the account and call publish() once. Returns (exit code, line)."""
    confirm(page, options)
    check_labels(page)
    url, login, bot_value = config_from_env(env)
    api = api_factory(url)
    try:
        api.login(login, bot_value)
    except ApiError as err:
        if err.code == "login-failed":
            raise PageRefused("account") from None
        raise
    check_account(api.userinfo())
    saved = publish(api, page.sidecar.title, page.raw, page.sidecar.base_revid,
                    expected_sha256=page.sidecar.expected_sha256, summary=SUMMARY)
    return 0, result_line(page.sidecar.title, saved.status, saved.revid, saved.sha256, None)


def run_publish(request: Request, pages: Path, env: Mapping[str, str], api_factory: ApiFactory) -> tuple[int, dict]:
    """Publish one page. Every outcome is one result line; the exit code follows spec 2.5."""
    try:
        page = load_page(request.target, pages)
    except PageRefused as err:
        return 2, result_line(None, "refused", None, None, err.reason)
    title = page.sidecar.title
    digest = text_hash(page.raw.decode("utf-8"))
    try:
        return _send(page, request.options, env, api_factory, digest)
    except PageRefused as err:
        return 2, result_line(title, "refused", None, digest, err.reason)
    except PublishRefused as err:
        return 2, result_line(title, "refused", None, digest, err.reason)
    except TimeoutError:
        return 1, result_line(title, "error", None, digest, "timeout")
    except Exception:  # noqa: BLE001 - exception text may carry request data; only a fixed code leaves
        return 1, result_line(title, "error", None, digest, "unexpected")


def run_hash(target: str, pages: Path) -> tuple[int, list[dict]]:
    try:
        found = read_page(target, pages)
    except PageRefused as err:
        return 2, [result_line(None, "refused", None, None, err.reason)]
    return 0, [result_line(found.title, "ok", None, text_hash(found.text), None)]


def run_check(target: str, pages: Path) -> tuple[int, list[dict]]:
    """check on one page, or on every page and orphan sidecar under a pages directory.

    A failure outside the per-page checks (a refused root or link, an OS error, or a NUL in the
    path) gives one unexpected error line and exit 1, so the output stays one JSON line."""
    try:
        if Path(target).is_dir():
            root = Path(os.path.abspath(target))
            rows = [(shown, title, reason if reason is not None or not shown.endswith(".wiki")
                     else _labels_at(root / shown, root))
                    for shown, title, reason in check_tree(root)]
        else:
            shown, title, reason = check_one(target, pages)
            rows = [(shown, title, reason if reason is not None else _labels_at(target, pages))]
    except (PageRefused, OSError, ValueError):
        return 1, [result_line(None, "error", None, None, "unexpected")]
    lines = [result_line(title, "refused" if reason else "ok", None, None, reason, path=shown)
             for shown, title, reason in rows]
    return (2 if any(line["reason"] for line in lines) else 0), lines


def run(argv: list[str], *, env: Mapping[str, str], api_factory: ApiFactory = MwApi) -> tuple[int, list[dict]]:
    """Run one command and return (exit code, result lines). Nothing is printed here."""
    try:
        request = parse_args(argv)
    except PageRefused as err:
        return 2, [result_line(None, "refused", None, None, err.reason)]
    pages = Path(request.options[PAGES_FLAG]) if PAGES_FLAG in request.options else DEFAULT_PAGES
    if request.command == "hash":
        return run_hash(request.target, pages)
    if request.command == "check":
        return run_check(request.target, pages)
    code, line = run_publish(request, pages, env, api_factory)
    return code, [line]


def main(argv: list[str] | None = None, *, env: Mapping[str, str] | None = None,
         api_factory: ApiFactory = MwApi, out: TextIO | None = None) -> int:
    """CLI entry point. env defaults to os.environ; out defaults to sys.stdout."""
    stream = out if out is not None else sys.stdout
    code, lines = run(list(sys.argv[1:] if argv is None else argv),
                      env=os.environ if env is None else env, api_factory=api_factory)
    for line in lines:
        stream.write(json.dumps(line, ensure_ascii=True) + "\n")
    stream.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
