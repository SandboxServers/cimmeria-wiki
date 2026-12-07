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
ON_BLOCK = """on:
  schedule:
    - cron: "*/5 * * * *"
  workflow_dispatch:
"""
SECRET_MSG = "uptime.yml: references secrets.UPTIME_ALERT_WEBHOOK, which this workflow may not use"
TOKEN_MSG = ("uptime.yml: references secrets without a direct .NAME (indexed, spread or passed whole), "
             "name each secret as secrets.NAME")
KEY_MSG = ("uptime.yml: job probe passes secrets by key (secrets: inherit or a map), "
           "name each secret as secrets.NAME")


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
        self.assertEqual(self.fixture_problems(text), [TOKEN_MSG])

    def test_secret_indexing_is_rejected_in_another_workflow(self):
        found = self.mutate("ci.yml", "        run: python -m pip install -r requirements-dev.txt",
                            "        env:\n          X: ${{ secrets[format('GITHUB_%s', 'TOKEN')] }}\n"
                            "        run: python -m pip install -r requirements-dev.txt")
        self.assertEqual(found, [TOKEN_MSG.replace("uptime.yml", "ci.yml")])

    def test_tojson_of_secrets_is_rejected_in_uptime(self):
        text = UPTIME_FIXTURE.replace("${{ secrets.UPTIME_ALERT_WEBHOOK }}", "${{ toJSON(secrets) }}")
        self.assertEqual(self.fixture_problems(text), [TOKEN_MSG])

    def test_spaced_secrets_dot_name_is_rejected_in_uptime(self):
        text = UPTIME_FIXTURE.replace("${{ secrets.UPTIME_ALERT_WEBHOOK }}",
                                      "${{ secrets . UPTIME_ALERT_WEBHOOK }}")
        self.assertEqual(self.fixture_problems(text), [TOKEN_MSG])

    def test_job_level_secrets_inherit_is_rejected_in_uptime(self):
        text = UPTIME_FIXTURE.replace("    runs-on: ubuntu-latest\n",
                                      "    runs-on: ubuntu-latest\n    secrets: inherit\n", 1)
        self.assertEqual(self.fixture_problems(text), [
            TOKEN_MSG, KEY_MSG])

    def test_mixed_case_secrets_context_is_checked(self):
        text = UPTIME_FIXTURE.replace("secrets.UPTIME_ALERT_WEBHOOK", "SECRETS.OTHER_NAME")
        self.assertEqual(self.fixture_problems(text), [
            "uptime.yml: references secrets.OTHER_NAME, which this workflow may not use"])

    # LR-26 fix round: uptime.yml may hold only read scopes, and actions: read at most.

    def test_uptime_actions_write_is_rejected(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace(
            "      actions: read\n", "      actions: write\n", 1))
        self.assertEqual(found, ["uptime.yml: job probe sets actions: write, uptime.yml may only read"])

    def test_uptime_contents_write_is_rejected(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace(
            "      contents: read\n", "      contents: write\n", 1))
        self.assertEqual(found, ["uptime.yml: job probe sets contents: write, uptime.yml may only read"])

    def test_uptime_read_all_is_rejected(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace(
            "    permissions:\n      actions: read\n      contents: read\n", "    permissions: read-all\n", 1))
        self.assertEqual(found, ["uptime.yml: job probe is read-all, uptime.yml may only grant read scopes"])

    def test_uptime_write_all_is_rejected(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace(
            "    permissions:\n      actions: read\n      contents: read\n", "    permissions: write-all\n", 1))
        self.assertIn("uptime.yml: job probe is write-all, uptime.yml may only grant read scopes", found)

    def test_uptime_top_level_read_all_is_rejected(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace("permissions: {}\n", "permissions: read-all\n", 1))
        self.assertEqual(found, ["uptime.yml: top level is read-all, uptime.yml may only grant read scopes"])

    def test_read_all_in_another_workflow_is_rejected(self):
        found = self.mutate("ci.yml", "permissions: {}\n", "permissions: read-all\n")
        self.assertEqual(found, ["ci.yml: top level grants Actions access, only uptime.yml may"])

    # LR-26 fix round: the webhook secret is allowed only under these trigger forms (and no others).

    def test_uptime_trigger_forms_that_are_schedule_or_dispatch_pass(self):
        forms = {
            "string": "on: schedule\n",
            "list": "on: [schedule, workflow_dispatch]\n",
            "quoted key": '"on":\n  schedule:\n    - cron: "*/5 * * * *"\n  workflow_dispatch:\n',
            "boolean key": 'true:\n  schedule:\n    - cron: "*/5 * * * *"\n  workflow_dispatch:\n',
        }
        for form, block in forms.items():
            with self.subTest(form=form):
                self.assertEqual(self.fixture_problems(UPTIME_FIXTURE.replace(ON_BLOCK, block)), [])

    def test_uptime_trigger_forms_with_other_events_are_rejected(self):
        forms = {
            "list with push": "on: [schedule, push]\n",
            "boolean key with workflow_run": 'true:\n  workflow_run:\n    workflows: ["ci"]\n    types: [completed]\n',
            "mapping with workflow_call": "on:\n  schedule:\n    - cron: \"*/5 * * * *\"\n  workflow_call:\n",
        }
        for form, block in forms.items():
            with self.subTest(form=form):
                found = self.fixture_problems(UPTIME_FIXTURE.replace(ON_BLOCK, block))
                self.assertEqual(found, [SECRET_MSG])

    def test_uptime_secret_is_rejected_under_other_file_names(self):
        for name in ("uptime.yaml", "Uptime.yml"):
            with self.subTest(name=name):
                self.assertEqual(self.fixture_problems(UPTIME_FIXTURE, name=name), [
                    f"{name}: job probe grants Actions access, only uptime.yml may",
                    f"{name}: references secrets.UPTIME_ALERT_WEBHOOK, which this workflow may not use"])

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

    # LR-26 fix round: the parsed YAML values are scanned too, and escapes in a double-quoted
    # expression are refused. Each exact-list assertion fails if the parsed-value scan is removed.

    ESCAPE_MSG = ("uptime.yml: a double-quoted expression uses a \\x, \\u or line-break escape, "
                  "write it without escapes")
    OTHER_MSG = "uptime.yml: references secrets.OTHER_NAME, which this workflow may not use"
    HOOK_PLAIN = "HOOK: ${{ secrets.UPTIME_ALERT_WEBHOOK }}"

    def hook_fixture(self, value):
        return UPTIME_FIXTURE.replace(self.HOOK_PLAIN, "HOOK: " + value, 1)

    def test_escaped_secrets_word_in_double_quotes_is_rejected(self):
        # \x73 decodes to "s": the raw text holds no "secrets." but the parsed value does.
        found = self.fixture_problems(self.hook_fixture(r'"${{ \x73ecrets.OTHER_NAME }}"'))
        self.assertEqual(found, [self.OTHER_MSG, self.ESCAPE_MSG])

    def test_line_folded_secrets_word_in_double_quotes_is_rejected(self):
        # A backslash before a line break joins "sec" and "rets" once the YAML is parsed.
        value = '"${{ sec\\\n            rets.OTHER_NAME }}"'
        found = self.fixture_problems(self.hook_fixture(value))
        self.assertEqual(found, [self.OTHER_MSG, self.ESCAPE_MSG])

    def test_escaped_tojson_of_secrets_is_rejected(self):
        found = self.fixture_problems(self.hook_fixture(r'"${{ toJSON(\x73ecrets) }}"'))
        self.assertEqual(found, [TOKEN_MSG, self.ESCAPE_MSG])

    def test_unicode_escaped_secrets_word_is_rejected(self):
        escaped = '"${{ ' + chr(92) + 'u0073ecrets.OTHER_NAME }}"'
        found = self.fixture_problems(self.hook_fixture(escaped))
        self.assertEqual(found, [self.OTHER_MSG, self.ESCAPE_MSG])

    def test_escape_outside_an_expression_is_allowed(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace("name: uptime\n", 'name: "up\\x74ime"\n', 1))
        self.assertEqual(found, [])

    def test_secret_named_in_raw_and_parsed_text_is_reported_once(self):
        found = self.fixture_problems(UPTIME_FIXTURE.replace(
            "HOOK: ${{ secrets.UPTIME_ALERT_WEBHOOK }}", "HOOK: ${{ secrets.OTHER_NAME }}", 1))
        self.assertEqual(found, [self.OTHER_MSG])


