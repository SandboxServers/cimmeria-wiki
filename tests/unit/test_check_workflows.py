"""Workflow policy check: the real folder passes, and each rule breaks alone."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL_DIR = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "tools" / "ci"))

from check_workflows import LOCAL_ONLY, problems  # noqa: E402

# Minimal uptime-shaped workflow: schedule and manual triggers, the webhook secret, actions: read.
UPTIME_FIXTURE = """name: uptime

on:
  schedule:
    - cron: "*/5 * * * *"
  workflow_dispatch:

permissions: {}

jobs:
  probe:
    permissions:
      actions: read
      contents: read
    runs-on: ubuntu-latest
    steps:
      - name: Alert
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          HOOK: ${{ secrets.UPTIME_ALERT_WEBHOOK }}
        run: echo probe
"""


class WorkflowPolicy(unittest.TestCase):
    def mutate(self, name, old, new):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "workflows"
            shutil.copytree(REAL_DIR, target)
            path = target / name
            text = path.read_text(encoding="utf-8")
            self.assertEqual(text.count(old), 1, f"fixture text not unique in {name}")
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            return problems(target)

    def test_real_folder_has_no_problems(self):
        self.assertEqual(problems(REAL_DIR), [])

    def test_pull_request_target_is_rejected(self):
        found = self.mutate("ci.yml", "  pull_request:\n",
                            "  pull_request:\n  pull_request_target:\n")
        self.assertEqual(len(found), 1, found)

    def test_self_hosted_runner_is_rejected(self):
        found = self.mutate("ci.yml", "runs-on: ubuntu-latest", "runs-on: self-hosted")
        self.assertEqual(len(found), 1, found)

    def test_unpinned_action_is_rejected(self):
        found = self.mutate("ci.yml",
                            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
                            "actions/checkout@v4")
        self.assertEqual(len(found), 1, found)

    def test_id_token_outside_release_is_rejected(self):
        found = self.mutate("ci.yml", "      contents: read\n    runs-on: ubuntu-latest",
                            "      contents: read\n      id-token: write\n    runs-on: ubuntu-latest")
        self.assertEqual(len(found), 1, found)

    def test_missing_top_level_permissions_is_rejected(self):
        found = self.mutate("ci.yml", "permissions: {}\n", "")
        self.assertEqual(len(found), 1, found)

    def test_packages_write_outside_image_is_rejected(self):
        found = self.mutate("ci.yml", "      contents: read\n    runs-on: ubuntu-latest",
                            "      contents: read\n      packages: write\n    runs-on: ubuntu-latest")
        self.assertEqual(len(found), 1, found)

    def test_secret_outside_allowlist_is_rejected(self):
        found = self.mutate("ci.yml", "        run: python -m pip install -r requirements-dev.txt",
                            "        env:\n          TOKEN: ${{ secrets.FOO }}\n"
                            "        run: python -m pip install -r requirements-dev.txt")
        self.assertEqual(len(found), 1, found)

    def test_id_token_with_contents_write_in_one_job_is_rejected(self):
        # Grants contents: write to the manifest job, which already holds id-token: write.
        found = self.mutate("release.yml", "      contents: read\n      packages: read",
                            "      contents: write\n      packages: read")
        self.assertEqual(found, [
            "release.yml: job manifest combines id-token: write with contents: write"])

    def test_push_trigger_on_image_is_rejected(self):
        found = self.mutate("image.yml", "on:\n  workflow_dispatch:\n",
                            "on:\n  workflow_dispatch:\n  push:\n")
        self.assertEqual(len(found), 1, found)

    # LR-26: uptime.yml alone may name UPTIME_ALERT_WEBHOOK (only on schedule or manual runs)
    # and alone may hold actions: read. Every other workflow keeps the old rules.

    def fixture_problems(self, text, name="uptime.yml"):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)
            (target / name).write_text(text, encoding="utf-8")
            return problems(target)

    def test_uptime_workflow_with_webhook_and_actions_read_passes(self):
        self.assertEqual(self.fixture_problems(UPTIME_FIXTURE), [])

    def test_uptime_webhook_in_another_workflow_is_rejected(self):
        found = self.mutate("ci.yml", "        run: python -m pip install -r requirements-dev.txt",
                            "        env:\n          HOOK: ${{ secrets.UPTIME_ALERT_WEBHOOK }}\n"
                            "        run: python -m pip install -r requirements-dev.txt")
        self.assertEqual(found, [
            "ci.yml: references secrets.UPTIME_ALERT_WEBHOOK, which this workflow may not use"])

    def test_uptime_webhook_with_pull_request_trigger_is_rejected(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace("on:\n", "on:\n  pull_request:\n", 1))
        self.assertEqual(found, [
            "uptime.yml: references secrets.UPTIME_ALERT_WEBHOOK, which this workflow may not use"])

    def test_uptime_webhook_with_push_trigger_is_rejected(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace("on:\n", "on:\n  push:\n", 1))
        self.assertEqual(found, [
            "uptime.yml: references secrets.UPTIME_ALERT_WEBHOOK, which this workflow may not use"])

    def test_actions_read_in_another_workflow_is_rejected(self):
        found = self.mutate("ci.yml", "      contents: read\n    runs-on: ubuntu-latest",
                            "      contents: read\n      actions: read\n    runs-on: ubuntu-latest")
        self.assertEqual(found, [
            "ci.yml: job test grants Actions access, only uptime.yml may"])

    def test_secret_indexing_is_rejected_in_uptime(self):
        text = UPTIME_FIXTURE.replace(
            "${{ secrets.UPTIME_ALERT_WEBHOOK }}", "${{ secrets['UPTIME_ALERT_WEBHOOK'] }}")
        self.assertEqual(self.fixture_problems(text), [
            "uptime.yml: indexes secrets[...], name each secret as secrets.NAME instead"])

    def test_secret_indexing_is_rejected_in_another_workflow(self):
        found = self.mutate("ci.yml", "        run: python -m pip install -r requirements-dev.txt",
                            "        env:\n          X: ${{ secrets[format('GITHUB_%s', 'TOKEN')] }}\n"
                            "        run: python -m pip install -r requirements-dev.txt")
        self.assertEqual(found, [
            "ci.yml: indexes secrets[...], name each secret as secrets.NAME instead"])

    # WB-19a: the local-only waiver flags are never allowed in a workflow file.

    def test_local_only_flag_in_a_workflow_is_rejected(self):
        found = self.mutate("ci.yml", "permissions: {}\n",
                            "permissions: {}\n# python tools/release/check_promote.py --local-only\n")
        self.assertEqual(found, [
            "ci.yml: contains --local-only or -LocalOnly, which are for local drills only"])

    def test_local_only_switch_in_a_workflow_is_rejected(self):
        found = self.mutate("image.yml", "on:\n  workflow_dispatch:\n",
                            "on:\n  workflow_dispatch:\n# stack/release/release.ps1 promote -LocalOnly\n")
        self.assertEqual(found, [
            "image.yml: contains --local-only or -LocalOnly, which are for local drills only"])

    def test_local_only_abbreviations_and_case_are_matched(self):
        for flag in ("-LocalOnly", "-localonly", "-LOCALONLY", "-LocalO", "-localo", "-Local",
                     "--local-only", "--LOCAL-ONLY", "--local", "--local=1", "-LocalOnly:$true"):
            with self.subTest(flag=flag):
                self.assertIsNotNone(LOCAL_ONLY.search(f"run: x {flag}"))

    def test_local_only_lookalikes_are_not_matched(self):
        for text in ("--localhost", "-Localized", "--local-only-x", "git-local", "localonly", "Local",
                     "--local_only", "-LocalOnlyX"):
            with self.subTest(text=text):
                self.assertIsNone(LOCAL_ONLY.search(f"run: x {text}"))

    def test_local_only_abbreviation_in_a_workflow_is_rejected(self):
        found = self.mutate("ci.yml", "permissions: {}\n",
                            "permissions: {}\n# python tools/release/check_promote.py --localo\n")
        self.assertEqual(found, [
            "ci.yml: contains --local-only or -LocalOnly, which are for local drills only"])

    # WB-17 job-level rules. Reverting a rule makes its test fail: the mutated file then
    # yields no problem (or the wrong one), so the exact-list assertion fails.

    def test_id_token_in_promote_is_rejected(self):
        # Rule: id-token: write only in job manifest. promote also holds packages: write,
        # so the packages/id-token combination rule reports a second problem.
        found = self.mutate("release.yml",
                            "    needs: publish\n    permissions:\n      contents: read\n      packages: write\n",
                            "    needs: publish\n    permissions:\n      contents: read\n"
                            "      packages: write\n      id-token: write\n")
        self.assertEqual(found, [
            "release.yml: job promote holds id-token: write, only job manifest may",
            "release.yml: job promote combines packages: write with id-token: write"])

    def test_verify_blob_without_identity_is_rejected(self):
        # Rule: every cosign verify-blob in release.yml carries the pinned identity.
        found = self.mutate("release.yml",
                            '--certificate-identity "https://github.com/SandboxServers/cimmeria-wiki/'
                            '.github/workflows/release.yml@refs/heads/main" \\\n'
                            "            --certificate-oidc-issuer https://token.actions.githubusercontent.com \\\n"
                            "            manifest.json\n      - name: Read image digest",
                            "--certificate-oidc-issuer https://token.actions.githubusercontent.com \\\n"
                            "            manifest.json\n      - name: Read image digest")
        self.assertEqual(found, [
            "release.yml: cosign verify-blob has no --certificate-identity pinned to "
            "SandboxServers/cimmeria-wiki on refs/heads/main"])

    def test_verify_blob_on_another_branch_is_rejected(self):
        # Rule: the identity must end in @refs/heads/main, not any other ref.
        found = self.mutate("release.yml",
                            "release.yml@refs/heads/main\" \\\n"
                            "            --certificate-oidc-issuer https://token.actions.githubusercontent.com \\\n"
                            "            manifest.json\n      - name: Read image digest",
                            "release.yml@refs/heads/feature\" \\\n"
                            "            --certificate-oidc-issuer https://token.actions.githubusercontent.com \\\n"
                            "            manifest.json\n      - name: Read image digest")
        self.assertEqual(len(found), 1, found)
        self.assertIn("--certificate-identity pinned", found[0])

    def test_packages_write_in_release_manifest_is_rejected(self):
        # Rule: packages: write only in image.yml (any job) and in release.yml job promote.
        found = self.mutate("release.yml", "      contents: read\n      packages: read\n      id-token: write",
                            "      contents: read\n      packages: write\n      id-token: write")
        self.assertEqual(found, [
            "release.yml: packages: write is only allowed in job promote",
            "release.yml: job manifest combines packages: write with id-token: write"])

    def test_imagetools_create_without_prefer_index_is_rejected(self):
        # Rule (WB-18 hotfix): every imagetools create in release.yml carries
        # --prefer-index=false, so :live is a carbon copy of the verified digest.
        found = self.mutate("release.yml",
                            'imagetools create --prefer-index=false --tag "$IMAGE_REPO:live"',
                            'imagetools create --tag "$IMAGE_REPO:live"')
        self.assertEqual(found, [
            "release.yml: docker buildx imagetools create lacks --prefer-index=false"])

    def test_packages_write_with_contents_write_in_promote_is_rejected(self):
        # Rule: packages: write never combines with contents: write in one job.
        found = self.mutate("release.yml",
                            "    needs: publish\n    permissions:\n      contents: read\n      packages: write\n",
                            "    needs: publish\n    permissions:\n      contents: write\n      packages: write\n")
        self.assertEqual(found, [
            "release.yml: job promote combines packages: write with contents: write"])


if __name__ == "__main__":
    unittest.main()
