"""Static checks for the article-type layout pages in docs/style/types/ (LR-51p, spec tests 1 to 3). No network.

Test 1: every type page has the nine sections, in order. Test 2: each example sidecar passes
wikilib.page_files.parse_sidecar and its example file name maps to the sidecar title through
title_from_parts. Test 3: status labels, tiers, fuzzy label spellings and template names are
checked against docs/style/labels.md and the LR-52 interface. Reverting one heading, or
changing one tier spelling, makes the named test fail.
"""

from __future__ import annotations

import difflib
import json
import re
import unittest
from pathlib import Path

from wikilib.page_files import PageRefused, parse_sidecar, title_from_parts
from wikilib.publisher import PST_MARKERS

ROOT = Path(__file__).resolve().parents[2]
TYPES = ROOT / "docs" / "style" / "types"
LABELS = ROOT / "docs" / "style" / "labels.md"
HEADINGS = (
    "Purpose and namespace",
    "Title rule",
    "Page status label",
    "Allowed tiers and citations",
    "Infobox",
    "Provenance and notice calls",
    "Section skeleton",
    "Worked example",
    "Drafter don'ts",
)
LR52_TEMPLATES = frozenset({"AI-drafted", "Provenance"})
# Labels each pilot page may carry (owner rulings D-51a to D-51d).
EXPECTED = {
    "policy-and-help.md": {"status": {"Current development"}, "tiers": set()},
    "game-system.md": {
        "status": {"Cimmeria reconstruction", "Current development"},
        "tiers": {"Emulator behaviour", "Seed data"},
    },
}
TEMPLATE_CALL = re.compile(r"\{\{\s*([^|{}\n]+?)\s*(?=\||\}\})")
PROVENANCE_ARG = re.compile(r"\{\{Provenance\|(status|tier)=([^|{}\n]*)")
INFOBOX_CALL = re.compile(r"\{\{Infobox/[^{}\n]*\}\}")
# Infobox status= takes a page status label; evidence= takes a tier label (see game-system.md, policy-and-help.md).
INFOBOX_ARG = re.compile(r"\|(status|evidence)=([^|{}\n]*)")
# Every named argument of every template call, in prose and fenced blocks alike.
TEMPLATE_BODY = re.compile(r"\{\{([^{}\n]*)\}\}")
JSON_LABEL = re.compile(r'"(?:status|tier|evidence)"\s*:\s*"([^"\n]*)"')
COMMIT_ARG = re.compile(r"commit=([^|{}\n]*)")
HEX40 = re.compile(r"[0-9a-f]{40}")
# Placeholders in interface-form text, such as status=... or status=<label>. They name a slot, not a label.
PLACEHOLDER = re.compile(r"\.\.\.|<[^<>]*>")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _type_pages() -> list[Path]:
    return sorted(p for p in TYPES.glob("*.md") if p.name != "README.md")


def _labels() -> tuple[frozenset[str], frozenset[str]]:
    """(tier labels, page status labels) read from the exact table text in labels.md."""
    text = _read(LABELS)
    tiers = frozenset(re.findall(r"^\| \d \| ([^|]+?) \|", text, re.M))
    status_part = text.split("## Page status labels", 1)[1].split("\n## ", 1)[0]
    status = frozenset(re.findall(r"^\| ([^|]+?) \| ", status_part, re.M)) - {"Label"}
    return tiers, status


def _sections(text: str) -> dict[str, str]:
    """Body of each numbered '## n. Name' section, keyed by name."""
    found = list(re.finditer(r"^## (\d+)\. (.+?)\s*$", text, re.M))
    out: dict[str, str] = {}
    for i, match in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(text)
        out[match.group(2)] = text[match.end():end]
    return out


def _fenced(text: str, lang: str) -> list[str]:
    return re.findall(r"^```" + lang + r"\n(.*?)^```\s*$", text, re.M | re.S)


def _spans(text: str) -> list[str]:
    return re.findall(r"`([^`\n]+)`", text)


def _label_candidates(text: str) -> list[str]:
    """Label-like values in a page: backtick spans, status/tier/evidence arguments of template calls, and JSON labels.

    Covers prose and fenced code blocks alike, so a misspelling inside a worked example is caught too.
    """
    values = [value for body in TEMPLATE_BODY.findall(text) for value in _named_values(body)]
    return _spans(text) + values + JSON_LABEL.findall(text)


def _named_values(body: str) -> list[str]:
    """Values of the key=value arguments in one template body such as 'Infobox/X|status=A|evidence=B'."""
    out = []
    for arg in body.split("|")[1:]:
        key, sep, value = arg.partition("=")
        if sep and key.strip() in ("status", "tier", "evidence"):
            out.append(value.strip())
    return out


