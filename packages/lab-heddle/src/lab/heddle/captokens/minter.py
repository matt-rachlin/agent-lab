"""The capability-token authority: mint, verify, revoke — and the Tool SDK wire.

This is the single point where a capability token is *created* and *checked*,
and where a verified token becomes the authority the Tool SDK enforces.

The layering it closes:

* the Tool SDK (:mod:`lab.heddle.toolsdk`) gates an invocation on
  :attr:`~lab.heddle.toolsdk.context.InvocationContext.granted_scopes` — but it
  is agnostic about *where* those scopes came from;
* a :class:`~lab.heddle.captokens.token.CapabilityToken` is a durable, expiring,
  revocable, signed grant of exactly those scopes to a specific agent+tool;
* :meth:`CapabilityMinter.authorize` is the seam — it verifies a token and
  turns it into the ``InvocationContext`` whose ``granted_scopes`` the SDK then
  enforces. A run therefore carries no ambient authority: its scopes are exactly
  what a currently-valid token grants, no more.

Every gate is fail-closed: a wrong-signature, expired, revoked, wrong-agent, or
wrong-tool token yields *no* scopes (raises), and mint refuses to grant a scope
the tool does not declare.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from lab.heddle.captokens.errors import (
    OverGrantError,
    TokenAgentMismatch,
    TokenExpired,
    TokenRevoked,
    TokenSignatureInvalid,
    TokenToolMismatch,
)
from lab.heddle.captokens.revocation import InMemoryRevocationStore, RevocationStore
from lab.heddle.captokens.signer import CapabilitySigner
from lab.heddle.captokens.token import CapabilityToken
from lab.heddle.toolsdk.context import InvocationContext
from lab.heddle.toolsdk.tool import Tool

from lab.platform.authz import ApprovalCallback, Authorizer


class CapabilityMinter:
    """Mints, verifies, and revokes capability tokens over one signing key."""

    def __init__(
        self,
        signer: CapabilitySigner,
        *,
        revocations: RevocationStore | None = None,
        default_ttl: timedelta = timedelta(minutes=15),
    ) -> None:
        self._signer = signer
        self._revocations: RevocationStore = (
            revocations if revocations is not None else InMemoryRevocationStore()
        )
        self._default_ttl = default_ttl

    # ----- construction helpers ------------------------------------------- #

    @classmethod
    def from_env(
        cls,
        *,
        revocations: RevocationStore | None = None,
        default_ttl: timedelta = timedelta(minutes=15),
    ) -> CapabilityMinter:
        """A minter keyed from ``$LAB_CAPABILITY_TOKEN_KEY`` (fail-closed)."""
        return cls(CapabilitySigner.from_env(), revocations=revocations, default_ttl=default_ttl)

    # ----- mint ------------------------------------------------------------ #

    def mint(
        self,
        *,
        agent: str,
        tool: Tool,
        scopes: Iterable[str],
        ttl: timedelta | None = None,
        now: datetime | None = None,
    ) -> str:
        """Mint an opaque capability token granting ``scopes`` on ``tool`` to ``agent``.

        The requested ``scopes`` must be a subset of the tool's *declared*
        :class:`~lab.heddle.toolsdk.spec.ToolCapabilities` — a token can never
        grant more than the tool itself admits (refused with
        :class:`~lab.heddle.captokens.errors.OverGrantError`). Returns the wire
        string an agent carries into :meth:`authorize`.
        """
        requested = frozenset(scopes)
        declared = tool.capabilities.scopes
        over = requested - declared
        if over:
            raise OverGrantError(
                f"cannot mint a token granting {sorted(over)} on tool {tool.name!r}: outside "
                f"its declared capability {sorted(declared)} — a token grants a subset, never more"
            )
        issued = now.astimezone(UTC) if now is not None else datetime.now(UTC)
        expires = issued + (ttl if ttl is not None else self._default_ttl)
        token = CapabilityToken(
            token_id="capt_" + secrets.token_urlsafe(18),
            agent=agent,
            tool=tool.name,
            scopes=tuple(sorted(requested)),
            issued_at=issued,
            expires_at=expires,
        )
        signature = self._signer.sign(token.canonical_bytes())
        return token.encode(signature)

    # ----- verify ---------------------------------------------------------- #

    def verify(
        self,
        wire: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
        now: datetime | None = None,
        check_revocation: bool = True,
    ) -> CapabilityToken:
        """Verify ``wire`` and return its trusted claims, or raise (fail-closed).

        Checks, in fail-closed order: wire shape, signature, agent binding (if
        ``agent`` given), tool binding (if ``tool`` given), expiry, revocation.
        The first failing gate raises the matching
        :class:`~lab.heddle.captokens.errors.CapabilityError`; only a token that
        clears *every* gate is returned.
        """
        payload, signature = CapabilityToken.split_wire(wire)
        if not self._signer.verify(payload, signature):
            raise TokenSignatureInvalid(
                "capability token signature does not verify — tampered or minted under another key"
            )
        token = CapabilityToken.from_payload(payload)

        if agent is not None and token.agent != agent:
            raise TokenAgentMismatch(
                f"capability token is bound to agent {token.agent!r}, not {agent!r}"
            )
        if tool is not None and token.tool != tool:
            raise TokenToolMismatch(
                f"capability token authorizes tool {token.tool!r}, not {tool!r} — a token minted "
                "for one tool cannot authorize another"
            )
        if token.is_expired(now=now):
            raise TokenExpired(
                f"capability token expired at {token.expires_at.isoformat()} "
                f"(token_id {token.token_id})"
            )
        if check_revocation and self._revocations.is_revoked(token.token_id):
            raise TokenRevoked(f"capability token {token.token_id} has been revoked")
        return token

    # ----- revoke ---------------------------------------------------------- #

    def revoke(self, wire: str) -> str:
        """Revoke the token carried by ``wire`` and return its ``token_id``.

        The signature is checked (you cannot revoke a forgery), but expiry and
        prior revocation are *not* — revoking an already-expired or already-revoked
        token is a harmless no-op, and an authentic-but-expired token can still be
        killed. After this returns, :meth:`verify` refuses the token with
        :class:`~lab.heddle.captokens.errors.TokenRevoked`.
        """
        payload, signature = CapabilityToken.split_wire(wire)
        if not self._signer.verify(payload, signature):
            raise TokenSignatureInvalid("cannot revoke a token whose signature does not verify")
        token = CapabilityToken.from_payload(payload)
        self._revocations.revoke(token.token_id)
        return token.token_id

    def revoke_id(self, token_id: str) -> None:
        """Revoke by ``token_id`` directly (when the wire form is not at hand)."""
        self._revocations.revoke(token_id)

    # ----- Tool SDK wiring ------------------------------------------------- #

    def granted_scopes(
        self,
        wire: str,
        *,
        tool: Tool,
        agent: str | None = None,
        now: datetime | None = None,
    ) -> frozenset[str]:
        """Verify ``wire`` against ``tool`` and return the scopes it grants.

        The low-level seam: the returned ``frozenset`` is exactly what the Tool
        SDK checks as :attr:`~lab.heddle.toolsdk.context.InvocationContext.granted_scopes`.
        """
        token = self.verify(wire, agent=agent, tool=tool.name, now=now)
        return token.granted_scopes

    def authorize(
        self,
        wire: str,
        *,
        tool: Tool,
        agent: str | None = None,
        now: datetime | None = None,
        workflow: str = "",
        authorizer: Authorizer | None = None,
        approver: ApprovalCallback | None = None,
        containerized: bool | None = None,
    ) -> InvocationContext:
        """Verify ``wire`` and build the ``InvocationContext`` the Tool SDK enforces.

        The verified token's ``agent`` becomes the context actor (unless overridden)
        and its scopes become ``granted_scopes`` — so an agent presenting a valid
        token gets exactly, and only, the authority that token carries. Feed the
        result straight to :func:`lab.heddle.toolsdk.invoke.invoke_tool`.
        """
        token = self.verify(wire, agent=agent, tool=tool.name, now=now)
        return InvocationContext.for_run(
            actor=token.agent,
            granted_scopes=token.granted_scopes,
            workflow=workflow,
            authorizer=authorizer,
            approver=approver,
            containerized=containerized,
        )