# LR-03b: a step that builds or pushes an image may name only secrets.GITHUB_TOKEN.
IMAGE_HEADER = """name: image

on:
  workflow_dispatch:

permissions: {}

jobs:
  build:
    permissions:
      contents: read
      packages: write
    runs-on: ubuntu-latest
    steps:
"""
IMAGE_CHECKOUT = "      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n"
IMAGE_BUILD_ACTION = ("      - name: Build\n"
                      "        uses: docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc # v7.4.0\n"
                      "        with:\n          context: .\n          build-args: |\n            BASE=example\n")


def build_message(step, secret):
    return (f"image.yml: job build step {step} builds or pushes an image, so it may name only "
            f"secrets.GITHUB_TOKEN, not secrets.{secret}")


IMAGE_REFERENCE_MSG = "image.yml: references secrets.CIMWIKI_KEY, which this workflow may not use"


class BuildStepSecrets(unittest.TestCase):
    def image_problems(self, steps, header=IMAGE_HEADER):
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary) / "image.yml").write_text(header + steps, encoding="utf-8")
            return problems(Path(temporary))

    def test_build_steps_without_secrets_pass(self):
        self.assertEqual(self.image_problems(IMAGE_CHECKOUT + IMAGE_BUILD_ACTION), [])

    def test_build_action_with_registry_secret_is_rejected(self):
        text = (IMAGE_CHECKOUT + IMAGE_BUILD_ACTION).replace(
            "            BASE=example\n", "            BASE=${{ secrets.CIMWIKI_KEY }}\n")
        self.assertEqual(self.image_problems(text), [IMAGE_REFERENCE_MSG, build_message(2, "CIMWIKI_KEY")])

    def test_docker_build_run_with_secret_is_rejected(self):
        steps = (IMAGE_CHECKOUT + "      - name: Build\n        run: docker build -t example:test "
                 "--build-arg K=${{ secrets.CIMWIKI_KEY }} .\n")
        self.assertEqual(self.image_problems(steps), [IMAGE_REFERENCE_MSG, build_message(2, "CIMWIKI_KEY")])

    def test_buildx_and_push_runs_with_secret_are_rejected(self):
        for command in ("docker buildx build -t example:test .", "docker push example:test"):
            with self.subTest(command=command):
                steps = (IMAGE_CHECKOUT + "      - name: Build\n        run: "
                         + command + " ${{ secrets.CIMWIKI_KEY }}\n")
                self.assertIn(build_message(2, "CIMWIKI_KEY"), self.image_problems(steps))

    def test_more_build_forms_with_secret_are_rejected(self):
        # LR-03b nit: compose build, image build, buildx bake and the bake action are build steps.
        forms = {
            "compose build": "        run: docker compose build web ${{ secrets.CIMWIKI_KEY }}\n",
            "image build": "        run: docker image build -t example:test . ${{ secrets.CIMWIKI_KEY }}\n",
            "buildx bake": "        run: docker buildx bake web ${{ secrets.CIMWIKI_KEY }}\n",
            "bake action": ("        uses: docker/bake-action@example # v1\n"
                            "        env:\n          KEY: ${{ secrets.CIMWIKI_KEY }}\n"),
        }
        for form, step in forms.items():
            with self.subTest(form=form):
                found = self.image_problems(IMAGE_CHECKOUT + "      - name: Build\n" + step)
                self.assertIn(build_message(2, "CIMWIKI_KEY"), found)

    def test_compose_up_with_secret_is_not_a_build_step(self):
        steps = (IMAGE_CHECKOUT + "      - name: Start\n"
                 "        run: docker compose up -d ${{ secrets.CIMWIKI_KEY }}\n")
        self.assertEqual(self.image_problems(steps), [IMAGE_REFERENCE_MSG])

    def test_build_tool_forms_with_secret_are_rejected(self):
        # LR-03b fix4: docker-compose, a -f file, a --context, up --build, podman, buildah, nerdctl and kaniko.
        commands = (
            "docker-compose build web",
            "docker compose -f x.yml build web",
            "docker --context remote build -t example:test .",
            "docker compose up --build -d",
            "docker buildx bake web",
            "podman build -t example:test .",
            "buildah bud -t example:test .",
            "nerdctl build -t example:test .",
            "/kaniko/executor --context .",
        )
        for command in commands:
            with self.subTest(command=command):
                steps = (IMAGE_CHECKOUT + "      - name: Build\n        run: "
                         + command + " ${{ secrets.CIMWIKI_KEY }}\n")
                self.assertIn(build_message(2, "CIMWIKI_KEY"), self.image_problems(steps))

    def test_build_tool_forms_with_github_token_only_pass(self):
        steps = (IMAGE_CHECKOUT + "      - name: Build\n        env:\n"
                 "          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
                 "        run: docker compose -f x.yml build web\n")
        self.assertEqual(self.image_problems(steps), [])

    def test_non_build_docker_and_podman_commands_with_secret_pass(self):
        # Negative: no build, bake, push or bud word as a command. build-web is a name, not the build verb.
        commands = ("docker ps", "docker logs build-web", "docker run example:test",
                    "podman ps", "docker compose up -d")
        for command in commands:
            with self.subTest(command=command):
                steps = (IMAGE_CHECKOUT + "      - name: Check\n        run: "
                         + command + " ${{ secrets.CIMWIKI_KEY }}\n")
                self.assertEqual(self.image_problems(steps), [IMAGE_REFERENCE_MSG])

    def test_build_step_with_github_token_passes(self):
        steps = (IMAGE_CHECKOUT + "      - name: Build\n        env:\n"
                 "          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
                 "        run: docker build -t example:test .\n")
        self.assertEqual(self.image_problems(steps), [])

    def test_job_env_with_secret_is_inherited_by_build_step(self):
        header = IMAGE_HEADER.replace("    runs-on: ubuntu-latest\n",
                                      "    runs-on: ubuntu-latest\n    env:\n"
                                      "      KEY: ${{ secrets.CIMWIKI_KEY }}\n", 1)
        steps = IMAGE_CHECKOUT + "      - name: Build\n        run: docker build -t example:test .\n"
        self.assertEqual(self.image_problems(steps, header=header),
                         [IMAGE_REFERENCE_MSG, build_message(2, "CIMWIKI_KEY")])

    def test_indexed_secrets_in_build_step_are_rejected(self):
        steps = (IMAGE_CHECKOUT + "      - name: Build\n        run: docker build -t example:test "
                 "${{ secrets['GITHUB_TOKEN'] }}\n")
        found = self.image_problems(steps)
        self.assertIn("image.yml: job build step 2 builds or pushes an image, so it may name only "
                      "secrets.GITHUB_TOKEN, and not secrets without a direct .NAME", found)

    def test_registry_login_with_github_token_and_separate_build_passes(self):
        login = ("      - name: Log in\n"
                 "        uses: docker/login-action@8aa5831fb8d48d8f76594c7ddde61ae58019f550 # v4.8.0\n"
                 "        with:\n          registry: ghcr.io\n          username: example\n"
                 "          password: ${{ secrets.GITHUB_TOKEN }}\n")
        self.assertEqual(self.image_problems(IMAGE_CHECKOUT + login + IMAGE_BUILD_ACTION), [])

    def test_secret_in_the_real_release_build_args_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "workflows"
            shutil.copytree(REAL_DIR, target)
            path = target / "image.yml"
            text = path.read_text(encoding="utf-8")
            old = "            BASE=${{ env.IMAGE }}@${{ steps.build.outputs.digest }}\n"
            self.assertEqual(text.count(old), 1, "fixture text not unique in image.yml")
            path.write_text(text.replace(old, old + "            KEY=${{ secrets.CIMWIKI_KEY }}\n", 1),
                            encoding="utf-8")
            found = problems(target)
        self.assertEqual(found, [IMAGE_REFERENCE_MSG, build_message(9, "CIMWIKI_KEY")])


if __name__ == "__main__":
    unittest.main()
