"""Contract test for the scoped Watchtower on the throwaway stack (WB-18c, Issue #38). Needs the stack.

Run: tools/dev/test.ps1 -Contract -Pattern test_watchtower_local.py. Preconditions, checked in setUpClass and
failing (never skipping) when one is false: stack.ps1 up -ComposeOverride stack/release/watchtower.yaml is
active, the registry is up, releases v1 and v2 are built and made, and web runs v1's digest. The class seeds a
bystander image and container, then runs one Watchtower pass per step with docker compose run --rm and a
15-minute timeout. Loopback only. Accounts are named by role only. Writes no evidence (WB-19 does).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from tests.contract.base import ROOT, ContractTest
from tests.contract.test_release_local import REPO, build_digest, registry_port, run_release

STACK = ROOT / "stack"
STATE = STACK / "state"
STATE_REL = STATE / "release"
FLAGS = STATE / "flags"
CHECKPOINTS = STATE / "checkpoints"
OVERRIDE_RECORD = STATE / "compose-override.txt"
REG_ENV = STATE_REL / "registry.env"
ENV_FILE = STATE / ".env"
COMPOSE = STACK / "compose.yaml"
BUCKET_FILE = STACK / "compose.bucket.yaml"
BUCKET_ACTIVE = STATE / "overlays-active" / "p1-bucket.php"
OVERRIDE_REL = "release/watchtower.yaml"
RELEASE_PAGE = "MediaWiki:Cimwiki-release.json"
BYSTANDER_REPO = "cimwiki-bystander"
# nginx:1.27-alpine, index digest looked up 2026-12-06 (docker buildx imagetools inspect). Small, has sh and sleep.
BYSTANDER_BASE = "nginx:1.27-alpine@sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10"
ENABLE = "com.centurylinklabs.watchtower.enable"
SCOPE = "com.centurylinklabs.watchtower.scope"
LIFECYCLE = {
    "com.centurylinklabs.watchtower.lifecycle.pre-update": "/cimwiki/hooks/pre-update.sh",
    "com.centurylinklabs.watchtower.lifecycle.pre-update-timeout": "5",
    "com.centurylinklabs.watchtower.lifecycle.post-update": "/cimwiki/hooks/post-update.sh",
    "com.centurylinklabs.watchtower.lifecycle.post-update-timeout": "5",
}
CHECKPOINT_RE = re.compile(r"^\d{8}T\d{6}Z\.sql\.gz$")
PASS_TIMEOUT = 900
LOG_RE = re.compile(r"pre-update|post-update|skip|exit", re.IGNORECASE)


def _run(cmd: list[str], timeout: int = PASS_TIMEOUT) -> subprocess.CompletedProcess:
    """Run a command and return its result; never raises on a non-zero exit."""
    return subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)


def _output(done: subprocess.CompletedProcess) -> str:
    return (done.stdout or "") + (done.stderr or "")


def _must(done: subprocess.CompletedProcess, what: str) -> str:
    if done.returncode != 0:
        raise RuntimeError(f"{what} failed (exit {done.returncode}): {_output(done)[-1500:]}")
    return done.stdout


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _checkpoint_names() -> set[str]:
    if not CHECKPOINTS.is_dir():
        return set()
    return {p.name for p in CHECKPOINTS.iterdir() if CHECKPOINT_RE.match(p.name)}


def _stack_flags(project: str) -> list[str]:
    """The same flags stack.ps1 Get-ComposeFlags passes, then the base env file."""
    flags = ["-p", project, "--project-directory", str(STACK), "-f", str(COMPOSE)]
    if BUCKET_ACTIVE.is_file():
        flags += ["-f", str(BUCKET_FILE)]
    if _read_text(OVERRIDE_RECORD).strip():
        flags += ["-f", str(STACK / OVERRIDE_REL)]
        if REG_ENV.is_file():
            flags += ["--env-file", str(REG_ENV)]
    return [*flags, "--env-file", str(ENV_FILE)]


def _compose(project: str, *args: str, timeout: int = PASS_TIMEOUT) -> subprocess.CompletedProcess:
    return _run(["docker", "compose", *_stack_flags(project), *args], timeout=timeout)


def _service_id(project: str, service: str) -> str:
    out = _must(_compose(project, "ps", "-q", service), f"compose ps {service}").strip()
    if not out:
        raise RuntimeError(f"no running container for {service}")
    return out.splitlines()[0]


def _container_image(container_id: str) -> str:
    return _must(_run(["docker", "container", "inspect", "-f", "{{.Image}}", container_id]),
                 "docker container inspect").strip()


def _container_labels(container_id: str) -> dict:
    out = _must(_run(["docker", "container", "inspect", "-f", "{{json .Config.Labels}}", container_id]),
                "docker container inspect labels").strip()
    return json.loads(out) or {}


def _image_labels(image_id: str) -> dict:
    out = _must(_run(["docker", "image", "inspect", "-f", "{{json .Config.Labels}}", image_id]),
                "docker image inspect labels").strip()
    return json.loads(out) or {}


def _image_id(ref: str) -> str:
    return _must(_run(["docker", "image", "inspect", "-f", "{{.Id}}", ref]), f"docker image inspect {ref}").strip()


def _watchtower_pass(project: str) -> subprocess.CompletedProcess:
    return _compose(project, "run", "--rm", "-e", "WATCHTOWER_RUN_ONCE=true", "watchtower")


class WatchtowerLocalTest(ContractTest):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.project = cls.stack.project
        cls._check_preconditions()
        cls.port = registry_port()
        cls._seed_bystander()

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            (FLAGS / "read-only").unlink(missing_ok=True)
        finally:
            super().tearDownClass()

    @classmethod
    def _check_preconditions(cls) -> None:
        if _read_text(OVERRIDE_RECORD).strip().replace("\\", "/") != OVERRIDE_REL:
            raise RuntimeError("override not active; run stack/stack.ps1 up -ComposeOverride stack/release/watchtower.yaml")
        if not REG_ENV.is_file():
            raise RuntimeError("registry is not up; run stack/release/release.ps1 registry-up")
        for version in ("v1", "v2"):
            for name in ("build.json", "manifest.json"):
                if not (STATE_REL / version / name).is_file():
                    raise RuntimeError(f"release {version} is not built and made ({name} missing)")
        web_image = _container_image(_service_id(cls.project, "web"))
        if web_image != _image_id(cls.ref("v1")):
            raise RuntimeError("web does not run v1's digest; run stack/stack.ps1 up -ComposeOverride after promote v1")

    @classmethod
    def ref(cls, version: str) -> str:
        return f"127.0.0.1:{registry_port()}/{REPO}@{build_digest(version)}"

    @classmethod
    def _seed_bystander(cls) -> None:
        """Push the base as the bystander :live tag, start it, then push a second image with one LABEL added."""
        tag = f"127.0.0.1:{cls.port}/{BYSTANDER_REPO}:live"
        _must(_run(["docker", "pull", BYSTANDER_BASE]), "pull bystander base")
        _must(_run(["docker", "tag", BYSTANDER_BASE, tag]), "tag first bystander")
        _must(_run(["docker", "push", tag]), "push first bystander")
        _must(_compose(cls.project, "up", "-d", "--force-recreate", "bystander"), "start bystander")
        cls.bystander_id = _service_id(cls.project, "bystander")
        cls.bystander_first_image = _container_image(cls.bystander_id)

        build_dir = STATE / f"bystander-build-{uuid.uuid4().hex[:8]}"
        build_dir.mkdir(parents=True)
        try:
            (build_dir / "Dockerfile").write_text(
                f"FROM {BYSTANDER_BASE}\nLABEL cimwiki.contract.bystander=\"second\"\n", encoding="utf-8")
            _must(_run(["docker", "build", "-t", tag, str(build_dir)]), "build second bystander")
            _must(_run(["docker", "push", tag]), "push second bystander")
        finally:
            shutil.rmtree(build_dir, ignore_errors=True)
        cls.bystander_second_image = _image_id(tag)
        if cls.bystander_second_image == cls.bystander_first_image:
            raise RuntimeError("second bystander image equals the first; the test needs a newer image")

    # W1

    def test_w1_labels(self) -> None:
        web_id = _service_id(self.project, "web")
        web_labels = _container_labels(web_id)
        self.assertEqual(web_labels.get(ENABLE), "true", "web carries enable=true")
        self.assertEqual(web_labels.get(SCOPE), "cimwiki", "web carries the scope label")
        image_labels = _image_labels(_container_image(web_id))
        for key, value in LIFECYCLE.items():
            self.assertEqual(image_labels.get(key), value, f"web image label {key}")
        for service in ("db", "files", "bystander"):
            labels = _container_labels(_service_id(self.project, service))
            self.assertEqual(labels.get(SCOPE), "cimwiki", f"{service} carries the scope label")
            self.assertNotIn(ENABLE, labels, f"{service} carries no enable label")

    # W2

    def test_w2_scoped_update_through_hooks(self) -> None:
        self.assertFalse((FLAGS / "read-only").exists(), "read-only is set; clear it before W2")
        self.assertFalse((FLAGS / "deploy-mode").exists(), "deploy-mode is set; clear it before W2")
        ids = {svc: _service_id(self.project, svc) for svc in ("db", "files", "bystander")}
        checkpoints_before = _checkpoint_names()
        run_before = _read_text(FLAGS / "deploy-run")

        promoted = run_release("promote", "-Version", "v2")
        self.assertEqual(promoted.returncode, 0, _output(promoted)[-1000:])
        done = _watchtower_pass(self.project)
        self.assertEqual(done.returncode, 0, _output(done)[-1500:])
        lines = [line for line in _output(done).splitlines() if re.search(r"pre-update|post-update", line, re.I)]
        print("\nW2 watchtower lines (pre-update/post-update):")
        for line in lines:
            print(line)

        web_id = _service_id(self.project, "web")
        self.assertEqual(_container_image(web_id), _image_id(self.ref("v2")), "web runs v2's digest")
        self.assertEqual(len(_checkpoint_names() - checkpoints_before), 1, "one new checkpoint")
        self.assertNotEqual(_read_text(FLAGS / "deploy-run"), run_before, "deploy-run changed (pre-update ran)")
        self.assertFalse((FLAGS / "deploy-mode").exists(), "deploy-mode is absent after post-update")
        release = json.loads(self.api("sysop").latest(RELEASE_PAGE)[1])
        self.assertEqual(release.get("data_version"), "v2", "release page data_version is v2")
        for svc, before_id in ids.items():
            self.assertEqual(_service_id(self.project, svc), before_id, f"{svc} container id unchanged")
        self.assertEqual(_container_image(ids["bystander"]), self.bystander_first_image,
                         "bystander still runs the first bystander image")

    # W3

    def test_w3_exit_75_under_read_only_skips(self) -> None:
        read_only = FLAGS / "read-only"
        FLAGS.mkdir(parents=True, exist_ok=True)
        web_before = _container_image(_service_id(self.project, "web"))
        self.assertEqual(web_before, _image_id(self.ref("v2")), "web runs v2 before W3")
        checkpoints_before = _checkpoint_names()
        read_only.write_text("on\n", encoding="utf-8")
        try:
            promoted = run_release("promote", "-Version", "v1")
            self.assertEqual(promoted.returncode, 0, _output(promoted)[-1000:])
            done = _watchtower_pass(self.project)
            self.assertEqual(done.returncode, 0, _output(done)[-1500:])
            log = _output(done)
            lines = [line for line in log.splitlines() if LOG_RE.search(line)]
            print("\nW3 watchtower lines (skip observation):")
            for line in lines:
                print(line)
            # The skip must be logged by Watchtower itself, not only inferred from the unchanged digest.
            self.assertIn("Skipping container due to pre-update exit code 75", log, "Watchtower logged the exit 75 skip")
            self.assertIn("read-only is set; update skipped", log, "the pre-update hook logged the read-only skip")
            self.assertEqual(_container_image(_service_id(self.project, "web")), web_before,
                             "web still runs v2's digest under read-only")
            self.assertEqual(_checkpoint_names(), checkpoints_before, "no new checkpoint under read-only")
            self.assertFalse((FLAGS / "deploy-mode").exists(), "deploy-mode absent under read-only")
            self.assertTrue(read_only.is_file(), "read-only is still present")
        finally:
            read_only.unlink(missing_ok=True)


if __name__ == "__main__":
    import unittest

    unittest.main()
