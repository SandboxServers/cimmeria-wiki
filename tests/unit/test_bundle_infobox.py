"""Static checks for the LR-54p infoboxes and navbox: bundle/Module/TypeInfobox.lua,
bundle/Module/Navbox.lua and the three templates under bundle/Template/.

No Lua runner exists (D-52c), so these tests read the source text only. The Python rule below
states what the Lua check functions must do, and the tests pin the Lua text to that statement.
The render cases run on the throwaway stack in tests/contract/test_bundle_infobox.py.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from wikilib import bundle

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "bundle"
TYPE_LUA = BUNDLE / "Module" / "TypeInfobox.lua"
NAVBOX_LUA = BUNDLE / "Module" / "Navbox.lua"
PROV_LUA = BUNDLE / "Module" / "Provenance.lua"
GAME_TPL = BUNDLE / "Template" / "Infobox" / "Game_system.wikitext"
POLICY_TPL = BUNDLE / "Template" / "Infobox" / "Policy_and_help.wikitext"
NAVBOX_TPL = BUNDLE / "Template" / "Navbox.wikitext"
GAME_MD = ROOT / "docs" / "style" / "types" / "game-system.md"
POLICY_MD = ROOT / "docs" / "style" / "types" / "policy-and-help.md"
NEW_FILES = (TYPE_LUA, NAVBOX_LUA, GAME_TPL, POLICY_TPL, NAVBOX_TPL)
HEX40_RE = re.compile(r"[0-9a-f]{40}")
FULL_CATEGORY = "Category:Pages with unlabelled provenance"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _section5_rows(md_path: Path) -> list[list[str]]:
    """Cells of each body row of the table under '## 5. Infobox', header and separator removed."""
    text = md_path.read_text(encoding="utf-8")
    start = text.index("## 5. Infobox")
    end = text.find("\n## ", start + 1)
    section = text[start: end if end != -1 else len(text)].splitlines()
    rows = []
    for line in section:
        if not line.startswith("|") or line.startswith("| Parameter") or line.startswith("|---"):
            continue
        rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def _md_spec(md_path: Path) -> dict[str, dict]:
    """Parameter spec as the layout states it in section 5 (required flag, values, format)."""
    spec: dict[str, dict] = {}
    for name_cell, required, allowed, _carries in _section5_rows(md_path):
        entry: dict = {}
        when = re.match(r"required when `status` is `([^`]+)`", required)
        if when:
            entry["required"] = False
            entry["requiredWhen"] = when.group(1)
        elif required == "required":
            entry["required"] = True
        elif required.startswith("optional"):
            entry["required"] = False
        else:
            raise AssertionError(f"unreadable Required cell: {required!r}")
        if "40 lowercase hex" in allowed:
            entry["format"] = "hex40"
        values = re.findall(r"`([^`]+)`", allowed)
        if values:
            entry["values"] = values
        spec[name_cell.strip("`")] = entry
    return spec


def _lua_spec(text: str, table_name: str) -> dict[str, dict]:
    """Parameter spec as the Lua table states it. One parameter per line, as the module requires."""
    match = re.search(r"local " + table_name + r" = \{\n(.*?)\n\}", text, re.S)
    assert match, table_name
    spec: dict[str, dict] = {}
    for name, body in re.findall(r"^\t(\w+) = \{ (.*?) \},$", match.group(1), re.M):
        entry: dict = {}
        entry["required"] = re.search(r"required = (true|false)", body).group(1) == "true"
        when = re.search(r"requiredWhen = '([^']*)'", body)
        if when:
            entry["requiredWhen"] = when.group(1)
        fmt = re.search(r"format = '(\w+)'", body)
        if fmt:
            entry["format"] = fmt.group(1)
        vals = re.search(r"values = \{ (.*?) \}", body)
        if vals:
            entry["values"] = re.findall(r"'([^']*)'", vals.group(1))
        spec[name] = entry
    return spec


def _lua_list(text: str, name: str) -> list[str]:
    match = re.search(r"local " + name + r" = \{(.*?)\n\}", text, re.S)
    assert match, name
    return re.findall(r"'([^']*)'", match.group(1))


def _labels() -> tuple[list[str], list[str]]:
    text = PROV_LUA.read_text(encoding="utf-8")
    return _lua_list(text, "STATUS_LABELS"), _lua_list(text, "TIER_LABELS")


class PageRule:
    """Python statement of the Lua check (check in TypeInfobox.lua) for one type's spec."""

    def __init__(self, spec: dict[str, dict]) -> None:
        self.spec = spec
        self.status_labels, self.tier_labels = _labels()

    def problems(self, args: dict) -> list[str]:
        spec = self.spec
        out = [f"Unknown parameter: {name}" for name in sorted(args) if name not in spec]
        status = args.get("status")
        if not isinstance(status, str) or status not in self.status_labels:
            out.append("Unlabelled")
        elif status not in spec["status"]["values"]:
            out.append("Status not allowed for this type")
        commit = args.get("commit")
        needed = spec["commit"].get("required", False) or (
            "requiredWhen" in spec["commit"] and status == spec["commit"]["requiredWhen"])
        if commit is None or commit == "":
            if needed:
                out.append("Commit missing")
            elif commit is not None:
                out.append("Commit not 40 lowercase hex")
        elif spec["commit"].get("format") == "hex40" and not HEX40_RE.fullmatch(commit):
            out.append("Commit not 40 lowercase hex")
        if "evidence" in spec:
            evidence = args.get("evidence")
            if evidence is not None and (
                    not isinstance(evidence, str) or evidence not in self.tier_labels
                    or evidence not in spec["evidence"]["values"]):
                out.append("Evidence not allowed")
        return out


