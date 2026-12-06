"""Contract test for the local release path (WB-18a, contract C10). Needs the stack and the registry up.

Run: tools/dev/test.ps1 -Contract -Pattern test_release_local.py. Loopback only. The registry
and its :live tag are throwaway; nothing here touches GHCR, cosign, Watchtower or a colo host.
The tests drive stack/release/release.ps1 as a subprocess. Refusals are checked by the exit code
and by the live digest, which must not move on a refused promote.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from wikilib.canonical import canonical_bytes
from wikilib.signing import sign_ed25519

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "stack" / "release" / "release.ps1"
STATE_REL = ROOT / "stack" / "state" / "release"
KEYS = ROOT / "stack" / "state" / "keys"
REPO = "cimwiki-release"
ACCEPT = ", ".join([
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.index.v1+json",
])
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _pwsh() -> str:
    return shutil.which("pwsh") or "pwsh"


def run_release(*args: str) -> subprocess.CompletedProcess:
    """Run release.ps1 with the given arguments; never raises on a non-zero exit."""
    return subprocess.run(
        [_pwsh(), "-NoProfile", "-File", str(RELEASE), *args],
        capture_output=True, text=True, timeout=1200,
    )


def registry_port() -> int:
    text = (STATE_REL / "registry.env").read_text(encoding="ascii")
    match = re.search(r"^REG_PORT=(\d+)$", text, re.M)
    if not match:
        raise RuntimeError("registry.env has no REG_PORT")
    return int(match.group(1))


def live_digest() -> str:
    """The digest the local registry reports for the :live tag (Docker-Content-Digest)."""
    url = f"http://127.0.0.1:{registry_port()}/v2/{REPO}/manifests/live"
    req = urllib.request.Request(url, method="HEAD", headers={"Accept": ACCEPT})
    try:
        with _NO_PROXY.open(req, timeout=10) as resp:
            return resp.headers.get("Docker-Content-Digest", "")
    except urllib.error.HTTPError as exc:
        return f"http-{exc.code}"


def build_digest(version: str) -> str:
    data = json.loads((STATE_REL / version / "build.json").read_text(encoding="utf-8"))
    return data["digest"]


def build_pinned(version: str) -> bool:
    data = json.loads((STATE_REL / version / "build.json").read_text(encoding="utf-8"))
    return data.get("pinned") is True


def promote_args(version: str) -> list[str]:
    """promote -Version, plus -LocalOnly when the build recorded pinned=false (WB-19a)."""
    args = ["promote", "-Version", version]
    if not build_pinned(version):
        args.append("-LocalOnly")
    return args


class ReleaseLocalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if os.environ.get("CIMWIKI_CONTRACT") != "1":
            raise unittest.SkipTest("release contract needs the stack; run tools/dev/test.ps1 -Contract")
        if not (STATE_REL / "registry.env").is_file():
            raise RuntimeError("registry is not up; run stack/release/release.ps1 registry-up")
        for version in ("v1", "v2"):
            built = run_release("build", "-Version", version)
            if built.returncode != 0:
                raise RuntimeError(f"build {version} failed: {built.stdout}{built.stderr}")
            made = run_release("make", "-Version", version)
            if made.returncode != 0:
                raise RuntimeError(f"make {version} failed: {made.stdout}{made.stderr}")

    def test_v1_and_v2_build_to_distinct_digests(self) -> None:
        v1, v2 = build_digest("v1"), build_digest("v2")
        self.assertRegex(v1, DIGEST_RE)
        self.assertRegex(v2, DIGEST_RE)
        self.assertNotEqual(v1, v2)

    def test_promote_v1_moves_live_to_v1_digest(self) -> None:
        done = run_release(*promote_args("v1"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(live_digest(), build_digest("v1"))

    def test_one_byte_changed_manifest_is_refused_and_live_is_unchanged(self) -> None:
        before = live_digest()
        manifest = (STATE_REL / "v2" / "manifest.json").read_bytes()
        tampered = bytearray(manifest)
        tampered[10] ^= 0x01
        bad_manifest = STATE_REL / "v2" / "tampered-manifest.json"
        bad_manifest.write_bytes(bytes(tampered))
        sig = STATE_REL / "v2" / "manifest.json.sig"
        try:
            done = run_release("promote", "-Version", "v2",
                               "-ManifestPath", str(bad_manifest), "-SigPath", str(sig))
        finally:
            bad_manifest.unlink(missing_ok=True)
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(live_digest(), before)

    def test_pinned_false_is_refused_without_local_only_and_passes_with_it(self) -> None:
        # WB-19a: a validly signed v2 manifest that records pinned=false. Without -LocalOnly the pinned
        # rule refuses it and :live keeps its digest; the same promote with -LocalOnly passes.
        before = live_digest()
        obj = json.loads((STATE_REL / "v2" / "manifest.json").read_text(encoding="utf-8"))
        obj["pinned"] = False
        data = canonical_bytes(obj)
        private = (KEYS / "release.key.pem").read_bytes()
        sig_b64 = base64.b64encode(sign_ed25519(data, private)).decode("ascii") + "\n"
        unpinned = STATE_REL / "v2" / "pinned-false-manifest.json"
        unpinned_sig = STATE_REL / "v2" / "pinned-false-manifest.json.sig"
        unpinned.write_bytes(data)
        unpinned_sig.write_text(sig_b64, encoding="ascii")
        paths = ["-ManifestPath", str(unpinned), "-SigPath", str(unpinned_sig)]
        try:
            refused = run_release("promote", "-Version", "v2", *paths)
            self.assertNotEqual(refused.returncode, 0, refused.stdout + refused.stderr)
            self.assertIn("pinned", refused.stdout)
            self.assertEqual(live_digest(), before)
            passed = run_release("promote", "-Version", "v2", "-LocalOnly", *paths)
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
            self.assertEqual(live_digest(), build_digest("v2"))
        finally:
            unpinned.unlink(missing_ok=True)
            unpinned_sig.unlink(missing_ok=True)

    def test_label_mismatch_is_refused_and_live_is_unchanged(self) -> None:
        # A manifest that is validly signed but names a different bundle sha256 than the image label.
        before = live_digest()
        obj = json.loads((STATE_REL / "v2" / "manifest.json").read_text(encoding="utf-8"))
        obj["bundle"]["sha256"] = "0" * 64
        data = canonical_bytes(obj)
        private = (KEYS / "release.key.pem").read_bytes()
        sig_b64 = base64.b64encode(sign_ed25519(data, private)).decode("ascii") + "\n"
        mismatch = STATE_REL / "v2" / "label-mismatch-manifest.json"
        mismatch_sig = STATE_REL / "v2" / "label-mismatch-manifest.json.sig"
        mismatch.write_bytes(data)
        mismatch_sig.write_text(sig_b64, encoding="ascii")
        try:
            done = run_release("promote", "-Version", "v2",
                               "-ManifestPath", str(mismatch), "-SigPath", str(mismatch_sig))
        finally:
            mismatch.unlink(missing_ok=True)
            mismatch_sig.unlink(missing_ok=True)
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("org.cimwiki.bundle.sha256", done.stdout)
        self.assertEqual(live_digest(), before)


if __name__ == "__main__":
    unittest.main()
