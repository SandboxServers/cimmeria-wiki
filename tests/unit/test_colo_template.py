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
COLO_NGINX = COLO_DIR / "nginx.conf"
COLO_LOGROTATE = COLO_DIR / "logrotate" / "cimwiki"
LOCAL = ROOT / "stack" / "release" / "watchtower.yaml"
STACK_NGINX = ROOT / "stack" / "files" / "nginx.conf"

ENABLE = "com.centurylinklabs.watchtower.enable"
SCOPE = "com.centurylinklabs.watchtower.scope"
WATCHTOWER_DIGEST = "sha256:849df619799241d19611336404e47d6a1c38373b1da5210aaaa1c3abd70d4187"
WEB_IMAGE = "ghcr.io/sandboxservers/cimmeria-wiki:live"
SECRET_KEY_RE = re.compile(r"PASSWORD|SECRET|TOKEN|KEY|URL|USER|SERVER|HEALTH")
REF_RE = re.compile(r"^\$\{[A-Z][A-Z0-9_]*(:\?[^}]*)?\}$")
PINNED_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
WEB_PORT_RE = re.compile(r"^127\.0\.0\.1:\$\{CIMWIKI_HTTP_PORT[^}]*\}:80$")
FILES_PORT_RE = re.compile(r"^127\.0\.0\.1:\$\{CIMWIKI_FILES_PORT[^}]*\}:80$")
LOOPBACK_PORT_TEXTS = ('"127.0.0.1:${CIMWIKI_HTTP_PORT', '"127.0.0.1:${CIMWIKI_FILES_PORT')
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


