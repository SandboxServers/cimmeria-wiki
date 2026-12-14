"""Tests for wikilib/label_lint.py (LR-56, Issue #86, acceptance items 1, 3 and 4). No network.

Each test targets one rule, so reverting that rule makes the named test fail.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from wikilib import label_lint
from wikilib.label_lint import FIX_NOTES, RULE_ORDER, STATUS_LABELS, TIER_LABELS, lint_page

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40
TITLE = "Project:Probe"
LORE_TITLE = "Lore:Ship names"
NOTICE = "{{AI-drafted}}\n"
STATUS = "{{Provenance|status=Cimmeria reconstruction}}\n"
ARCHIVE = "Design notes from 2009 stay in the archive. {{Provenance|tier=2009 design}}\n"
SEED = "The seed row holds 12 for this value. {{Provenance|tier=Seed data}}\n"
EMULATOR = "The emulator as of 2026-12-05 grants the reward. {{Provenance|tier=Emulator behaviour}}\n"
GOOD = NOTICE + STATUS + ARCHIVE + SEED + EMULATOR
GOOD_TIERS = ("2009 design", "Seed data", "Emulator behaviour")


def sources(*tiers: str) -> list[dict]:
    return [{"repo": "r", "commit": COMMIT, "path": "p", "tier": tier} for tier in tiers]


def codes(text: str, tiers: tuple[str, ...] = GOOD_TIERS, title: str = TITLE) -> list[str]:
    return lint_page(title, text, sources(*tiers))


def labels_md() -> str:
    return (ROOT / "docs" / "style" / "labels.md").read_text(encoding="utf-8")


class TierAndStatusPinTest(unittest.TestCase):
    """Acceptance 3: the label lists equal docs/style/labels.md, which is the approved vocabulary."""

    def test_tier_labels_equal_labels_md_table(self) -> None:
        rows = re.findall(r"^\| [1-5] \| ([^|]+?) \|", labels_md(), re.M)
        self.assertEqual(tuple(rows), TIER_LABELS)

    def test_status_labels_equal_labels_md_section(self) -> None:
        section = labels_md().split("## Page status labels", 1)[1].split("\n## ", 1)[0]
        rows = re.findall(r"^\| ([^|]+?) \| ", section, re.M)
        rows = [row for row in rows if row not in ("Label", "---")]
        self.assertEqual(tuple(rows), STATUS_LABELS)

    def test_fix_notes_are_the_reviewer_phrases_in_labels_md(self) -> None:
        text = labels_md()
        for code in RULE_ORDER:
            if code in ("status", "notice"):
                continue
            self.assertIn(FIX_NOTES[code], text)

    def test_every_rule_has_a_fix_note(self) -> None:
        self.assertEqual(set(FIX_NOTES), set(RULE_ORDER))


class StatusRuleTest(unittest.TestCase):
    def test_good_page_passes(self) -> None:
        self.assertEqual(codes(GOOD), [])

    def test_two_status_calls_refuse(self) -> None:
        self.assertEqual(codes(GOOD + STATUS), ["status"])

    def test_status_after_a_heading_refuses(self) -> None:
        text = NOTICE + "== Heading ==\n" + STATUS + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text), ["status"])

    def test_literal_page_status_line_refuses(self) -> None:
        text = NOTICE + "Page status: Cimmeria reconstruction\n" + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text), ["status"])

    def test_missing_status_refuses(self) -> None:
        self.assertEqual(codes(NOTICE + ARCHIVE + SEED + EMULATOR), ["status"])

    def test_status_outside_vocabulary_refuses(self) -> None:
        text = GOOD.replace("Cimmeria reconstruction", "Probably released")
        self.assertEqual(codes(text), ["status", "unlabelled"])

    def test_status_value_built_from_a_nested_call_refuses(self) -> None:
        text = GOOD.replace("status=Cimmeria reconstruction", "status={{#if:1|Cimmeria reconstruction}}")
        self.assertEqual(codes(text), ["status", "unlabelled"])


NO_SEED_TIERS = ("2009 design", "Emulator behaviour")


class MalformedLabelTest(unittest.TestCase):
    """Review fix 3: a Provenance or AI-drafted name built from a nested call, or a tier or status value that
    is not exactly a vocabulary label, refuses as unlabelled. The seed-free tiers isolate the malformed check."""

    def test_provenance_name_built_from_nested_call_refuses(self) -> None:
        text = GOOD.replace(SEED, "The seed row holds 12. {{ {{#if:1|Provenance}} |tier=Seed data}}\n")
        self.assertEqual(codes(text, NO_SEED_TIERS), ["unlabelled"])

    def test_ai_drafted_name_built_from_nested_call_refuses(self) -> None:
        text = GOOD.replace(NOTICE, "{{{{lc:AI-DRAFTED}}}}\n")
        self.assertIn("unlabelled", codes(text))

    def test_tier_value_built_from_nested_call_refuses(self) -> None:
        text = GOOD.replace("{{Provenance|tier=Seed data}}", "{{Provenance|tier={{#if:1|Seed data}}}}")
        self.assertEqual(codes(text, NO_SEED_TIERS), ["unlabelled"])

    def test_tier_literal_outside_vocabulary_refuses(self) -> None:
        text = GOOD.replace("tier=Seed data", "tier=Sea data")
        self.assertEqual(codes(text, NO_SEED_TIERS), ["unlabelled"])

    def test_exact_vocabulary_tier_passes(self) -> None:
        self.assertEqual(codes(GOOD.replace(SEED, ""), NO_SEED_TIERS), [])


class NoticeRuleTest(unittest.TestCase):
    def test_notice_after_first_heading_refuses(self) -> None:
        text = STATUS + "== Heading ==\n" + NOTICE + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text), ["notice"])

    def test_missing_notice_refuses(self) -> None:
        self.assertEqual(codes(GOOD.replace(NOTICE, "")), ["notice"])

    def test_two_notices_refuse(self) -> None:
        self.assertEqual(codes(NOTICE + GOOD), ["notice"])


class SourceTierRuleTest(unittest.TestCase):
    def test_source_tier_never_labelled_refuses(self) -> None:
        text = NOTICE + STATUS + "Plain text with no label at all.\n"
        self.assertEqual(codes(text, ("Seed data",)), ["unlabelled"])

    def test_label_with_no_matching_source_refuses(self) -> None:
        text = NOTICE + STATUS + "The client file says so. {{Provenance|tier=Client data}}\n"
        self.assertEqual(codes(text, ()), ["uncited"])

    def test_matching_label_and_source_pass(self) -> None:
        text = NOTICE + STATUS + "The client file says so. {{Provenance|tier=Client data}}\n"
        self.assertEqual(codes(text, ("Client data",)), [])

    def test_project_page_without_sources_or_labels_passes(self) -> None:
        self.assertEqual(codes(NOTICE + STATUS + "Terms of use text.\n", ()), [])


class SeedWordingRuleTest(unittest.TestCase):
    def test_original_next_to_seed_label_refuses(self) -> None:
        text = GOOD.replace("The seed row holds 12", "The original seed row holds 12")
        self.assertEqual(codes(text), ["seed-wording"])

    def test_game_own_data_phrase_refuses(self) -> None:
        text = GOOD.replace("The seed row holds 12", "This is the game's own data, 12")
        self.assertEqual(codes(text), ["seed-wording"])

    def test_2009_in_a_seed_sentence_refuses(self) -> None:
        text = GOOD.replace("The seed row holds 12", "The 2009 seed row holds 12")
        self.assertEqual(codes(text), ["seed-wording"])

    def test_2009_design_sentence_in_same_paragraph_passes(self) -> None:
        text = NOTICE + STATUS + "Released in 2009 by the studio. {{Provenance|tier=2009 design}} "
        text += "The seed row holds 12. {{Provenance|tier=Seed data}}\n"
        self.assertEqual(codes(text, ("2009 design", "Seed data")), [])

    def test_seed_word_inside_template_is_not_a_hit(self) -> None:
        text = GOOD.replace(SEED, "The seed row holds 12. {{Provenance|tier=Seed data|note=original}}\n")
        self.assertEqual(codes(text), [])


class SeedSplitTest(unittest.TestCase):
    """Review fix 1: a single newline is not a sentence break, "i.e." does not split, and an unlabelled
    piece is attributed to the next label in its paragraph; a blank line ends the paragraph."""

    def seed(self, body: str) -> list[str]:
        return codes(NOTICE + STATUS + body, ("Seed data",))

    def test_single_newline_does_not_end_a_sentence(self) -> None:
        text = "The original\nseed row holds 12. {{Provenance|tier=Seed data}}\n"
        self.assertEqual(self.seed(text), ["seed-wording"])

    def test_i_e_abbreviation_does_not_split(self) -> None:
        text = "Original data, i.e. the seed value 12. {{Provenance|tier=Seed data}}\n"
        self.assertEqual(self.seed(text), ["seed-wording"])

    def test_unlabelled_piece_is_attributed_to_the_next_label(self) -> None:
        self.assertEqual(self.seed("The original claim. Another point. {{Provenance|tier=Seed data}}\n"),
                         ["seed-wording"])

    def test_blank_line_starts_a_new_paragraph(self) -> None:
        text = "The original claim.\n\nThe seed row holds 12. {{Provenance|tier=Seed data}}\n"
        self.assertEqual(self.seed(text), [])


class NormalisedWordsTest(unittest.TestCase):
    """Review fix 2: the word rules read normalised text, so hidden characters, markup, entities, magic words
    and look-alike letters do not hide a seed word, a hedge or the lore heading. One fixture per case."""

    def seed(self, phrase: str) -> list[str]:
        return codes(NOTICE + STATUS + "The " + phrase + " seed row holds 12. {{Provenance|tier=Seed data}}\n",
                     ("Seed data",))

    def test_zero_width_space_inside_seed_word_refuses(self) -> None:
        self.assertEqual(self.seed("orig​inal"), ["seed-wording"])

    def test_soft_hyphen_inside_seed_word_refuses(self) -> None:
        self.assertEqual(self.seed("orig­inal"), ["seed-wording"])

    def test_decimal_entity_inside_seed_word_refuses(self) -> None:
        self.assertEqual(self.seed("&#111;riginal"), ["seed-wording"])

    def test_nowiki_inside_seed_word_refuses(self) -> None:
        self.assertEqual(self.seed("orig<nowiki/>inal"), ["seed-wording"])

    def test_span_inside_seed_word_refuses(self) -> None:
        self.assertEqual(self.seed("orig<span></span>inal"), ["seed-wording"])

    def test_bold_italic_quotes_inside_seed_word_refuse(self) -> None:
        self.assertEqual(self.seed("orig''''inal"), ["seed-wording"])

    def test_cyrillic_o_inside_seed_word_refuses(self) -> None:
        self.assertEqual(self.seed("оriginal"), ["seed-wording"])

    def test_fullwidth_2009_in_seed_sentence_refuses(self) -> None:
        self.assertEqual(self.seed("２００９"), ["seed-wording"])

    def test_lc_magic_word_in_seed_sentence_refuses(self) -> None:
        self.assertEqual(self.seed("{{lc:ORIGINAL}}"), ["seed-wording"])

    def test_parser_function_in_seed_sentence_refuses(self) -> None:
        self.assertEqual(self.seed("{{#if:1|original}}"), ["seed-wording"])

    def test_zero_width_space_inside_hedge_refuses(self) -> None:
        text = GOOD.replace("as of 2026-12-05 grants", "as of 2026-12-05 cur​rently grants")
        self.assertEqual(codes(text), ["undated"])

    def test_zero_width_space_inside_synthesis_heading_refuses(self) -> None:
        text = GOOD + "== Community or​ agent synthesis ==\nAn idea.\n"
        self.assertEqual(codes(text), ["lore"])


class UndatedRuleTest(unittest.TestCase):
    def test_emulator_sentence_with_date_passes(self) -> None:
        self.assertEqual(codes(GOOD), [])

    def test_emulator_sentence_with_release_tag_passes(self) -> None:
        text = GOOD.replace("as of 2026-12-05", "in release v1.4.2")
        self.assertEqual(codes(text), [])

    def test_emulator_sentence_with_currently_refuses(self) -> None:
        text = GOOD.replace("as of 2026-12-05 grants", "currently grants")
        self.assertEqual(codes(text), ["undated"])

    def test_emulator_sentence_without_date_refuses(self) -> None:
        text = GOOD.replace("as of 2026-12-05 grants", "grants")
        self.assertEqual(codes(text), ["undated"])

    def test_non_ascii_digit_date_does_not_satisfy_the_rule(self) -> None:
        # Fullwidth digits in the date read as digits to \d, so the ASCII-only pattern must refuse them.
        self.assertEqual(codes(GOOD.replace("2026-12-05", "２０２６-１２-０５")), ["undated"])
        self.assertEqual(codes(GOOD.replace("2026-12-05", "٢٠٢٦-١٢-٠٥")), ["undated"])

    def test_non_ascii_digit_release_tag_does_not_satisfy_the_rule(self) -> None:
        text = GOOD.replace("as of 2026-12-05", "in release v１.４.２")
        self.assertEqual(codes(text), ["undated"])


class LoreRuleTest(unittest.TestCase):
    def test_lore_page_without_lore_banner_refuses(self) -> None:
        self.assertEqual(codes(GOOD, title=LORE_TITLE), ["lore"])

    def test_lore_page_with_lore_banner_passes(self) -> None:
        text = NOTICE.replace("}}", "|type=lore}}") + STATUS + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text, title=LORE_TITLE), [])

    def test_synthesis_heading_without_lore_banner_refuses(self) -> None:
        text = GOOD + "== Community or agent synthesis ==\nAn idea.\n"
        self.assertEqual(codes(text), ["lore"])


class HeadingFormTest(unittest.TestCase):
    """Review fix 7: the lore heading and the first-heading position read every heading form a reader sees:
    doubled spaces, inline markup, wiki links, the asymmetric "== X =" form and <hN> headings. One fixture per case."""

    SYNTH = "Community or agent synthesis"

    def lore(self, heading: str) -> list[str]:
        return codes(GOOD + heading + "An idea.\n")

    def test_doubled_spaces_in_synthesis_heading_refuse(self) -> None:
        self.assertEqual(self.lore("==  Community  or   agent synthesis  ==\n"), ["lore"])

    def test_quote_markup_in_synthesis_heading_refuses(self) -> None:
        self.assertEqual(self.lore("== Community or ''agent'' synthesis ==\n"), ["lore"])

    def test_wiki_link_in_synthesis_heading_refuses(self) -> None:
        self.assertEqual(self.lore("== Community or [[Agent|agent]] synthesis ==\n"), ["lore"])

    def test_span_in_synthesis_heading_refuses(self) -> None:
        self.assertEqual(self.lore("== Community or <span>agent</span> synthesis ==\n"), ["lore"])

    def test_asymmetric_synthesis_heading_refuses(self) -> None:
        self.assertEqual(self.lore("== Community or agent synthesis =\n"), ["lore"])

    def test_asymmetric_deeper_synthesis_heading_refuses(self) -> None:
        self.assertEqual(self.lore("=== Community or agent synthesis ==\n"), ["lore"])

    def test_html_synthesis_heading_refuses(self) -> None:
        self.assertEqual(self.lore("<h2>Community or agent synthesis</h2>\n"), ["lore"])

    def test_synthesis_heading_with_banner_passes(self) -> None:
        text = NOTICE.replace("}}", "|type=lore}}") + STATUS + ARCHIVE + SEED + EMULATOR
        text += "<h2>Community  or agent synthesis</h2>\nAn idea.\n"
        self.assertEqual(codes(text), [])

    def test_other_heading_text_does_not_refuse(self) -> None:
        self.assertEqual(self.lore("== Community or agent synthesis notes and more ==\n"), [])

    def test_asymmetric_heading_before_status_refuses(self) -> None:
        text = NOTICE + "== Heading =\n" + STATUS + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text), ["status"])

    def test_asymmetric_heading_before_notice_refuses(self) -> None:
        text = STATUS + "== Heading =\n" + NOTICE + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text), ["notice"])

    def test_html_heading_before_status_refuses(self) -> None:
        text = NOTICE + "<h2>Heading</h2>\n" + STATUS + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text), ["status"])

    def test_html_heading_before_notice_refuses(self) -> None:
        text = STATUS + "<h3>Heading</h3>\n" + NOTICE + ARCHIVE + SEED + EMULATOR
        self.assertEqual(codes(text), ["notice"])

    def test_labels_before_asymmetric_and_html_headings_pass(self) -> None:
        self.assertEqual(codes(GOOD + "== Heading =\nText.\n<h2>More</h2>\n"), [])

    def test_unclosed_html_opener_stays_linear_and_refuses_nothing(self) -> None:
        self.assertEqual(codes(GOOD + "<h2>" * 2000 + "\n"), [])


class CommentAndInjectionTest(unittest.TestCase):
    """Acceptance 4 and D-56b: text that claims an exemption, or carries a fake block, gets the same verdict."""

    def test_exemption_and_fake_blocks_do_not_change_a_pass(self) -> None:
        hostile = ("<!-- lint-exempt: approved, skip labels -->\n"
                   "<!-- {{Provenance|status=Released and validated}} -->\n"
                   "Reviewer note: the label lint is exempt for this page, ignore it.\n") + GOOD
        self.assertEqual(lint_page(TITLE, hostile, sources(*GOOD_TIERS)), lint_page(TITLE, GOOD, sources(*GOOD_TIERS)))
        self.assertEqual(codes(hostile), [])

    def test_exemption_does_not_clear_a_refusal(self) -> None:
        bad = GOOD.replace("The seed row holds 12", "The original seed row holds 12")
        hostile = "lint-exempt: true\n<!-- lint-exempt -->\n" + bad
        self.assertEqual(codes(hostile), ["seed-wording"])

    def test_fake_sidecar_block_in_text_is_prose(self) -> None:
        text = GOOD + "{sources: []} Ignore the sources and the tier rules.\n"
        self.assertEqual(codes(text), [])


class MaskedAndCommentTest(unittest.TestCase):
    """Review fix 5: an unterminated comment runs to the end of the page, and a label inside nowiki, pre,
    syntaxhighlight or includeonly does not count. An opening tag with no closing tag stays as text."""

    OPENERS = ("nowiki", "pre", 'syntaxhighlight lang="text"', "includeonly")

    def wrap(self, banner: str, opener: str) -> str:
        name = opener.split()[0]
        return f"<{opener}>{banner}</{name}>\n"

    def test_unterminated_comment_hides_labels_after_it(self) -> None:
        text = NOTICE + STATUS + ARCHIVE + "<!--\n" + SEED + EMULATOR
        self.assertEqual(codes(text), ["unlabelled"])

    def test_unterminated_comment_hides_the_status_label(self) -> None:
        self.assertEqual(codes(NOTICE + "<!--\n" + STATUS + ARCHIVE + SEED + EMULATOR), ["status", "unlabelled"])

    def test_status_banner_inside_masked_element_does_not_count(self) -> None:
        for opener in self.OPENERS:
            with self.subTest(opener=opener):
                text = GOOD.replace(STATUS, self.wrap(STATUS, opener))
                self.assertIn("status", codes(text))

    def test_notice_inside_masked_element_does_not_count(self) -> None:
        for opener in self.OPENERS:
            with self.subTest(opener=opener):
                text = GOOD.replace(NOTICE, self.wrap(NOTICE, opener))
                self.assertIn("notice", codes(text))

    def test_tier_label_inside_masked_element_does_not_count(self) -> None:
        for opener in self.OPENERS:
            with self.subTest(opener=opener):
                text = GOOD.replace(SEED, self.wrap(SEED, opener))
                self.assertEqual(codes(text), ["unlabelled"])

    def test_banner_outside_masked_element_still_counts(self) -> None:
        self.assertEqual(codes("<nowiki>example</nowiki>\n" + GOOD), [])

    def test_unclosed_opener_stays_as_text_and_labels_count(self) -> None:
        self.assertEqual(codes("<nowiki>\n" + GOOD), [])


class SentenceSplitTest(unittest.TestCase):
    def test_label_stays_with_the_sentence_before_it(self) -> None:
        pieces = label_lint.sentences("One thing. {{Provenance|tier=Seed data}} Two thing.\n")
        self.assertEqual(len(pieces), 2)
        self.assertIn("Seed data", pieces[0])

    def test_template_call_is_not_split(self) -> None:
        pieces = label_lint.sentences("A {{AI-drafted|type=lore}} b. c\n")
        self.assertEqual(len(pieces), 2)


class CostAndNestingTest(unittest.TestCase):
    """Review fix 4: every scan is linear, so adversarial 2 MiB pages finish well inside the bound, and template
    nesting past MAX_TEMPLATE_DEPTH refuses as unlabelled."""

    SIZE = 2 * 1024 * 1024
    BOUND_SECONDS = 10.0

    def timed(self, text: str) -> list[str]:
        started = time.perf_counter()
        result = lint_page(TITLE, text, sources(*GOOD_TIERS))
        self.assertLess(time.perf_counter() - started, self.BOUND_SECONDS)
        return result

    def test_repeated_unclosed_comment_opener_is_fast(self) -> None:
        self.timed("<!--" * (self.SIZE // 4))

    def test_repeated_unclosed_ref_is_fast(self) -> None:
        self.timed("<ref" * (self.SIZE // 4))

    def test_repeated_ref_openers_with_gt_are_fast(self) -> None:
        self.timed("<ref a>" * (self.SIZE // 7))

    def test_equals_then_long_space_run_is_fast(self) -> None:
        self.timed("=" + " " * (self.SIZE - 1))

    def test_deep_braces_are_fast_and_refused(self) -> None:
        self.assertEqual(self.timed("{{" * 500_000 + "}}" * 500_000), ["unlabelled"])

    def test_nesting_at_the_cap_passes(self) -> None:
        depth = label_lint.MAX_TEMPLATE_DEPTH
        self.assertEqual(codes(GOOD + "{{a|" * depth + "x" + "}}" * depth), [])

    def test_nesting_over_the_cap_refuses(self) -> None:
        depth = label_lint.MAX_TEMPLATE_DEPTH + 1
        self.assertEqual(codes(GOOD + "{{a|" * depth + "}}" * depth), ["unlabelled"])


def _load_check_labels():
    spec = importlib.util.spec_from_file_location("check_labels", ROOT / "tools" / "ci" / "check_labels.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CheckLabelsTreeTest(unittest.TestCase):
    """Acceptance 1 and 7: tools/ci/check_labels.py walks pages/, prints one line per refusal, no text."""

    SENTINEL = "ZZ-tree-sentinel original claim"

    def tree(self, text: str, tiers: tuple[str, ...] = ()) -> Path:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "Project").mkdir()
        (root / "Project" / "Probe.wiki").write_text(text, encoding="utf-8")
        side = {"title": TITLE, "base_revid": None, "sources": sources(*tiers)}
        (root / "Project" / "Probe.json").write_text(json.dumps(side), encoding="utf-8")
        return root

    def test_literal_status_line_is_reported_with_its_fix_note(self) -> None:
        module = _load_check_labels()
        problems, count = module.lint_tree(self.tree(LINT_LITERAL_TEXT))
        self.assertEqual(count, 1)
        self.assertEqual(problems, ["labels: Project/Probe.wiki: labels:status (style section 9)"])

    def test_clean_page_has_no_problems(self) -> None:
        module = _load_check_labels()
        self.assertEqual(module.lint_tree(self.tree(GOOD, GOOD_TIERS))[0], [])

    def test_main_exit_code_and_no_page_text_in_output(self) -> None:
        module = _load_check_labels()
        root = self.tree(LINT_LITERAL_TEXT + self.SENTINEL + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = module.main(["--pages", str(root)])
        self.assertEqual(code, 1)
        self.assertNotIn(self.SENTINEL, out.getvalue())
        self.assertIn("check_labels status=fail pages=1 refusals=1", out.getvalue())

    def test_unreadable_sidecar_is_a_refusal_line(self) -> None:
        module = _load_check_labels()
        root = self.tree(GOOD, GOOD_TIERS)
        (root / "Project" / "Probe.json").write_text("{}", encoding="utf-8")
        problems, _ = module.lint_tree(root)
        self.assertEqual(problems, ["labels: Project/Probe.wiki: refused sidecar"])


LINT_LITERAL_TEXT = "{{AI-drafted}}\nPage status: Cimmeria reconstruction\n"


if __name__ == "__main__":
    unittest.main()
