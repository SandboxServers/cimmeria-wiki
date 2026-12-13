"""Contract tests for the publisher runner (LR-74, spec section 4 items 13 to 16). Needs the stack.

Run through tools/dev/test.ps1 -Contract -Pattern test_publish_runner.py. Pages are written to a
temporary pages tree and removed in tearDown. Accounts are named by role; no login, password or
cookie is printed or recorded, and the runner receives them only through its environment names.
Verdicts go to evidence/p0 only and never satisfy a launch gate; evidence/gates is not written.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.contract.base import ContractTest
from wikilib.mwapi import ApiError
from wikilib.publish_runner import run
from wikilib.publisher import PublishRefused, publish

TAG = "cimwiki-ai"
RUNNER_NOTE = "LR-74 publisher runner; accounts by role, no credential recorded"


def _obs(name: str, expected, actual, ok: bool | None = None) -> dict:
    return {"name": name, "expected": str(expected), "actual": str(actual),
            "ok": (expected == actual) if ok is None else ok}


def _tags_of_revision(api, revid: int) -> list[str]:
    reply = api.get(action="query", prop="revisions", revids=str(revid), rvprop="tags")
    pages = reply.get("query", {}).get("pages", {})
    for page in pages.values():
        for rev in page.get("revisions", []):
            return list(rev.get("tags", []))
    return []


class PublishRunnerContractTests(ContractTest):
    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.pages = self.tmp / "pages"
        self.pages.mkdir()

    def env_for(self, role: str) -> dict[str, str]:
        account = self.stack.accounts[role]
        return {
            "CIMWIKI_PUBLISH_URL": self.stack.wiki_url,
            "CIMWIKI_PUBLISHER_LOGIN": account.login,
            "CIMWIKI_PUBLISHER_BOT_PASSWORD": account.password,
        }

    def stem(self) -> str:
        return f"Runner_{uuid.uuid4().hex[:8]}"

    def page(self, ns: str, stem: str, text: str, **side: object) -> str:
        sidecar = {"title": f"{ns}:{stem.replace('_', ' ')}", "base_revid": None, "sources": [], **side}
        wiki_path = self.pages / ns / f"{stem}.wiki"
        wiki_path.parent.mkdir(parents=True, exist_ok=True)
        wiki_path.write_text(text, encoding="utf-8")
        (self.pages / ns / f"{stem}.json").write_text(json.dumps(sidecar), encoding="utf-8")
        return str(wiki_path)

    def publish(self, path: str, role: str = "publisher", *extra: str) -> tuple[int, dict]:
        code, lines = run(["publish", path, "--pages", str(self.pages), *extra],
                          env=self.env_for(role))
        return code, lines[0]

    def finish(self, check: str, observations: list[dict]) -> None:
        self.record("p0", check, "pass" if all(o["ok"] for o in observations) else "fail",
                    observations, notes=RUNNER_NOTE)
        for item in observations:
            self.assertTrue(item["ok"], item["name"])

    def test_new_and_existing_pages_are_saved_and_tagged(self) -> None:
        stem = self.stem()
        obs: list[dict] = []
        code, line = self.publish(self.page("Project", stem, "Runner new page.\n"))
        obs.append(_obs("new page status", (0, "published"), (code, line["status"])))
        tags = _tags_of_revision(self.api("sysop"), line["revid"]) if line.get("revid") else []
        obs.append(_obs("new page carries the ai tag", TAG, ",".join(tags), TAG in tags))
        revid, _ = self.api("sysop").latest(f"Project:{stem.replace('_', ' ')}")
        code, line = self.publish(self.page("Project", stem, "Runner edit.\n",
                                            base_revid=revid))
        obs.append(_obs("existing page with correct base", (0, "published"), (code, line["status"])))
        self.finish("lr74-runner-publish", obs)

    def test_stale_base_hash_mismatch_and_rerun(self) -> None:
        stem = self.stem()
        title = f"Project:{stem.replace('_', ' ')}"
        obs: list[dict] = []
        code, first = self.publish(self.page("Project", stem, "Runner first.\n"))
        obs.append(_obs("seed publish", (0, "published"), (code, first["status"])))
        self.api("sysop").edit(title, "Human edit.\n", "LR-74 human edit")
        code, line = self.publish(self.page("Project", stem, "Runner second.\n", base_revid=first["revid"]))
        obs.append(_obs("stale base refused", (2, "base"), (code, line["reason"])))
        other = self.stem()
        code, line = self.publish(self.page("Project", other, "Wrong hash.\n", expected_sha256="0" * 64))
        obs.append(_obs("wrong expected hash refused", (2, "hash"), (code, line["reason"])))
        other_revid = self.api("sysop").latest(f"Project:{other.replace('_', ' ')}")[0]
        obs.append(_obs("refused hash created no page", None, other_revid, ok=other_revid is None))
        rerun = self.stem()
        path = self.page("Project", rerun, "Runner rerun.\n")
        self.publish(path)
        code, again = self.publish(path)
        obs.append(_obs("rerun gives already-published", (0, "already-published"),
                        (code, again["status"])))
        self.finish("lr74-runner-refusals", obs)

    def test_project_and_help_publish_and_template_is_refused_twice(self) -> None:
        stem = self.stem()
        obs: list[dict] = []
        code, line = self.publish(self.page("Project", stem, "Project page.\n"))
        obs.append(_obs("Project page published", (0, "published"), (code, line["status"])))
        code, line = self.publish(self.page("Help", stem, "Help page.\n"))
        obs.append(_obs("Help page published", (0, "published"), (code, line["status"])))
        template = self.page("Template", stem, "Template body.\n")
        calls: list[str] = []

        def factory(url: str):
            calls.append(url)
            raise AssertionError("a local refusal must not reach the network")

        code, lines = run(["publish", template, "--pages", str(self.pages)],
                          env=self.env_for("publisher"), api_factory=factory)
        obs.append(_obs("Template refused locally", (2, "namespace"), (code, lines[0]["reason"])))
        obs.append(_obs("local refusal made no network call", 0, len(calls)))
        direct_refused = False
        direct_code = "none"
        try:
            publish(self.api("publisher"), f"Template:{stem.replace('_', ' ')}",
                    b"Template body.\n", None)
        except (PublishRefused, ApiError) as exc:
            direct_refused = True
            direct_code = getattr(exc, "code", None) or str(exc.args[0] if exc.args else "refused")
        obs.append(_obs("direct publish() to Template refused by the server fence", True,
                        direct_refused, ok=direct_refused))
        obs.append(_obs("fence code recorded", "named", direct_code, ok=direct_code != "none"))
        self.finish("lr74-runner-fence", obs)

    def test_sysop_credential_is_refused_and_writes_nothing(self) -> None:
        stem = self.stem()
        title = f"Project:{stem.replace('_', ' ')}"
        code, line = self.publish(self.page("Project", stem, "Sysop attempt.\n"), role="sysop")
        obs = [
            _obs("sysop credential refused", (2, "account"), (code, line["reason"])),
            _obs("no page written under sysop", None, self.api("sysop").latest(title)[0],
                 ok=self.api("sysop").latest(title)[0] is None),
        ]
        self.finish("lr74-runner-account", obs)


if __name__ == "__main__":
    unittest.main()
