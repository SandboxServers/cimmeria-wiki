"""Static checks on the public proxy site block template (LR-16).

Reads deploy/colo/wiki.caddy.template as text. It parses the Caddyfile by line and brace depth,
and never runs Caddy, Docker or the network.
"""

from __future__ import annotations

import ipaddress
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "deploy" / "colo" / "wiki.caddy.template"
README = ROOT / "deploy" / "colo" / "README.md"

ALLOWED_PLACEHOLDERS = ("<domain>", "<web-port>", "<files-port>")
IP_TOKEN_RE = re.compile(r"[0-9A-Fa-f:.]+")
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9+/_-]{32,}={0,2}")
HEX_SHAPE = re.compile(r"[0-9A-Fa-f]{24,}")
SECRET_WORD = re.compile(r"(?i)password|passwd|secret|token|api[_-]?key")


def _code_lines(text: str) -> list[tuple[int, str]]:
    """Numbered directive lines: comments and blank lines removed, indentation stripped."""
    out = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        out.append((number, stripped))
    return out


def _depth_map(text: str) -> list[tuple[int, int, str]]:
    """(line number, brace depth before the line, stripped line) for each code line."""
    depth = 0
    out = []
    for number, line in _code_lines(text):
        out.append((number, depth, line))
        depth += line.count("{") - line.count("}")
    return out


def _ip_literals(text: str) -> list[str]:
    found = []
    for token in IP_TOKEN_RE.findall(text):
        try:
            ipaddress.ip_address(token)
        except ValueError:
            continue
        found.append(token)
    return found


class ColoCaddyTemplateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = TEMPLATE.read_text(encoding="utf-8")
        cls.code = _code_lines(cls.text)
        cls.lines = _depth_map(cls.text)

    def _first(self, prefix: str) -> int:
        for number, line in self.code:
            if line.startswith(prefix):
                return number
        raise AssertionError(f"no directive starts with {prefix!r}")

    def test_t1_strips_client_copies_before_the_wiki_headers_are_set(self) -> None:
        strips = [
            self._first("request_header -X-Forwarded-For"),
            self._first("request_header -X-Forwarded-Proto"),
        ]
        sets = [number for number, line in self.code if line.startswith("header_up X-Forwarded-")]
        self.assertTrue(sets)
        for strip in strips:
            for set_line in sets:
                with self.subTest(strip=strip, set_line=set_line):
                    self.assertLess(strip, set_line)

    def test_t1_every_reverse_proxy_sets_for_and_proto(self) -> None:
        proxies = [number for number, line in self.code if line.startswith("reverse_proxy ")]
        self.assertEqual(len(proxies), 2)
        for_sets = [n for n, line in self.code if line == "header_up X-Forwarded-For {remote_host}"]
        proto_sets = [n for n, line in self.code if line == "header_up X-Forwarded-Proto https"]
        self.assertEqual(len(for_sets), 2)
        self.assertEqual(len(proto_sets), 2)
        self.assertNotIn("header_up X-Forwarded-For {http.request.header.X-Forwarded-For}", self.text)

    def test_t2_mw_config_is_blocked_with_404(self) -> None:
        self.assertRegex(self.text, r"(?m)^\s*@installer path /mw-config /mw-config/\*$")
        self.assertIn("handle @installer {\n\t\trespond 404\n\t}", self.text)

    def test_t2_maintenance_paths_are_refused_with_403(self) -> None:
        matcher = re.search(r"(?m)^\s*@maintenance path (.+)$", self.text)
        self.assertIsNotNone(matcher)
        paths = matcher.group(1).split()
        for expected in ("/maintenance/*", "/includes/*", "/vendor/*", "/.git/*"):
            with self.subTest(path=expected):
                self.assertIn(expected, paths)
        self.assertIn("handle @maintenance {\n\t\trespond 403\n\t}", self.text)

    def test_t3_no_ip_literal_anywhere(self) -> None:
        self.assertEqual(_ip_literals(self.text), [])

    def test_t3_upstreams_are_placeholders_on_localhost(self) -> None:
        upstreams = re.findall(r"reverse_proxy (\S+)", self.text)
        self.assertEqual(sorted(upstreams), ["localhost:<files-port>", "localhost:<web-port>"])
        for number, line in self.code:
            for token in re.findall(r"\S+:\d+\b", line):
                with self.subTest(line=number, token=token):
                    self.fail(f"numeric port in directive: {token}")
        self.assertIn("localhost:<web-port>", self.text)
        self.assertIn("localhost:<files-port>", self.text)
        self.assertEqual(self.code[self._index_of_site()][1], "<domain> {")

    def _index_of_site(self) -> int:
        for index, (_number, line) in enumerate(self.code):
            if line == "<domain> {":
                return index
        raise AssertionError("site block must start with <domain> {")

    def test_t4_https_only(self) -> None:
        directives = "\n".join(line for _number, line in self.code)
        self.assertIsNone(re.search(r"https?://", directives, re.IGNORECASE))
        self.assertIsNone(re.search(r"(?m)^auto_https\s+off", directives))
        self.assertIsNone(re.search(r":80\b", directives))
        self.assertIn('Strict-Transport-Security "max-age=31536000"', self.text)
        self.assertIn('X-Content-Type-Options "nosniff"', self.text)
        self.assertIn('Referrer-Policy "strict-origin-when-cross-origin"', self.text)
        self.assertIn("-Server", self.text)

    def test_t5_no_secret_shaped_value(self) -> None:
        for number, line in self.code:
            with self.subTest(line=number):
                self.assertIsNone(TOKEN_SHAPE.search(line), line)
                self.assertIsNone(HEX_SHAPE.search(line), line)
                self.assertIsNone(SECRET_WORD.search(line), line)

    def test_t6_size_limit_and_timeouts(self) -> None:
        self.assertRegex(self.text, r"(?m)^\s*max_size \d+MB$")
        for key in ("dial_timeout", "response_header_timeout", "read_timeout", "write_timeout"):
            with self.subTest(key=key):
                self.assertRegex(self.text, rf"(?m)^\s*{key} \d+s$")

    def test_t7_images_only_go_to_files_and_article_rewrite_is_present(self) -> None:
        self.assertIn("@images path /images/*", self.text)
        self.assertIn("reverse_proxy localhost:<files-port> {", self.text)
        self.assertIn("rewrite @article /index.php?title={re.article.1}&{query}", self.text)

    def test_t8_braces_balance_and_file_shape(self) -> None:
        self.assertEqual(self.text.count("{") - self.text.count("}"), 0)
        self.assertNotIn("\r", self.text)
        self.assertTrue(self.text.endswith("}\n"))
        self.assertLess(len(self.text.splitlines()), 700)

    def test_t9_readme_documents_the_template_and_the_open_question(self) -> None:
        readme = README.read_text(encoding="utf-8")
        self.assertIn("## Public proxy site block", readme)
        self.assertIn("wiki.caddy.template", readme)
        self.assertIn("## Open question: real client address", readme)


if __name__ == "__main__":
    unittest.main()
