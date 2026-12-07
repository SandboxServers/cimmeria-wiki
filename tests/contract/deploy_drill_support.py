"""Shared helpers for the scoped Watchtower deploy drills (WB-19b1, Issue #41). Loopback only.

Imported by tests/contract/test_deploy_drills.py (D1) and tests/contract/test_deploy_drills_b.py (D2-D4), and by
the unit tests in tests/unit/test_deploy_drills_static.py, which need no Docker. The helpers reuse the release and
Watchtower contract modules and do not change them. Drills run on the throwaway stack with
stack.ps1 up -ComposeOverride stack/release/watchtower.yaml and the loopback registry. They never
touch GHCR or deploy/colo/.

Each drill records its result with record_evidence. A drill's observations are plain dicts with
the four keys wikilib.evidence requires: name, expected, actual, ok.
"""

from __future__ import annotations

import gzip
import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from tests.contract.base import ROOT
from tests.contract.test_release_local import REPO, build_digest, promote_args, registry_port, run_release
from tests.contract.test_watchtower_local import (
    CHECKPOINTS,
    FLAGS,
    OVERRIDE_RECORD,
    STACK,
    STATE,
    STATE_REL,
    _checkpoint_names,
    _compose,
    _container_image,
    _image_id,
    _must,
    _output,
    _read_text,
    _run,
    _service_id,
    _stack_flags,
)
from wikilib.evidence import write_evidence
from wikilib.stack import db_query, load_stack, stack_meta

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
PRE_UPDATE_HOOK = "/cimwiki/hooks/pre-update.sh"
PROBE_TABLE = "cimwiki_probe"
# D3 build context and tags. The context is written under stack/state (gitignored) and never committed.
TAMPER_DIR = STATE_REL / "d3-tamper"
TAMPER_BASE_TAG = "cimwiki-d3-base:v2"
TAMPER_TAG = "cimwiki-d3-tamper:live"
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
    while True:
        try:
            # _compose runs the command and returns its CompletedProcess; flock -n exits 0 when the lock is free.
            done = _compose(project, "exec", "-T", "web", "flock", "-n", POST_UPDATE_LOCK, "true", timeout=30)
            if done.returncode == 0:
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


# Helpers for D2-D4 (WB-19b1 piece B). Each is used by tests/contract/test_deploy_drills_b.py.

def ensure_web(version: str, project: str) -> list[str]:
    """Setup for a drill: leave web running version's digest. When it does not, reset read-only and
    deploy-mode, promote version and run one pass. Returns the checkpoint names that pass added, or []
    when no pass ran. Raises when the pass does not leave web on version."""
    if web_digest(project) == version_image_id(version):
        return []
    reset_flags("read-only", "deploy-mode")
    wait_for_post_update_lock(project)
    before = checkpoints()
    promoted = promote(version)
    if promoted.returncode != 0:
        raise RuntimeError(f"promote {version} failed: {_output(promoted)[-1000:]}")
    one_pass(project)
    wait_for_post_update_lock(project)
    require_web_runs(version, project)
    return sorted(checkpoints() - before)


def db_down(project: str) -> None:
    """D2 fault: stop the db service so pre-update's runJobs step cannot reach the database. Web keeps running."""
    _must(_compose(project, "stop", "db", timeout=300), "compose stop db")


def db_up(project: str, timeout: float = 180) -> None:
    """Undo db_down: start db and wait until a SELECT answers. Raises after timeout seconds."""
    _must(_compose(project, "start", "db", timeout=300), "compose start db")
    deadline = time.monotonic() + timeout
    while True:
        try:
            db_query(ROOT, "SELECT 1")
            return
        except Exception:  # the database is still starting; retried until the deadline
            if time.monotonic() > deadline:
                raise RuntimeError(f"db did not answer within {timeout:.0f} s after start")
            time.sleep(3)


def hook_mode(project: str, mode: str) -> subprocess.CompletedProcess:
    """D2 non-75 arm: chmod the pre-update hook inside the running web container, as root. Mode 000 makes
    the hook unrunnable, so the lifecycle call fails with a status other than 75. Restore with mode 755."""
    return _compose(project, "exec", "-T", "-u", "root", "web", "chmod", mode, PRE_UPDATE_HOOK, timeout=120)


def partial_checkpoints() -> list[str]:
    """Names of leftover *.partial files in the checkpoint folder (a killed pre-update leaves these)."""
    if not CHECKPOINTS.is_dir():
        return []
    return sorted(p.name for p in CHECKPOINTS.iterdir() if p.name.endswith(".partial"))


