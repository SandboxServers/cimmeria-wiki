"""Contract tests for the script-only publisher and its stale-base guard (WB-11). Needs the stack.

Run through tools/dev/test.ps1 -Contract -Pattern test_publisher_race.py. Artifacts are written
to a temp directory keyed by SHA-256 and removed in tearDown. No key or signature is used anywhere.
Accounts are named by role; no username or password is printed or recorded.

Cases 2 and 3 are meant to run at 0 ms (default stack) and at 300 ms (stack up with
-Overlay p0-guard-delay). The delay is read from stack_meta(ROOT)["overlays"] and written to
the evidence notes; this test does not change the stack.

Verdicts go to evidence only. An honest fail or finding is recorded there and does not change
the test status (see the WB-11 Acceptance). Case 1 also answers F4 from guard.log: did the guard
see the merged text, the sent text, or nothing on the edit-conflict merge path.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from tests.contract.base import ROOT, ContractTest
from wikilib.mwapi import ApiError, sha256_text
from wikilib.publisher import PublishRefused, PublishResult, normalize, publish
from wikilib.stack import stack_meta

SUMMARY = "WB-11 publisher race"
GUARD_OVERLAY = "p0-guard-delay"
GUARD_DELAY_MS = 300
GUARD_LOG = ROOT / "stack" / "state" / "logs" / "guard.log"
GUARD_CODE = "cimwiki-publishguard-refused"  # the code a direct pub.edit raises
GUARD_REFUSED = f"api:{GUARD_CODE}"  # the reason publish() reports for the same refusal
NEW_PAGE_REFUSALS = {"base", "api:articleexists", "api:edit-already-exists", GUARD_REFUSED}

AB_BASE = "== A ==\nalpha one\n\n== B ==\nbeta one"
AB_A_CHANGED = "== A ==\nalpha two\n\n== B ==\nbeta one"
AB_B_CHANGED = "== A ==\nalpha one\n\n== B ==\nbeta two"
AB_BOTH_CHANGED = "== A ==\nalpha two\n\n== B ==\nbeta two"


def _sha_of(data: bytes) -> str:
    return sha256_text(normalize(data.decode("utf-8")))


DEFINITE_ANSWERS = ("pre-merge", "post-merge")


def _merge_answer(entries: list[dict], merged_sha: str, merged_lf_sha: str,
                  sent_sha: str) -> tuple[str, str]:
    """F4: which text the guard hashed on the merge path. Returns (answer, matched variant).
    post-merge when received_sha256 equals sha256 of M or of M plus one trailing LF (MediaWiki
    adds the newline); pre-merge when it equals sha256 of the sent text. Nothing else is a match:
    not-called and other are reported as they are and never count as an answer."""
    if not entries:
        return "not-called", "-"
    seen = {entry.get("received_sha256") for entry in entries}
    if merged_sha in seen:
        return "post-merge", "M"
    if merged_lf_sha in seen:
        return "post-merge", "M+LF"
    if sent_sha in seen:
        return "pre-merge", "sent"
    return "other", "-"


def _which(stored: str, merged: str, sent: str, human: str) -> str:
    """Which text the page holds after a save: the merged text, the sent text, the human text
    or other."""
    if stored == merged:
        return "merged"
    if normalize(stored) == normalize(sent):
        return "sent"
    if normalize(stored) == normalize(human):
        return "human"
    return "other"


def _obs(name: str, expected, actual, ok: bool | None = None) -> dict:
    return {"name": name, "expected": str(expected), "actual": str(actual),
            "ok": (expected == actual) if ok is None else ok}


class PublisherRaceTests(ContractTest):
    def setUp(self) -> None:
        super().setUp()
        self._artifact_dir = Path(tempfile.mkdtemp(prefix="wb11-artifacts-"))

    def tearDown(self) -> None:
        shutil.rmtree(self._artifact_dir, ignore_errors=True)
        super().tearDown()

    # helpers

    def _artifact(self, text: str) -> bytes:
        """Write the artifact under its SHA-256 in the temp dir and return the stored bytes."""
        data = normalize(text).encode("utf-8")
        path = self._artifact_dir / f"{hashlib.sha256(data).hexdigest()}.txt"
        path.write_bytes(data)
        return path.read_bytes()

    def _guard_delay_ms(self) -> int:
        return GUARD_DELAY_MS if GUARD_OVERLAY in tuple(stack_meta(ROOT)["overlays"]) else 0

    def _notes(self, extra: str = "") -> str:
        ms = self._guard_delay_ms()
        text = f"guard delay {ms} ms (overlay {GUARD_OVERLAY} {'on' if ms else 'off'})"
        return f"{text}; {extra}" if extra else text

    def _revid(self, title: str) -> int | None:
        return self.api("sysop").latest(title)[0]

    def _seed(self, text: str) -> tuple[str, int]:
        """A fresh Main page created by sysop. Returns (title, base revid)."""
        title = self.unique_title("", "Race")
        self.api("sysop").edit(title, text, SUMMARY, createonly=True)
        return title, int(self._revid(title) or 0)

    def _publisher_revs(self, title: str, base: int | None) -> list[dict]:
        """Revisions after base (all when base is None) made by the publisher account."""
        user = self.api("publisher").userinfo()["name"]
        sysop = self.api("sysop")
        found = sysop.revisions(title) if base is None else sysop.revisions(title, newer_than=base)
        return [rev for rev in found if rev.get("user") == user
                and (base is None or int(rev["revid"]) > base)]

    def _log_size(self) -> int:
        return GUARD_LOG.stat().st_size if GUARD_LOG.exists() else 0

    def _guard_entries(self, start: int, title: str) -> list[dict]:
        """guard.log lines written after start whose title matches (JSON after the prefix)."""
        if not GUARD_LOG.exists():
            return []
        entries = []
        for line in GUARD_LOG.read_bytes()[start:].decode("utf-8", "replace").splitlines():
            brace = line.find("{")
            if brace < 0:
                continue
            try:
                entry = json.loads(line[brace:])
            except ValueError:
                continue
            if entry.get("title") == title:
                entries.append(entry)
        return entries

    def _refusal(self, call) -> str:
        """Run call; return 'allow' or 'refuse:<reason or error code>'."""
        try:
            call()
        except PublishRefused as err:
            return f"refuse:{err.reason}"
        except ApiError as err:
            return f"refuse:{err.code}"
        return "allow"

    # case 1: non-overlapping human edit

    def _trusted_merge(self) -> tuple[str, list[dict]]:
        """Control A: trusted saves A with baserevid after autoconfirmed changed B. Returns the merged
        text M and the guard.log lines for the control title. trusted is not ai-agent, so the guard
        returns before it logs: the lines are expected to be none."""
        control, control_base = self._seed(AB_BASE)
        self.api("autoconfirmed").edit(control, AB_B_CHANGED, SUMMARY)
        start = self._log_size()
        self.api("trusted").edit(control, AB_A_CHANGED, SUMMARY, baserevid=control_base)
        merged = self.api("sysop").latest(control)[1] or ""
        return merged, self._guard_entries(start, control)

    def test_nonoverlapping_human_edit_is_refused(self) -> None:
        # The control first: a trusted save with baserevid gives the merged text M that MediaWiki
        # produces for the same A and B changes. The guard is not called on this path.
        title, base = self._seed(AB_BASE)
        merged, trusted_entries = self._trusted_merge()
        control_ok = "alpha two" in merged and "beta two" in merged
        merged_sha = sha256_text(merged)
        merged_lf_sha = sha256_text(merged + "\n")
        sent_sha = sha256_text(normalize(AB_A_CHANGED))
        # Race: the publisher saves A changed with baserevid=base while autoconfirmed changes B in
        # before_save. MediaWiki merges A and B (the merge path), then the guard sees the merge.
        artifact = self._artifact(AB_A_CHANGED)
        human = {}

        def human_edit() -> None:
            self.api("autoconfirmed").edit(title, AB_B_CHANGED, SUMMARY)
            human["revid"] = self._revid(title)

        start = self._log_size()
        refused = self._refusal(lambda: publish(
            self.api("publisher"), title, artifact, base, summary=SUMMARY, before_save=human_edit))
        race_entries = self._guard_entries(start, title)
        answer, variant = _merge_answer(race_entries, merged_sha, merged_lf_sha, sent_sha)
        lf_note = (" MediaWiki normalises the trailing newline: the guard hashed M plus one LF."
                   if variant == "M+LF" else "")
        stored = self.api("sysop").latest(title)[1] or ""
        stored_which = _which(stored, merged, sent_sha, normalize(AB_B_CHANGED))
        pubs = self._publisher_revs(title, base)
        latest_text = stored
        merge_text = "both-changed" if normalize(merged) == normalize(AB_BOTH_CHANGED) else "other"
        observations = [
            _obs("publish-refused", "refuse", "refuse" if refused.startswith("refuse") else "allow"),
            _obs("publisher-revisions-after-base", 0, len(pubs)),
            _obs("latest-is-human", "beta two" in latest_text and "alpha one" in latest_text,
                 self._revid(title) == human.get("revid") and "beta two" in latest_text,
                 ok=self._revid(title) == human.get("revid")),
            _obs("control-merged-both-sections", True, control_ok),
            _obs("guard-answer", "pre-merge or post-merge", answer, ok=answer in DEFINITE_ANSWERS),
        ]
        result = "pass" if all(item["ok"] for item in observations) else "fail"
        self.record("p0", "publisher-race-nonoverlapping", result, observations, self._notes(
            f"publish refusal {refused}; guard answer on the race title {answer}; guard lines for "
            f"the race title {len(race_entries)}; stored text after the refusal {stored_which}; "
            f"sent {sent_sha}; trusted merged {merged_sha}"))
        self.record("p0", "publish-guard-merge-path", "finding", [
            _obs("trusted-merge-text", "both-changed", merge_text),
            _obs("trusted-guard-lines", 0, len(trusted_entries)),
            _obs("race-guard-lines", 1, len(race_entries)),
            _obs("race-guard-answer", "pre-merge or post-merge", answer,
                 ok=answer in DEFINITE_ANSWERS),
            _obs("race-stored-text", "human", stored_which),
        ], self._notes(
            "F4 measured on the race title in case 1: publisher save with baserevid=base while an "
            "autoconfirmed B change landed in before_save, so MediaWiki merged A and B. The answer "
            "compares the received_sha256 of the race title's guard.log line with sha256 of the "
            "trusted control merge text M and of M plus one LF (post-merge) and with sha256 of the "
            f"sent text (pre-merge). Answer {answer}, matched variant {variant}.{lf_note} "
            f"The publish was {refused}; stored text {stored_which}. "
            "The trusted control (guard not called: it returns early for non-ai-agent users) "
            "supplies M."))

    # cases 2 and 3: two publishers at once, same account

    def _race_once(self, title: str, base: int | None, texts: tuple[bytes, bytes]) -> dict:
        client = self.api("publisher")
        barrier = threading.Barrier(2)
        outcomes: list = [None, None]

        def run(index: int) -> None:
            barrier.wait()
            try:
                outcomes[index] = publish(client, title, texts[index], base, summary=SUMMARY)
            except PublishRefused as err:
                outcomes[index] = err.reason
            except Exception as err:  # recorded as an outcome, never hidden
                outcomes[index] = f"error:{type(err).__name__}"

        threads = [threading.Thread(target=run, args=(i,)) for i in (0, 1)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)
        winners = [o for o in outcomes if isinstance(o, PublishResult)]
        losers = [o for o in outcomes if isinstance(o, str)]
        pubs = self._publisher_revs(title, base)
        hashes = {_sha_of(texts[0]), _sha_of(texts[1])}
        return {
            "winners": len(winners),
            "losers": losers,
            "publisher_revisions": len(pubs),
            "winner_hash_ok": bool(pubs) and pubs[-1]["sha256"] in hashes
            and bool(winners) and pubs[-1]["sha256"] == winners[0].sha256,
        }

    def _race_observations(self, runs: list[dict], new_page: bool) -> list[dict]:
        observations = []
        for index, run in enumerate(runs):
            loser_ok = all(reason in NEW_PAGE_REFUSALS for reason in run["losers"]) if new_page \
                else len(run["losers"]) == 1
            observations.append({
                "name": f"iteration-{index}",
                "expected": "1 publish, 1 raised, 1 publisher revision, hash of a sent text",
                "actual": json.dumps({k: v for k, v in run.items()}, sort_keys=True),
                "ok": run["winners"] == 1 and len(run["losers"]) == 1
                and run["publisher_revisions"] == 1 and run["winner_hash_ok"] and loser_ok,
            })
        return observations

    def test_two_publishers_same_account(self) -> None:
        runs = []
        for index in range(10):
            title, base = self._seed(AB_BASE)
            texts = (self._artifact(f"Race page {index} publisher one"),
                     self._artifact(f"Race page {index} publisher two"))
            runs.append(self._race_once(title, base, texts))
        observations = self._race_observations(runs, new_page=False)
        result = "pass" if all(item["ok"] for item in observations) else "fail"
        self.record("p0", "publisher-race-concurrent", result, observations,
                    self._notes("10 iterations, two threads, one publisher account"))

    def test_two_creations_of_new_page(self) -> None:
        runs = []
        for index in range(10):
            title = self.unique_title("", "RaceNew")
            texts = (self._artifact(f"New page {index} publisher one"),
                     self._artifact(f"New page {index} publisher two"))
            runs.append(self._race_once(title, None, texts))
        observations = self._race_observations(runs, new_page=True)
        result = "pass" if all(item["ok"] for item in observations) else "fail"
        self.record("p0", "publisher-race-createonly", result, observations,
                    self._notes("10 iterations, base None (createonly), two threads"))

    # case 4: retry after a timeout

    def test_retry_after_timeout(self) -> None:
        title, base = self._seed(AB_BASE)
        artifact = self._artifact(AB_A_CHANGED)
        client = self.api("publisher")
        timed_out = False
        try:
            publish(client, title, artifact, base, summary=SUMMARY, fault="timeout-after-send")
        except TimeoutError:
            timed_out = True
        retry = publish(client, title, artifact, base, summary=SUMMARY)
        pubs = self._publisher_revs(title, base)
        observations = [
            _obs("first-call-timeout", True, timed_out),
            _obs("retry-status", "already-published", retry.status),
            _obs("publisher-revisions-after-base", 1, len(pubs)),
        ]
        result = "pass" if all(item["ok"] for item in observations) else "fail"
        self.record("p0", "publisher-retry-after-timeout", result, observations, self._notes())

    # case 5: refusals

    def test_refusals(self) -> None:
        title, base = self._seed(AB_BASE)
        pub = self.api("publisher")
        observations = []

        def step(name: str, expected: str, call, want_allow: bool = False) -> int:
            before = self._revid(title)
            actual = self._refusal(call)
            moved = self._revid(title) != before
            observations.append({"name": name, "expected": expected, "actual": actual,
                                 "ok": actual == expected and moved == want_allow})
            return int(self._revid(title) or 0)

        # changed base: a human edit makes the page newer than the base the agent used
        self.api("autoconfirmed").edit(title, "Refusal page, human change", SUMMARY)
        stale = base
        step("changed-base", "refuse:base", lambda: publish(
            pub, title, self._artifact("Refusal page, publisher"), stale, summary=SUMMARY))
        current = int(self._revid(title) or 0)
        step("wrong-expected-sha256", "refuse:hash", lambda: publish(
            pub, title, self._artifact("Refusal page, publisher"), current,
            expected_sha256="0" * 64, summary=SUMMARY))
        forged = f"[cimwiki-publish sha256={sha256_text('other bytes')} base={current}]"
        step("forged-tag", "refuse:" + GUARD_CODE, lambda: pub.edit(
            title, "Refusal page, forged", f"{SUMMARY} {forged}", baserevid=current))
        step("untagged-publisher-edit", "refuse:" + GUARD_CODE, lambda: pub.edit(
            title, "Refusal page, untagged", SUMMARY, baserevid=current))
        step("untagged-autoconfirmed-edit", "allow", lambda: self.api("autoconfirmed").edit(
            title, "Refusal page, human untagged", SUMMARY), want_allow=True)
        result = "pass" if all(item["ok"] for item in observations) else "fail"
        self.record("p0", "publisher-refusals", result, observations, self._notes())


if __name__ == "__main__":
    unittest.main()
