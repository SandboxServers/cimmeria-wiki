"""Workflow policy check for .github/workflows (WB-06, job-level rules WB-17).

Modelled on Cimmeria's tools/launcher-release/test_workflow_policy.py.
Run as `python tools/ci/check_workflows.py [workflow_dir]`; exits 1 and
lists every problem when the policy is broken.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

# While the wiki stack is a P0 prototype, image.yml must not have a push trigger.
PROTOTYPE = True
PIN = re.compile(r"^[0-9a-f]{40}$")
# Deliberately scans the raw text, comments included, not the parsed tree: a
# secret named in a comment is still a leak risk and should be reviewed.
# Contexts are case-insensitive in GitHub expressions, so the matching is too.
NAMED_REF = re.compile(r"secrets\.([A-Za-z0-9_]+)", re.IGNORECASE)
# Any secrets token not directly followed by .NAME (secrets['X'], toJSON(secrets), secrets . X,
# a bare secrets: key) hides the name from NAMED_REF, so it is refused outright.
INDEX_REF = re.compile(r"(?<![\w.])secrets\b(?!\.[A-Za-z_])", re.IGNORECASE)
# A YAML escape (\x, \u, \U or a backslash before a line break) inside a double-quoted scalar.
ESCAPE = re.compile(r"\\(?:[xuU]|\r?\n)")
# GITHUB_TOKEN is allowed in every workflow. The uptime alert webhook is allowed only in uptime.yml,
# and only while that workflow's triggers are exactly schedule and/or workflow_dispatch.
UPTIME_WORKFLOW = "uptime.yml"
UPTIME_HOOK_NAME = "UPTIME_ALERT_WEBHOOK"
UPTIME_TRIGGERS = {"schedule", "workflow_dispatch"}
# WB-19a: the local-only waiver (release.ps1 promote -LocalOnly, check_promote --local-only) is for local
# drills and contract tests only. It must never appear in a workflow, so a CI promote cannot skip the pinned rule.
# Case-insensitive, and an abbreviation counts: -Local, -LocalO, -localonly, --local (a prefix of --local-only).
# Not matched: a longer word such as --localhost, or a flag with more after it.
LOCAL_ONLY = re.compile(r"(?<![\w-])--?local(?:-?o(?:n(?:l(?:y)?)?)?)?(?![\w-])", re.IGNORECASE)
VERIFY = re.compile(r"cosign\s+verify-blob\b")
# WB-18 hotfix: imagetools create must copy the digest as-is (--prefer-index=false).
IMAGETOOLS_CREATE = re.compile(r"imagetools\s+create\b")
PREFER_INDEX_FALSE = re.compile(r"--prefer-index=false\b")
IDENTITY = re.compile(
    r'--certificate-identity\s+"?[^\s"]*SandboxServers/cimmeria-wiki[^\s"]*@refs/heads/main')
# LR-03b: a step that builds or pushes an image (docker build, docker image build, docker compose
# build, buildx (including buildx bake), docker push, the build-push or bake action, or imagetools
# create) may name no secret except GITHUB_TOKEN, for the registry login. Out of scope: builds run
# through a script file, bash or make. A build secret (docker build --secret) is never allowed here;
# any build secret needs an explicit named allowlist entry in this file, reviewed with the workflow.
# Build and push tools: docker (also docker-compose, docker --context x, docker compose -f x build,
# docker compose up --build) with build, bake or push later on the same command; podman, nerdctl and
# buildah with build, bake, push or bud; then buildx, kaniko, the build-push and bake actions and
# imagetools create as words. A command may wrap with a trailing backslash; ; | & end it.
BUILD_STEP = re.compile(
    r"\bdocker(?:-compose)?\b(?:\\\r?\n|[^\n;|&])*?(?<![\w-])(?:build|bake|push|--build)(?![\w-])"
    r"|\b(?:podman|nerdctl|buildah)\b(?:\\\r?\n|[^\n;|&])*?(?<![\w-])(?:build|bake|push|bud)(?![\w-])"
    r"|\b(?:buildx|kaniko|build-push-action|bake-action)\b"
    r"|\bimagetools\s+create\b",
    re.IGNORECASE)
DEFAULT_DIR = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _pairs(node):
    """Yield every (key, value) pair in a parsed YAML tree, depth first."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key, value
            yield from _pairs(value)
    elif isinstance(node, list):
        for item in node:
            yield from _pairs(item)