def _seconds(value: object) -> int:
    match = re.fullmatch(r"(\d+)s", str(value))
    if not match:
        raise AssertionError(f"start_period must be whole seconds: {value!r}")
    return int(match.group(1))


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

    def test_t1_no_colo_service_enables_the_global_watchtower(self) -> None:
        # The host runs a global Watchtower with WATCHTOWER_LABEL_ENABLE=true: enable=true here would hand it a container.
        enabled = sorted(s for s, svc in self.colo["services"].items() if _labels(svc).get(ENABLE) == "true")
        self.assertEqual(enabled, [])
        self.assertEqual(_labels(self.colo["services"]["web"]).get(SCOPE), "cimwiki")
        for svc_name in ("db", "files", "watchtower"):
            with self.subTest(service=svc_name):
                self.assertEqual(_labels(self.colo["services"][svc_name]).get(ENABLE), "false")
        # The local override keeps its own enable label on web only.
        local_enabled = sorted(s for s, svc in self.local["services"].items() if _labels(svc).get(ENABLE) == "true")
        self.assertEqual(local_enabled, ["web"])

    def test_t2_scope_label_rule_per_file(self) -> None:
        # Local override: every service is scoped, as before. Colo: only web is in our scope.
        for svc_name, svc in self.local["services"].items():
            with self.subTest(file="local", service=svc_name):
                self.assertEqual(_labels(svc).get(SCOPE), "cimwiki")
        for svc_name, svc in self.colo["services"].items():
            with self.subTest(file="colo", service=svc_name):
                expected = "cimwiki" if svc_name == "web" else None
                self.assertEqual(_labels(svc).get(SCOPE), expected)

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

    def test_t4_local_watchtower_keeps_label_enable(self) -> None:
        cmd = [str(c) for c in self.local["services"]["watchtower"]["command"]]
        self.assertEqual(_flag_value(cmd, "--scope"), "cimwiki")
        self.assertIn("--label-enable", cmd)
        self._assert_common_watchtower_flags(self.local["services"]["watchtower"])

    def test_t4_colo_watchtower_has_scope_and_no_label_enable(self) -> None:
        wt = self.colo["services"]["watchtower"]
        cmd = [str(c) for c in wt["command"]]
        self.assertEqual(_flag_value(cmd, "--scope"), "cimwiki")
        self.assertNotIn("--label-enable", cmd)
        self._assert_common_watchtower_flags(wt)

    def _assert_common_watchtower_flags(self, wt: dict) -> None:
        cmd = [str(c) for c in wt["command"]]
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

    def test_t6_colo_text_has_no_ip_literal_except_the_two_loopback_ports(self) -> None:
        # The only address allowed in the colo file is the loopback bind on web's and files' port lines (checked by t8).
        self.assertEqual(self.colo_text.count("127.0.0.1"), 2)
        text_without_ports = self.colo_text
        for text in LOOPBACK_PORT_TEXTS:
            self.assertEqual(self.colo_text.count(text), 1, text)
            text_without_ports = text_without_ports.replace(text, "")
        self.assertEqual(_ip_literals(text_without_ports), [])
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
        self.assertIn("CIMWIKI_HTTP_PORT", names)
        self.assertIn("CIMWIKI_FILES_PORT", names)
        self.assertNotIn("CIMWIKI_EDGE_NETWORK", names)

    def test_t8_web_and_files_each_publish_one_loopback_port(self) -> None:
        self.assertEqual(_walk_keys(self.colo) & HOST_KEYS, set())
        published = {}
        for svc_name, svc in self.colo["services"].items():
            ports = [str(p) for p in svc.get("ports") or []]
            if ports:
                published[svc_name] = ports
        self.assertEqual(sorted(published), ["files", "web"])
        self.assertEqual(sum(len(p) for p in published.values()), 2)
        self.assertEqual(len(published["web"]), 1)
        self.assertRegex(published["web"][0], WEB_PORT_RE)
        self.assertEqual(len(published["files"]), 1)
        self.assertRegex(published["files"][0], FILES_PORT_RE)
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

    def test_t12_web_and_files_join_public_and_db_joins_wiki_only(self) -> None:
        # The host proxy is on the host network and cannot join a docker network, so no network is external.
        # files joins public only: it publishes its port there and must not reach db, so it is not on wiki.
        networks = self.colo["networks"]
        self.assertEqual(sorted(networks), ["public", "wiki"])
        for name, net in networks.items():
            with self.subTest(network=name):
                self.assertFalse((net or {}).get("external"))
        self.assertIs(networks["wiki"].get("internal"), True)
        self.assertIsNone(networks["public"].get("internal"))
        self.assertEqual(sorted(self.colo["services"]["web"]["networks"]), ["public", "wiki"])
        self.assertEqual(sorted(self.colo["services"]["files"]["networks"]), ["public"])
        self.assertEqual(sorted(self.colo["services"]["db"]["networks"]), ["wiki"])
        self.assertNotIn("edge", self.colo_text)

    def test_t13_colo_nginx_conf_is_a_copy_of_the_stack_file(self) -> None:
        self.assertEqual(COLO_NGINX.read_bytes(), STACK_NGINX.read_bytes())
        files_mounts = [str(v) for v in self.colo["services"]["files"]["volumes"]]
        self.assertIn("./nginx.conf:/etc/nginx/conf.d/default.conf:ro", files_mounts)
        self.assertEqual(_ip_literals(COLO_NGINX.read_text(encoding="utf-8")), [])

    def test_t14_web_and_files_have_healthchecks(self) -> None:
        # web: php is in the image, so the probe is a php command with no address literal (localhost).
        web_hc = self.colo["services"]["web"]["healthcheck"]
        self.assertEqual(web_hc["test"][:3], ["CMD", "php", "-r"])
        self.assertIn("localhost", web_hc["test"][3])
        # Compose writes a literal $ as $$, so the probe's variable must appear in the escaped form.
        self.assertIn("$$f=@fsockopen(", web_hc["test"][3])
        self.assertIn("api.php?action=query&meta=siteinfo&format=json", web_hc["test"][3])
        # Apache can take a while to start, so the first probes must not count against the container.
        self.assertGreaterEqual(_seconds(web_hc["start_period"]), 60)
        # files: busybox wget in the alpine image; any HTTP response passes, because / answers 404.
        files_hc = self.colo["services"]["files"]["healthcheck"]
        self.assertEqual(files_hc["test"][0], "CMD-SHELL")
        self.assertIn("wget", files_hc["test"][1])
        self.assertIn("grep -q HTTP", files_hc["test"][1])
        # The address comes from hostname -i, first field via cut, because nginx listens on IPv4 only.
        self.assertIn("hostname -i", files_hc["test"][1])
        self.assertIn("cut", files_hc["test"][1])
        for svc_name in ("web", "files"):
            hc = self.colo["services"][svc_name]["healthcheck"]
            with self.subTest(service=svc_name):
                for key in ("interval", "timeout", "retries", "start_period"):
                    self.assertIn(key, hc)

    def test_t15_every_service_caps_json_file_logs(self) -> None:
        for svc_name, svc in self.colo["services"].items():
            with self.subTest(service=svc_name):
                logging = svc.get("logging") or {}
                self.assertEqual(logging.get("driver"), "json-file")
                options = logging.get("options") or {}
                self.assertEqual(str(options.get("max-size")), "10m")
                self.assertEqual(str(options.get("max-file")), "5")

    def test_t16_logrotate_file_rotates_state_logs(self) -> None:
        text = COLO_LOGROTATE.read_text(encoding="utf-8")
        lines = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        self.assertEqual(lines[0], "/opt/cimwiki/state/logs/*.log {")
        self.assertEqual(lines[-1], "}")
        directives = set(lines[1:-1])
        for expected in ("weekly", "maxsize 10M", "rotate 8", "compress", "copytruncate", "missingok", "notifempty"):
            with self.subTest(directive=expected):
                self.assertIn(expected, directives)
        self.assertEqual(_ip_literals(text), [])
        self.assertIsNone(re.search(r"https?://", text, re.IGNORECASE))

    def test_t17_readme_has_logrotate_step_and_health_section(self) -> None:
        self.assertIn("7. Logrotate: copy `deploy/colo/logrotate/cimwiki`", self.readme_text)
        self.assertIn("## Health and logs", self.readme_text)
        self.assertIn("/etc/logrotate.d/cimwiki", self.readme_text)

    def test_t18_captcha_names_pass_through_with_empty_default(self) -> None:
        # Optional names (LR-13): an empty default keeps the captcha off. They are not :? required references.
        web_env = self.colo["services"]["web"]["environment"]
        for key in ("CIMWIKI_CAPTCHA_QUESTION", "CIMWIKI_CAPTCHA_ANSWER"):
            with self.subTest(key=key):
                self.assertEqual(web_env.get(key), "${" + key + ":-}")
                self.assertRegex(self.env_text, rf"(?m)^{key}=$")


if __name__ == "__main__":
    unittest.main()
