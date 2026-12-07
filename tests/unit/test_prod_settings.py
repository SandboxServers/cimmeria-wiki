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
# The ten containment rights. Each must finish, after every assignment in file order, as an explicit false.
CONTAINMENT_RIGHTS = [
    ("*", "edit"),
    ("*", "createpage"),
    ("*", "createtalk"),
    ("*", "upload"),
    ("*", "writeapi"),
    ("*", "createaccount"),
    ("user", "upload"),
    ("user", "reupload"),
    ("user", "reupload-shared"),
    ("user", "createaccount"),
]
GROUP_ASSIGN = re.compile(r"^\$wgGroupPermissions\[(.+?)\]\[(.+?)\]\s*=\s*(.*?);$")
REVOKE_HEADER = re.compile(r"^\$wgRevokePermissions\['([^']+)'\]\s*=\s*\[$")
OPEN_GROUPS = ("*", "user")
LITERAL_KEY = re.compile(r"^'([^']*)'$")
TRUE_FOR_OPEN_GROUP = re.compile(r"^\$wgGroupPermissions\['(\*|user)'\]\[[^\]]+\]\s*=\s*true;$")
# Settings that can grant rights to '*' or 'user' by another route. This file must not set them.
GROUP_HOOKS = ["$wgImplicitGroups", "$wgAutopromote", "$wgAddGroups"]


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


# MediaWiki right names are long hyphenated words, not secrets. Listed by name so the token check stays strict.
RIGHT_NAME_LITERALS = frozenset({"abusefilter-blocked-external-domains-log"})


def _literal_problems(code: list[str]) -> list[str]:
    """K1: a string literal shaped like a hex key or a long token."""
    return [
        lit
        for lit in _literals("\n".join(code))
        if lit not in RIGHT_NAME_LITERALS and (HEX_SHAPE.search(lit) or TOKEN_SHAPE.search(lit))
    ]


def _load_problems(text: str) -> list[str]:
    """K1: a glob of overlay files, or a require of the P0 LocalSettings.php."""
    joined = "\n".join(_code_lines(text))
    out = []
    if re.search(r"\bglob\s*\(", joined):
        out.append("glob(")
    if re.search(r"require\b.*LocalSettings\.php", joined):
        out.append("require of LocalSettings.php")
    return out


def _group_state(code: list[str]) -> tuple[dict[tuple[str, str], bool], list[str]]:
    """Apply every $wgGroupPermissions assignment in file order.

    Returns the final value for each literal (group, right) pair, and the lines this check cannot
    model. A key that is not a literal (the deploy loop's variables) may only assign false.
    """
    state: dict[tuple[str, str], bool] = {}
    problems: list[str] = []
    for line in code:
        stripped = line.strip()
        if "$wgGroupPermissions" in stripped and not stripped.startswith("$wgGroupPermissions["):
            # Fail closed: an occurrence not at the start of a code line (after another statement,
            # or a whole-array reassignment) cannot be modelled here.
            problems.append(line)
            continue
        if not stripped.startswith("$wgGroupPermissions["):
            continue
        m = GROUP_ASSIGN.match(stripped)
        if m is None:
            problems.append(line)
            continue
        group_key, right_key, rhs = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        if rhs not in ("true", "false"):
            problems.append(line)
            continue
        g = LITERAL_KEY.match(group_key)
        r = LITERAL_KEY.match(right_key)
        if g is None or r is None:
            if rhs != "false":
                problems.append(line)
            continue
        state[(g.group(1), r.group(1))] = rhs == "true"
    return state, problems


def _revoke_problems(code: list[str]) -> list[str]:
    """Fail closed on $wgRevokePermissions: only a literal header for a closed group is allowed.

    A loop, a computed key, a whole-array form, or any header for '*' or 'user' is a problem.
    """
    out = []
    for line in code:
        stripped = line.strip()
        if "$wgRevokePermissions" not in stripped:
            continue
        m = REVOKE_HEADER.match(stripped)
        if m is None or m.group(1) in OPEN_GROUPS:
            out.append(line)
    return out


