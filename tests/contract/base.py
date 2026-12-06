"""Base class for contract tests against the throwaway stack (WB-10).

ContractTest skips unless CIMWIKI_CONTRACT is "1", which tools/dev/test.ps1 -Contract sets only
when the stack answers. Sessions are logged in once per role and cached for the process.
Test images are generated in code (png). Evidence goes through wikilib.evidence only.
"""

from __future__ import annotations

import os
import struct
import unittest
import uuid
import zlib
from pathlib import Path

from wikilib.evidence import write_evidence
from wikilib.mwapi import MwApi
from wikilib.stack import StackInfo, load_stack, stack_meta

ROOT = Path(__file__).resolve().parents[2]
_SESSIONS: dict[tuple[str, str], MwApi] = {}


class ContractTest(unittest.TestCase):
    stack: StackInfo

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if os.environ.get("CIMWIKI_CONTRACT") != "1":
            raise unittest.SkipTest("contract tests need the stack; run tools/dev/test.ps1 -Contract")
        cls.stack = load_stack(ROOT)

    def api(self, role: str) -> MwApi:
        """Return a logged-in client for a C4 role, cached per wiki URL and role."""
        key = (self.stack.wiki_url, role)
        if key not in _SESSIONS:
            account = self.stack.accounts[role]
            client = MwApi(self.stack.wiki_url)
            client.login(account.login, account.password)
            _SESSIONS[key] = client
        return _SESSIONS[key]

    def unique_title(self, ns_prefix: str, stem: str) -> str:
        """A page title with a short random suffix, e.g. Agent:Stem-1a2b3c4d."""
        title = f"{stem}-{uuid.uuid4().hex[:8]}"
        return f"{ns_prefix}:{title}" if ns_prefix else title

    def png(self, w: int = 2, h: int = 2, rgb: tuple[int, int, int] = (0, 0, 0)) -> bytes:
        """A solid-colour RGB PNG built in memory with zlib and struct."""

        def chunk(tag: bytes, data: bytes) -> bytes:
            crc = zlib.crc32(tag + data) & 0xFFFFFFFF
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

        row = b"\x00" + bytes(rgb) * w
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(row * h))
            + chunk(b"IEND", b"")
        )

    def record(self, tier: str, check: str, result: str, observations: list[dict], notes: str = "") -> Path:
        """Write one prototype result to evidence/<tier>/<check>.json (contract C5)."""
        return write_evidence(ROOT, tier, check, result, observations,
                              stack=stack_meta(ROOT), notes=notes)