def checkpoint_has_probe(path: Path) -> bool:
    """True when the gzip dump at path creates the cimwiki_probe table (a v2-schema checkpoint)."""
    with gzip.open(path, "rb") as fh:
        return f"`{PROBE_TABLE}`".encode("utf-8") in fh.read()


def restore_target() -> Path:
    """The newest complete checkpoint whose dump has no cimwiki_probe table, that is, one from before the
    v2 schema. Raises with a clear message when none exists (run the D1 update first)."""
    for name in sorted(checkpoints(), reverse=True):
        path = CHECKPOINTS / name
        if not checkpoint_has_probe(path):
            return path
    raise RuntimeError("no complete checkpoint without the cimwiki_probe table; run D1 (promote v2 and one pass) first")


def restore(path: Path) -> subprocess.CompletedProcess:
    """stack.ps1 restore <file>: put the database back from one checkpoint file."""
    cmd = ["pwsh", "-NoProfile", "-File", str(STACK / "stack.ps1"), "restore", str(path)]
    return _run(cmd, timeout=SETUP_TIMEOUT)


TAMPER_DOCKERFILE = (
    "# D3 test-only image (WB-19b1). Its baked bundle.json differs from the org.cimwiki.bundle.sha256 label,\n"
    "# so InstallRelease refuses it in post-update. Pushed straight to :live, bypassing promote.\n"
    f"FROM {TAMPER_BASE_TAG}\n"
    "RUN echo '# D3 tamper' >> /cimwiki/release/bundle.json\n"
)


def _docker(args: list[str], what: str) -> str:
    return _must(_run(["docker", *args], timeout=1200), what)


def push_tampered_live(version: str) -> str:
    """D3 setup: build a copy of version's image whose baked bundle.json differs from its bundle label, and
    push it to the loopback :live tag with docker push (promote and its check are bypassed on purpose).
    Returns the local image id of the tampered copy."""
    TAMPER_DIR.mkdir(parents=True, exist_ok=True)
    (TAMPER_DIR / "Dockerfile").write_bytes(TAMPER_DOCKERFILE.encode("utf-8"))
    _docker(["tag", version_image_id(version), TAMPER_BASE_TAG], "docker tag tamper base")
    _docker(["build", "-q", "-t", TAMPER_TAG, str(TAMPER_DIR)], "docker build tampered image")
    tampered_id = _image_id(TAMPER_TAG)
    live = f"127.0.0.1:{registry_port()}/{REPO}:live"
    _docker(["tag", TAMPER_TAG, live], "docker tag tampered :live")
    _docker(["push", live], "docker push tampered :live")
    return tampered_id


# Helpers for D5 and D7 (WB-19b2 piece C). Each is used by tests/contract/test_deploy_drills_c.py.

REGISTRY_SERVICE = "registry"
REGISTRY_REPO_NAME = re.compile(r"[^a-z0-9_-]")
# Phrases that name a registry connection failure in Watchtower's output (matched case-insensitively). Generic
# words such as "error" are left out so an unrelated line cannot satisfy the D7 check. The drill records which
# phrases matched, not the lines themselves. Best-effort reading: the first live run decides whether it is enough.
REGISTRY_FAILURE_WORDS = ("connection refused", "dial tcp", "no such host", "i/o timeout", "unauthorized")


def set_flag(name: str, text: str = "on\n") -> None:
    """Create a flag file under stack/state/flags (read-only is the only flag set this way here)."""
    FLAGS.mkdir(parents=True, exist_ok=True)
    (FLAGS / name).write_text(text, encoding="utf-8")


def pass_log(done: subprocess.CompletedProcess) -> str:
    """The combined stdout and stderr of one Watchtower pass (Watchtower logs to both)."""
    return _output(done)


def registry_project() -> str:
    """The compose project release.ps1 gives the loopback registry: cimwiki-<worktree leaf>-reg."""
    leaf = REGISTRY_REPO_NAME.sub("-", ROOT.name.lower())
    return f"cimwiki-{leaf}-reg"


def registry_container() -> str:
    """The id of the loopback registry container, found by its compose labels (works while it is stopped).
    Raises unless exactly one container matches."""
    ids = _must(_run(["docker", "container", "ls", "-aq",
                      "--filter", f"label=com.docker.compose.project={registry_project()}",
                      "--filter", f"label=com.docker.compose.service={REGISTRY_SERVICE}"], timeout=120),
                "docker container ls (registry)").split()
    if len(ids) != 1:
        raise RuntimeError(f"expected one registry container for {registry_project()}, found {len(ids)}; "
                           "run stack/release/release.ps1 registry-up")
    return ids[0]


