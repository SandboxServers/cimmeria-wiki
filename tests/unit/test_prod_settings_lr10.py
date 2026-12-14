"""Static checks for the LR-10 settings in the production file (Issue #66, LR-10b).

Reads the production settings file through the helpers in test_prod_settings. Nothing here runs PHP.
"""

from __future__ import annotations

import re
import unittest

from tests.unit.test_prod_settings import PROD, _code_lines

# LR-10 B1: no page may override the site robot policy. The exemption list must come after the namespaces block.
EXEMPTION_LINE = "$wgExemptFromUserRobotsControl = array_merge( range( 0, 15 ), [ 828, 829 ], array_keys( $wgExtraNamespaces ) );"
LAST_NAMESPACE_LINE = "$wgExtraNamespaces[3025] = 'Review_talk';"

# LR-10 items 1-5: the final value of each setting in file order. $wgRightsPage stays unset (D-10b).
LR10_FINAL_VALUES = {
    "$wgRightsUrl": "'https://creativecommons.org/licenses/by-sa/4.0/'",
    "$wgRightsText": "'Creative Commons Attribution-ShareAlike 4.0 International'",
    "$wgRightsIcon": "'/resources/assets/licenses/cc-by-sa.png'",
    "$wgEnableEmail": "false",
    "$wgEnableUserEmail": "false",
    "$wgCookieHttpOnly": "true",
    "$wgCookieSameSite": "'Lax'",
    "$wgDebugToolbar": "false",
    "$wgShowDebug": "false",
    "$wgDebugComments": "false",
    "$wgDebugLogFile": "''",
    "$wgDebugDumpSql": "false",
    "$wgDefaultRobotPolicy": "'noindex,nofollow'",
}
SETTING_ASSIGN = re.compile(r"^(\$wg\w+)\s*=\s*(.*?);$")
GETENV_NAME = re.compile(r"getenv\(\s*['\"]([^'\"]*)['\"]")
LR10_NAMES = frozenset(LR10_FINAL_VALUES) | {"$wgExemptFromUserRobotsControl"}
GLOBALS_ACCESS = re.compile(r"(?i)\$GLOBALS\s*\[")
GETENV_CALL = re.compile(r"\bgetenv\b(?:\s*\(([^()]*)\))?")
CIMWIKI_ARG = re.compile(r"'CIMWIKI_[A-Z0-9_]+'")
# The one allowed non-literal getenv: the required-env loop over the literal list below (LR-03).
LOOP_HEAD = "foreach ( [ 'CIMWIKI_SERVER', 'CIMWIKI_SECRET_KEY', 'CIMWIKI_DB_PASSWORD' ] as $cimwikiRequiredEnv ) {"
LOOP_CALL = "if ( (string)getenv( $cimwikiRequiredEnv ) === '' ) {"


def _getenv_problems(code: list[str]) -> list[str]:
    """Every getenv must be a bare call with a literal 'CIMWIKI_*' name, or the one allowed loop call."""
    stripped = [line.strip() for line in code]
    loop_ok = stripped.count(LOOP_HEAD) == 1 and stripped.count(LOOP_CALL) == 1
    out = []
    for line in code:
        for m in GETENV_CALL.finditer(line):
            arg = m.group(1)
            if arg is not None and CIMWIKI_ARG.fullmatch(arg.strip()):
                continue
            if arg is not None and arg.strip() == "$cimwikiRequiredEnv" and loop_ok and line.strip() == LOOP_CALL:
                continue
            out.append(line.strip())
    return out


def _lr10_name_problems(code: list[str]) -> list[str]:
    """Each LR-10 setting name must occur exactly once in code, as a plain one-statement assignment."""
    joined = "\n".join(code)
    out = []
    for name in sorted(LR10_NAMES):
        pat = re.compile(re.escape(name) + r"(?!\w)")
        if len(pat.findall(joined)) != 1:
            out.append(name)
            continue
        line = next(line.strip() for line in code if pat.search(line))
        if re.fullmatch(re.escape(name) + r"\s*=(?!=)[^;]*;", line) is None:
            out.append(name)
    return out


def _final_values(code: list[str]) -> dict[str, str]:
    """Right-hand side of each $wg assignment; the last one in file order wins."""
    values: dict[str, str] = {}
    for line in code:
        m = SETTING_ASSIGN.match(line.strip())
        if m:
            values[m.group(1)] = m.group(2).strip()
    return values