def _game_spec() -> dict[str, dict]:
    return _md_spec(GAME_MD)


def _policy_spec() -> dict[str, dict]:
    return _md_spec(POLICY_MD)


class ParameterParity(unittest.TestCase):
    def test_game_system_lua_spec_equals_layout_table(self):
        self.assertEqual(_lua_spec(TYPE_LUA.read_text(encoding="utf-8"), "GAME_SYSTEM"), _game_spec())

    def test_policy_and_help_lua_spec_equals_layout_table(self):
        self.assertEqual(_lua_spec(TYPE_LUA.read_text(encoding="utf-8"), "POLICY_AND_HELP"), _policy_spec())

    def test_layout_tables_name_the_expected_parameters(self):
        self.assertEqual(set(_game_spec()), {"status", "commit", "evidence"})
        self.assertEqual(set(_policy_spec()), {"status", "commit"})
        self.assertNotIn("evidence", _policy_spec())

    def test_renaming_a_parameter_breaks_parity(self):
        text = TYPE_LUA.read_text(encoding="utf-8").replace("\tevidence = {", "\tevidenz = {", 1)
        self.assertNotEqual(_lua_spec(text, "GAME_SYSTEM"), _game_spec())


class LabelSubsets(unittest.TestCase):
    def test_module_requires_provenance(self):
        self.assertIn("local Provenance = require('Module:Provenance')", TYPE_LUA.read_text(encoding="utf-8"))

    def test_each_type_subset_is_inside_the_provenance_lists(self):
        status, tiers = _labels()
        game, policy = _game_spec(), _policy_spec()
        self.assertTrue(set(game["status"]["values"]) <= set(status))
        self.assertTrue(set(game["evidence"]["values"]) <= set(tiers))
        self.assertTrue(set(policy["status"]["values"]) <= set(status))

    def test_no_label_is_copied_outside_a_subset(self):
        status, tiers = _labels()
        allowed = set(_game_spec()["status"]["values"]) | set(_game_spec()["evidence"]["values"])
        allowed |= set(_policy_spec()["status"]["values"])
        quoted = set(re.findall(r"'([^']*)'", TYPE_LUA.read_text(encoding="utf-8")))
        for label in (set(status) | set(tiers)) & quoted:
            self.assertIn(label, allowed, label)

    def test_subset_comment_names_the_layout_section(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        self.assertIn("docs/style/types/game-system.md section 5", text)
        self.assertIn("docs/style/types/policy-and-help.md section 5", text)

    def test_renamed_label_fails_subset_check(self):
        status, _ = _labels()
        self.assertNotIn("Current developement", status)
        self.assertNotIn("Current developement", set(_game_spec()["status"]["values"]))


class CheckRule(unittest.TestCase):
    GAME_VALID = [
        {"status": "Cimmeria reconstruction"},
        {"status": "Cimmeria reconstruction", "evidence": "Emulator behaviour"},
        {"status": "Cimmeria reconstruction", "evidence": "Seed data"},
        {"status": "Current development", "commit": COMMIT},
        {"status": "Current development", "commit": COMMIT, "evidence": "Seed data"},
        {"status": "Cimmeria reconstruction", "commit": COMMIT},
    ]

    def test_game_system_valid_cases_have_no_problem(self):
        rule = PageRule(_game_spec())
        for args in self.GAME_VALID:
            with self.subTest(args=args):
                self.assertEqual(rule.problems(args), [])

    def test_game_system_status_cases(self):
        rule = PageRule(_game_spec())
        unlabelled = [{}, {"status": ""}, {"status": "Approved"}, {"status": "current development"},
                      {"status": "Cimmeria reconstruction "}, {"status": "Current development "}]
        for args in unlabelled:
            with self.subTest(args=args):
                self.assertEqual(rule.problems({**args, "commit": COMMIT}), ["Unlabelled"])
        refused = [{"status": "Historical SGW evidence"}, {"status": "Released and validated"}]
        for args in refused:
            with self.subTest(args=args):
                self.assertEqual(rule.problems({**args, "commit": COMMIT}),
                                 ["Status not allowed for this type"])

    def test_game_system_commit_cases(self):
        rule = PageRule(_game_spec())
        cd = {"status": "Current development"}
        self.assertEqual(rule.problems(cd), ["Commit missing"])
        self.assertEqual(rule.problems({**cd, "commit": ""}), ["Commit missing"])
        bad = ["0" * 39, "0" * 41, "A" * 40, "g" * 40, COMMIT.upper(), COMMIT + " "]
        for value in bad:
            with self.subTest(commit=value):
                self.assertEqual(rule.problems({**cd, "commit": value}), ["Commit not 40 lowercase hex"])
        # Optional commit on a reconstruction page is checked only when given.
        self.assertEqual(rule.problems({"status": "Cimmeria reconstruction", "commit": "0" * 39}),
                         ["Commit not 40 lowercase hex"])
        self.assertEqual(rule.problems({"status": "Cimmeria reconstruction", "commit": ""}),
                         ["Commit not 40 lowercase hex"])

    def test_game_system_evidence_cases(self):
        rule = PageRule(_game_spec())
        base = {"status": "Cimmeria reconstruction"}
        for value in ("Emulator behaviour", "Seed data"):
            self.assertEqual(rule.problems({**base, "evidence": value}), [])
        for value in ("RE finding", "2009 design", "Client data", "seed data", "Seed data ", ""):
            with self.subTest(evidence=value):
                self.assertEqual(rule.problems({**base, "evidence": value}), ["Evidence not allowed"])

    def test_game_system_unknown_parameter(self):
        rule = PageRule(_game_spec())
        self.assertEqual(rule.problems({"status": "Cimmeria reconstruction", "foo": "x"}),
                         ["Unknown parameter: foo"])

    def test_policy_and_help_cases(self):
        rule = PageRule(_policy_spec())
        cd = {"status": "Current development", "commit": COMMIT}
        self.assertEqual(rule.problems(cd), [])
        self.assertEqual(rule.problems({"status": "Cimmeria reconstruction", "commit": COMMIT}),
                         ["Status not allowed for this type"])
        self.assertEqual(rule.problems({"status": "Released and validated", "commit": COMMIT}),
                         ["Status not allowed for this type"])
        self.assertEqual(rule.problems({"commit": COMMIT}), ["Unlabelled"])
        self.assertEqual(rule.problems({"status": "", "commit": COMMIT}), ["Unlabelled"])
        self.assertEqual(rule.problems({"status": "Current development "}), ["Unlabelled", "Commit missing"])
        self.assertEqual(rule.problems({"status": "Current development"}), ["Commit missing"])
        self.assertEqual(rule.problems({**cd, "commit": ""}), ["Commit missing"])
        for value in ("0" * 39, "0" * 41, COMMIT.upper(), "z" * 40):
            with self.subTest(commit=value):
                self.assertEqual(rule.problems({**cd, "commit": value}), ["Commit not 40 lowercase hex"])
        self.assertEqual(rule.problems({**cd, "evidence": "Seed data"}), ["Unknown parameter: evidence"])


class LuaPinnedToRule(unittest.TestCase):
    def test_check_functions_and_entry_points_exist(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        for entry in ("function p.checkGameSystem(args)", "function p.checkPolicyAndHelp(args)",
                      "function p.gameSystem(frame)", "function p.policyAndHelp(frame)"):
            self.assertIn(entry, text)

    def test_problem_texts_are_the_visible_tags(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        for tag in ("'Unlabelled'", "'Commit missing'", "'Commit not 40 lowercase hex'",
                    "'Status not allowed for this type'", "'Evidence not allowed'",
                    "'Unknown parameter: ' .. name"):
            self.assertIn(tag, text)
        self.assertIn("'[[' .. TRACKING_CATEGORY .. ']]'", text)
        self.assertIn("TRACKING_CATEGORY = 'Category:Pages with unlabelled provenance'", text)

    def test_hex_rule_is_lowercase_40(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        self.assertIn("return #value == 40 and value:match('^[0-9a-f]+$') ~= nil", text)

    def test_status_and_tier_come_from_provenance_predicates(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        self.assertIn("not Provenance.isStatus(status)", text)
        self.assertIn("not Provenance.isTier(evidence)", text)
        self.assertIn("if status == nil or not Provenance.isStatus(status) then", text)

    def test_missing_required_commit_is_checked_before_format(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        self.assertLess(text.index("if needed then"), text.index("elseif spec.commit.format == 'hex40'"))

    def test_commit_branch_is_pinned_to_the_rule(self):
        # PageRule: an absent or empty commit is refused as missing when needed, and as a bad format
        # when a non-nil empty commit is given and not needed (the Lua `elseif commit ~= nil` branch).
        text = " ".join(TYPE_LUA.read_text(encoding="utf-8").split())
        self.assertIn("if commit == nil or commit == '' then if needed then "
                      "table.insert(problems, 'Commit missing') elseif commit ~= nil then "
                      "table.insert(problems, 'Commit not 40 lowercase hex') end", text)

    def test_requiredwhen_logic_is_pinned_to_the_rule(self):
        # PageRule: needed = required, or requiredWhen is set and equals the status value.
        text = " ".join(TYPE_LUA.read_text(encoding="utf-8").split())
        self.assertIn("local needed = spec.commit.required or (spec.commit.requiredWhen ~= nil "
                      "and status == spec.commit.requiredWhen)", text)

    def test_status_is_checked_before_the_type_subset(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        self.assertLess(text.index("Provenance.isStatus(status)"),
                        text.index("'Status not allowed for this type'"))


class ProvenanceCallSurface(unittest.TestCase):
    def test_only_the_pure_predicates_are_called(self):
        for path in (TYPE_LUA, NAVBOX_LUA):
            calls = set(re.findall(r"Provenance\.(\w+)", path.read_text(encoding="utf-8")))
            self.assertTrue(calls <= {"isStatus", "isTier"}, (path, calls))

    def test_no_main_status_or_tier_call_anywhere(self):
        for path in (TYPE_LUA, NAVBOX_LUA, GAME_TPL, POLICY_TPL, NAVBOX_TPL):
            text = path.read_text(encoding="utf-8")
            for name in ("main", "status", "tier", "aiNotice"):
                self.assertIsNone(re.search(r"Provenance[:.]" + name + r"\b", text), (path, name))
            self.assertIsNone(re.search(r"#invoke:Provenance", text), path)
            self.assertNotIn("{{Provenance", text, path)

    def test_templates_invoke_only_the_new_modules(self):
        self.assertEqual(GAME_TPL.read_text(encoding="utf-8").split("<noinclude>")[0].strip(),
                         "{{#invoke:TypeInfobox|gameSystem}}")
        self.assertEqual(POLICY_TPL.read_text(encoding="utf-8").split("<noinclude>")[0].strip(),
                         "{{#invoke:TypeInfobox|policyAndHelp}}")
        self.assertEqual(NAVBOX_TPL.read_text(encoding="utf-8").split("<noinclude>")[0].strip(),
                         "{{#invoke:Navbox|main}}")


class NavboxText(unittest.TestCase):
    def test_navigation_role_and_aria_label_equal_title(self):
        text = NAVBOX_LUA.read_text(encoding="utf-8")
        self.assertIn("attr('role', 'navigation')", text)
        self.assertIn("attr('aria-label', title)", text)
        self.assertIn("local title = args.title", text)

    def test_empty_title_renders_a_visible_tag(self):
        # Title rule in the module comment: a missing or empty title shows 'Title missing', in the
        # title row and in the aria-label (the same variable feeds both), so it is never unnamed.
        text = NAVBOX_LUA.read_text(encoding="utf-8")
        self.assertIn("local TITLE_MISSING = 'Title missing'", text)
        self.assertIn("if title == nil or title == '' then\n\t\ttitle = TITLE_MISSING\n\tend", text)
        self.assertIn("attr('aria-label', title)", text)
        self.assertIn("Title rule: a missing or empty title renders the visible text 'Title missing'", text)

    def test_ten_rows_with_group_labels(self):
        text = NAVBOX_LUA.read_text(encoding="utf-8")
        self.assertIn("local ROWS = 10", text)
        self.assertIn("args['list' .. i]", text)
        self.assertIn("args['group' .. i]", text)

    def test_no_collapse_and_no_page_list(self):
        text = NAVBOX_LUA.read_text(encoding="utf-8")
        self.assertNotIn("collapsible", text)
        self.assertNotIn("[[", text)


class ColourAndWording(unittest.TestCase):
    def test_no_fact_claim_words(self):
        for path in NEW_FILES:
            low = path.read_text(encoding="utf-8").lower()
            self.assertNotIn("approved", low, path)
            self.assertNotIn("verified", low, path)
            for hit in re.finditer(r"official", low):
                self.assertNotIn("not official canon", low[max(0, hit.start() - 10):hit.end() + 20], path)

    def test_no_colour_only_signal(self):
        for path in NEW_FILES:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"css\(\s*'(color|background)", path)
            self.assertNotRegex(text, r"style\s*=", path)
            self.assertNotRegex(text, r"(?<!&)#[0-9a-fA-F]{3,6}\b", path)
            self.assertNotRegex(text, r"\brgba?\(", path)
            self.assertNotRegex(text, r"@media|templatestyles", path)
        self.assertIn("currentColor", TYPE_LUA.read_text(encoding="utf-8"))

    def test_width_and_mobile_safe_width(self):
        text = TYPE_LUA.read_text(encoding="utf-8")
        self.assertIn("css('width', '22em')", text)
        self.assertIn("css('max-width', '100%')", text)


class FilesAndTitles(unittest.TestCase):
    def test_lf_no_bom_and_under_caps(self):
        for path in NEW_FILES:
            data = path.read_bytes()
            self.assertNotIn(b"\r", data, path)
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"), path)
            self.assertLess(len(data.decode("utf-8").splitlines()), 500, path)

    def test_only_template_and_module_names_for_the_new_files(self):
        for path in (TYPE_LUA, NAVBOX_LUA):
            self.assertEqual(path.parent.name, "Module")
        for path in (GAME_TPL, POLICY_TPL):
            self.assertEqual(path.parent.name, "Infobox")
        self.assertEqual(NAVBOX_TPL.parent.name, "Template")

    def test_bundle_builds_the_new_titles_from_the_files(self):
        pages = json.loads(bundle.build_bytes(BUNDLE).decode("utf-8"))["pages"]
        expected = {
            "Module:TypeInfobox": TYPE_LUA,
            "Module:Navbox": NAVBOX_LUA,
            "Template:Infobox/Game system": GAME_TPL,
            "Template:Infobox/Policy and help": POLICY_TPL,
            "Template:Navbox": NAVBOX_TPL,
        }
        for title, path in expected.items():
            with self.subTest(title=title):
                self.assertEqual(pages[title], path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
