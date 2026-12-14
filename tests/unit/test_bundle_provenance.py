"""Static checks for the LR-52 provenance bundle: bundle/Module/Provenance.lua and the templates
bundle/Template/Provenance.wikitext and bundle/Template/AI-drafted.wikitext.

No Lua runner exists (D-52c), so these tests read the source text only. The Lua behaviour is
checked by the Scribunto render tests in tests/contract/test_bundle_provenance.py. The Python
rule below states what the Lua must do; the tests pin the Lua text to that statement.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LUA = ROOT / "bundle" / "Module" / "Provenance.lua"
PROV_TPL = ROOT / "bundle" / "Template" / "Provenance.wikitext"
AI_TPL = ROOT / "bundle" / "Template" / "AI-drafted.wikitext"
LABELS_MD = ROOT / "docs" / "style" / "labels.md"
BUNDLE = ROOT / "bundle"

CATEGORY = "Category:Pages with unlabelled provenance"
AI_NOTICE = "AI-assisted page: drafted by an AI agent; not official canon."
AI_LORE = "Community or agent synthesis: written by an AI agent; not official canon."
TIER_LINE = "{{#invoke:Provenance|main}}"
AI_LINE = "{{#invoke:Provenance|aiNotice|type={{{type|}}}}}"


def _lua() -> str:
    return LUA.read_text(encoding="utf-8")


# The only folders a bundle may hold: Module/, Template/ and the one Template/Infobox/ subfolder
# (LR-54p). Nothing deeper, no other subfolder, no file at the bundle root.
ALLOWED_BUNDLE_DIRS = ("Module", "Template", "Template/Infobox")


def _stray_bundle_files(root: Path) -> list[Path]:
    """Files under `root` whose folder is not one of ALLOWED_BUNDLE_DIRS."""
    allowed = {(root / d).resolve() for d in ALLOWED_BUNDLE_DIRS}
    return [p for p in root.rglob("*") if p.is_file() and p.parent.resolve() not in allowed]


def _md_column(md: str, heading: str, index: int) -> list[str]:
    """Cell `index` (0 = first column) of each body row of the table under `heading`."""
    start = md.index(heading)
    end = md.find("\n## ", start + len(heading))
    section = md[start: end if end != -1 else len(md)].splitlines()
    rows = [ln for ln in section if ln.startswith("|")]
    body = [r for r in rows[2:]]  # header row, then the |---| separator
    return [r.split("|")[index + 1].strip() for r in body]


def _lua_list(text: str, name: str) -> list[str]:
    m = re.search(r"local " + name + r" = \{(.*?)\n\}", text, re.S)
    assert m, name
    return re.findall(r"'([^']*)'", m.group(1))


def _func_body(text: str, signature: str) -> list[str]:
    """Stripped non-comment, non-blank lines of a top-level Lua function body."""
    m = re.search(r"(?ms)^function " + re.escape(signature) + r"\s*$(.*?)^end\s*$", text)
    assert m, signature
    lines = [ln.strip() for ln in m.group(1).splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("--")]


def _labels() -> tuple[list[str], list[str]]:
    md = LABELS_MD.read_text(encoding="utf-8")
    tiers = _md_column(md, "## The five tiers", 1)
    status = _md_column(md, "## Page status labels", 0)
    return tiers, status


class PageParse:
    """Python statement of the Lua rule for one page parse (p.main and its helpers)."""

    STATUS = ("Historical SGW evidence", "Cimmeria reconstruction", "Current development",
              "Released and validated")
    TIERS = ("2009 design", "Client data", "RE finding", "Emulator behaviour", "Seed data")

    def __init__(self) -> None:
        self.status_calls = 0

    def call(self, args: dict) -> tuple[str, str | None]:
        has_status = "status" in args
        has_tier = "tier" in args
        if has_status and has_tier:
            return ("unlabelled", None)
        if has_status:
            self.status_calls += 1
            if self.status_calls > 1:
                return ("more", None)
            value = args["status"]
            return ("status", value) if isinstance(value, str) and value in self.STATUS else ("unlabelled", None)
        if has_tier and isinstance(args["tier"], str) and args["tier"] in self.TIERS:
            return ("tier", args["tier"])
        return ("unlabelled", None)


class LabelLists(unittest.TestCase):
    def test_lua_lists_equal_labels_md_tables(self):
        tiers, status = _labels()
        text = _lua()
        self.assertEqual(_lua_list(text, "TIER_LABELS"), tiers)
        self.assertEqual(_lua_list(text, "STATUS_LABELS"), status)

    def test_five_tiers_and_four_statuses(self):
        tiers, status = _labels()
        self.assertEqual(len(tiers), 5)
        self.assertEqual(len(status), 4)

    def test_changing_one_label_breaks_equality(self):
        # The comparison is only useful if a one-label change is seen. Mutate the markdown text.
        md = LABELS_MD.read_text(encoding="utf-8")
        mutated = md.replace("| Seed data |", "| Seed data 2 |", 1)
        self.assertNotEqual(_md_column(mutated, "## The five tiers", 1), _lua_list(_lua(), "TIER_LABELS"))
        mutated_lua = _lua().replace("'Seed data',", "'Seed datum',", 1)
        self.assertNotEqual(_lua_list(mutated_lua, "TIER_LABELS"), _labels()[0])

    def test_source_named_in_module_comment(self):
        self.assertIn("Source: docs/style/labels.md", _lua())


class RuleAndLuaText(unittest.TestCase):
    def test_each_valid_status_renders(self):
        for label in PageParse.STATUS:
            self.assertEqual(PageParse().call({"status": label}), ("status", label))

    def test_each_valid_tier_renders(self):
        for label in PageParse.TIERS:
            self.assertEqual(PageParse().call({"tier": label}), ("tier", label))

    def test_empty_unknown_case_and_trailing_text_are_unlabelled(self):
        cases = [{"status": ""}, {"tier": ""}, {}, {"status": "current development"},
                 {"status": "Current development (draft)"}, {"tier": "seed data"},
                 {"tier": "Seed data "}, {"tier": "Seed data (x)"}, {"tier": "Approved"}]
        for args in cases:
            self.assertEqual(PageParse().call(args), ("unlabelled", None), args)

    def test_two_status_calls_give_more_than_one(self):
        page = PageParse()
        self.assertEqual(page.call({"status": "Current development"})[0], "status")
        self.assertEqual(page.call({"status": "Current development"}), ("more", None))

    def test_status_and_tier_together_are_unlabelled(self):
        self.assertEqual(PageParse().call({"status": "Current development", "tier": "Seed data"}),
                         ("unlabelled", None))

    def test_lua_is_pinned_to_the_rule(self):
        text = _lua()
        self.assertEqual(
            _func_body(text, "p.isStatus(s)"),
            ["return type(s) == 'string' and STATUS_SET[s] == true"])
        self.assertEqual(
            _func_body(text, "p.isTier(s)"),
            ["return type(s) == 'string' and TIER_SET[s] == true"])
        for line in (
            "if args.status ~= nil and args.tier ~= nil then",
            "if countStatusCall() > 1 then",
            "if p.isStatus(args.status) then",
            "if args.tier ~= nil and p.isTier(args.tier) then",
            "return unlabelledTier()",
        ):
            self.assertIn(line, text)

    def test_status_and_tier_entry_points_are_exported(self):
        # Spec interface: status(frame) and tier(frame) alongside main and aiNotice.
        text = _lua()
        for entry in ("function p.status(frame)", "function p.tier(frame)",
                      "function p.main(frame)", "function p.aiNotice(frame)"):
            self.assertIn(entry, text)
        self.assertIn("if argsOf(frame).status == nil then", text)
        self.assertIn("if args.tier == nil or args.status ~= nil then", text)

    def test_status_count_is_checked_before_the_value(self):
        body = _func_body(_lua(), "p.main(frame)")
        self.assertLess(body.index("if countStatusCall() > 1 then"),
                        body.index("if p.isStatus(args.status) then"))

    def test_tracking_category_and_visible_tags(self):
        text = _lua()
        self.assertIn("'Category:Pages with unlabelled provenance'", text)
        for tag in ("'Unlabelled'", "'Page status: Unlabelled'", "'More than one page status'"):
            self.assertIn(tag, text)

    def test_commit_shown_only_for_current_development(self):
        text = _lua()
        self.assertIn("if args.status == 'Current development' then", text)
        self.assertIn("addDetail(box, 'Commit', args.commit)", text)
        self.assertIn("elseif args.status == 'Released and validated' then", text)
        self.assertIn("addDetail(box, 'Tag', args.tag)", text)
        self.assertIn("addDetail(box, 'Evidence', args.evidence)", text)

    def test_ai_wording_matches_owner_ruling_byte_for_byte(self):
        text = _lua()
        self.assertIn("local AI_NOTICE = '" + AI_NOTICE + "'", text)
        self.assertIn("local AI_LORE_NOTICE = '" + AI_LORE + "'", text)
        self.assertIn("frame.args.type == 'lore' and AI_LORE_NOTICE or AI_NOTICE", text)


class TemplateText(unittest.TestCase):
    def test_provenance_template_body_is_the_invoke_only(self):
        body = PROV_TPL.read_text(encoding="utf-8").split("<noinclude>")[0]
        self.assertEqual(body.strip(), TIER_LINE)

    def test_ai_template_body_is_the_invoke_only(self):
        body = AI_TPL.read_text(encoding="utf-8").split("<noinclude>")[0]
        self.assertEqual(body.strip(), AI_LINE)

    def test_no_parser_functions_are_used(self):
        # ParserFunctions is not loaded on the stack; only #invoke may be used.
        for path in (PROV_TPL, AI_TPL):
            for hit in re.findall(r"\{\{#(\w+)", path.read_text(encoding="utf-8")):
                self.assertEqual(hit, "invoke", path)

    def test_documentation_states_the_interface(self):
        text = PROV_TPL.read_text(encoding="utf-8")
        for needle in ("status=", "tier=", "commit=", "tag=", "evidence=", CATEGORY, "Unlabelled"):
            self.assertIn(needle, text)
        self.assertIn("type=lore", AI_TPL.read_text(encoding="utf-8"))


class WordingAndColour(unittest.TestCase):
    def _texts(self):
        return {"lua": _lua(), "prov": PROV_TPL.read_text(encoding="utf-8"),
                "ai": AI_TPL.read_text(encoding="utf-8")}

    def test_no_fact_claim_words(self):
        for name, text in self._texts().items():
            for line in text.splitlines():
                low = line.lower()
                if "approved" in low or "verified" in low:
                    self.fail(f"{name}: {line!r}")
                if "official" in low:
                    # Only the owner-ruled negation "not official canon" may carry the word.
                    self.assertIn("not official canon", low, f"{name}: {line!r}")

    def test_no_colour_only_signal(self):
        for name, text in self._texts().items():
            self.assertNotRegex(text, r"css\(\s*'(color|background)", name)
            self.assertNotRegex(text, r"style\s*=", name)
            self.assertNotRegex(text, r"#[0-9a-fA-F]{3,6}\b", name)
            self.assertNotRegex(text, r"\brgba?\(", name)
        self.assertIn("currentColor", _lua())

    def test_each_state_has_text(self):
        text = _lua()
        for label in ("Unlabelled", "More than one page status", "Page status: ", "AI_NOTICE"):
            self.assertIn(label, text)

    def test_no_forbidden_provenance_words(self):
        for name, text in self._texts().items():
            self.assertIsNone(re.search(r"(?i)\b(retail|original data|shipped data)\b", text), name)


class FilesAndLayout(unittest.TestCase):
    FILES = (LUA, PROV_TPL, AI_TPL)

    def test_lf_no_bom(self):
        for path in self.FILES:
            data = path.read_bytes()
            self.assertNotIn(b"\r", data, path)
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"), path)

    def test_under_caps(self):
        for path in self.FILES:
            count = len(path.read_text(encoding="utf-8").splitlines())
            self.assertLess(count, 500, path)

    def test_only_template_and_module_directories(self):
        for path in self.FILES:
            self.assertTrue(path.is_file(), path)
            self.assertIn(path.parent.name, ("Template", "Module"), path)
        self.assertEqual(_stray_bundle_files(BUNDLE), [])

    def test_other_subfolder_is_refused(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in ("Template/Infobox/A.wikitext", "Module/B.lua", "Template/Other/C.wikitext",
                        "Template/Infobox/Deep/D.wikitext", "Stray.txt"):
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("x", encoding="utf-8")
            bad = sorted(p.relative_to(root).as_posix() for p in _stray_bundle_files(root))
            self.assertEqual(bad, ["Stray.txt", "Template/Infobox/Deep/D.wikitext",
                                   "Template/Other/C.wikitext"])

    def test_no_write_or_bucket_calls(self):
        text = _lua()
        for token in ("bucket.put", "mw.ext", "setContent", "frame:expandTemplate", "editpage"):
            self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
