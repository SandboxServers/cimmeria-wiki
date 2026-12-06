"""Ed25519 signing for manifests (contract C6, WB-08).

P0 uses a local key pair (TrustConfig kind "ed25519-local"). Keys are passed in as PEM
bytes and never stored by this module. Keyless (sigstore) verification is done by the
cosign CLI in release.yml, not here: verify_signature raises NotImplementedError for it.
"""

from __future__ import annotations

from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519


class SignatureError(Exception):
    """The signature is missing, malformed, or does not match the payload."""


@dataclass
class TrustConfig:
    """Who may sign. kind is "ed25519-local" (P0) or "sigstore-keyless" (checked by cosign in CI)."""

    kind: str
    public_key_pem: bytes | None = None


def generate_ed25519() -> tuple[bytes, bytes]:
    """Return a new key pair as (private PEM, public PEM). Callers write keys to a temp dir."""
    key = ed25519.Ed25519PrivateKey.generate()
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


def sign_ed25519(payload: bytes, private_key_pem: bytes) -> bytes:
    """Return the raw 64-byte Ed25519 signature of payload."""
    try:
        key = serialization.load_pem_private_key(private_key_pem, password=None)
    except (ValueError, TypeError) as exc:
        raise ValueError("private key is not a valid PEM key") from exc
    if not isinstance(key, ed25519.Ed25519PrivateKey):
        raise ValueError("private key is not Ed25519")
    return key.sign(payload)


def verify_signature(payload: bytes, signature: bytes, trust: TrustConfig) -> None:
    """Raise SignatureError unless signature is a valid Ed25519 signature of payload."""
    if trust.kind == "sigstore-keyless":
        raise NotImplementedError("D-WB2: keyless verification runs with the cosign CLI in release.yml, not in Python")
    if trust.kind != "ed25519-local":
        raise SignatureError(f"unknown trust kind: {trust.kind!r}")
    if not trust.public_key_pem:
        raise SignatureError("no public key is configured")
    try:
        public = serialization.load_pem_public_key(trust.public_key_pem)
    except (ValueError, TypeError) as exc:
        raise SignatureError("public key is not a valid PEM key") from exc
    if not isinstance(public, ed25519.Ed25519PublicKey):
        raise SignatureError("public key is not Ed25519")
    try:
        public.verify(signature, payload)
    except InvalidSignature as exc:
        raise SignatureError("signature does not match the payload") from exc
