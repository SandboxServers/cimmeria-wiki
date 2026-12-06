"""Static checks on the colo template and the local Watchtower override (WB-18c, Issue #38).

Reads YAML and text only. No Docker, no network. Loads with a loader that accepts the !reset tag.
"""

from __future__ import annotations

import ipaddress
import re
import unittest
from pathlib import Path

import yaml

from wikilib.evidence import _address_hits

ROOT = Path(__file__).resolve().parents[2]
COLO_DIR = ROOT / "deploy" / "colo"
COLO = COLO_DIR / "compose.yaml"
ENV_EXAMPLE = COLO_DIR / "env.example"
COLO_README = COLO_DIR / "README.md"
LOCAL = ROOT / "stack" / "release" / "watchtower.yaml"

ENABLE = "com.centurylinklabs.watchtower.enable"
SCOPE = "com.centurylinklabs.watchtower.scope"
WATCHTOWER_DIGEST = "sha256:849df619799241d19611336404e47d6a1c38373b1da5210aaaa1c3abd70d4187"
WEB_IMAGE = "ghcr.io/sandboxservers/cimmeria-wiki:live"
SECRET_KEY_RE = re.compile(r"PASSWORD|SECRET|TOKEN|KEY|URL|USER|SERVER|HEALTH")
REF_RE = re.compile(r"^\$\{[A-Z][A-Z0-9_]*(:\?[^}]*)?\}$")
PINNED_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
IP_TOKEN_RE = re.compile(r"[0-9A-Fa-f:.]+")
HOST_KEYS = {"hostname", "domainname", "extra_hosts", "dns", "env_file"}


class _Loader(yaml.SafeLoader):
    """SafeLoader that accepts the Compose !reset tag (the value becomes None)."""


_Loader.add_constructor("!reset", lambda loader, node: None)


def _load(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)


def _ip_literals(text: str) -> list[str]:
    """Every token that parses as an IP address, loopback included."""
    found = []
    for token in IP_TOKEN_RE.findall(text):
        try:
            ipaddress.ip_address(token)
        except ValueError:
            continue
        found.append(token)
    return found