class Lr10Settings(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.code = _code_lines(PROD.read_text(encoding="utf-8"))
        cls.final = _final_values(cls.code)

    def test_lr10_final_values_and_rights_page_unset(self) -> None:
        for name, expected in LR10_FINAL_VALUES.items():
            with self.subTest(setting=name):
                self.assertEqual(self.final.get(name), expected)
        self.assertNotIn("$wgRightsPage", self.final)

    def test_getenv_names_are_cimwiki_only(self) -> None:
        names = GETENV_NAME.findall("\n".join(self.code))
        self.assertTrue(names and all(re.fullmatch(r"CIMWIKI_[A-Z0-9_]+", n) for n in names), names)

    def test_robots_exemption_is_set_once_after_the_namespaces_block(self) -> None:
        code = [line.strip() for line in self.code]
        self.assertEqual(code.count(EXEMPTION_LINE), 1)
        self.assertGreater(code.index(EXEMPTION_LINE), code.index(LAST_NAMESPACE_LINE))

    def test_each_lr10_name_is_one_plain_assignment_line(self) -> None:
        self.assertEqual(_lr10_name_problems(self.code), [])

    def test_no_globals_array_in_the_file(self) -> None:
        self.assertIsNone(GLOBALS_ACCESS.search(PROD.read_text(encoding="utf-8")))


class Lr10NamePlantedFixtures(unittest.TestCase):
    def setUp(self) -> None:
        self.code = _code_lines(PROD.read_text(encoding="utf-8"))

    def test_second_assignment_of_an_lr10_name_goes_red(self) -> None:
        self.assertIn("$wgShowDebug", _lr10_name_problems(self.code + ["$wgShowDebug = true;"]))

    def test_assignment_inside_a_block_goes_red(self) -> None:
        self.assertIn("$wgEnableEmail", _lr10_name_problems(self.code + ["if ( true ) { $wgEnableEmail = true; }"]))

    def test_two_assignments_on_one_line_go_red(self) -> None:
        line = "$wgEnableEmail = false; $wgEnableEmail = true;"
        self.assertIn("$wgEnableEmail", _lr10_name_problems(self.code + [line]))

    def test_read_of_an_lr10_name_goes_red(self) -> None:
        self.assertIn("$wgShowDebug", _lr10_name_problems(self.code + ["$cimwikiX = $wgShowDebug;"]))

    def test_globals_access_goes_red(self) -> None:
        self.assertIsNotNone(GLOBALS_ACCESS.search("$GLOBALS['wgShowDebug'] = true;"))
        self.assertIsNotNone(GLOBALS_ACCESS.search("$GLOBALS [ 'wgShowDebug' ] = true;"))

    def test_control_plain_assignment_passes(self) -> None:
        self.assertEqual(_lr10_name_problems(self.code + ["$cimwikiNote = 1;"]), [])


class GetenvPlantedFixtures(unittest.TestCase):
    def setUp(self) -> None:
        self.code = _code_lines(PROD.read_text(encoding="utf-8"))

    def test_every_getenv_in_the_prod_file_is_literal_or_the_loop_call(self) -> None:
        self.assertEqual(_getenv_problems(self.code), [])

    def test_control_literal_cimwiki_name_passes(self) -> None:
        self.assertEqual(_getenv_problems(["$wgSecretKey = getenv( 'CIMWIKI_SECRET_KEY' ) ?: '';"]), [])

    def test_variable_name_goes_red(self) -> None:
        self.assertEqual(_getenv_problems(["$x = getenv( $name );"]), ["$x = getenv( $name );"])

    def test_empty_call_goes_red(self) -> None:
        self.assertEqual(len(_getenv_problems(["$x = getenv();"])), 1)

    def test_bare_getenv_goes_red(self) -> None:
        self.assertEqual(len(_getenv_problems(["$x = array_map( 'getenv', $names );"])), 1)

    def test_concatenated_name_goes_red(self) -> None:
        self.assertEqual(len(_getenv_problems(["$x = getenv( 'CIMWIKI_' . $suffix );"])), 1)

    def test_non_cimwiki_literal_goes_red(self) -> None:
        self.assertEqual(len(_getenv_problems(["$x = getenv( 'HOME' );"])), 1)

    def test_duplicated_loop_call_goes_red(self) -> None:
        self.assertGreaterEqual(len(_getenv_problems(self.code + [LOOP_CALL])), 1)


if __name__ == "__main__":
    unittest.main()