ANTI_ABUSE_LOADS = ("AbuseFilter", "SpamBlacklist", "TitleBlacklist", "Nuke")
# Rights the loaded extensions give '*' or 'user' that expose filter or spam-hit logs. Each must end false.
READER_REVOKES = [
    ("*", "abusefilter-view"),
    ("*", "abusefilter-log"),
    ("user", "abusefilter-view"),
    ("user", "abusefilter-log"),
    ("user", "abusefilter-blocked-external-domains-log"),
    ("user", "spamblacklistlog"),
]
ANTI_ABUSE_BEGIN = "// LR-13 anti-abuse begin"
ANTI_ABUSE_END = "// LR-13 anti-abuse end"


def _anti_abuse_block(text: str) -> list[str]:
    """The raw lines between the LR-13 begin and end markers. Exactly one pair must exist."""
    lines = [line.strip() for line in text.splitlines()]
    if lines.count(ANTI_ABUSE_BEGIN) != 1 or lines.count(ANTI_ABUSE_END) != 1:
        raise AssertionError("the anti-abuse block needs exactly one begin and one end marker")
    start, end = lines.index(ANTI_ABUSE_BEGIN), lines.index(ANTI_ABUSE_END)
    return lines[start + 1:end]


def _containment_failures(text: str) -> list[str]:
    """Everything that breaks containment in a settings text. An empty list means it holds."""
    code = _code_lines(text)
    state, problems = _group_state(code)
    out = [f"{g}:{r} does not end false" for g, r in CONTAINMENT_RIGHTS if state.get((g, r)) is not False]
    out += [f"true assigned: {line.strip()}" for line in code if TRUE_FOR_OPEN_GROUP.match(line.strip())]
    out += [f"cannot model: {line.strip()}" for line in problems + _revoke_problems(code)]
    joined = "\n".join(code)
    out += [f"group hook present: {hook}" for hook in GROUP_HOOKS if hook in joined]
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

    def test_no_moderation_or_bucket_extension_config(self) -> None:
        joined = "\n".join(self.code)
        self.assertNotIn("Moderation", joined)
        self.assertNotIn("wfLoadExtension( 'Bucket' )", joined)

    def test_anti_abuse_extensions_load_once_inside_the_block(self) -> None:
        block = _anti_abuse_block(self.prod)
        for name in ANTI_ABUSE_LOADS:
            with self.subTest(name=name):
                line = f"wfLoadExtension( '{name}' );"
                self.assertEqual(self.code.count(line), 1)
                self.assertIn(line, block)

    def test_anti_abuse_block_adds_no_grant(self) -> None:
        block = _anti_abuse_block(self.prod)
        self.assertEqual([line for line in block if "$wgGrantPermissions" in line], [])
        self.assertEqual([line for line in block if re.search(r"\]\s*=\s*true;", line)], [])

    def test_readers_hold_no_filter_or_log_right_after_the_loads(self) -> None:
        state, problems = _group_state(self.code)
        self.assertEqual(problems, [])
        for pair in READER_REVOKES:
            with self.subTest(pair=pair):
                self.assertIs(state.get(pair), False)
        # Every revoke sits inside the anti-abuse block, after the last load in file order.
        block = _anti_abuse_block(self.prod)
        last_load = max(self.code.index(f"wfLoadExtension( '{name}' );") for name in ANTI_ABUSE_LOADS)
        for pair in READER_REVOKES:
            line = f"$wgGroupPermissions['{pair[0]}']['{pair[1]}'] = false;"
            with self.subTest(line=line):
                self.assertIn(line, block)
                self.assertGreater(self.code.index(line), last_load)

    def test_planted_reader_true_after_the_revokes_is_seen_as_true(self) -> None:
        # The file-order model must report a later true as the final value, so the test above goes red.
        for pair in READER_REVOKES:
            line = f"$wgGroupPermissions['{pair[0]}']['{pair[1]}'] = true;"
            with self.subTest(line=line):
                state, _ = _group_state(_code_lines(self.prod + line + "\n"))
                self.assertIs(state.get(pair), True)

    def test_anti_abuse_defaults_are_local_and_safe(self) -> None:
        block = _anti_abuse_block(self.prod)
        self.assertIn("$wgAbuseFilterCentralDB = false;", block)
        self.assertIn("$wgBlacklistSettings = [ 'spam' => [ 'files' => [] ] ];", block)
        for line in block:
            with self.subTest(line=line):
                self.assertNotIn("http", line.lower())
        actions = next(line for line in block if line.startswith("$wgAbuseFilterActions"))
        for action in ("block", "blockautopromote", "rangeblock", "degroup"):
            self.assertIn(f"'{action}' => false", actions)
            self.assertNotRegex(actions, rf"'{action}' => true")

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

    def test_cookie_secure_is_explicit_after_the_https_check(self) -> None:
        # Cookies go over TLS only. The setting is explicit, not left to 'detect' (X-Forwarded-Proto).
        code = [line.strip() for line in self.code]
        self.assertEqual(code.count("$wgCookieSecure = true;"), 1)
        self.assertNotIn("$wgCookieSecure = false;", code)
        https_check = next(i for i, line in enumerate(code) if line.startswith("if ( strpos( (string)getenv( 'CIMWIKI_SERVER'"))
        self.assertGreater(code.index("$wgCookieSecure = true;"), https_check)
        self.assertIn("Do not rely on 'detect', which depends on X-Forwarded-Proto.", self.prod)

    def test_readme_names_cookie_secure_and_states_the_proxy_header_as_a_requirement(self) -> None:
        readme = README.read_text(encoding="utf-8")
        self.assertIn("$wgCookieSecure", readme)
        self.assertNotIn("live Caddy site", readme)
        self.assertIn("requirement", readme)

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
# Nothing yet checks that /mw-config/ is blocked (at the proxy or in the image). The LR-17 packet must add that check.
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


