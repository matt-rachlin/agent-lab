"""The symmetric signer that makes a capability token opaque + verifiable.

A capability token is minted and verified by the same control plane (Heddle),
so a symmetric HMAC-SHA256 secret is the right primitive: it makes the token
opaque on the wire (the claims are signed, tamper-evident) and cheap to verify
in-process, without the key-distribution surface Ed25519 would add. This is a
deliberately *different* trust axis from :mod:`lab.platform.trust`'s Ed25519
human-promotion signatures: those authorize a human's durable claim across
machines; this authorizes one agent's short-lived tool grant within one
control plane.

The key is 32 raw bytes. :meth:`CapabilitySigner.from_env` reads it from
``LAB_CAPABILITY_TOKEN_KEY`` (64 hex chars); :meth:`generate` mints an ephemeral
per-process key for tests and single-process deployments. There is no keyless
fallback — a signer with no key cannot exist, so an unsigned token cannot.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets

#: Environment variable carrying the 64-hex-char (32-byte) HMAC key.
KEY_ENV = "LAB_CAPABILITY_TOKEN_KEY"

#: Required raw key length in bytes (256-bit HMAC key).
_KEY_BYTES = 32


class CapabilitySigner:
    """An HMAC-SHA256 signer over a 32-byte secret key."""

    __slots__ = ("_key",)

    def __init__(self, key: bytes) -> None:
        if len(key) != _KEY_BYTES:
            raise ValueError(
                f"capability signing key must be {_KEY_BYTES} bytes, got {len(key)} — "
                f"generate one with secrets.token_hex({_KEY_BYTES})"
            )
        self._key = bytes(key)

    @classmethod
    def generate(cls) -> CapabilitySigner:
        """A signer over a fresh random key (ephemeral: tests / single process)."""
        return cls(secrets.token_bytes(_KEY_BYTES))

    @classmethod
    def from_hex(cls, hex_key: str) -> CapabilitySigner:
        """A signer over a key given as 64 hex characters."""
        try:
            raw = bytes.fromhex(hex_key.strip())
        except ValueError as exc:
            raise ValueError(f"{KEY_ENV} must be valid hex: {exc}") from exc
        return cls(raw)

    @classmethod
    def from_env(cls, *, env: str = KEY_ENV) -> CapabilitySigner:
        """A signer over the key in ``$LAB_CAPABILITY_TOKEN_KEY``.

        Fail-closed: an unset or malformed key raises rather than falling back to
        a keyless (unverifiable) mode.
        """
        value = os.environ.get(env)
        if not value:
            raise ValueError(
                f"{env} is unset — a capability signer needs a 64-hex-char key "
                f'(generate: python -c "import secrets; print(secrets.token_hex(32))")'
            )
        return cls.from_hex(value)

    def sign(self, payload: bytes) -> str:
        """The hex HMAC-SHA256 of ``payload`` under this key."""
        return hmac.new(self._key, payload, hashlib.sha256).hexdigest()

    def verify(self, payload: bytes, signature_hex: str) -> bool:
        """Constant-time check that ``signature_hex`` signs ``payload``."""
        expected = self.sign(payload)
        return hmac.compare_digest(expected, signature_hex)
