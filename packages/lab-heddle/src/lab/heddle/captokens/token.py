"""The ``CapabilityToken`` claim set and its opaque, signed wire form.

A capability token is a **scoped, expiring, verifiable grant**: it says *this
agent* may use *this tool* with *these scopes* until *this instant*. The claims
are immutable (frozen) and content-addressed by a random ``token_id`` (the unit
of revocation). The wire form is deliberately opaque — the claims are encoded
and signed, never handed around as loose fields — so a token is a single
bearer string an agent carries into an invocation:

    capt1.<b64url(canonical-claims-json)>.<hmac-sha256-hex>

Only :mod:`lab.heddle.captokens.minter` mints and verifies this: minting signs
the claims, verification recomputes the signature and re-checks every bound
field. The model itself carries no key and asserts no trust — parsing a wire
form yields claims that are only trustworthy once the minter has verified the
signature over them.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, field_validator

#: Wire-format version tag — bumped on any breaking claim-shape change.
WIRE_VERSION = "capt1"


def _b64url_encode(raw: bytes) -> str:
    """URL-safe base64 without padding (compact, wire-safe)."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    """Inverse of :func:`_b64url_encode`, restoring stripped padding."""
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


class CapabilityToken(BaseModel):
    """The immutable claim set of a capability grant.

    * ``token_id`` — the revocation handle (a random opaque id, minted once).
    * ``agent`` — the ASB identity the grant is bound to (bundle name or digest).
    * ``tool`` — the single tool name this token authorizes.
    * ``scopes`` — the granted scopes; a subset of the tool's declared surface,
      enforced at mint (:class:`~lab.heddle.captokens.errors.OverGrantError`).
    * ``issued_at`` / ``expires_at`` — the validity window (tz-aware UTC).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    token_id: str
    agent: str
    tool: str
    scopes: tuple[str, ...]
    issued_at: datetime
    expires_at: datetime

    @field_validator("issued_at", "expires_at")
    @classmethod
    def _require_tz(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("capability token timestamps must be timezone-aware (UTC)")
        return value.astimezone(UTC)

    @property
    def granted_scopes(self) -> frozenset[str]:
        """The grant as the ``frozenset`` the Tool SDK's context expects."""
        return frozenset(self.scopes)

    def is_expired(self, *, now: datetime | None = None) -> bool:
        """True iff the token is at or past its expiry at ``now`` (UTC default)."""
        moment = now.astimezone(UTC) if now is not None else datetime.now(UTC)
        return moment >= self.expires_at

    def canonical_bytes(self) -> bytes:
        """The exact bytes the signature covers — canonical JSON, sorted keys.

        Timestamps are ISO-8601 UTC strings so the signed payload is stable
        across processes and pydantic versions.
        """
        payload = {
            "v": WIRE_VERSION,
            "token_id": self.token_id,
            "agent": self.agent,
            "tool": self.tool,
            "scopes": list(self.scopes),
            "issued_at": self.issued_at.astimezone(UTC).isoformat(),
            "expires_at": self.expires_at.astimezone(UTC).isoformat(),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def _body(self) -> str:
        """The b64url-encoded claim body (the middle segment of the wire form)."""
        return _b64url_encode(self.canonical_bytes())

    def encode(self, signature_hex: str) -> str:
        """The opaque wire string binding these claims to ``signature_hex``."""
        return f"{WIRE_VERSION}.{self._body()}.{signature_hex}"

    @classmethod
    def split_wire(cls, wire: str) -> tuple[bytes, str]:
        """Split a wire string into ``(signed_payload_bytes, signature_hex)``.

        Validates only the *shape* (version tag + three segments + decodable
        body) — never the signature. Raises
        :class:`~lab.heddle.captokens.errors.MalformedToken` on a bad shape.
        """
        from lab.heddle.captokens.errors import MalformedToken

        if not isinstance(wire, str):
            raise MalformedToken("capability token must be a string")
        parts = wire.split(".")
        if len(parts) != 3 or parts[0] != WIRE_VERSION:
            raise MalformedToken(
                f"not a {WIRE_VERSION} capability token (expected "
                f"'{WIRE_VERSION}.<body>.<sig>', got {len(parts)} segment(s))"
            )
        _, body, signature = parts
        if not body or not signature:
            raise MalformedToken("capability token has an empty body or signature")
        try:
            payload = _b64url_decode(body)
        except (ValueError, TypeError) as exc:
            raise MalformedToken(f"capability token body is not valid base64url: {exc}") from exc
        return payload, signature

    @classmethod
    def from_payload(cls, payload: bytes) -> CapabilityToken:
        """Parse the signed claim bytes back into a model (post-signature-check).

        Raises :class:`~lab.heddle.captokens.errors.MalformedToken` if the bytes
        are not the canonical claim JSON.
        """
        from lab.heddle.captokens.errors import MalformedToken

        try:
            data = json.loads(payload.decode("utf-8"))
            if not isinstance(data, dict) or data.get("v") != WIRE_VERSION:
                raise MalformedToken("capability token claims missing/!= wire version")
            return cls(
                token_id=str(data["token_id"]),
                agent=str(data["agent"]),
                tool=str(data["tool"]),
                scopes=tuple(str(s) for s in data["scopes"]),
                issued_at=datetime.fromisoformat(str(data["issued_at"])),
                expires_at=datetime.fromisoformat(str(data["expires_at"])),
            )
        except MalformedToken:
            raise
        except (ValueError, KeyError, TypeError) as exc:
            raise MalformedToken(f"capability token claims are malformed: {exc}") from exc