def _insert_after(text: str, anchor: str, new_line: str) -> str:
    out = []
    for line in text.splitlines():
        out.append(line)
        if line.strip() == anchor:
            out.append(new_line)
    return "\n".join(out) + "\n"


class ContainmentEvaluation(unittest.TestCase):
    def test_final_values_of_the_ten_containment_rights_are_false(self) -> None:
        state, problems = _group_state(_code_lines(PROD.read_text(encoding="utf-8")))
        self.assertEqual(problems, [])
        for pair in CONTAINMENT_RIGHTS:
            with self.subTest(pair=pair):
                self.assertIs(state.get(pair), False)

    def test_prod_file_passes_containment(self) -> None:
        self.assertEqual(_containment_failures(PROD.read_text(encoding="utf-8")), [])

    def test_assignments_apply_in_file_order(self) -> None:
        false_then_true = ["$wgGroupPermissions['x']['r'] = false;", "$wgGroupPermissions['x']['r'] = true;"]
        true_then_false = ["$wgGroupPermissions['x']['r'] = true;", "$wgGroupPermissions['x']['r'] = false;"]
        self.assertIs(_group_state(false_then_true)[0][("x", "r")], True)
        self.assertIs(_group_state(true_then_false)[0][("x", "r")], False)

    def test_non_literal_key_may_only_assign_false(self) -> None:
        ok = _group_state(["$wgGroupPermissions[$cimwikiGroup][$cimwikiRight] = false;"])[1]
        bad = _group_state(["$wgGroupPermissions[$cimwikiGroup][$cimwikiRight] = true;"])[1]
        self.assertEqual(ok, [])
        self.assertEqual(len(bad), 1)


class ContainmentPlantedFixtures(unittest.TestCase):
    def setUp(self) -> None:
        self.prod = PROD.read_text(encoding="utf-8")

    def test_appended_true_for_user_upload_goes_red(self) -> None:
        planted = self.prod + "$wgGroupPermissions['user']['upload'] = true;\n"
        failures = _containment_failures(planted)
        self.assertIn("true assigned: $wgGroupPermissions['user']['upload'] = true;", failures)
        self.assertIn("user:upload does not end false", failures)

    def test_false_line_above_a_true_line_goes_red(self) -> None:
        anchor = "$wgGroupPermissions['*']['edit'] = false;"
        planted = _insert_after(self.prod, anchor, "$wgGroupPermissions['*']['edit'] = true;")
        self.assertNotEqual(planted, self.prod)
        failures = _containment_failures(planted)
        self.assertIn("*:edit does not end false", failures)
        self.assertIn("true assigned: $wgGroupPermissions['*']['edit'] = true;", failures)

    def test_group_hook_goes_red(self) -> None:
        failures = _containment_failures(self.prod + "$wgImplicitGroups[] = 'user';\n")
        self.assertIn("group hook present: $wgImplicitGroups", failures)

    def test_whole_group_array_goes_red(self) -> None:
        failures = _containment_failures(self.prod + "$wgGroupPermissions['*'] = [ 'edit' => true ];\n")
        self.assertTrue(any(f.startswith("cannot model:") for f in failures))

    def test_group_permission_after_another_statement_goes_red(self) -> None:
        line = "$cimwikiNote = 1; $wgGroupPermissions['user']['upload'] = true;"
        failures = _containment_failures(self.prod + line + "\n")
        self.assertIn(f"cannot model: {line}", failures)

    def test_whole_group_permissions_reassignment_goes_red(self) -> None:
        line = "$wgGroupPermissions = [ 'user' => [ 'upload' => true ] ];"
        failures = _containment_failures(self.prod + line + "\n")
        self.assertIn(f"cannot model: {line}", failures)

    def test_revoke_loop_on_open_group_goes_red(self) -> None:
        line = "foreach ( [ '*', 'user' ] as $cimwikiGroup ) { $wgRevokePermissions[$cimwikiGroup]['upload'] = true; }"
        failures = _containment_failures(self.prod + line + "\n")
        self.assertIn(f"cannot model: {line}", failures)

    def test_revoke_header_for_user_goes_red(self) -> None:
        line = "$wgRevokePermissions['user'] = [ 'upload' => true ];"
        failures = _containment_failures(self.prod + line + "\n")
        self.assertIn(f"cannot model: {line}", failures)


