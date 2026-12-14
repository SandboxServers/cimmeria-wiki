"""Contract tests for the LR-54p type infoboxes and the generic navbox (Template:Infobox/Game system,
Template:Infobox/Policy and help, Template:Navbox). Needs the throwaway loopback stack.

Run through tools/dev/test.ps1 -Contract -Pattern test_bundle_infobox.py. All ten bundle pages are
installed from wikilib.bundle output as the test sync-bot account (test-only). Specimens are rendered
through action=parse with a title and are never saved. Packet test 12 (revert the commit-format check
and watch the invalid cases fail) is a manual run recorded in the PR, not automated here. Evidence goes
to evidence/p0/lr54p-infobox-render.json only. Nothing here satisfies a launch gate and evidence/gates/
is not written. Accounts are named by role only.
"""

from __future__ import annotations

import re
import unittest
import uuid

from tests.contract.base import ROOT, ContractTest
from wikilib.bundle import collect_pages
from wikilib.evidence import write_evidence
from wikilib.stack import stack_meta

CATEGORY = "Pages with unlabelled provenance"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
GAME = "{{Infobox/Game system|"
POLICY = "{{Infobox/Policy and help|"

# Valid specimens: (name, page text, values that must appear, banner-free of extra status calls).
VALID = [
    ("game reconstruction",
     GAME + "status=Cimmeria reconstruction|evidence=Emulator behaviour}}"
     "{{Provenance|status=Cimmeria reconstruction}}",
     ["Page status", "Commit", "Evidence", "Cimmeria reconstruction", "Emulator behaviour"]),
    ("game current development",
     GAME + "status=Current development|commit=" + COMMIT + "}}"
     "{{Provenance|status=Current development|commit=" + COMMIT + "}}",
     ["Page status", "Commit", "Evidence", "Current development", COMMIT]),
    ("policy current development",
     POLICY + "status=Current development|commit=" + COMMIT + "}}"
     "{{Provenance|status=Current development|commit=" + COMMIT + "}}",
     ["Page status", "Commit", "Current development", COMMIT]),
]

# Whitespace note: a trailing space in a named template argument cannot reach the Lua check, because
# MediaWiki trims named arguments before Scribunto sees them (`status=Current development |` arrives
# as "Current development"). The inner double space below is the whitespace case that does reach
# Lua, so it stands in for the trailing-space case in the render tests. The Python unit tests cover
# the trailing-space values directly.

# Invalid specimens (packet test 3 cases): (name, page text, visible tag the infobox must show).
BAD_COMMIT = {
    "39 hex": COMMIT[:39],
    "41 hex": COMMIT + "0",
    "uppercase hex": COMMIT.upper(),
    "non-hex": COMMIT[:39] + "g",
}
INVALID = [
    ("game no status", GAME + "evidence=Seed data}}", "Unlabelled"),
    ("game empty status", GAME + "status=}}", "Unlabelled"),
    ("game wrong case", GAME + "status=current development|commit=" + COMMIT + "}}", "Unlabelled"),
    ("game inner double space", GAME + "status=Current  development|commit=" + COMMIT + "}}",
     "Unlabelled"),
    ("game refused historical", GAME + "status=Historical SGW evidence}}",
     "Status not allowed for this type"),
    ("game refused released", GAME + "status=Released and validated}}",
     "Status not allowed for this type"),
    ("game commit missing", GAME + "status=Current development}}", "Commit missing"),
    ("game evidence bogus", GAME + "status=Cimmeria reconstruction|evidence=Bogus}}",
     "Evidence not allowed"),
    ("game evidence tier outside list", GAME + "status=Cimmeria reconstruction|"
     "evidence=Historical SGW evidence}}", "Evidence not allowed"),
    ("game unknown parameter", GAME + "status=Cimmeria reconstruction|foo=bar}}",
     "Unknown parameter: foo"),
    ("policy no status", POLICY + "commit=" + COMMIT + "}}", "Unlabelled"),
    ("policy wrong status", POLICY + "status=Cimmeria reconstruction}}",
     "Status not allowed for this type"),
    ("policy commit missing", POLICY + "status=Current development}}", "Commit missing"),
    ("policy unknown evidence", POLICY + "status=Current development|commit=" + COMMIT
     + "|evidence=Seed data}}", "Unknown parameter: evidence"),
]
INVALID += [(f"game commit {label}", GAME + "status=Current development|commit=" + value + "}}",
             "Commit not 40 lowercase hex") for label, value in BAD_COMMIT.items()]
INVALID += [(f"policy commit {label}", POLICY + "status=Current development|commit=" + value + "}}",
             "Commit not 40 lowercase hex") for label, value in BAD_COMMIT.items()]


def _html(parse: dict) -> str:
    text = parse["text"]
    return text["*"] if isinstance(text, dict) else str(text)


def _categories(parse: dict) -> set[str]:
    names = set()
    for item in parse.get("categories", []):
        name = item.get("category") or item.get("*") or ""
        names.add(name.replace("_", " ").split(":", 1)[-1].strip())
    return names


