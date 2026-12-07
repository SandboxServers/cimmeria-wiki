"""Static checks for the production settings (LR-03 ADR, checks K1 and K5).

Reads the production settings file, the host stub and the colo README. Nothing here
runs PHP or touches a live stack.
"""

from __future__ import annotations

import hashlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROD = ROOT / "stack" / "mediawiki" / "LocalSettings.prod.php"
DOCKERFILE = ROOT / "stack" / "mediawiki" / "Dockerfile"
STUB = ROOT / "deploy" / "colo" / "LocalSettings.stub.php"
README = ROOT / "deploy" / "colo" / "README.md"

# Pinned by K5: changing the stub is a reviewed diff. The README carries the same value.
STUB_SHA256 = "90d5ccd1cbe5a0380a4db23b1c2a31ed4baf7062a5894c42a1434396d0f90405"

STUB_LINES = [
    "<?php",
    "// cimwiki host stub: every setting is in the image. Do not edit; see docs/runbooks/host-settings.md.",
    "require '/var/www/html/LocalSettings.prod.php';",
]

SECRET_ASSIGN = re.compile(r"^\s*(\$wgSecretKey|\$wgDBpassword|\$wgUpgradeKey|\$wgSMTP)\b[^=]*=\s*(.*?);\s*$")
SECRET_KEY_NAME = re.compile(r"secret|password|token|apikey|key$", re.IGNORECASE)
ENV_RHS = re.compile(r"^getenv\(\s*'CIMWIKI_[A-Z0-9_]+'\s*\)(\s*\?:\s*'')?$")
ARRAY_KEY_PAIR = re.compile(r"'([^'\"]+)'\s*=>\s*(.*?),?\s*$")
ARRAY_KEY_ASSIGN = re.compile(r"\[\s*'([^'\"]+)'\s*\]\s*=\s*(.*?);\s*$")
STRING_LITERAL = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"")
HEX_SHAPE = re.compile(r"[0-9A-Fa-f]{24,}")
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9+/_-]{32,}={0,2}")
IP_LITERAL = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
INLINE_SECRET_VALUE = re.compile(r"(?i)(secret|password|passwd|api[_-]?key|token)['\"]?\s*(=>|[:=])\s*['\"][^'\"\s]{12,}")

# LR-03 fix: anonymous and logged-in readers get no write, upload or account rights.
# Later packets open accounts and uploads in their own settings. Each line is pinned.
CONTAINMENT_LINES = [
    "$wgGroupPermissions['*']['edit'] = false;",
    "$wgGroupPermissions['*']['createpage'] = false;",
    "$wgGroupPermissions['*']['createtalk'] = false;",
    "$wgGroupPermissions['*']['upload'] = false;",
    "$wgGroupPermissions['*']['writeapi'] = false;",
    "$wgGroupPermissions['*']['createaccount'] = false;",
    "$wgGroupPermissions['user']['upload'] = false;",
    "$wgGroupPermissions['user']['reupload'] = false;",
    "$wgGroupPermissions['user']['reupload-shared'] = false;",
    "$wgGroupPermissions['user']['createaccount'] = false;",
]
READER_FLAG_LINES = [
    "$wgShowExceptionDetails = false;",
    "$wgDevelopmentWarnings = false;",
    "$wgAllowUserCss = false;",
    "$wgAllowUserJs = false;",
]


def _code_lines(text: str) -> list[str]:
    """Lines that are code, not comment. Every comment in the prod file starts its line."""
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("##") or stripped.startswith("#"):
            continue
        out.append(line)
    return out


def _literals(text: str) -> list[str]:
    return [m.group(1) if m.group(1) is not None else m.group(2) for m in STRING_LITERAL.finditer(text)]


def _assign_problems(code: list[str]) -> list[str]:
    """K1: a secret assignment whose right-hand side is not getenv('CIMWIKI_...')."""
    return [line for line in code if (m := SECRET_ASSIGN.match(line)) and ENV_RHS.match(m.group(2).strip()) is None]


def _array_problems(code: list[str]) -> list[str]:
    """K1: a secret-named array key whose value is not getenv('CIMWIKI_...')."""
    out = []
    for line in code:
        for pattern in (ARRAY_KEY_PAIR, ARRAY_KEY_ASSIGN):
            for m in pattern.finditer(line):
                if SECRET_KEY_NAME.search(m.group(1)) and ENV_RHS.match(m.group(2).strip()) is None:
                    out.append(line)
    return out


