"""Contract tests for the LR-52 provenance bundle (Module:Provenance, Template:Provenance,
Template:AI-drafted). Needs the throwaway loopback stack.

Run through tools/dev/test.ps1 -Contract -Pattern test_bundle_provenance.py. The three pages are
installed on the throwaway stack as the test sync-bot account (test-only, LR-52 packet). Specimens
are rendered through action=parse with a title and are never saved. Each case records one
observation. tearDownClass writes the prototype evidence lr52-provenance-render. Nothing here
satisfies a launch gate and evidence/gates/ is not written. Accounts are named by role only.
"""

from __future__ import annotations

import unittest
import uuid

from tests.contract.base import ROOT, ContractTest
from wikilib.evidence import write_evidence
from wikilib.stack import stack_meta

CATEGORY = "Pages with unlabelled provenance"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
PAGES = {
    "Module:Provenance": ROOT / "bundle" / "Module" / "Provenance.lua",
    "Template:Provenance": ROOT / "bundle" / "Template" / "Provenance.wikitext",
    "Template:AI-drafted": ROOT / "bundle" / "Template" / "AI-drafted.wikitext",
}
AI_NOTICE = "AI-assisted page: drafted by an AI agent; not official canon."
AI_LORE = "Community or agent synthesis: written by an AI agent; not official canon."
SPECIMENS = {
    "no status": "{{Provenance}}",
    "empty status": "{{Provenance|status=}}",
    "unknown status": "{{Provenance|status=Approved}}",
    "unknown tier": "{{Provenance|tier=Bogus}}",
    "two status calls": "{{Provenance|status=Current development|commit=" + COMMIT + "}}"
                        "{{Provenance|status=Current development|commit=" + COMMIT + "}}",
}


def _html(parse: dict) -> str:
    text = parse["text"]
    return text["*"] if isinstance(text, dict) else str(text)


def _categories(parse: dict) -> set[str]:
    names = set()
    for item in parse.get("categories", []):
        name = item.get("category") or item.get("*") or ""
        names.add(name.replace("_", " ").split(":", 1)[-1].strip())
    return names


class ProvenanceBundleTest(ContractTest):
    observations: list[dict] = []
    installed = False

    @classmethod
    def tearDownClass(cls) -> None:
        passed = bool(cls.observations) and all(item["ok"] for item in cls.observations)
        write_evidence(ROOT, "p0", "lr52-provenance-render", "pass" if passed else "fail",
                       cls.observations, stack=stack_meta(ROOT),
                       notes="LR-52 Module:Provenance and the two templates on the throwaway "
                             "stack; prototype result, not a launch gate; the unknown-value revert "
                             "check (case 8) is a manual run recorded in the PR")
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

    def _install(self) -> None:
        sync = self.api("sync-bot")
        for title, path in PAGES.items():
            sync.edit(title, path.read_text(encoding="utf-8"), "LR-52 test install (test-only)")

    def _parse(self, text: str, skin: str | None = None) -> dict:
        params = {"action": "parse", "text": text, "prop": "text|categories", "format": "json",
                  "title": "Provenance Probe " + uuid.uuid4().hex[:8], "contentmodel": "wikitext"}
        if skin:
            params["useskin"] = skin
        return self.api("sysop").post(**params)["parse"]

    def _skins(self) -> list[str]:
        reply = self.api("sysop").get(action="query", meta="siteinfo", siprop="skins",
                                      format="json")
        return [str(item.get("code")) for item in reply["query"]["skins"] if item.get("code")]

    # cases

    def test_1_pages_installed_match_bundle_files(self) -> None:
        sysop = self.api("sysop")
        matches = {}
        for title, path in PAGES.items():
            _, text = sysop.latest(title)
            matches[title] = (text or "") == path.read_text(encoding="utf-8")
        ok = all(matches.values())
        self._observe("case 5a installed pages equal bundle files", "all true",
                      ",".join(f"{t}={v}" for t, v in matches.items()), ok)
        self.assertTrue(ok, matches)

    def test_2_current_development_renders_and_is_not_tracked(self) -> None:
        parse = self._parse("{{Provenance|status=Current development|commit=" + COMMIT + "}}")
        html = _html(parse)
        tracked = CATEGORY in _categories(parse)
        ok = "Current development" in html and COMMIT in html and not tracked
        self._observe("case 5b current development renders, not tracked",
                      "label and commit shown, not in category",
                      f"label={'Current development' in html} commit={COMMIT in html} "
                      f"tracked={tracked}", ok)
        self.assertTrue(ok)

    def test_3_released_shows_tag_and_evidence(self) -> None:
        parse = self._parse("{{Provenance|status=Released and validated|tag=v1.0.0"
                            "|evidence=E-probe}}")
        html = _html(parse)
        ok = ("Released and validated" in html and "v1.0.0" in html and "E-probe" in html
              and CATEGORY not in _categories(parse))
        self._observe("case 5c released shows tag and evidence", "label, tag and evidence shown",
                      f"label={'Released and validated' in html} tag={'v1.0.0' in html} "
                      f"evidence={'E-probe' in html}", ok)
        self.assertTrue(ok)

    def test_4_seed_tier_renders_label_text(self) -> None:
        parse = self._parse("A seed value.{{Provenance|tier=Seed data}}")
        html = _html(parse)
        ok = "(Seed data)" in html and CATEGORY not in _categories(parse)
        self._observe("case 5d tier tag renders label", "(Seed data) shown, not tracked",
                      f"shown={'(Seed data)' in html}", ok)
        self.assertTrue(ok)

    def test_6_invalid_specimens_are_tracked_and_visible(self) -> None:
        for name, text in SPECIMENS.items():
            with self.subTest(specimen=name):
                parse = self._parse(text)
                html = _html(parse)
                tracked = CATEGORY in _categories(parse)
                visible = "Unlabelled" in html or "More than one page status" in html
                ok = tracked and visible
                self._observe(f"case 6 {name} tracked and visible", "in category, tag shown",
                              f"tracked={tracked} visible={visible}", ok)
                self.assertTrue(ok, name)

    def test_7_ai_notice_text_in_every_skin(self) -> None:
        skins = self._skins()
        self.assertTrue(skins)
        for kind, expected in (("{{AI-drafted}}", AI_NOTICE),
                               ("{{AI-drafted|type=lore}}", AI_LORE)):
            for skin in skins:
                with self.subTest(kind=kind, skin=skin):
                    html = _html(self._parse(kind, skin))
                    ok = expected in html
                    self._observe(f"case 7 {kind} in {skin}", "exact ruled text in HTML",
                                  f"present={ok}", ok)
                    self.assertTrue(ok, (kind, skin))


if __name__ == "__main__":
    unittest.main()
