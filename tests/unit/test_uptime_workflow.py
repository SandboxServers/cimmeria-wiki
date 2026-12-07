"""Static checks on .github/workflows/uptime.yml (LR-26): schedule, secret scope, curl hygiene, no literal hosts."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "uptime.yml"
JQ_CANDIDATES = (
    r"C:\Program Files\Git\usr\bin\jq.exe",
    r"C:\Program Files\Git\mingw64\bin\jq.exe",
    str(ROOT / "tools" / "bin" / "jq.exe"),
)


def find_jq():
    """Return a jq executable: the PATH entry, else a known Windows location, else None."""
    found = shutil.which("jq")
    if found:
        return found
    for candidate in JQ_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


JQ = find_jq()
JQ_REASON = "jq is not on PATH or in a known location; install jq to run the transition tests"
URL_LITERAL = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
IP_LITERAL = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
ALERT_IF = "steps.probe.outputs.failed == 'true'"
FAIL_IF = "failure() || steps.probe.outputs.failed == 'true'"
SECRET_USE = "${{ secrets.UPTIME_ALERT_WEBHOOK }}"


def curl_commands(text):
    """Return each curl statement: its line plus any trailing-backslash continuation lines."""
    lines = text.splitlines()
    commands = []
    for index, line in enumerate(lines):
        if line.lstrip().startswith("#") or not re.search(r"\bcurl\b", line):
            continue
        parts = [line]
        end = index
        while parts[-1].rstrip().endswith("\\") and end + 1 < len(lines):
            end += 1
            parts.append(lines[end])
        commands.append(" ".join(parts))
    return commands


class UptimeWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.data = yaml.safe_load(cls.text)
        cls.job = cls.data["jobs"]["probe"]
        cls.steps = cls.job["steps"]
        cls.by_name = {step["name"]: step for step in cls.steps}

    def test_runs_every_five_minutes_and_on_demand(self):
        on = self.data.get("on", self.data.get(True))
        self.assertEqual(set(on), {"schedule", "workflow_dispatch"})
        self.assertEqual(on["schedule"], [{"cron": "*/5 * * * *"}])

    def test_top_level_permissions_are_empty_and_job_reads_actions_only(self):
        self.assertEqual(self.data["permissions"], {})
        self.assertEqual(self.job["permissions"], {"actions": "read"})

    def test_concurrency_group_and_timeouts_are_set(self):
        self.assertEqual(self.data["concurrency"]["group"], "uptime-probe")
        self.assertFalse(self.data["concurrency"]["cancel-in-progress"])
        self.assertIsInstance(self.job["timeout-minutes"], int)
        for name in ("Probe the wiki", "Alert on a failure transition"):
            self.assertIn("timeout-minutes", self.by_name[name], name)

    def test_step_roles_run_in_order(self):
        # Names may change; what matters is probe, then alert, then the failing exit, in that order.
        self.assertEqual(list(self.data["jobs"]), ["probe"])
        self.assertIn("probe", [step.get("id") for step in self.steps])
        probe = [i for i, s in enumerate(self.steps) if s.get("id") == "probe"][0]
        alert = [i for i, s in enumerate(self.steps) if s.get("if") == ALERT_IF][0]
        fail = [i for i, s in enumerate(self.steps) if s.get("if") == FAIL_IF][0]
        self.assertLess(probe, alert)
        self.assertLess(alert, fail)
        self.assertIn("WIKI_BASE_URL is not set", self.steps[0]["run"])

    def test_if_conditions_are_pinned(self):
        self.assertEqual(self.by_name["Alert on a failure transition"]["if"], ALERT_IF)
        self.assertEqual(self.by_name["Fail the job when the wiki is down"]["if"], FAIL_IF)
        self.assertNotIn("if", self.steps[0])
        self.assertNotIn("if", self.by_name["Probe the wiki"])

    def test_probe_paths_and_base_url_variable(self):
        for path in ("index.php?title=Main_Page", "api.php?action=query&meta=siteinfo&format=json",
                     "load.php?modules=startup&only=scripts&raw=1"):
            self.assertIn(path, self.text)
        self.assertIn("vars.WIKI_BASE_URL", self.text)
        self.assertIn("WIKI_BASE_URL is not set", self.text)

    def test_http_status_is_checked_on_main_page_and_siteinfo(self):
        self.assertEqual(self.text.count("%{http_code}"), 2)
        self.assertEqual(self.text.count('"$code" = "200"'), 2)
        self.assertIn("jq -e '.query.general'", self.text)

    def test_only_the_alert_webhook_secret_is_named(self):
        self.assertEqual(set(re.findall(r"secrets\.([A-Za-z0-9_]+)", self.text)),
                         {"UPTIME_ALERT_WEBHOOK"})
        self.assertIsNone(re.search(r"secrets(?!\.[A-Za-z_])", self.text, re.IGNORECASE))

    def test_webhook_secret_only_in_alert_step_env(self):
        self.assertNotIn("UPTIME_ALERT_WEBHOOK", str(self.data.get("env")))
        self.assertNotIn("UPTIME_ALERT_WEBHOOK", str(self.job.get("env")))
        holders = [name for name, step in self.by_name.items()
                   if "UPTIME_ALERT_WEBHOOK" in str(step.get("env", {}))]
        self.assertEqual(holders, ["Alert on a failure transition"])
        self.assertEqual(self.by_name["Alert on a failure transition"]["env"]["UPTIME_ALERT_WEBHOOK"],
                         SECRET_USE)
        for name, step in self.by_name.items():
            run = step.get("run", "")
            # The only permitted mention in run text is the environment variable reference.
            self.assertNotIn("UPTIME_ALERT_WEBHOOK", run.replace("$UPTIME_ALERT_WEBHOOK", ""), name)
            self.assertNotIn("secrets.", run, name)

    def test_every_curl_fails_on_error_and_has_a_time_limit(self):
        commands = curl_commands(self.text)
        self.assertEqual(len(commands), 4, commands)
        for command in commands:
            self.assertIn(" --fail ", command)
            self.assertIn("--max-time", command)
            self.assertIn("--proto '=https'", command)

    def test_curl_keeps_tls_and_skips_verbose_output(self):
        for command in curl_commands(self.text):
            self.assertIsNone(re.search(r"\s--?(?:verbose|insecure)\b|\s-[a-zA-Z]*[vk][a-zA-Z]*\b", command),
                              command)
        self.assertNotRegex(self.text, r"(?m)^\s*set\s+-[a-zA-Z]*x")
        self.assertNotIn("xtrace", self.text)

    def test_no_url_or_ip_literal(self):
        self.assertIsNone(URL_LITERAL.search(self.text))
        self.assertIsNone(IP_LITERAL.search(self.text))
        self.assertNotIn("localhost", self.text.lower())

    def test_no_third_party_action_is_used(self):
        for step in self.steps:
            self.assertNotIn("uses", step)

    def test_scheduled_workflow_expiry_is_noted(self):
        self.assertIn("60 days", self.text)
        self.assertIn("--event schedule", self.text)

    def test_webhook_value_is_never_echoed(self):
        # Naming the variable in a message is fine; printing its value is not.
        self.assertNotRegex(self.text, r"echo[^\n]*\$\{?UPTIME_ALERT_WEBHOOK")
        self.assertNotRegex(self.text, r"echo[^\n]*secrets\.UPTIME_ALERT_WEBHOOK")


PICK_RE = re.compile(r"jq -r --argjson current \"\$RUN_ID\" '([^']*)'")
STATE_RE = re.compile(r"jq -r '(\[\.jobs\[\][^']*)'")


def run_list(*pairs):
    """Canned `gh run list` output: (databaseId, conclusion) pairs, newest first."""
    return json.dumps([{"databaseId": run, "conclusion": conclusion} for run, conclusion in pairs])


def run_view(config, probe, fail_step, job_name="probe"):
    """Canned `gh run view --json jobs` output; each argument is a step conclusion or None (no step)."""
    steps = []
    for name, conclusion in (("Check configuration", config), ("Probe the wiki", probe),
                             ("Fail the job when the wiki is down", fail_step)):
        if conclusion is not None:
            steps.append({"name": name, "conclusion": conclusion})
    return json.dumps({"jobs": [{"name": job_name, "steps": steps}]})


@unittest.skipUnless(JQ, JQ_REASON)
class UptimeTransition(unittest.TestCase):
    """Runs the jq programs embedded in uptime.yml, so a reversed decision fails here."""

    @classmethod
    def setUpClass(cls):
        text = WORKFLOW.read_text(encoding="utf-8")
        cls.pick_program = PICK_RE.search(text).group(1)
        cls.state_program = STATE_RE.search(text).group(1)

    def jq(self, program, stdin, *args):
        result = subprocess.run([JQ, "-r", *args, program], input=stdin, capture_output=True,
                                text=True, check=True)
        return result.stdout.strip()

    def previous(self, runs, current="100"):
        return self.jq(self.pick_program, runs, "--argjson", "current", current)

    def state(self, view):
        return self.jq(self.state_program, view)

    def test_previous_probe_failed_is_down(self):
        view = run_view(config="success", probe="failure", fail_step="failure")
        self.assertEqual(self.state(view), "down")

    def test_previous_check_configuration_failed_is_not_down(self):
        # WIKI_BASE_URL unset: the probe never ran, and the first real outage after it must still alert.
        view = run_view(config="failure", probe=None, fail_step="failure")
        self.assertEqual(self.state(view), "up")

    def test_previous_probe_passed_is_not_down(self):
        view = run_view(config="success", probe="success", fail_step=None)
        self.assertEqual(self.state(view), "up")

    def test_no_probe_job_is_not_down(self):
        view = run_view(config="success", probe="failure", fail_step="failure", job_name="other")
        self.assertEqual(self.state(view), "up")

    def test_empty_run_list_is_none(self):
        self.assertEqual(self.previous("[]"), "none")

    def test_current_run_is_excluded(self):
        self.assertEqual(self.previous(run_list((100, ""), (99, "failure"))), "99")

    def test_cancelled_previous_run_is_skipped(self):
        self.assertEqual(self.previous(run_list((101, "cancelled"), (99, "success"))), "99")

    def test_skipped_previous_run_is_skipped(self):
        self.assertEqual(self.previous(run_list((101, "skipped"), (99, "failure"))), "99")

    def test_newest_eligible_run_is_chosen(self):
        self.assertEqual(self.previous(run_list((99, "success"), (98, "failure"))), "99")

    def test_only_ineligible_runs_gives_none(self):
        self.assertEqual(self.previous(run_list((100, ""), (99, "cancelled"))), "none")

    def test_failed_previous_run_decides_down_end_to_end(self):
        runs = run_list((100, ""), (99, "failure"))
        picked = self.previous(runs)
        self.assertEqual(picked, "99")
        self.assertEqual(self.state(run_view("success", "failure", "failure")), "down")


if __name__ == "__main__":
    unittest.main()
