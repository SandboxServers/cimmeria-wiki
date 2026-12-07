"""Contract test for the in-image deploy hooks and checkpoint (WB-18b, contract C10). Needs the stack.

Run: tools/dev/test.ps1 -Contract -Pattern test_deploy_hooks.py. Needs the WB-18a registry up and
release v1 and v2 built (release.ps1 registry-up, build -Version v1 and v2). The test starts the v2
release image as the web service with docker compose up --no-build, WEB_IMAGE in the process
environment, then runs the hooks with docker compose exec. No Watchtower is involved. Loopback only.
Flags, checkpoints and logs are read and written on the host through the bind mounts under stack/state.
Each test resets the flags it uses. Restore is last in the class order because it reloads the database.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from tests.contract.base import ROOT, ContractTest, _SESSIONS
from tests.contract.test_release_local import REPO, build_digest, registry_port
from wikilib.evidence import write_evidence
from wikilib.mwapi import MwApi
from wikilib.stack import db_query, stack_meta

STACK = ROOT / "stack"
STATE = STACK / "state"
STATE_REL = STATE / "release"
COMPOSE = STACK / "compose.yaml"
STACK_PS1 = STACK / "stack.ps1"
FLAGS = STATE / "flags"
CHECKPOINTS = STATE / "checkpoints"
DEPLOY_LOG = STATE / "logs" / "deploy.log"
HOOKS = "/cimwiki/hooks"
POST_UPDATE_LOCK = "/tmp/cimwiki-post-update.lock"
RELEASE_PAGE = "MediaWiki:Cimwiki-release.json"
CHECKPOINT_RE = re.compile(r"^\d{8}T\d{6}Z\.sql\.gz$")
EVIDENCE_CHECK = "deploy-hooks"
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _pwsh() -> str:
    return shutil.which("pwsh") or "pwsh"


def _compose(project: str, *args: str) -> list[str]:
    return ["docker", "compose", "-p", project, "--project-directory", str(STACK),
            "-f", str(COMPOSE), "--env-file", str(STATE / ".env"), *args]


def _run(cmd: list[str], env: dict | None = None, timeout: int = 900) -> subprocess.CompletedProcess:
    """Run a command and return its result; never raises on a non-zero exit."""
    return subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          timeout=timeout, env=env)


def _web_env(image: str | None) -> dict:
    """The process environment with WEB_IMAGE set to image, or removed when image is None."""
    env = dict(os.environ)
    env.pop("WEB_IMAGE", None)
    if image is not None:
        env["WEB_IMAGE"] = image
    return env


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _write_flag(path: Path, text: str) -> None:
    """Write a flag file with LF endings. The hooks read it with head -n 1 and keep a trailing CR, so a
    CRLF write from Windows (write_text) would make the run id and the hold marker never match."""
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def _checkpoint_names() -> set[str]:
    if not CHECKPOINTS.is_dir():
        return set()
    return {p.name for p in CHECKPOINTS.iterdir() if CHECKPOINT_RE.match(p.name)}


def _tmp_dumps(project: str) -> list[str]:
    """Raw dump files under /tmp in the web container, as full paths (sorted)."""
    done = _run(_compose(project, "exec", "-T", "web", "sh", "-c",
                         "ls -1 /tmp/cimwiki-dump-* 2>/dev/null || true"))
    return sorted(line.strip() for line in done.stdout.splitlines() if line.strip())


class DeployHooksTest(ContractTest):
    observations: list[dict] = []

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if not (STATE_REL / "registry.env").is_file():
            raise RuntimeError("registry is not up; run stack/release/release.ps1 registry-up")
        for version in ("v1", "v2"):
            if not (STATE_REL / version / "build.json").is_file():
                raise RuntimeError(f"release {version} is not built; run release.ps1 build -Version {version}")
        cls.observations = []
        cls.project = str(stack_meta(ROOT).get("project", "")) or cls.stack.project
        cls.bundle_titles = sorted(json.loads(
            (STATE_REL / "v2" / "bundle.json").read_text(encoding="utf-8"))["pages"])
        cls.record_titles = sorted(json.loads(
            (STATE_REL / "v2" / "data-export.json").read_text(encoding="utf-8"))["records"])
        cls.image = (f"127.0.0.1:{registry_port()}/{REPO}@{build_digest('v2')}")
        cls._start_web(cls.image)

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            if cls.observations:
                ok = all(item["ok"] for item in cls.observations)
                write_evidence(ROOT, "p0", EVIDENCE_CHECK, "pass" if ok else "fail", cls.observations,
                               stack=stack_meta(ROOT),
                               notes="WB-18b prototype: deploy hooks and checkpoint in the release image as web.")
        finally:
            try:
                cls._start_web(None)
            finally:
                super().tearDownClass()

    @classmethod
    def _start_web(cls, image: str | None) -> None:
        """Recreate web from image (or from the stack default) and wait until the wiki answers."""
        up = _run(_compose(cls.stack.project, "up", "-d", "--no-build", "--no-deps",
                           "--force-recreate", "web"), env=_web_env(image))
        if up.returncode != 0:
            raise RuntimeError(f"web up failed (exit {up.returncode}): {up.stdout}{up.stderr}")
        deadline = time.monotonic() + 180
        url = cls.stack.wiki_url.rstrip("/") + "/api.php?action=query&meta=siteinfo&format=json"
        while True:
            try:
                with _NO_PROXY.open(url, timeout=10) as resp:
                    if resp.status == 200:
                        return
            except (urllib.error.URLError, OSError):
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("web did not answer within 180 s after recreate")
            time.sleep(3)

    def setUp(self) -> None:
        # A post-update run from the entrypoint can still hold the lock. Wait until it is free so the
        # deploy.log baseline and the flags are read after that run has finished writing.
        self._wait_for_post_update_lock()
        for name in ("read-only", "deploy-mode"):
            (FLAGS / name).unlink(missing_ok=True)

    def _wait_for_post_update_lock(self, timeout: float = 120) -> None:
        deadline = time.monotonic() + timeout
        cmd = _compose(self.stack.project, "exec", "-T", "web", "flock", "-n", POST_UPDATE_LOCK, "true")
        while True:
            try:
                if _run(cmd, timeout=30).returncode == 0:
                    return
            except subprocess.TimeoutExpired:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError(f"{POST_UPDATE_LOCK} still held after {timeout:.0f} s")
            time.sleep(2)

    # helpers

    def _check(self, name: str, expected: object, actual: object) -> None:
        ok = expected == actual
        type(self).observations.append({
            "name": name, "expected": str(expected), "actual": str(actual), "ok": bool(ok),
        })
        self.assertEqual(actual, expected, name)

    def _hook(self, name: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        flags = [x for key, value in (env or {}).items() for x in ("-e", f"{key}={value}")]
        return _run(_compose(self.stack.project, "exec", "-T", *flags, "web", "sh", f"{HOOKS}/{name}"))

    def _latest(self, titles: list[str]) -> dict[str, int | None]:
        api = self.api("sysop")
        return {title: api.latest(title)[0] for title in titles}

    def _bundle_snapshot(self) -> dict[str, int | None]:
        return self._latest([*self.bundle_titles, *self.record_titles, RELEASE_PAGE])

    def _fresh_session(self, role: str) -> MwApi:
        """A client that logs in again; used after restore, which drops sessions with the database."""
        _SESSIONS.pop((self.stack.wiki_url, role), None)
        return self.api(role)

    # tests

    def test_bad_bundle_hash_fails_closed(self) -> None:
        # A real pre-update first, so the hold carries this run's id.
        self._check("pre-update before the bad-label run exits 0", 0, self._hook("pre-update.sh").returncode)
        before = self._bundle_snapshot()
        log_before = _read_text(DEPLOY_LOG).count("post-update FAILED")
        wrong = "0" * 64
        done = self._hook("post-update.sh", env={"CIMWIKI_BUNDLE_SHA256": wrong})
        self._check("post-update with a wrong bundle label exits non-zero", True, done.returncode != 0)
        self._check("no page written after a refused bundle", before, self._bundle_snapshot())
        self._check("deploy-mode still set after a refusal",
                    True, (FLAGS / "deploy-mode").is_file())
        self._check("one deploy.log line for the failure",
                    log_before + 1, _read_text(DEPLOY_LOG).count("post-update FAILED"))

    def test_earlier_failed_hold_is_not_cleared_by_a_later_success(self) -> None:
        # Run A: pre-update sets the hold, post-update fails on a bad label and the hold stays.
        self._check("run A pre-update exits 0", 0, self._hook("pre-update.sh").returncode)
        failed = self._hook("post-update.sh", env={"CIMWIKI_BUNDLE_SHA256": "0" * 64})
        self._check("run A post-update exits non-zero", True, failed.returncode != 0)
        held = _read_text(FLAGS / "deploy-mode")
        self._check("run A left its own marker in deploy-mode", True,
                    held.startswith("deploy ") and " run=" in held)
        log_before = _read_text(DEPLOY_LOG).count("post-update FAILED")
        # Run B: a normal pre-update and a post-update that would succeed, except for the earlier hold.
        self._check("run B pre-update exits 0", 0, self._hook("pre-update.sh").returncode)
        self._check("run B pre-update keeps the hold of run A", held, _read_text(FLAGS / "deploy-mode"))
        done = self._hook("post-update.sh")
        self._check("run B post-update exits non-zero", True, done.returncode != 0)
        self._check("run A hold stays after run B succeeds", held, _read_text(FLAGS / "deploy-mode"))
        self._check("one deploy.log line for run B", log_before + 1, _read_text(DEPLOY_LOG).count("post-update FAILED"))
        self._check("the line names deploy-mode-not-this-run", True,
                    "step=deploy-mode-not-this-run" in _read_text(DEPLOY_LOG).splitlines()[-1])

    def test_z_checkpoint_then_restore_brings_a_page_back(self) -> None:
        title = self.unique_title("", "DeployHook")
        self.api("sysop").edit(title, "before checkpoint", "WB-18b contract")
        tmp = Path(tempfile.mkdtemp(prefix="cimwiki-ckpt-"))
        try:
            made = _run([_pwsh(), "-NoProfile", "-File", str(STACK_PS1), "checkpoint", str(tmp)])
            self._check("stack.ps1 checkpoint exits 0", 0, made.returncode)
            self._check("checkpoint holds db.sql.gz", True, (tmp / "db.sql.gz").is_file())
            self._check("checkpoint holds images.tar.gz", True, (tmp / "images.tar.gz").is_file())
            self.api("sysop").edit(title, "after checkpoint", "WB-18b contract")
            back = _run([_pwsh(), "-NoProfile", "-File", str(STACK_PS1), "restore", str(tmp)])
            self._check("stack.ps1 restore exits 0", 0, back.returncode)
            text = self._fresh_session("sysop").latest(title)[1]
            self._check("restored page has its checkpoint text", "before checkpoint", text)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_human_deploy_mode_is_never_cleared(self) -> None:
        hold = "operator hold, do not clear\n"
        flag = FLAGS / "deploy-mode"
        _write_flag(flag, hold)
        before = _run(_compose(self.stack.project, "exec", "-T", "web", "sh", "-c", "ls -1 /cimwiki/checkpoints | wc -l"))
        pre = self._hook("pre-update.sh")
        self._check("pre-update with a human hold exits 75", 75, pre.returncode)
        self._check("human hold content unchanged after pre-update", hold, _read_text(flag))
        post = self._hook("post-update.sh")
        self._check("post-update with a human hold exits non-zero", True, post.returncode != 0)
        self._check("human hold content unchanged after post-update", hold, _read_text(flag))
        self._check("pre-update with a human hold writes no checkpoint",
                    before.stdout.strip(), _run(_compose(self.stack.project, "exec", "-T", "web", "sh", "-c", "ls -1 /cimwiki/checkpoints | wc -l")).stdout.strip())

    def test_post_update_read_only_writes_nothing(self) -> None:
        _write_flag(FLAGS / "read-only", "on\n")
        before = self._bundle_snapshot()
        done = self._hook("post-update.sh")
        self._check("post-update under read-only exits 0", 0, done.returncode)
        self._check("no page written under read-only", before, self._bundle_snapshot())
        self._check("read-only flag stays", True, (FLAGS / "read-only").is_file())
        self._check("no deploy-mode written by post-update", False, (FLAGS / "deploy-mode").exists())

    def test_post_update_run_twice_adds_no_revisions(self) -> None:
        first = self._hook("post-update.sh")
        self._check("first post-update exits 0", 0, first.returncode)
        after_first = self._bundle_snapshot()
        second = self._hook("post-update.sh")
        self._check("second post-update exits 0", 0, second.returncode)
        self._check("second run adds no revision to any page", after_first, self._bundle_snapshot())

    def test_post_update_writes_pages_as_the_bot_roles(self) -> None:
        done = self._hook("post-update.sh")
        self._check("post-update exits 0", 0, done.returncode)
        api = self.api("sysop")
        sync = self.stack.accounts["sync-bot"]
        imp = self.stack.accounts["import-bot"]
        for title in self.bundle_titles[:3]:
            user = api.revisions(title, limit=1)[0]["user"]
            self._check(f"bundle page {title} last edited by sync-bot", sync.username, user)
        for title in self.record_titles[:3]:
            user = api.revisions(title, limit=1)[0]["user"]
            self._check(f"record page {title} last edited by import-bot", imp.username, user)
        groups = api.get(action="query", list="users", ususers=sync.username,
                         usprop="groups")["query"]["users"][0].get("groups", [])
        self._check("sync-bot user is in the sync-bot group", True, "sync-bot" in groups)
        groups = api.get(action="query", list="users", ususers=imp.username,
                         usprop="groups")["query"]["users"][0].get("groups", [])
        self._check("import-bot user is in the import-bot group", True, "import-bot" in groups)

    def test_pre_then_post_sets_then_clears_deploy_mode(self) -> None:
        before = _checkpoint_names()
        pre = self._hook("pre-update.sh")
        self._check("pre-update exits 0", 0, pre.returncode)
        flag = _read_text(FLAGS / "deploy-mode")
        self._check("deploy-mode starts with 'deploy '", True, flag.startswith("deploy "))
        new = sorted(_checkpoint_names() - before)
        self._check("pre-update adds one checkpoint", 1, len(new))
        if new:
            with gzip.open(CHECKPOINTS / new[0], "rb") as handle:
                dump = handle.read(4096)
            self._check("checkpoint is a gzip with a MariaDB dump header", True, b"MariaDB" in dump or b"MySQL" in dump or b"-- " in dump)
        post = self._hook("post-update.sh")
        self._check("post-update exits 0", 0, post.returncode)
        self._check("post-update clears deploy-mode", False, (FLAGS / "deploy-mode").exists())

    def test_pre_update_read_only_skips_and_writes_nothing(self) -> None:
        _write_flag(FLAGS / "read-only", "on\n")
        before = _checkpoint_names()
        done = self._hook("pre-update.sh")
        self._check("pre-update under read-only exits 75", 75, done.returncode)
        self._check("no deploy-mode written under read-only", False, (FLAGS / "deploy-mode").exists())
        self._check("no checkpoint written under read-only", set(), _checkpoint_names() - before)

    def test_killed_dump_leaves_no_partial_and_keep_three_holds(self) -> None:
        # WB-19a step 3. A pre-update killed during its dump leaves the partial files in the checkpoint directory
        # and a raw dump in /tmp (older hook builds). A kill cannot be timed reliably, so the run is made to fail
        # in its dump step instead: the dump gets a wrong database password. The planted files are removed only
        # by the start-of-run cleanup, because a failed run exits before the end of the script, where an older
        # hook removed partials on success. Keep-3 still holds.
        for _ in range(4):
            if len(_checkpoint_names()) >= 3:
                break
            self._check("pre-update exits 0 while filling the checkpoints", 0, self._hook("pre-update.sh").returncode)
            time.sleep(1.1)  # checkpoint names have one-second resolution
        self._check("three complete checkpoints exist before the killed run", True, len(_checkpoint_names()) >= 3)
        CHECKPOINTS.mkdir(parents=True, exist_ok=True)
        for name in ("20250101T000000Z.sql.partial", "20250101T000000Z.sql.gz.partial"):
            (CHECKPOINTS / name).write_bytes(b"partial")
        stale_dump = "/tmp/cimwiki-dump-20250101T000000Z.sql"
        planted = _compose(self.stack.project, "exec", "-T", "web", "sh", "-c", f"printf partial > {stale_dump}")
        self._check("stale /tmp dump planted in the web container", 0, _run(planted).returncode)
        self._check("stale /tmp dump is present before the run", [stale_dump], _tmp_dumps(self.stack.project))
        dump_fails = _read_text(DEPLOY_LOG).count("pre-update FAILED step=dump")
        wrong = {"CIMWIKI_DB_PASSWORD": str.join("-", ["wrong", "password", "for", "contract", "test"])}
        done = self._hook("pre-update.sh", env=wrong)
        self._check("pre-update with a failing dump exits 75", 75, done.returncode)
        self._check("the failing run logs one dump failure", dump_fails + 1,
                    _read_text(DEPLOY_LOG).count("pre-update FAILED step=dump"))
        self._check("the failed run removes the deploy-mode it wrote", False, (FLAGS / "deploy-mode").exists())
        leftovers = sorted(p.name for p in CHECKPOINTS.glob("*.partial"))
        self._check("the killed run's partial files are removed", [], leftovers)
        self._check("the stale /tmp dump is removed", [], _tmp_dumps(self.stack.project))
        self._check("keep-3 holds with complete checkpoints", 3, len(_checkpoint_names()))

    def test_restart_during_hold_is_logged_and_hold_cleared_after_health(self) -> None:
        # WB-19a step 2: a container start while a deploy hold is set writes one restart line before the
        # background post-update runs. deploy-run holds the flag's id, so post-update clears the hold once
        # health passes.
        run_id = os.urandom(8).hex()
        _write_flag(FLAGS / "deploy-mode", f"deploy 20260101T000000Z run={run_id}\n")
        _write_flag(FLAGS / "deploy-run", f"{run_id}\n")
        before = _read_text(DEPLOY_LOG).count("restart during hold")
        self._start_web(self.image)
        expected = f"restart during hold flag=deploy run={run_id} deploy-run={run_id}"
        lines = [x for x in _read_text(DEPLOY_LOG).splitlines() if "restart during hold" in x]
        self._check("the restart line is logged once", before + 1, len(lines))
        self._check("the restart line names the flag run and deploy-run",
                    True, bool(lines) and lines[-1].endswith(expected))
        deadline = time.monotonic() + 300
        while (FLAGS / "deploy-mode").exists() and time.monotonic() < deadline:
            time.sleep(3)
        self._check("deploy-mode is cleared once health passes", False, (FLAGS / "deploy-mode").exists())

    def test_json_compare_is_strict_in_the_image(self) -> None:
        # The install treats stored and baked JSON as equal only when the values are strictly equal, so a
        # value that merely loose-equals another ("1e3" and "1000", 0 and false) is a change. Run in the image.
        code = (
            "require '/var/www/html/extensions/CimWikiGuard/maintenance/InstallRelease.php';"
            "$m = new ReflectionMethod('InstallRelease', 'same');"
            "$cases = ["
            "'string-1e3' => ['{\"a\":\"1e3\"}', '{\"a\":\"1000\"}'],"
            "'zero-vs-false' => ['{\"a\":0}', '{\"a\":false}'],"
            "'int-vs-float' => ['{\"a\":1000}', '{\"a\":1e3}'],"
            "'large-int-vs-float' => ['{\"a\":1000000000000000000}', '{\"a\":1e18}'],"
            "'key-order' => ['{\"b\":1,\"a\":2}', '{\"a\":2,\"b\":1}'],"
            "'crlf-trailing' => ['{\"a\":1}'.chr(13).chr(10).chr(10), '{\"a\":1}'],"
            "'empty-object-vs-array' => ['{\"a\":{}}', '{\"a\":[]}'],"
            "];"
            "$r = [];"
            "foreach ($cases as $k => $p) { $r[$k] = $m->invoke(null, $p[0], $p[1]) ? 'same' : 'differ'; }"
            "echo json_encode($r);"
        )
        done = _run(_compose(self.stack.project, "exec", "-T", "web", "php", "-r", code))
        self._check("strict-compare probe runs in the image and exits 0", 0, done.returncode)
        try:
            actual = json.loads(done.stdout.strip())
        except ValueError:
            actual = done.stdout.strip()
        self._check("strict compare: 1e3 and 1000 differ as strings, 0 and false differ, an integral float and "
                    "its int are equal (WB-19a rule), including 1e18 and 1000000000000000000 (the cast is what makes "
                    "them equal, json_encode writes 1e18 in exponent form), {} and [] differ, key order and "
                    "CRLF/trailing whitespace are tolerated", {
                        "string-1e3": "differ", "zero-vs-false": "differ", "int-vs-float": "same",
                        "large-int-vs-float": "same", "key-order": "same", "crlf-trailing": "same",
                        "empty-object-vs-array": "differ"}, actual)

    def test_numeric_forms_install_twice_adds_one_revision_each(self) -> None:
        # WB-19a step 5. The synthetic numeric-forms fixture is copied into this web container as its data export;
        # The copy lives in the container layer and would make the later tests' post-update refuse (the image
        # label no longer matches the data file), so cleanup recreates web from the v2 image, which drops it.
        # The first install writes one revision per record, and the second writes nothing and does not refuse.
        # Not shown: that reverting steps 4 and 5 makes this test fail. It was not run against the reverted code.
        # The revert guard for the comparison rule is test_json_compare_is_strict_in_the_image.
        self.addCleanup(self._start_web, self.image)
        fixture = ROOT / "tests" / "fixtures" / "release" / "numeric-forms.json"
        data = json.loads(fixture.read_text(encoding="utf-8"))
        digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
        copied = _run(_compose(self.stack.project, "cp", str(fixture), "web:/cimwiki/release/data-export.json"))
        self._check("numeric-forms fixture copied in as the data export", 0, copied.returncode)
        flags = [x for key, value in {"CIMWIKI_DATA_SHA256": digest, "CIMWIKI_DATA_VERSION": data["version"]}.items()
                 for x in ("-e", f"{key}={value}")]
        install = ["php", "/var/www/html/maintenance/run.php", "CimWikiGuard:InstallRelease"]
        titles = sorted(data["records"])
        api = self.api("sysop")
        first = _run(_compose(self.stack.project, "exec", "-T", *flags, "web", *install))
        self._check("first install of numeric-forms exits 0", 0, first.returncode)
        counts = {title: len(api.revisions(title, limit=50)) for title in titles}
        self._check("first install gives one revision per record", {title: 1 for title in titles}, counts)
        second = _run(_compose(self.stack.project, "exec", "-T", *flags, "web", *install))
        self._check("second install of numeric-forms exits 0 with no refusal", 0, second.returncode)
        self._check("second install changes nothing", True, "changed=0" in second.stdout)
        self._check("second install keeps one revision per record", counts,
                    {title: len(api.revisions(title, limit=50)) for title in titles})

    def test_v2_probe_env_and_table_are_present(self) -> None:
        env = _run(_compose(self.stack.project, "exec", "-T", "web", "sh", "-c", 'printf %s "$CIMWIKI_PROBE_SCHEMA"'))
        self._check("CIMWIKI_PROBE_SCHEMA reaches web as 1", "1", env.stdout.strip())
        self._check("probe table exists on v2", 1, len(db_query(ROOT, "SHOW TABLES LIKE 'cimwiki_probe'")))


if __name__ == "__main__":
    import unittest

    unittest.main()
