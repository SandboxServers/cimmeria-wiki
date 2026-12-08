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

# Client-supplied headers that must never reach the wiki or the upstream unchanged.
CLIENT_HEADERS = (
    "X-Forwarded-For",
    "X-Forwarded-Proto",
    "X-Real-IP",
    "Forwarded",
    "X-Forwarded-Host",
    "X-Forwarded-Port",
    "X-Forwarded-Server",
)
ARTICLE_EXCLUDED = (
    "/index.php /api.php /api.php/* /load.php /rest.php /rest.php/* /opensearch_desc.php "
    "/resources/* /skins/* /extensions/* /images/* /robots.txt /favicon.ico"
)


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
        cls.raw = TEMPLATE.read_bytes()
        cls.text = TEMPLATE.read_text(encoding="utf-8")
        cls.code = _code_lines(cls.text)
        cls.lines = _depth_map(cls.text)

    def _first(self, prefix: str) -> int:
        for number, line in self.code:
            if line.startswith(prefix):
                return number
        raise AssertionError(f"no directive starts with {prefix!r}")

    def _first_handler(self) -> int:
        return min(n for n, _d, line in self.lines if line.startswith(("handle", "reverse_proxy")))

    def test_t1_strips_every_client_forwarding_header_at_site_level(self) -> None:
        first_handler = self._first_handler()
        for header in CLIENT_HEADERS:
            with self.subTest(header=header):
                matches = [(n, d) for n, d, line in self.lines if line == f"request_header -{header}"]
                self.assertEqual(len(matches), 1, "strip must appear exactly once")
                number, depth = matches[0]
                self.assertEqual(depth, 1, "strip must sit at site level, before any handler")
                self.assertLess(number, first_handler)

    def test_t1_proto_is_set_after_the_client_copy_is_stripped(self) -> None:
        strip = self._first("request_header -X-Forwarded-Proto")
        sets = [n for n, line in self.code if line == "header_up X-Forwarded-Proto https"]
        self.assertEqual(len(sets), 2)
        for set_line in sets:
            with self.subTest(set_line=set_line):
                self.assertLess(strip, set_line)

    def test_t1_no_redundant_xff_set_and_x_real_ip_is_dropped_upstream(self) -> None:
        # Caddy sets X-Forwarded-For from the TCP peer by itself. An explicit header_up is redundant
        # and caddy adapt warns about it. The strip above is what stops a client value from passing.
        self.assertFalse([line for _n, line in self.code if line.startswith("header_up X-Forwarded-For")])
        self.assertNotIn("header_up X-Forwarded-For {http.request.header.X-Forwarded-For}", self.text)
        drops = [n for n, line in self.code if line == "header_up -X-Real-IP"]
        self.assertEqual(len(drops), 2)

    def test_t1_every_reverse_proxy_sets_proto_and_drops_x_real_ip(self) -> None:
        proxies = [number for number, line in self.code if line.startswith("reverse_proxy ")]
        self.assertEqual(len(proxies), 2)
        proto_sets = [n for n, line in self.code if line == "header_up X-Forwarded-Proto https"]
        self.assertEqual(len(proto_sets), 2)

    def test_t2_mw_config_is_blocked_with_404(self) -> None:
        self.assertRegex(self.text, r"(?m)^\s*@installer path /mw-config /mw-config/\*$")
        self.assertIn("handle @installer {\n\t\trespond 404\n\t}", self.text)

    def test_t2_maintenance_paths_are_refused_with_403(self) -> None:
        matcher = re.search(r"(?m)^\s*@maintenance path (.+)$", self.text)
        self.assertIsNotNone(matcher)
        paths = matcher.group(1).split()
        for expected in ("/maintenance/*", "/includes/*", "/vendor/*", "/.git/*", "/.git", "/.env"):
            with self.subTest(path=expected):
                self.assertIn(expected, paths)
        self.assertIn("handle @maintenance {\n\t\trespond 403\n\t}", self.text)

    def test_t2_dotfiles_are_refused_except_well_known(self) -> None:
        match = re.search(r"(?m)^\s*path_regexp dotfiles (\S+)$", self.text)
        self.assertIsNotNone(match)
        pattern = re.compile(match.group(1))
        self.assertIn("@dotfiles {\n\t\tpath_regexp dotfiles (^|/)\\.\n\t\tnot path /.well-known/*\n\t}", self.text)
        self.assertIn("handle @dotfiles {\n\t\trespond 403\n\t}", self.text)
        for blocked in ("/.env", "/.git/config", "/images/.hidden", "/a/.b/c", "/.well-known/x"):
            with self.subTest(blocked=blocked):
                self.assertIsNotNone(pattern.search(blocked))
        for allowed in ("/Main_Page", "/images/A.png", "/a.b/c"):
            with self.subTest(allowed=allowed):
                self.assertIsNone(pattern.search(allowed))

    def test_t2_localsettings_files_are_refused_with_403(self) -> None:
        match = re.search(r"(?m)^\s*@localsettings path_regexp localsettings (\S+)$", self.text)
        self.assertIsNotNone(match)
        pattern = re.compile(match.group(1))
        self.assertIn("handle @localsettings {\n\t\trespond 403\n\t}", self.text)
        for blocked in ("/LocalSettings.php", "/LocalSettings.prod.php", "/x/LocalSettings.stub.php"):
            with self.subTest(blocked=blocked):
                self.assertIsNotNone(pattern.search(blocked))
        self.assertIsNone(pattern.search("/Main_Page"))

    def test_t2_no_install_path_is_defined(self) -> None:
        self.assertNotRegex(self.text, r"(?m)^\s*@\w+ path .*/install\b")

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

    def test_t7_article_rewrite_keeps_the_query_and_adds_no_empty_ampersand(self) -> None:
        self.assertIn(f"@article_q {{\n\t\tpath_regexp article_q ^/(.+)$\n\t\tnot path {ARTICLE_EXCLUDED}\n\t\texpression {{query}} != \"\"\n\t}}", self.text)
        self.assertIn(f"@article_p {{\n\t\tpath_regexp article_p ^/(.+)$\n\t\tnot path {ARTICLE_EXCLUDED}\n\t\texpression {{query}} == \"\"\n\t}}", self.text)
        self.assertIn("rewrite @article_q /index.php?title={re.article_q.1}&{query}", self.text)
        self.assertIn("rewrite @article_p /index.php?title={re.article_p.1}\n", self.text)
        self.assertNotIn("title={re.article.1}&{query}", self.text)

    def test_t7_rest_and_api_path_info_are_excluded_from_both_rewrites(self) -> None:
        excludes = [line for _n, line in self.code if line.startswith("not path /index.php")]
        self.assertEqual(len(excludes), 2, "both article matchers carry the exclusion list")
        for line in excludes:
            with self.subTest(line=line):
                tokens = line.split()
                for form in ("/rest.php", "/rest.php/*", "/api.php", "/api.php/*"):
                    self.assertIn(form, tokens)

    def test_t8_braces_balance_and_file_shape(self) -> None:
        self.assertEqual(self.text.count("{") - self.text.count("}"), 0)
        self.assertNotIn(b"\r", self.raw)
        self.assertTrue(self.text.endswith("}\n"))
        self.assertLess(len(self.text.splitlines()), 700)

    def test_t9_readme_documents_the_template_and_the_open_question(self) -> None:
        readme = README.read_text(encoding="utf-8")
        self.assertIn("## Public proxy site block", readme)
        self.assertIn("wiki.caddy.template", readme)
        self.assertIn("## Open question: real client address", readme)

    def test_t9_readme_covers_the_edge_guidance(self) -> None:
        readme = README.read_text(encoding="utf-8")
        for phrase in (
            "trusted_proxies",
            "no /install path",
            "/mw-config",
            "LocalSettings",
            "$wgMaxUploadSize",
            "caddy validate --config",
            "caddy reload --config",
            "for the owner to confirm; nothing applied by agents",
            "Forwarded",
            "X-Real-IP",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, readme)
        self.assertIn("\n\n## Operator steps\n", readme)


if __name__ == "__main__":
    unittest.main()
