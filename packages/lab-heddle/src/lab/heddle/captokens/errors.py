"""Refusals raised while minting, verifying, or revoking a capability token.

Every one of these is a **fail-closed** refusal: a token that cannot be proven
good — wrong signature, expired, revoked, bound to another agent or another
tool, or malformed — never yields scopes. A raised error here is the capability
layer's mirror of the Tool SDK's gate refusals (:mod:`lab.heddle.toolsdk.errors`):
it proves authority was *checked*, not merely carried.
"""

from __future__ import annotations


class CapabilityError(RuntimeError):
    """Base for every capability-token mint / verify / revoke refusal."""


class OverGrantError(CapabilityError):
    """Mint was asked to grant a scope the tool does not declare.

    A capability token may never grant more than the tool's own
    :class:`~lab.heddle.toolsdk.spec.ToolCapabilities` declares — the token is a
    *subset* grant, never a widening one. Refused at mint (fail-closed) so an
    over-broad token never comes into existence.
    """


class MalformedToken(CapabilityError):
    """The wire form is not a well-formed ``capt1`` token (bad shape/encoding)."""


class TokenSignatureInvalid(CapabilityError):
    """The token's signature does not verify under the configured key.

    Either the claims were tampered with after minting, or the token was minted
    under a different signing key. Fail-closed: an unverifiable token is worthless.
    """


class TokenExpired(CapabilityError):
    """The token's ``expires_at`` is at or before the verification instant."""


class TokenRevoked(CapabilityError):
    """The token's id is present in the revocation store — explicitly killed."""


class TokenAgentMismatch(CapabilityError):
    """The token is bound to a different agent than the one presenting it."""


class TokenToolMismatch(CapabilityError):
    """The token is bound to a different tool than the one being invoked.

    This is what stops a token minted for tool ``A`` from authorizing tool ``B``.
    """