def _literal_problems(code: list[str]) -> list[str]:
    """K1: a string literal shaped like a hex key or a long token."""
    return [lit for lit in _literals("\n".join(code)) if HEX_SHAPE.search(lit) or TOKEN_SHAPE.search(lit)]


def _load_problems(text: str) -> list[str]:
    """K1: a glob of overlay files, or a require of the P0 LocalSettings.php."""
    joined = "\n".join(_code_lines(text))
    out = []
    if re.search(r"\bglob\s*\(", joined):
        out.append("glob(")
    if re.search(r"require\b.*LocalSettings\.php", joined):
        out.append("require of LocalSettings.php")
    return out


class ProdSettingsStatic(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.prod = PROD.read_text(encoding="utf-8")
        cls.code = _code_lines(cls.prod)

    def test_k1_secret_assignments_read_only_from_cimwiki_env(self) -> None:
        seen = sum(1 for line in self.code if SECRET_ASSIGN.match(line))
        self.assertGreaterEqual(seen, 2)
        self.assertEqual(_assign_problems(self.code), [])

    def test_k1_secret_array_keys_read_only_from_cimwiki_env(self) -> None:
        self.assertEqual(_array_problems(self.code), [])

    def test_k1_no_secret_shaped_literal(self) -> None:
        self.assertEqual(_literal_problems(self.code), [])

    def test_k1_no_overlay_glob_or_p0_settings_require(self) -> None:
        self.assertEqual(_load_problems(self.prod), [])

    def test_no_p0_strings_in_code(self) -> None:
        joined = "\n".join(self.code)
        self.assertNotIn("CimWiki P0", joined)
        self.assertNotIn("p0-", joined)
        self.assertIsNone(re.search(r"\bP0\b", joined))

    def test_no_p0_grants_or_autoconfirm_hooks(self) -> None:
        joined = "\n".join(self.code)
        self.assertNotIn("$wgGrantPermissions", joined)
        self.assertNotIn("$wgGrantPermissionGroups", joined)
        self.assertNotIn("$wgAutopromote", joined)
        self.assertNotIn("['autoconfirmed']['autopatrol']", joined)
        self.assertNotIn("$wgCimWikiProbeSchema", joined)
        self.assertNotIn("$wgRateLimits", joined)

    def test_no_moderation_or_abuse_extension_config(self) -> None:
        joined = "\n".join(self.code)
        self.assertNotIn("Moderation", joined)
        self.assertNotIn("wfLoadExtension( 'Bucket' )", joined)
        self.assertNotIn("Abuse", joined)

    def test_no_ip_literal_in_code(self) -> None:
        self.assertEqual(IP_LITERAL.findall("\n".join(self.code)), [])

    def test_no_inline_secret_value(self) -> None:
        self.assertIsNone(INLINE_SECRET_VALUE.search(self.prod))

    def test_required_vector_skin_and_article_path(self) -> None:
        self.assertIn("wfLoadSkin( 'Vector' );", self.prod)
        self.assertIn("$wgArticlePath = '/$1';", self.prod)
        self.assertIn("$wgShowVersionInHTTPHeader = false;", self.prod)
        self.assertIn("'X-Powered-By'", self.prod)

    def test_containment_closes_anonymous_and_user_write_rights(self) -> None:
        # Each line is pinned on its own: removing any one of them fails its subtest.
        code = [line.strip() for line in self.code]
        for line in CONTAINMENT_LINES:
            with self.subTest(line=line):
                self.assertIn(line, code)

    def test_explicit_reader_safety_flags(self) -> None:
        code = [line.strip() for line in self.code]
        for line in READER_FLAG_LINES:
            with self.subTest(line=line):
                self.assertIn(line, code)

    def test_sitename_and_project_namespace_follow_d14(self) -> None:
        code = [line.strip() for line in self.code]
        self.assertIn("$wgSitename = 'Cimmeria Wiki';", code)
        self.assertIn("$wgMetaNamespace = 'Project';", code)
        self.assertNotIn("Stargate Worlds Wiki", "\n".join(self.code))

    def test_forcehttps_is_not_set_and_the_reason_is_written_down(self) -> None:
        # $wgForceHTTPS = true would redirect the in-container plain-HTTP health checks (LR-03 fix).
        self.assertIsNone(re.search(r"^\$wgForceHTTPS\s*=", "\n".join(self.code), re.MULTILINE))
        self.assertIn("$wgForceHTTPS is deliberately NOT set", self.prod)
        self.assertIn("X-Forwarded-Proto: https", self.prod)
        self.assertIn("http://localhost", self.prod)
        self.assertIn("HTTP 200", self.prod)

    def test_file_is_lf_and_under_500_lines(self) -> None:
        raw = PROD.read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertLess(len(self.prod.splitlines()), 500)

    def test_dockerfile_copies_prod_file_to_image_path(self) -> None:
        text = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("COPY LocalSettings.prod.php /var/www/html/LocalSettings.prod.php", text)
        self.assertNotRegex(text, r"COPY\s+LocalSettings\.php")


# Planted fixtures: each one must turn the K1 checks red. They are held in memory, never written to disk.
# Risk note (LR-17): the MediaWiki /mw-config installer writes its own LocalSettings.php. The K1 checks
# keep the prod file the only settings source; the LR-17 packet must stop the installer from adding a second one.
FIXTURE_HEX_SECRET_KEY = "$wgSecretKey = '0123456789abcdef0123456789abcdef';\n"
FIXTURE_CLIENT_SECRET = "$wgCimWikiClient = [ 'clientSecret' => 'xxxxxxxxxxxxxxxxxxxxxxxx' ];\n"
FIXTURE_OVERLAY_GLOB = "foreach ( glob( '/cimwiki/overlays/*.php' ) as $overlay ) { require $overlay; }\n"
FIXTURE_P0_REQUIRE = "require '/var/www/html/LocalSettings.php';\n"
FIXTURE_CLEAN_SECRET = "$wgSecretKey = getenv( 'CIMWIKI_SECRET_KEY' ) ?: '';\n"


class K1PlantedFixtureStatic(unittest.TestCase):
    def test_control_clean_env_secret_passes_every_check(self) -> None:
        code = _code_lines(FIXTURE_CLEAN_SECRET)
        self.assertEqual(_assign_problems(code), [])
        self.assertEqual(_literal_problems(code), [])
        self.assertEqual(_load_problems(FIXTURE_CLEAN_SECRET), [])

    def test_hex_secret_key_literal_goes_red(self) -> None:
        code = _code_lines(FIXTURE_HEX_SECRET_KEY)
        self.assertEqual(len(_assign_problems(code)), 1)
        self.assertEqual(len(_literal_problems(code)), 1)

    def test_client_secret_literal_goes_red(self) -> None:
        code = _code_lines(FIXTURE_CLIENT_SECRET)
        self.assertEqual(len(_array_problems(code)), 1)
        self.assertIsNotNone(INLINE_SECRET_VALUE.search(FIXTURE_CLIENT_SECRET))

    def test_overlay_glob_goes_red(self) -> None:
        self.assertEqual(_load_problems(FIXTURE_OVERLAY_GLOB), ["glob("])

    def test_require_of_p0_settings_goes_red(self) -> None:
        self.assertEqual(_load_problems(FIXTURE_P0_REQUIRE), ["require of LocalSettings.php"])


class HostStubStatic(unittest.TestCase):
    def test_stub_is_exactly_three_lines_with_final_newline(self) -> None:
        raw = STUB.read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertTrue(raw.endswith(b"\n"))
        self.assertFalse(raw.endswith(b"\n\n"))
        self.assertEqual(raw.decode("utf-8").split("\n")[:-1], STUB_LINES)

    def test_stub_has_no_secret_shaped_value(self) -> None:
        text = STUB.read_text(encoding="utf-8")
        for lit in _literals(text):
            self.assertIsNone(HEX_SHAPE.search(lit), lit)
            self.assertIsNone(TOKEN_SHAPE.search(lit), lit)
        self.assertIsNone(INLINE_SECRET_VALUE.search(text))
        self.assertNotIn("getenv", text)
        self.assertIsNone(IP_LITERAL.search(text))

    def test_k5_stub_hash_is_pinned(self) -> None:
        self.assertEqual(hashlib.sha256(STUB.read_bytes()).hexdigest(), STUB_SHA256)

    def test_readme_carries_the_same_hash_and_stub_text(self) -> None:
        readme = README.read_text(encoding="utf-8")
        self.assertIn(STUB_SHA256, readme)
        self.assertIn("Verify sha256 before install", readme)
        for line in STUB_LINES:
            self.assertIn(line, readme)

    def test_readme_is_crlf(self) -> None:
        raw = README.read_bytes()
        bare_lf = len(re.findall(rb"(?<!\r)\n", raw))
        self.assertEqual(bare_lf, 0)


if __name__ == "__main__":
    unittest.main()