def _walk_keys(node: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            keys.add(str(key))
            keys |= _walk_keys(value)
    elif isinstance(node, list):
        for item in node:
            keys |= _walk_keys(item)
    return keys


def _labels(svc: dict) -> dict:
    labels = svc.get("labels") or {}
    if not isinstance(labels, dict):
        raise AssertionError("labels must be a mapping in this template")
    return labels


def _flag_value(cmd: list, flag: str) -> str | None:
    if flag not in cmd:
        return None
    index = cmd.index(flag)
    return str(cmd[index + 1]) if index + 1 < len(cmd) else None


class ColoTemplateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.colo = _load(COLO)
        cls.local = _load(LOCAL)
        cls.colo_text = COLO.read_text(encoding="utf-8")
        cls.env_text = ENV_EXAMPLE.read_text(encoding="utf-8")
        cls.local_text = LOCAL.read_text(encoding="utf-8")
        cls.readme_text = COLO_README.read_text(encoding="utf-8")

    def _both(self):
        return (("local", self.local["services"]), ("colo", self.colo["services"]))

    def test_t1_only_web_carries_enable_label(self) -> None:
        for name, services in self._both():
            with self.subTest(file=name):
                enabled = sorted(s for s, svc in services.items() if _labels(svc).get(ENABLE) == "true")
                self.assertEqual(enabled, ["web"])

    def test_t2_every_service_carries_scope_label(self) -> None:
        for name, services in self._both():
            for svc_name, svc in services.items():
                with self.subTest(file=name, service=svc_name):
                    self.assertEqual(_labels(svc).get(SCOPE), "cimwiki")

    def test_t3_images_are_pinned_except_web_and_local_bystander(self) -> None:
        for svc_name, svc in self.colo["services"].items():
            if svc_name == "web":
                self.assertEqual(svc["image"], WEB_IMAGE)
                self.assertNotIn("build", svc)
            elif "image" in svc:
                with self.subTest(file="colo", service=svc_name):
                    self.assertRegex(str(svc["image"]), PINNED_RE)
        for svc_name, svc in self.local["services"].items():
            if svc_name in ("web", "bystander") or "image" not in svc:
                continue
            with self.subTest(file="local", service=svc_name):
                self.assertRegex(str(svc["image"]), PINNED_RE)
        self.assertIsNone(self.local["services"]["web"]["build"])

    def test_t4_watchtower_flags_and_digest(self) -> None:
        for name, doc in (("local", self.local), ("colo", self.colo)):
            with self.subTest(file=name):
                wt = doc["services"]["watchtower"]
                cmd = [str(c) for c in wt["command"]]
                self.assertEqual(_flag_value(cmd, "--scope"), "cimwiki")
                self.assertIn("--label-enable", cmd)
                self.assertEqual(_flag_value(cmd, "--interval"), "300")
                self.assertIn("--enable-lifecycle-hooks", cmd)
                self.assertIn("--include-restarting", cmd)
                self.assertFalse(any(c.startswith("--cleanup") for c in cmd))
                env = wt.get("environment") or {}
                self.assertNotEqual(str(env.get("WATCHTOWER_CLEANUP", "false")).lower(), "true")
                self.assertTrue(wt["image"].endswith("@" + WATCHTOWER_DIGEST))

    def test_t5_docker_socket_mounts_are_read_only(self) -> None:
        for name, services in self._both():
            mounts = [str(v) for svc in services.values() for v in (svc.get("volumes") or [])
                      if "docker.sock" in str(v)]
            with self.subTest(file=name):
                self.assertTrue(mounts)
                for mount in mounts:
                    self.assertTrue(mount.endswith(":ro"), mount)

    def test_t6_colo_text_has_no_ip_literal_including_loopback(self) -> None:
        self.assertEqual(_ip_literals(self.colo_text), [])
        self.assertEqual(_ip_literals(self.env_text), [])

    def test_t6_local_file_has_no_non_loopback_literal(self) -> None:
        self.assertFalse(_address_hits(self.local_text))

    def test_t7_colo_secret_values_are_references_without_default(self) -> None:
        for svc_name, svc in self.colo["services"].items():
            for key, value in (svc.get("environment") or {}).items():
                if not SECRET_KEY_RE.search(key):
                    continue
                if key == "MARIADB_USER" and value == "wiki":
                    continue
                with self.subTest(service=svc_name, key=key):
                    self.assertRegex(str(value), REF_RE)

    def test_t7_env_example_values_are_empty_and_names_match_compose(self) -> None:
        names = []
        for line in self.env_text.splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            name, _sep, value = line.partition("=")
            self.assertEqual(value, "", line)
            names.append(name)
        self.assertEqual(sorted(names), sorted(set(names)))
        refs = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", self.colo_text))
        self.assertEqual(set(names), refs)

    def test_t8_no_host_keys_no_published_ports_no_literal_urls(self) -> None:
        self.assertEqual(_walk_keys(self.colo) & HOST_KEYS, set())
        for svc_name, svc in self.colo["services"].items():
            with self.subTest(service=svc_name):
                self.assertNotIn("ports", svc)
        for text in (self.colo_text, self.env_text):
            self.assertIsNone(re.search(r"https?://", text, re.IGNORECASE))

    def test_t9_watchtower_has_no_registry_credential(self) -> None:
        wt = self.colo["services"]["watchtower"]
        mounts = [str(m) for m in (wt.get("volumes") or [])]
        self.assertFalse(any("config.json" in m or ".docker" in m for m in mounts))
        env = wt.get("environment") or {}
        self.assertNotIn("REPO_USER", env)
        self.assertNotIn("REPO_PASS", env)

    def test_t10_web_state_mounts_use_the_colo_paths(self) -> None:
        mounts = [str(m) for m in self.colo["services"]["web"]["volumes"]]
        for expected in (
            "./state/flags:/cimwiki/flags",
            "./state/checkpoints:/cimwiki/checkpoints",
            "./state/logs:/cimwiki/logs",
            "./state/LocalSettings.php:/var/www/html/LocalSettings.php:ro",
        ):
            self.assertIn(expected, mounts)

    def test_t11_readme_has_no_ip_and_no_name_value_pair(self) -> None:
        self.assertEqual(_ip_literals(self.readme_text), [])
        self.assertIsNone(re.search(r"[A-Za-z_][A-Za-z0-9_]*=\S", self.readme_text))

    def test_t12_web_joins_external_edge_network_named_by_env(self) -> None:
        # Caddy reaches web over the external edge network; the name comes from an env reference.
        edge = self.colo["networks"]["edge"]
        self.assertIs(edge.get("external"), True)
        self.assertRegex(str(edge.get("name")), REF_RE)
        self.assertIn("edge", self.colo["services"]["web"]["networks"])


if __name__ == "__main__":
    unittest.main()
