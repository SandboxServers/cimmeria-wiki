"""Static checks for the LR-13 anti-abuse block and the CAPTCHA block in the production settings.

The helpers (PROD, _code_lines, _literals, _literal_problems) are imported from
tests/unit/test_prod_settings.py, not copied. Nothing here runs PHP or touches a live stack.
"""

from __future__ import annotations

import re
import unittest

from tests.unit.test_prod_settings import PROD, _code_lines, _group_state, _literal_problems, _literals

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




class AntiAbuseStatic(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.prod = PROD.read_text(encoding="utf-8")
        cls.code = _code_lines(cls.prod)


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
