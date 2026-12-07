"""Static checks for the LR-13 anti-abuse block and the CAPTCHA block in the production settings.

The helpers (PROD, _code_lines, _group_state, _literal_problems, _literals and the containment
constants) are imported from tests/unit/test_prod_settings.py, not copied. Nothing here runs PHP
or touches a live stack.
"""

from __future__ import annotations

import re
import unittest

from tests.unit.test_prod_settings import (
    CONTAINMENT_RIGHTS,
    OPEN_GROUPS,
    PROD,
    _code_lines,
    _group_state,
    _literal_problems,
    _literals,
)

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
# Automation and staff groups that skip the captcha on API edits. They are set only inside the captcha block.
# Order matches the prod file. Each group is defined there. '*' and 'user' never appear here.
SKIPCAPTCHA_GROUPS = ("sync-bot", "import-bot", "feedback-bot", "ai-agent", "moderator", "trusted")
SKIPCAPTCHA_LINES = [f"$wgGroupPermissions['{group}']['skipcaptcha'] = true;" for group in SKIPCAPTCHA_GROUPS]
SKIPCAPTCHA_ASSIGN = re.compile(r"^\$wgGroupPermissions\[.+\]\['skipcaptcha'\]\s*=")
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

    def test_anti_abuse_block_adds_no_grant_except_skipcaptcha(self) -> None:
        # The only true grant in the block is skipcaptcha for the listed groups, inside the captcha block.
        block = _anti_abuse_block(self.prod)
        self.assertEqual([line for line in block if "$wgGrantPermissions" in line], [])
        grants = [line for line in block if re.search(r"\]\s*=\s*true;", line)]
        self.assertEqual(grants, SKIPCAPTCHA_LINES)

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
        # The title blacklist reads only the on-wiki MediaWiki:Titleblacklist page, never a remote source.
        self.assertIn("$wgTitleBlacklistSources = [ [ 'type' => 'localpage', 'src' => 'MediaWiki:Titleblacklist' ] ];", block)
        for line in block:
            with self.subTest(line=line):
                self.assertNotIn("http", line.lower())
        actions = next(line for line in block if line.startswith("$wgAbuseFilterActions"))
        for action in ("throttle", "block", "blockautopromote", "rangeblock", "degroup"):
            self.assertIn(f"'{action}' => false", actions)
            self.assertNotRegex(actions, rf"'{action}' => true")


CAPTCHA_IF = "if ( $cimwikiCaptchaQuestion !== '' && $cimwikiCaptchaAnswer !== '' ) {"
CAPTCHA_READ = re.compile(r"^\$cimwikiCaptcha(Question|Answer) = \(string\)getenv\( 'CIMWIKI_CAPTCHA_(QUESTION|ANSWER)' \);$")
CAPTCHA_LOADS = ("ConfirmEdit", "ConfirmEdit/QuestyCaptcha")
# Literals allowed inside the captcha block. Names, class, trigger keys and the skipcaptcha group names only;
# no question or answer value.
CAPTCHA_LITERALS = frozenset({
    "CIMWIKI_CAPTCHA_QUESTION", "CIMWIKI_CAPTCHA_ANSWER", "ConfirmEdit", "ConfirmEdit/QuestyCaptcha",
    "QuestyCaptcha", "question", "answer", "edit", "create", "sendemail", "addurl", "createaccount", "badlogin",
    "skipcaptcha", *SKIPCAPTCHA_GROUPS, "",
})


def _captcha_block(code: list[str]) -> list[str]:
    """The code lines from the captcha if-line to its closing brace at column zero. The block has no nested if."""
    start = code.index(CAPTCHA_IF)
    end = code.index("}", start)
    return code[start:end + 1]


