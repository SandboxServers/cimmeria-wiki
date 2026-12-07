"""Static checks on .github/workflows/uptime.yml (LR-26): schedule, names, no literal hosts."""
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "uptime.yml"
URL_LITERAL = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
IP_LITERAL = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")


class UptimeWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.data = yaml.safe_load(cls.text)

    def test_runs_every_five_minutes_and_on_demand(self):
        on = self.data.get("on", self.data.get(True))
        self.assertEqual(set(on), {"schedule", "workflow_dispatch"})
        self.assertEqual(on["schedule"], [{"cron": "*/5 * * * *"}])

    def test_top_level_permissions_are_empty_and_job_reads_actions_only(self):
        self.assertEqual(self.data["permissions"], {})
        self.assertEqual(self.data["jobs"]["probe"]["permissions"], {"actions": "read"})

    def test_concurrency_group_and_timeouts_are_set(self):
        self.assertEqual(self.data["concurrency"]["group"], "uptime-probe")
        self.assertFalse(self.data["concurrency"]["cancel-in-progress"])
        job = self.data["jobs"]["probe"]
        self.assertIsInstance(job["timeout-minutes"], int)
        steps = {step["name"]: step for step in job["steps"]}
        for name in ("Probe the wiki", "Alert on a failure transition"):
            self.assertIn("timeout-minutes", steps[name], name)

    def test_job_and_step_names(self):
        self.assertEqual(list(self.data["jobs"]), ["probe"])
        names = [step["name"] for step in self.data["jobs"]["probe"]["steps"]]
        self.assertEqual(names, [
            "Check configuration",
            "Probe the wiki",
            "Alert on a failure transition",
            "Fail the job when the wiki is down",
        ])

    def test_probe_paths_and_base_url_variable(self):
        for path in ("index.php?title=Main_Page", "api.php?action=query&meta=siteinfo&format=json",
                     "load.php?modules=startup&only=scripts&raw=1"):
            self.assertIn(path, self.text)
        self.assertIn("vars.WIKI_BASE_URL", self.text)
        self.assertIn("WIKI_BASE_URL is not set", self.text)

    def test_only_the_alert_webhook_secret_is_named(self):
        self.assertEqual(set(re.findall(r"secrets\.([A-Za-z0-9_]+)", self.text)),
                         {"UPTIME_ALERT_WEBHOOK"})
        self.assertNotIn("secrets[", self.text)

    def test_no_url_or_ip_literal(self):
        self.assertIsNone(URL_LITERAL.search(self.text))
        self.assertIsNone(IP_LITERAL.search(self.text))
        self.assertNotIn("localhost", self.text.lower())

    def test_no_third_party_action_is_used(self):
        for job in self.data["jobs"].values():
            for step in job["steps"]:
                self.assertNotIn("uses", step)

    def test_webhook_value_is_never_echoed(self):
        # Naming the variable in a message is fine; printing its value is not.
        self.assertNotRegex(self.text, r"echo[^\n]*\$\{?UPTIME_ALERT_WEBHOOK")
        self.assertNotRegex(self.text, r"echo[^\n]*secrets\.UPTIME_ALERT_WEBHOOK")


if __name__ == "__main__":
    unittest.main()
