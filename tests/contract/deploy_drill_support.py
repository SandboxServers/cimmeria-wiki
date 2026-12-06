"""Shared helpers for the scoped Watchtower deploy drills (WB-19b1, Issue #41). Loopback only.

Imported by tests/contract/test_deploy_drills.py (D1 now; D2-D7 later) and by the unit tests in
tests/unit/test_deploy_drills_static.py, which need no Docker. The helpers reuse the release and
Watchtower contract modules and do not change them. Drills run on the throwaway stack with
stack.ps1 up -ComposeOverride stack/release/watchtower.yaml and the loopback registry. They never
touch GHCR or deploy/colo/.

Each drill records its result with record_evidence. A drill's observations are plain dicts with
the four keys wikilib.evidence requires: name, expected, actual, ok.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from tests.contract.base import ROOT
from tests.contract.test_release_local import REPO, build_digest, promote_args, registry_port, run_release
from tests.contract.test_watchtower_local import (
    FLAGS,
    OVERRIDE_RECORD,
    STACK,
    STATE,
    STATE_REL,
    _checkpoint_names,
    _compose,
    _container_image,
    _image_id,
    _output,
    _read_text,
    _run,
    _service_id,
)
from wikilib.evidence import write_evidence
from wikilib.stack import load_stack, stack_meta

OVERRIDE_REL = "release/watchtower.yaml"
OVERRIDE_ABS = STACK / OVERRIDE_REL
DEPLOY_LOG = STATE / "logs" / "deploy.log"
POST_UPDATE_LOCK = "/tmp/cimwiki-post-update.lock"
RELEASE_PAGE = "MediaWiki:Cimwiki-release.json"
PASS_TIMEOUT = 900
SETUP_TIMEOUT = 1800
KEEP = 3
NOTE = "prototype; does not satisfy gate 6. WB-19b1 scoped Watchtower drill on the throwaway stack, loopback only."
# The seven drill evidence names from Issue #41 (WB-19b). Only the names listed here can be recorded.
DRILL_EVIDENCE = frozenset({
    "deploy-good-update", "deploy-failed-pre-update", "deploy-failed-post-update", "deploy-rollback",
    "deploy-read-only-skip", "deploy-hard-kill", "deploy-registry-down",
})
RESULTS = ("pass", "fail")
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ref(version: str) -> str:
    """The loopback registry reference for a release build, pinned by digest."""
    return f"127.0.0.1:{registry_port()}/{REPO}@{build_digest(version)}"


def require_stack_setup() -> None:
    """Preconditions that need no Docker: the registry state folder and the override record."""
    if not (STATE_REL / "registry.env").is_file():
        raise RuntimeError("registry is not up; run stack/release/release.ps1 registry-up")
    if _read_text(OVERRIDE_RECORD).strip().replace("\\", "/") != OVERRIDE_REL:
        raise RuntimeError("override not active; run stack/stack.ps1 up -ComposeOverride "
                           "stack/release/watchtower.yaml")


def version_image_id(version: str) -> str:
    """The local image id of the release build for version, as the Docker daemon reports it after a pull."""
    return _image_id(ref(version))


def require_web_runs(version: str, project: str) -> None:
    """Raise unless the web container runs the digest of version (the drill's starting point)."""
    web = web_digest(project)
    if web != version_image_id(version):
        raise RuntimeError(f"web does not run {version}'s digest; promote {version} and bring the stack up "
                           "with -ComposeOverride before the drill")


def build_releases() -> None:
    """Setup step 1: release.ps1 build and make for v1 and v2. Raises on the first failure."""
    for version in ("v1", "v2"):
        for command in ("build", "make"):
            done = run_release(command, "-Version", version)
            if done.returncode != 0:
                raise RuntimeError(f"{command} {version} failed: {_output(done)[-1000:]}")


def promote(version: str) -> subprocess.CompletedProcess:
    """Promote version into the loopback :live tag, with -LocalOnly when its build is pinned=false."""
    return run_release(*promote_args(version))


def stack_up() -> subprocess.CompletedProcess:
    """Setup step 3: stack.ps1 up with the watchtower override given as an absolute path."""
    cmd = ["pwsh", "-NoProfile", "-File", str(STACK / "stack.ps1"), "up", "-ComposeOverride", str(OVERRIDE_ABS)]
    return _run(cmd, timeout=SETUP_TIMEOUT)


def one_pass(project: str) -> subprocess.CompletedProcess:
    """One Watchtower pass: the pinned watchtower service with WATCHTOWER_RUN_ONCE=1, then exit."""
    return _compose(project, "run", "--rm", "-e", "WATCHTOWER_RUN_ONCE=1", "watchtower", timeout=PASS_TIMEOUT)


def read_flag(name: str) -> str | None:
    """The text of a flag file under stack/state/flags, or None when the flag is absent."""
    path = FLAGS / name
    return path.read_text(encoding="utf-8") if path.is_file() else None


def deploy_log() -> str:
    return _read_text(DEPLOY_LOG)


def new_log_lines(before: str) -> list[str]:
    """The deploy.log lines added after the text before (the log is append-only)."""
    now = deploy_log()
    tail = now[len(before):] if now.startswith(before) else now
    return tail.splitlines()


def web_digest(project: str) -> str:
    """The image id the web container runs."""
    return _container_image(_service_id(project, "web"))


def web_health(wiki_url: str | None = None) -> bool:
    """True when the wiki answers siteinfo on loopback with HTTP 200."""
    url_base = (wiki_url or load_stack(ROOT).wiki_url).rstrip("/")
    try:
        with _NO_PROXY.open(url_base + "/api.php?action=query&meta=siteinfo&format=json", timeout=10) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def release_data_version(api) -> str | None:
    """The data_version named by MediaWiki:Cimwiki-release.json, or None when unreadable."""
    text = api.latest(RELEASE_PAGE)[1]
    try:
        return json.loads(text or "{}").get("data_version")
    except ValueError:
        return None


def wait_for_post_update_lock(project: str, timeout: float = 120) -> None:
    """Wait until no post-update run holds the lock, so the flags and log are read after it ends."""
    deadline = time.monotonic() + timeout
    cmd = _compose(project, "exec", "-T", "web", "flock", "-n", POST_UPDATE_LOCK, "true")
    while True:
        try:
            if _run(cmd, timeout=30).returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        if time.monotonic() > deadline:
            raise RuntimeError(f"{POST_UPDATE_LOCK} still held after {timeout:.0f} s")
        time.sleep(2)


def reset_flags(*names: str) -> None:
    for name in names:
        (FLAGS / name).unlink(missing_ok=True)


def checkpoints() -> set[str]:
    return _checkpoint_names()


def visible_to_human(flag: str | None, new_lines: list[str]) -> bool:
    """True when a human reading only the deploy-mode flag and the new deploy.log lines would see a failure.

    A flag left set, or a new FAILED or WARN line, is visible. Nothing else is.
    """
    if flag is not None:
        return True
    return any(" FAILED " in line or " WARN " in line for line in new_lines)


def observe(store: list[dict], name: str, expected: object, actual: object) -> bool:
    """Append one observation to store and return whether it matched."""
    ok = bool(expected == actual)
    store.append({"name": name, "expected": str(expected), "actual": str(actual), "ok": ok})
    return ok


def status_for(observations: list[dict]) -> str:
    """pass only when there is at least one observation and every one matched; otherwise fail."""
    return "pass" if observations and all(item["ok"] for item in observations) else "fail"


def record_evidence(name: str, status: str, observations: list[dict], *, human_noticed: bool | None,
                    root: Path = ROOT, stack: dict | None = None, notes: str = "") -> Path:
    """Write evidence/p0/<name>.json through wikilib.evidence.

    name must be one of DRILL_EVIDENCE, and status must equal status_for(observations), so a record
    can never say pass over a failed observation. human_noticed is the answer to "would a human reading
    only the deploy-mode flag and deploy.log have noticed the failure?" (None when not known). It is
    written into notes as human_noticed=yes|no|unknown. Every record carries NOTE, so none can claim
    to satisfy gate 6.
    """
    if name not in DRILL_EVIDENCE:
        raise ValueError(f"unknown drill evidence name: {name}")
    if status not in RESULTS:
        raise ValueError("status must be pass or fail")
    if status != status_for(observations):
        raise ValueError(f"status {status} does not match the observations")
    noticed = {True: "yes", False: "no", None: "unknown"}[human_noticed]
    text = f"{NOTE} human_noticed={noticed}" + (f" {notes}" if notes else "")
    meta = stack if stack is not None else stack_meta(root)
    return write_evidence(root, "p0", name, status, observations, stack=meta, notes=text)