def _skipcaptcha_problems(text: str) -> list[str]:
    """Ordered evaluation of skipcaptcha in a settings text. An empty list means the rule holds.

    The rule: '*' and 'user' never end true; each listed group ends true; every skipcaptcha
    assignment sits inside the captcha block, the only place the captcha is enabled.
    """
    code = [line.strip() for line in _code_lines(text)]
    state, problems = _group_state(code)
    start = code.index(CAPTCHA_IF)
    end = code.index("}", start)
    out = [f"cannot model: {line}" for line in problems]
    out += [f"{group} gets skipcaptcha" for group in OPEN_GROUPS if state.get((group, "skipcaptcha")) is True]
    out += [f"{group} does not end true" for group in SKIPCAPTCHA_GROUPS if state.get((group, "skipcaptcha")) is not True]
    out += [
        f"outside the captcha block: {line}"
        for index, line in enumerate(code)
        if SKIPCAPTCHA_ASSIGN.match(line) and not start <= index <= end
    ]
    return out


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

    def test_skipcaptcha_is_granted_to_each_listed_group_inside_the_captcha_block(self) -> None:
        block = _captcha_block(self.code)
        for line in SKIPCAPTCHA_LINES:
            with self.subTest(line=line):
                self.assertIn(line, block)

    def test_skipcaptcha_is_not_granted_to_star_or_user_anywhere(self) -> None:
        for group in OPEN_GROUPS:
            with self.subTest(group=group):
                self.assertEqual([line for line in self.code if f"['{group}']['skipcaptcha']" in line], [])
        state, _ = _group_state(self.code)
        for group in OPEN_GROUPS:
            with self.subTest(group=group):
                self.assertIsNot(state.get((group, "skipcaptcha")), True)

    def test_skipcaptcha_rules_hold_in_the_prod_file(self) -> None:
        self.assertEqual(_skipcaptcha_problems(self.prod), [])

    def test_containment_rights_stay_final_false_with_skipcaptcha(self) -> None:
        state, _ = _group_state(self.code)
        for pair in CONTAINMENT_RIGHTS:
            with self.subTest(pair=pair):
                self.assertIs(state.get(pair), False)


class SkipCaptchaPlanted(unittest.TestCase):
    # Each planted line is appended to the prod file and must turn the ordered evaluation red.
    @classmethod
    def setUpClass(cls) -> None:
        cls.prod = PROD.read_text(encoding="utf-8")

    def test_star_grant_goes_red(self) -> None:
        failures = _skipcaptcha_problems(self.prod + "$wgGroupPermissions['*']['skipcaptcha'] = true;\n")
        self.assertIn("* gets skipcaptcha", failures)

    def test_user_grant_goes_red(self) -> None:
        failures = _skipcaptcha_problems(self.prod + "$wgGroupPermissions['user']['skipcaptcha'] = true;\n")
        self.assertIn("user gets skipcaptcha", failures)

    def test_grant_after_the_captcha_block_goes_red(self) -> None:
        failures = _skipcaptcha_problems(self.prod + "$wgGroupPermissions['sync-bot']['skipcaptcha'] = true;\n")
        self.assertTrue(any(f.startswith("outside the captcha block:") for f in failures), failures)

    def test_later_false_for_a_listed_group_goes_red(self) -> None:
        failures = _skipcaptcha_problems(self.prod + "$wgGroupPermissions['ai-agent']['skipcaptcha'] = false;\n")
        self.assertIn("ai-agent does not end true", failures)

    def test_variable_key_grant_goes_red(self) -> None:
        failures = _skipcaptcha_problems(self.prod + "$wgGroupPermissions[$cimwikiGroup]['skipcaptcha'] = true;\n")
        self.assertTrue(any(f.startswith("cannot model:") for f in failures), failures)

    def test_a_star_grant_leaves_the_containment_rights_false(self) -> None:
        state, _ = _group_state(_code_lines(self.prod + "$wgGroupPermissions['*']['skipcaptcha'] = true;\n"))
        for pair in CONTAINMENT_RIGHTS:
            with self.subTest(pair=pair):
                self.assertIs(state.get(pair), False)


if __name__ == "__main__":
    unittest.main()