def registry_stop(container: str) -> None:
    """D7 fault: docker stop the registry container. The volume is kept (never docker compose down -v)."""
    _must(_run(["docker", "stop", container], timeout=300), "docker stop registry")


def registry_answers() -> bool:
    """True when the loopback registry answers its /v2/ API root with 200 or 401 (401 means it is up)."""
    url = f"http://127.0.0.1:{registry_port()}/v2/"
    try:
        with _NO_PROXY.open(url, timeout=10) as resp:
            return resp.status == 200
    except urllib.error.HTTPError as exc:
        return exc.code == 401
    except (urllib.error.URLError, OSError):
        return False


def registry_start(container: str, timeout: float = 120) -> None:
    """Undo registry_stop: docker start the container and wait until the registry answers. Raises on timeout.
    Used by a drill's addCleanup as well as in the drill body, so it must be safe to call twice."""
    _must(_run(["docker", "start", container], timeout=300), "docker start registry")
    deadline = time.monotonic() + timeout
    while not registry_answers():
        if time.monotonic() > deadline:
            raise RuntimeError(f"registry did not answer within {timeout:.0f} s after start")
        time.sleep(2)


def registry_failure_words(output: str) -> list[str]:
    """The REGISTRY_FAILURE_WORDS found in a Watchtower pass output, in list order (empty when none)."""
    lowered = output.lower()
    return [word for word in REGISTRY_FAILURE_WORDS if word in lowered]


# Helpers for D6 (WB-19b2 piece D). Each is used by tests/contract/test_deploy_drills_d.py. The holds are made
# with docker pause of the db container; a hard kill is docker kill of a web container; recovery is
# docker compose up -d web. The registry is only stopped by D7, never removed here.

HOLD_WAIT = 900
DB_SERVICE = "db"
WEB_SERVICE = "web"
RUN_ID_RE = re.compile(r"run=([0-9a-f]+)")


def wait_for(check: Callable[[], bool], timeout: float, interval: float = 3) -> bool:
    """Poll check until it is true (True) or timeout seconds pass (False)."""
    deadline = time.monotonic() + timeout
    while True:
        if check():
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(interval)


def one_pass_start(project: str) -> subprocess.Popen:
    """Start one Watchtower pass (WATCHTOWER_RUN_ONCE=1) without waiting, so a drill can act during it."""
    cmd = ["docker", "compose", *_stack_flags(project), "run", "--rm", "-e", "WATCHTOWER_RUN_ONCE=1", "watchtower"]
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)


def pass_finish(proc: subprocess.Popen, timeout: float = PASS_TIMEOUT) -> tuple[int | None, str]:
    """Wait for a pass from one_pass_start and return (exit code, output). The pass is killed after timeout."""
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
    return proc.returncode, out or ""


def stop_pass(proc: subprocess.Popen) -> None:
    """Cleanup: kill the local pass process if it still runs (a failed case may leave one behind)."""
    if proc.poll() is None:
        proc.kill()
        proc.communicate()


def container_state(container_id: str) -> str:
    """The docker State.Status of a container (running, exited, paused, ...), or missing."""
    done = _run(["docker", "container", "inspect", "-f", "{{.State.Status}}", container_id], timeout=120)
    return done.stdout.strip() if done.returncode == 0 else "missing"


def container_facts(container_id: str) -> str:
    """One line of docker facts: status, exit code, restart policy, restart count, start and finish times.
    Used to explain a container that a drill killed but that is still listed as running."""
    fmt = ("status={{.State.Status}} exit={{.State.ExitCode}} policy={{.HostConfig.RestartPolicy.Name}} "
           "restarts={{.RestartCount}} started={{.State.StartedAt}} finished={{.State.FinishedAt}}")
    done = _run(["docker", "container", "inspect", "-f", fmt, container_id], timeout=120)
    return done.stdout.strip() if done.returncode == 0 else "missing"


def pass_lines_naming(output: str, container_id: str, limit: int = 6) -> list[str]:
    """Up to limit lines of Watchtower output that name the container (by short id or by the web compose name),
    cut to 200 characters."""
    short = container_id[:12]
    return [line.strip()[:200] for line in output.splitlines() if short in line or "-web-" in line][:limit]