class InfoboxNavboxTest(ContractTest):
    observations: list[dict] = []
    installed = False

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.observations:
            passed = all(item["ok"] for item in cls.observations)
            write_evidence(ROOT, "p0", "lr54p-infobox-render", "pass" if passed else "fail",
                           cls.observations, stack=stack_meta(ROOT),
                           notes="LR-54p infobox and navbox templates on the throwaway stack; "
                                 "prototype result, not a launch gate; packet test 12 (revert "
                                 "check) is a manual run recorded in the PR")
        super().tearDownClass()

    def setUp(self) -> None:
        super().setUp()
        if not type(self).installed:
            self._install()
            type(self).installed = True

    # helpers

    def _observe(self, name: str, expected: str, actual: str, ok: bool) -> None:
        self.observations.append({"name": name, "expected": expected, "actual": actual,
                                  "ok": bool(ok)})

    def _bundle(self) -> dict[str, str]:
        return collect_pages(ROOT / "bundle")

    def _install(self) -> None:
        sync = self.api("sync-bot")
        for title, text in self._bundle().items():
            sync.edit(title, text, "LR-54p test install (test-only)")

    def _parse(self, text: str, skin: str | None = None) -> dict:
        params = {"action": "parse", "text": text, "prop": "text|categories", "format": "json",
                  "title": "Infobox Probe " + uuid.uuid4().hex[:8], "contentmodel": "wikitext"}
        if skin:
            params["useskin"] = skin
        return self.api("sysop").post(**params)["parse"]

    def _skins(self) -> list[str]:
        reply = self.api("sysop").get(action="query", meta="siteinfo", siprop="skins",
                                      format="json")
        return [str(item.get("code")) for item in reply["query"]["skins"] if item.get("code")]

    # Note: action=parse with useskin is weak per-skin evidence. It changes the skin option on the
    # parse, but the parser output is the same markup in every skin; it does not prove the rows
    # read correctly with each skin's CSS. Visual checks in each skin are a manual step.

    # cases

    def test_7_bundle_pages_installed_equal_bundle_output(self) -> None:
        sysop = self.api("sysop")
        matches = {}
        for title, text in self._bundle().items():
            _, installed = sysop.latest(title)
            matches[title] = (installed or "") == text
        ok = len(matches) == 10 and all(matches.values())
        self._observe("test 7 installed pages equal bundle output", "ten titles, all true",
                      f"titles={len(matches)} false={[t for t, v in matches.items() if not v]}",
                      ok)
        self.assertTrue(ok, matches)

    def test_8_valid_specimens_render_and_are_not_tracked(self) -> None:
        for name, text, values in VALID:
            with self.subTest(specimen=name):
                parse = self._parse(text)
                html = _html(parse)
                banners = len(re.findall(r"cimwiki-provenance-status", html))
                missing = [value for value in values if value not in html]
                tracked = CATEGORY in _categories(parse)
                ok = not missing and not tracked and banners == 1
                self._observe(f"test 8 {name}", "every row shown, one banner, not tracked",
                              f"missing={missing} banners={banners} tracked={tracked}", ok)
                self.assertTrue(ok, name)

    def test_9_invalid_specimens_tracked_and_tagged_in_each_skin(self) -> None:
        skins = self._skins()
        # An empty list would make the loop below pass without checking any skin.
        self.assertTrue(skins, "siteinfo returned no skins; the per-skin check would run nothing")
        for skin in skins:
            for name, text, tag in INVALID:
                with self.subTest(specimen=name, skin=skin):
                    parse = self._parse(text, skin)
                    html = _html(parse)
                    tracked = CATEGORY in _categories(parse)
                    visible = tag in html
                    ok = tracked and visible
                    self._observe(f"test 9 {name} in {skin}", f"tracked, shows {tag!r}",
                                  f"tracked={tracked} visible={visible}", ok)
                    self.assertTrue(ok, (name, skin))

    def test_10_page_level_invoke_is_recorded(self) -> None:
        text = "{{#invoke:TypeInfobox|gameSystem|status=Current development|commit=" + COMMIT + "}}"
        html = _html(self._parse(text))
        result = "supported" if "Current development" in html and COMMIT in html else "unsupported"
        self._observe("test 10 page-level #invoke with named arguments",
                      "recorded as supported or unsupported", result, result in
                      ("supported", "unsupported"))
        self.assertIn(result, ("supported", "unsupported"))

    def test_11_navbox_renders_title_list_and_role(self) -> None:
        html = _html(self._parse("{{Navbox|title=Example|list1=[[A]] • [[B]]}}"))
        has_role = re.search(r'<div[^>]*role="navigation"', html) is not None
        has_label = re.search(r'<div[^>]*aria-label="Example"', html) is not None
        shown = "Example" in html and ">A</a>" in html and ">B</a>" in html
        ok = has_role and has_label and shown
        self._observe("test 11 navbox title, list, role and aria-label",
                      "role=navigation, aria-label=Example, title and links shown",
                      f"role={has_role} label={has_label} shown={shown}", ok)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
