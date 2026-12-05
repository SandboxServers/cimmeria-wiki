"""Prototype evidence writer (WB-07, contract C5).

write_evidence writes one prototype result to evidence/<tier>/<check>.json. Prototype
results never satisfy a launch gate, so the tiers are p0 and p1 only; evidence/gates is
written by nothing in this batch. scan_document is shared with tools/ci/check_evidence.py.
"""

from __future__ import annotations

import ipaddress
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "cimwiki-evidence/1"
TIERS = ("p0", "p1")
RESULTS = ("pass", "fail", "finding")
CHECK_RE = re.compile(r"[a-z0-9][a-z0-9-]{2,63}")
SECRET_KEYS = frozenset({"password", "token", "secret"})
ALLOWED_ADDRESSES = frozenset({"127.0.0.1", "::1"})
TOKEN_RE = re.compile(r"[0-9a-fA-F:.]{7,}")
IPV4_RE = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
OBSERVATION_KEYS = {"name": str, "expected": str, "actual": str, "ok": bool}


def _address_hits(text: str) -> bool:
    """True when text holds an IP literal other than the loopback addresses."""
    for token in TOKEN_RE.findall(text) + IPV4_RE.findall(text):
        try:
            address = ipaddress.ip_address(token)
        except ValueError:
            continue
        if str(address) not in ALLOWED_ADDRESSES:
            return True
    return False


def scan_document(doc: object) -> list[str]:
    """Return one problem per string that holds a non-loopback IP and per secret-named key.

    Values are not echoed in the problem text, so a refused document is not copied into logs.
    """
    problems: list[str] = []

    def visit(value: object, where: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    continue
                if key.lower() in SECRET_KEYS:
                    problems.append(f"secret-named key at {where}")
                if _address_hits(key):
                    problems.append(f"IP literal in key at {where}")
                visit(item, f"{where}.{key}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, f"{where}[{index}]")
        elif isinstance(value, str) and _address_hits(value):
            problems.append(f"IP literal at {where}")

    visit(doc, "doc")
    return problems


def check_commit(root: Path) -> str:
    """Return git rev-parse HEAD for root, or "unknown" when git fails."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return "unknown"
    sha = result.stdout.strip() if result.returncode == 0 else ""
    return sha or "unknown"


def _check_observations(observations: object) -> None:
    if not isinstance(observations, list):
        raise ValueError("observations must be a list")
    for index, item in enumerate(observations):
        if not isinstance(item, dict) or set(item) != set(OBSERVATION_KEYS):
            raise ValueError(f"observation {index} must have exactly name, expected, actual, ok")
        for key, kind in OBSERVATION_KEYS.items():
            if not isinstance(item[key], kind):
                raise ValueError(f"observation {index} field {key} must be {kind.__name__}")


def write_evidence(root: Path, tier: str, check: str, result: str,
                   observations: list[dict], stack: dict, notes: str = "") -> Path:
    """Write root/evidence/<tier>/<check>.json and return its path (contract C5)."""
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}")
    if not isinstance(check, str) or not CHECK_RE.fullmatch(check):
        raise ValueError("check must match ^[a-z0-9][a-z0-9-]{2,63}$")
    if result not in RESULTS:
        raise ValueError(f"result must be one of {RESULTS}")
    _check_observations(observations)
    if not isinstance(stack, dict):
        raise ValueError("stack must be a dict")
    if not isinstance(notes, str):
        raise ValueError("notes must be a string")

    doc = {
        "schema": SCHEMA,
        "tier": tier,
        "check": check,
        "prototype": True,
        "result": result,
        "ran_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "check_commit": check_commit(Path(root)),
        "stack": stack,
        "observations": observations,
        "notes": notes,
    }
    problems = scan_document(doc)
    if problems:
        raise ValueError("refused: " + "; ".join(problems))

    folder = Path(root) / "evidence" / tier
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{check}.json"
    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    path.write_bytes(text.encode("utf-8"))
    return path