CAPTCHA_IF = "if ( $cimwikiCaptchaQuestion !== '' && $cimwikiCaptchaAnswer !== '' ) {"
CAPTCHA_READ = re.compile(r"^\$cimwikiCaptcha(Question|Answer) = \(string\)getenv\( 'CIMWIKI_CAPTCHA_(QUESTION|ANSWER)' \);$")
CAPTCHA_LOADS = ("ConfirmEdit", "ConfirmEdit/QuestyCaptcha")
# Literals allowed inside the captcha block. Names and class and trigger keys only; no question or answer value.
CAPTCHA_LITERALS = frozenset({
    "CIMWIKI_CAPTCHA_QUESTION", "CIMWIKI_CAPTCHA_ANSWER", "ConfirmEdit", "ConfirmEdit/QuestyCaptcha",
    "QuestyCaptcha", "question", "answer", "edit", "create", "sendemail", "addurl", "createaccount", "badlogin", "",
})


def _captcha_block(code: list[str]) -> list[str]:
    """The code lines from the captcha if-line to its closing brace at column zero. The block has no nested if."""
    start = code.index(CAPTCHA_IF)
    end = code.index("}", start)
    return code[start:end + 1]


class CaptchaStatic(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.prod = PROD.read_text(encoding="utf-8")
        cls.code = [line.strip() for line in _code_lines(cls.prod)]

    def test_captcha_values_are_read_only_through_getenv(self) -> None:
        reads = [line for line in self.code if line.startswith("$cimwikiCaptcha") and "=" in line and "getenv" in line]
        self.assertEqual(len(reads), 2)
        for line in reads:
            with self.subTest(line=line):
                self.assertRegex(line, CAPTCHA_READ)

    def test_captcha_loads_only_inside_the_both_set_condition(self) -> None:
        block = _captcha_block(self.code)
        self.assertEqual(self.code.count(CAPTCHA_IF), 1)
        for name in CAPTCHA_LOADS:
            with self.subTest(name=name):
                line = f"wfLoadExtension( '{name}' );"
                self.assertEqual(self.code.count(line), 1)
                self.assertIn(line, block)

    def test_captcha_block_has_no_secret_literal(self) -> None:
        block = "\n".join(_captcha_block(self.code))
        for lit in _literals(block):
            with self.subTest(literal=lit):
                self.assertIn(lit, CAPTCHA_LITERALS)
        self.assertEqual(_literal_problems(_captcha_block(self.code)), [])

    def test_captcha_triggers_and_class_are_set_inside_the_block(self) -> None:
        block = _captcha_block(self.code)
        self.assertIn("$wgCaptchaClass = 'QuestyCaptcha';", block)
        triggers = next(line for line in block if line.startswith("$wgCaptchaTriggers = ["))
        for key in ("edit", "create", "createaccount", "badlogin"):
            with self.subTest(key=key):
                self.assertIn(f"'{key}' => true", triggers)

    def test_no_captcha_value_in_the_file(self) -> None:
        self.assertIsNone(re.search(r"CAPTCHA_(QUESTION|ANSWER)\s*=\s*['\"]?[^'\"\s;)]", self.prod))

    def test_captcha_comment_says_account_opening_stays_blocked(self) -> None:
        self.assertIn("stays blocked until both are set", self.prod)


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