def _strings(node):
    """Yield every string key and value in a parsed YAML tree, list items included."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _strings(item)


def _scalar_nodes(node, seen=None):
    """Yield every scalar node of a composed YAML tree, each once (aliases resolve to one node)."""
    seen = set() if seen is None else seen
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            yield from _scalar_nodes(key, seen)
            yield from _scalar_nodes(value, seen)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from _scalar_nodes(item, seen)
    elif isinstance(node, yaml.ScalarNode):
        yield node


def _escape_problems(name: str, text: str) -> list[str]:
    """Refuse \\x, \\u, \\U and backslash-newline escapes in a double-quoted scalar holding ${{.

    YAML decodes those escapes, so `\\x73ecrets` reads as `secrets` after parsing while the raw
    text never contains the word. The parsed-value scan catches the name; this refuses the trick.
    """
    for node in _scalar_nodes(yaml.compose(text, Loader=yaml.SafeLoader)):
        if node.style != '"':
            continue
        raw = text[node.start_mark.index:node.end_mark.index]
        if ("${{" in raw or "${{" in node.value) and ESCAPE.search(raw):
            return [f"{name}: a double-quoted expression uses a \\x, \\u or line-break escape, "
                    "write it without escapes"]
    return []


def _triggers(data):
    on = data.get("on", data.get(True))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {key: None for key in on}
    if isinstance(on, dict):
        return on
    return {}


def _grants(permissions, scope):
    if permissions == "write-all":
        return True
    return isinstance(permissions, dict) and permissions.get(scope) == "write"


def _actions_access(permissions):
    """True when a permissions block gives any Actions API access."""
    if permissions in ("read-all", "write-all"):
        return True
    return isinstance(permissions, dict) and permissions.get("actions") in ("read", "write")


def _uptime_permission_problems(where, granted):
    """Problems with one uptime.yml permissions block: read scopes only, and actions: read or absent.

    A missing block (None) is reported by the top-level permissions check instead.
    """
    if granted is None:
        return []
    if not isinstance(granted, dict):
        return [f"{where} is {granted}, {UPTIME_WORKFLOW} may only grant read scopes"]
    found = []
    for scope, value in granted.items():
        allowed = ("read",) if scope == "actions" else ("read", "none")
        if value not in allowed:
            found.append(f"{where} sets {scope}: {value}, {UPTIME_WORKFLOW} may only read")
    return found


def _secret_allowed(name, triggers, secret):
    if secret.upper() == "GITHUB_TOKEN":
        return True
    return (name == UPTIME_WORKFLOW and secret.upper() == UPTIME_HOOK_NAME
            and bool(triggers) and set(triggers) <= UPTIME_TRIGGERS)


def _jobs(data):
    """Yield (job name, job mapping) for every job in a parsed workflow."""
    jobs = data.get("jobs")
    if isinstance(jobs, dict):
        for name, job in jobs.items():
            if isinstance(job, dict):
                yield name, job


def _grant_scopes(data):
    """Yield (where, permissions) for the top level and each job that sets its own.

    A job without its own permissions key inherits the top level, which is already yielded.
    """
    yield "top level", data.get("permissions")
    for job_name, job in _jobs(data):
        if "permissions" in job:
            yield f"job {job_name}", job["permissions"]


def _is_build_step(step: dict) -> bool:
    """True when a step's uses or run text builds or pushes an image."""
    return any(isinstance(value, str) and BUILD_STEP.search(value)
               for value in (step.get("uses"), step.get("run")))


def _build_secret_problems(name: str, data: dict) -> list[str]:
    """Refuse any secret other than GITHUB_TOKEN in a step that builds or pushes an image.

    Env set at the top level and on the job is inherited by the step, so it is read too.
    """
    found = []
    top_env = list(_strings(data.get("env")))
    for job_name, job in _jobs(data):
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        inherited = [*top_env, *_strings(job.get("env"))]
        for number, step in enumerate(steps, start=1):
            if not isinstance(step, dict) or not _is_build_step(step):
                continue
            sources = [*inherited, *_strings(step)]
            names: dict[str, str] = {}
            for source in sources:
                for secret in NAMED_REF.findall(source):
                    if secret.upper() != "GITHUB_TOKEN":
                        names.setdefault(secret.upper(), secret)
            where = f"{name}: job {job_name} step {number} builds or pushes an image"
            for secret in names.values():
                found.append(f"{where}, so it may name only secrets.GITHUB_TOKEN, not secrets.{secret}")
            if any(INDEX_REF.search(source) for source in sources):
                found.append(f"{where}, so it may name only secrets.GITHUB_TOKEN, and not secrets "
                             "without a direct .NAME")
    return found


def _statements(text: str, pattern: re.Pattern) -> list[str]:
    """Return each statement matching pattern: its line plus any trailing-backslash lines."""
    lines = text.splitlines()
    commands = []
    for index, line in enumerate(lines):
        if line.lstrip().startswith("#") or not pattern.search(line):
            continue
        parts = [line]
        end = index
        while parts[-1].rstrip().endswith("\\") and end + 1 < len(lines):
            end += 1
            parts.append(lines[end])
        commands.append("\n".join(parts))
    return commands


def _check_permissions(name: str, data: dict) -> list[str]:
    found = []
    for where, granted in _grant_scopes(data):
        if name == UPTIME_WORKFLOW:
            found.extend(f"{name}: {msg}" for msg in _uptime_permission_problems(where, granted))
        elif _actions_access(granted):
            found.append(f"{name}: {where} grants Actions access, only {UPTIME_WORKFLOW} may")
        if _grants(granted, "id-token"):
            if name != "release.yml":
                found.append(f"{name}: id-token: write is only allowed in release.yml")
            elif where != "job manifest":
                found.append(f"{name}: {where} holds id-token: write, only job manifest may")
        if _grants(granted, "packages"):
            if name == "image.yml":
                pass
            elif name == "release.yml":
                if where != "job promote":
                    found.append(f"{name}: packages: write is only allowed in job promote")
            else:
                found.append(f"{name}: packages: write is only allowed in image.yml")
    for job_name, job in _jobs(data):
        # A job without its own permissions key inherits the top-level ones.
        granted = job.get("permissions", data.get("permissions"))
        if _grants(granted, "id-token") and _grants(granted, "contents"):
            found.append(f"{name}: job {job_name} combines id-token: write with contents: write")
        if _grants(granted, "packages"):
            for scope in ("id-token", "contents"):
                if _grants(granted, scope):
                    found.append(f"{name}: job {job_name} combines packages: write with {scope}: write")
    return found


def _check_file(path: Path) -> list[str]:
    name = path.name
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        return [f"{name}: workflow is not a mapping"]
    found = []

    if "permissions" not in data:
        found.append(f"{name}: top-level permissions key is missing")

    triggers = _triggers(data)
    if "pull_request_target" in triggers:
        found.append(f"{name}: pull_request_target trigger is forbidden")
    if name == "image.yml" and PROTOTYPE and "push" in triggers:
        found.append(f"{name}: push trigger is forbidden while the prototype is on")

    for key, value in _pairs(data):
        if key == "runs-on" and "self-hosted" in str(value):
            found.append(f"{name}: runs-on uses self-hosted runners")
        if key == "uses" and isinstance(value, str) and not value.startswith("./"):
            ref = value.rpartition("@")[2] if "@" in value else ""
            if not PIN.match(ref):
                found.append(f"{name}: uses {value} is not pinned to a 40-hex commit SHA")

    found.extend(_check_permissions(name, data))

    if name == "release.yml":
        for command in _statements(text, VERIFY):
            if not IDENTITY.search(command):
                found.append(f"{name}: cosign verify-blob has no --certificate-identity "
                             "pinned to SandboxServers/cimmeria-wiki on refs/heads/main")
        for command in _statements(text, IMAGETOOLS_CREATE):
            if not PREFER_INDEX_FALSE.search(command):
                found.append(f"{name}: docker buildx imagetools create lacks --prefer-index=false")

    # Each rule scans the raw text (comments included) and every parsed string, so a YAML escape
    # such as "\x73ecrets" cannot hide a name. A secret named in both places is reported once.
    texts = [text, *_strings(data)]
    names: dict[str, str] = {}
    for source in texts:
        for secret in NAMED_REF.findall(source):
            names.setdefault(secret.upper(), secret)
    for secret in names.values():
        if not _secret_allowed(name, triggers, secret):
            found.append(f"{name}: references secrets.{secret}, which this workflow may not use")
    if any(INDEX_REF.search(source) for source in texts):
        found.append(f"{name}: references secrets without a direct .NAME (indexed, spread or passed "
                     "whole), name each secret as secrets.NAME")
    for job_name, job in _jobs(data):
        if any(key == "secrets" for key, _ in _pairs(job)):
            found.append(f"{name}: job {job_name} passes secrets by key (secrets: inherit or a map), "
                         "name each secret as secrets.NAME")
    found.extend(_build_secret_problems(name, data))
    if any(LOCAL_ONLY.search(source) for source in texts):
        found.append(f"{name}: contains --local-only or -LocalOnly, which are for local drills only")
    found.extend(_escape_problems(name, text))
    return found


def problems(workflow_dir: Path) -> list[str]:
    """Return one message per policy violation in the workflow folder."""
    found: list[str] = []
    files = sorted(p for p in workflow_dir.iterdir() if p.suffix in (".yml", ".yaml"))
    for path in files:
        found.extend(_check_file(path))
    return found


def main(argv: list[str]) -> int:
    workflow_dir = Path(argv[1]) if len(argv) > 1 else DEFAULT_DIR
    found = problems(workflow_dir)
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
