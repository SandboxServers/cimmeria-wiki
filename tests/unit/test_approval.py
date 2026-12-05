"""Tests for wikilib.approval (WB-08, contract C6, harness-design 5.1).

Each test targets one rule, so reverting that rule makes the test fail.
"""

from __future__ import annotations

import json
import unittest

from wikilib.approval import ApprovalError, build_approval, verify_approval
from wikilib.canonical import canonical_bytes
from wikilib.signing import SignatureError, TrustConfig, generate_ed25519, sign_ed25519

HEX40 = "1" * 40
HEX64 = "2" * 64


def _fields() -> dict:
    return {
        "repository": "cimmeria-wiki",
        "commit": HEX40,
        "artifact_sha256": HEX64,
        "destination": {"title": "Sample page", "page_id": 42},
        "base_revid": 1001,
        "verdicts": [{"reviewer": "P0 Sync bot", "verdict": "approve"}],
        "policy_version": "p0-1",
    }


class ApprovalRoundTripTest(unittest.TestCase):
    def setUp(self) -> None:
        self.private_pem, self.public_pem = generate_ed25519()
        self.trust = TrustConfig(kind="ed25519-local", public_key_pem=self.public_pem)

    def test_build_sign_verify_round_trip(self) -> None:
        record = build_approval(**_fields())
        data = canonical_bytes(record)
        signature = sign_ed25519(data, self.private_pem)
        result = verify_approval(data, signature, self.trust)
        self.assertEqual(result["destination"]["page_id"], 42)
        self.assertEqual(result["verdicts"][0]["verdict"], "approve")

    def test_one_flipped_byte_raises_signature_error(self) -> None:
        data = canonical_bytes(build_approval(**_fields()))
        signature = sign_ed25519(data, self.private_pem)
        tampered = bytearray(data)
        tampered[5] ^= 0x01
        with self.assertRaises(SignatureError):
            verify_approval(bytes(tampered), signature, self.trust)

    def test_new_page_with_null_base_revid_is_valid(self) -> None:
        fields = _fields()
        fields["base_revid"] = None
        fields["destination"] = {"title": "New page", "page_id": None}
        record = build_approval(**fields)
        self.assertIsNone(record["base_revid"])

    def test_valid_signature_over_record_missing_base_revid_raises_approval_error(self) -> None:
        incomplete = _fields()
        del incomplete["base_revid"]
        data = json.dumps(incomplete, sort_keys=True).encode("utf-8")
        signature = sign_ed25519(data, self.private_pem)
        with self.assertRaises(ApprovalError):
            verify_approval(data, signature, self.trust)

    def test_reject_verdict_raises_approval_error(self) -> None:
        fields = _fields()
        fields["verdicts"] = [{"reviewer": "P0 Sync bot", "verdict": "reject"}]
        with self.assertRaises(ApprovalError):
            build_approval(**fields)

    def test_signed_reject_record_fails_verification(self) -> None:
        fields = _fields()
        fields["verdicts"] = [
            {"reviewer": "P0 Sync bot", "verdict": "approve"},
            {"reviewer": "P0 Reviewer", "verdict": "reject"},
        ]
        data = json.dumps(fields, sort_keys=True).encode("utf-8")
        signature = sign_ed25519(data, self.private_pem)
        with self.assertRaises(ApprovalError):
            verify_approval(data, signature, self.trust)

    def test_empty_verdicts_raise_approval_error(self) -> None:
        fields = _fields()
        fields["verdicts"] = []
        with self.assertRaises(ApprovalError):
            build_approval(**fields)

    def test_short_commit_raises_approval_error(self) -> None:
        fields = _fields()
        fields["commit"] = "abc123"
        with self.assertRaises(ApprovalError):
            build_approval(**fields)

    def test_key_order_does_not_change_canonical_bytes(self) -> None:
        forward = _fields()
        backward = dict(reversed(list(forward.items())))
        self.assertEqual(canonical_bytes(forward), canonical_bytes(backward))


if __name__ == "__main__":
    unittest.main()
