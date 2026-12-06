"""Tests for wikilib.manifest, signing and canonical bytes (WB-08, contract C6).

Keys are generated in memory or in a temp directory; no key file is committed.
Each test targets one rule, so reverting that rule makes the test fail.
"""

from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from wikilib.canonical import canonical_bytes, sha256_hex
from wikilib.manifest import ManifestError, _parse_field, build_manifest, main, verify_manifest
from wikilib.signing import SignatureError, TrustConfig, generate_ed25519, sign_ed25519

HEX40 = "a" * 40
HEX64 = "b" * 64


def _fields() -> dict:
    return {
        "release": "2026.12.1",
        "created_at": "2026-12-05T12:00:00Z",
        "source_commit": HEX40,
        "image": {"repository": "cimwiki/mediawiki", "digest": "sha256:" + HEX64},
        "mediawiki": "1.43.0",
        "extensions": {"Scribunto": "c" * 40, "Cargo": "d" * 40},
        "bundle": {"sha256": HEX64, "path": "bundles/cimwiki-2026.12.1.tar"},
        "data_export": {"version": "seed-1", "sha256": HEX64, "path": "exports/seed-1.xml"},
        "needs_update_php": False,
    }


class ManifestRoundTripTest(unittest.TestCase):
    def setUp(self) -> None:
        self.private_pem, self.public_pem = generate_ed25519()
        self.trust = TrustConfig(kind="ed25519-local", public_key_pem=self.public_pem)

    def test_build_sign_verify_round_trip(self) -> None:
        manifest = build_manifest(**_fields())
        data = canonical_bytes(manifest)
        signature = sign_ed25519(data, self.private_pem)
        self.assertEqual(len(signature), 64)
        result = verify_manifest(data, signature, self.trust)
        self.assertEqual(result["release"], "2026.12.1")
        self.assertEqual(result["image"]["digest"], "sha256:" + HEX64)

    def test_one_flipped_byte_raises_signature_error(self) -> None:
        data = canonical_bytes(build_manifest(**_fields()))
        signature = sign_ed25519(data, self.private_pem)
        tampered = bytearray(data)
        tampered[10] ^= 0x01
        with self.assertRaises(SignatureError):
            verify_manifest(bytes(tampered), signature, self.trust)

    def test_good_signature_over_invalid_manifest_still_raises(self) -> None:
        # The signature is valid; validation must still reject the record.
        bad = _fields()
        del bad["mediawiki"]
        data = json.dumps(bad, sort_keys=True).encode("utf-8")
        signature = sign_ed25519(data, self.private_pem)
        with self.assertRaises(ManifestError):
            verify_manifest(data, signature, self.trust)

    def test_digest_without_sha256_prefix_raises_manifest_error(self) -> None:
        fields = _fields()
        fields["image"]["digest"] = HEX64
        with self.assertRaises(ManifestError):
            build_manifest(**fields)

        # Valid prefix, wrong hex length: must be rejected.
        fields = _fields()
        fields["image"]["digest"] = "sha256:" + "b" * 63
        with self.assertRaises(ManifestError):
            build_manifest(**fields)

        # Bare 71-char hex: a naive digest[7:] strip would accept it, so the prefix check must hold.
        fields = _fields()
        fields["image"]["digest"] = "b" * 71
        with self.assertRaises(ManifestError):
            build_manifest(**fields)

    def test_canonical_bytes_keeps_non_ascii_as_utf8(self) -> None:
        # ensure_ascii=False: the e-acute must be emitted as UTF-8, not é escapes.
        self.assertEqual(canonical_bytes({"k": "é"}), b'{"k":"\xc3\xa9"}')

    def test_non_bool_needs_update_php_raises_manifest_error(self) -> None:
        fields = _fields()
        fields["needs_update_php"] = 0
        with self.assertRaises(ManifestError):
            build_manifest(**fields)

    def test_key_order_does_not_change_canonical_bytes(self) -> None:
        forward = _fields()
        backward = dict(reversed(list(forward.items())))
        self.assertEqual(canonical_bytes(forward), canonical_bytes(backward))
        self.assertEqual(sha256_hex(canonical_bytes(forward)), sha256_hex(canonical_bytes(backward)))

    def test_sigstore_keyless_is_not_implemented(self) -> None:
        data = canonical_bytes(build_manifest(**_fields()))
        trust = TrustConfig(kind="sigstore-keyless")
        with self.assertRaises(NotImplementedError) as ctx:
            verify_manifest(data, b"\x00" * 64, trust)
        self.assertIn(
            "D-WB2: keyless verification runs with the cosign CLI in release.yml, not in Python",
            str(ctx.exception))


class PinnedFieldTest(unittest.TestCase):
    """The optional pinned key (WB-19a): a JSON boolean when present, absent is allowed."""

    def test_pinned_true_false_and_absent_are_accepted(self) -> None:
        for value in (True, False):
            with self.subTest(pinned=value):
                fields = _fields()
                fields["pinned"] = value
                self.assertEqual(build_manifest(**fields)["pinned"], value)
        self.assertNotIn("pinned", build_manifest(**_fields()))

    def test_pinned_string_and_int_are_refused(self) -> None:
        for value in ("true", 1, None):
            with self.subTest(pinned=value):
                fields = _fields()
                fields["pinned"] = value
                with self.assertRaises(ManifestError):
                    build_manifest(**fields)

    def test_other_extra_key_is_still_refused(self) -> None:
        fields = _fields()
        fields["pinned"] = True
        fields["notes"] = "x"
        with self.assertRaises(ManifestError):
            build_manifest(**fields)

    def test_pinned_parses_as_bool_from_cli_field(self) -> None:
        self.assertEqual(_parse_field("pinned=true"), ("pinned", True))
        self.assertEqual(_parse_field("pinned=false"), ("pinned", False))


class ManifestCliTest(unittest.TestCase):
    def test_build_then_verify_through_cli(self) -> None:
        private_pem, public_pem = generate_ed25519()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "release.json"
            pubkey = root / "pub.pem"
            pubkey.write_bytes(public_pem)
            field_args = []
            for key, value in _fields().items():
                text = json.dumps(value) if not isinstance(value, str) else value
                field_args.append(f"{key}={text}")
            argv = ["build", "--out", str(out)]
            for item in field_args:
                argv += ["--field", item]
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                self.assertEqual(main(argv), 0)
            data = out.read_bytes()
            self.assertEqual(data, canonical_bytes(build_manifest(**_fields())))

            sig_path = root / "release.json.sig"
            sig_path.write_text(
                base64.b64encode(sign_ed25519(data, private_pem)).decode("ascii") + "\n",
                encoding="ascii",
            )
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main(["verify", "--manifest", str(out), "--sig", str(sig_path),
                             "--pubkey", str(pubkey)])
            self.assertEqual(code, 0)
            self.assertIn("status=ok", buffer.getvalue())

    def test_verify_cli_fails_on_tampered_file(self) -> None:
        private_pem, public_pem = generate_ed25519()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = canonical_bytes(build_manifest(**_fields()))
            manifest = root / "m.json"
            manifest.write_bytes(data.replace(b"2026.12.1", b"2026.12.2"))
            sig = root / "m.json.sig"
            sig.write_text(base64.b64encode(sign_ed25519(data, private_pem)).decode("ascii"),
                           encoding="ascii")
            pubkey = root / "pub.pem"
            pubkey.write_bytes(public_pem)
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main(["verify", "--manifest", str(manifest), "--sig", str(sig),
                             "--pubkey", str(pubkey)])
            self.assertEqual(code, 1)
            self.assertIn("status=fail", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