class TypeHeadings(unittest.TestCase):
    def test_every_type_page_has_nine_sections_in_order(self):
        pages = _type_pages()
        self.assertGreaterEqual(len(pages), 2)
        expected = [f"## {n}. {name}" for n, name in enumerate(HEADINGS, start=1)]
        for page in pages:
            with self.subTest(page=page.name):
                found = re.findall(r"^## .+$", _read(page), re.M)
                self.assertEqual(found, expected)

    def test_every_type_page_is_listed_in_expected_table(self):
        self.assertEqual({p.name for p in _type_pages()}, set(EXPECTED))


class TypeExamples(unittest.TestCase):
    def test_example_sidecars_parse_and_map_to_the_example_title(self):
        for page in _type_pages():
            with self.subTest(page=page.name):
                sec = _sections(_read(page))["Worked example"]
                file_m = re.search(r"^File: `pages/([^`]+)\.wiki`", sec, re.M)
                self.assertIsNotNone(file_m)
                parts = tuple(file_m.group(1).split("/"))
                parts = parts[:-1] + (parts[-1] + ".wiki",)
                blocks = _fenced(sec, "json")
                self.assertEqual(len(blocks), 1)
                try:
                    sidecar = parse_sidecar(json.loads(blocks[0]))
                except PageRefused as err:
                    self.fail(f"sidecar refused: {err.reason}")
                self.assertEqual(title_from_parts(parts), sidecar.title)
                tiers = {src["tier"] for src in sidecar.sources}
                self.assertTrue(tiers <= EXPECTED[page.name]["tiers"])

    def test_example_wikitext_carries_no_pst_marker(self):
        for page in _type_pages():
            with self.subTest(page=page.name):
                sec = _sections(_read(page))["Worked example"]
                blocks = _fenced(sec, "wikitext")
                self.assertEqual(len(blocks), 1)
                for marker in PST_MARKERS:
                    self.assertNotIn(marker, blocks[0])

    def test_example_commit_arguments_are_40_hex(self):
        for page in _type_pages():
            with self.subTest(page=page.name):
                block = _fenced(_sections(_read(page))["Worked example"], "wikitext")[0]
                for value in COMMIT_ARG.findall(block):
                    self.assertRegex(value, HEX40)


class LabelsAndTemplates(unittest.TestCase):
    def test_labels_md_has_five_tiers_and_four_status_labels(self):
        tiers, status = _labels()
        self.assertEqual(len(tiers), 5)
        self.assertEqual(len(status), 4)

    def test_no_label_is_misspelled_in_a_type_page(self):
        tiers, status = _labels()
        known = tiers | status
        for page in _type_pages():
            with self.subTest(page=page.name):
                bad = []
                for span in _label_candidates(_read(page)):
                    if span in known or PLACEHOLDER.fullmatch(span):
                        continue
                    near = difflib.get_close_matches(span, sorted(known), n=1, cutoff=0.8)
                    if near:
                        bad.append(f"{span!r} is not the label {near[0]!r}")
                self.assertEqual(bad, [])

    def test_status_and_tier_labels_match_the_expected_sets(self):
        tiers, status = _labels()
        for page in _type_pages():
            with self.subTest(page=page.name):
                sections = _sections(_read(page))
                spans = set(_spans(sections["Page status label"]))
                self.assertEqual(spans & status, EXPECTED[page.name]["status"])
                spans = set(_spans(sections["Allowed tiers and citations"]))
                self.assertEqual(spans & tiers, EXPECTED[page.name]["tiers"])

    def test_template_names_are_interface_names(self):
        for page in _type_pages():
            with self.subTest(page=page.name):
                text = _read(page)
                declared = set(re.findall(r"`(Infobox/[^`]+)`", _sections(text)["Infobox"]))
                names = {m.group(1) for m in TEMPLATE_CALL.finditer(text)}
                self.assertTrue(names <= LR52_TEMPLATES | declared, names - LR52_TEMPLATES - declared)

    def test_provenance_values_are_exact_labels(self):
        tiers, status = _labels()
        for page in _type_pages():
            with self.subTest(page=page.name):
                for kind, value in PROVENANCE_ARG.findall(_read(page)):
                    if PLACEHOLDER.fullmatch(value):
                        continue
                    allowed = status if kind == "status" else tiers
                    self.assertIn(value, allowed)

    def test_infobox_values_are_exact_labels(self):
        tiers, status = _labels()
        allowed = {"status": status, "evidence": tiers}
        checked = 0
        for page in _type_pages():
            with self.subTest(page=page.name):
                for call in INFOBOX_CALL.findall(_read(page)):
                    for kind, value in INFOBOX_ARG.findall(call):
                        if PLACEHOLDER.fullmatch(value):
                            continue
                        checked += 1
                        self.assertIn(value, allowed[kind])
        self.assertGreater(checked, 0)


class TypeSize(unittest.TestCase):
    def test_each_page_is_under_the_soft_cap(self):
        for page in [*_type_pages(), TYPES / "README.md"]:
            with self.subTest(page=page.name):
                self.assertLess(len(_read(page).splitlines()), 500)


if __name__ == "__main__":
    unittest.main()