def image_of(container_id: str) -> str:
    """The image id a container was created from; works while the container is stopped."""
    return _container_image(container_id)


def web_container_id(project: str) -> str | None:
    """The id of the web container compose lists, or None when there is none."""
    done = _compose(project, "ps", "-q", WEB_SERVICE, timeout=120)
    ids = done.stdout.split() if done.returncode == 0 else []
    return ids[0] if ids else None


def running_web_image(project: str) -> str | None:
    """The image id of the web container when it is running, else None."""
    cid = web_container_id(project)
    if cid is None or container_state(cid) != "running":
        return None
    return image_of(cid)


def lock_held(project: str) -> bool:
    """True while a post-update run holds the lock in a running web container (flock -n fails)."""
    cid = web_container_id(project)
    if cid is None or container_state(cid) != "running":
        return False
    return _compose(project, "exec", "-T", WEB_SERVICE, "flock", "-n", POST_UPDATE_LOCK, "true",
                    timeout=60).returncode != 0


def web_tmp_names(project: str) -> list[str]:
    """The cimwiki-* names in the web container's /tmp (a killed hook can leave one); [] when web is not running."""
    cid = web_container_id(project)
    if cid is None or container_state(cid) != "running":
        return []
    done = _compose(project, "exec", "-T", WEB_SERVICE, "sh", "-c", "ls -1 /tmp", timeout=60)
    return sorted(name for name in done.stdout.split() if name.startswith("cimwiki-"))


def db_pause(project: str) -> str:
    """D6 hold: docker pause the db container. Its processes freeze, so a step that needs the database blocks.
    Returns the container id; undo with db_unpause."""
    cid = _service_id(project, DB_SERVICE)
    _must(_run(["docker", "pause", cid], timeout=120), "docker pause db")
    return cid


def health_status(container_id: str) -> str:
    """The docker State.Health.Status of a container (starting, healthy, unhealthy), or missing."""
    done = _run(["docker", "container", "inspect", "-f", "{{.State.Health.Status}}", container_id], timeout=120)
    return done.stdout.strip() if done.returncode == 0 else "missing"


def db_unpause(container_id: str, timeout: float = 180) -> None:
    """Undo db_pause, then wait until db reports healthy again. compose up -d web depends on db being healthy,
    so an immediate restart after unpause fails with 'dependency failed: db is unhealthy'. Safe to call when the
    container is not paused (cleanup calls it twice). Returns at once when db is missing. Raises after timeout."""
    state = container_state(container_id)
    if state == "missing":
        return
    if state == "paused":
        _must(_run(["docker", "unpause", container_id], timeout=120), "docker unpause db")
    deadline = time.monotonic() + timeout
    while health_status(container_id) != "healthy":
        if time.monotonic() > deadline:
            raise RuntimeError(f"db did not report healthy within {timeout:.0f} s after unpause")
        time.sleep(3)


def docker_kill(container_id: str) -> None:
    """D6 fault: docker kill a web container. It is not removed, so compose up -d web can start it again."""
    _must(_run(["docker", "kill", container_id], timeout=120), "docker kill web")


def web_up(project: str) -> subprocess.CompletedProcess:
    """D6 recovery: docker compose up -d web, as an operator runs it after a hard kill."""
    return _compose(project, "up", "-d", WEB_SERVICE, timeout=SETUP_TIMEOUT)


def hold_reached() -> bool:
    """True when deploy-mode is a deploy flag and deploy-run holds the same run id (pre-update is held)."""
    fid = flag_run_id(read_flag("deploy-mode"))
    return fid is not None and fid == deploy_run_id()


def flag_run_id(text: str | None) -> str | None:
    """The run id of a 'deploy <TS> run=<id>' flag text, or None for a missing or human flag."""
    if not text or not text.startswith("deploy "):
        return None
    found = RUN_ID_RE.search(text)
    return found.group(1) if found else None


def deploy_run_id() -> str | None:
    """The id in the deploy-run flag (written by pre-update on every run), or None when missing."""
    return (read_flag("deploy-run") or "").strip() or None


def restart_line_logged(before: str, run_id: str | None) -> bool:
    """True when deploy.log gained the entrypoint restart line for run_id (flag and deploy-run both carry it)."""
    if not run_id:
        return False
    want = f"entrypoint restart during hold flag=deploy run={run_id} deploy-run={run_id}"
    return any(want in line for line in new_log_lines(before))
