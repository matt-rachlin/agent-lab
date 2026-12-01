"""Capability tokens — scoped, expiring, revocable, verifiable tool grants.

The auth-scopes layer (Wave-4 assurance, roadmap §51). Where the Tool SDK
(:mod:`lab.heddle.toolsdk`) *enforces* an invocation against a run's
:attr:`~lab.heddle.toolsdk.context.InvocationContext.granted_scopes` but stays
agnostic about their provenance, this package is where those scopes come from: a
:class:`CapabilityToken` is a durable, signed, expiring grant of specific scopes
to a specific ``(agent, tool)`` pair, and :class:`CapabilityMinter` is the
authority that mints, verifies, and revokes it.

The seam that ties the two together is :meth:`CapabilityMinter.authorize`, which
verifies a token and returns the ``InvocationContext`` whose ``granted_scopes``
the Tool SDK then checks. A deployed agent therefore holds no ambient authority —
it holds a token, and the token's currently-valid grant *is* its authority:

    minter = CapabilityMinter(CapabilitySigner.from_env())
    wire = minter.mint(agent="asb:coder@3", tool=tool, scopes={"fs:read"})
    ctx = minter.authorize(wire, tool=tool)          # verifies + fills granted_scopes
    invoke_tool(tool, {"path": "x"}, ctx)            # Tool SDK enforces the grant

Every failure mode is fail-closed: an expired, revoked, wrong-agent, wrong-tool,
tampered, or over-broad token yields *no* scopes (raises a
:class:`~lab.heddle.captokens.errors.CapabilityError`).
"""

from __future__ import annotations

from lab.heddle.captokens.errors import (
    CapabilityError,
    MalformedToken,
    OverGrantError,
    TokenAgentMismatch,
    TokenExpired,
    TokenRevoked,
    TokenSignatureInvalid,
    TokenToolMismatch,
)
from lab.heddle.captokens.minter import CapabilityMinter
from lab.heddle.captokens.revocation import (
    FileRevocationStore,
    InMemoryRevocationStore,
    RevocationStore,
)
from lab.heddle.captokens.signer import CapabilitySigner
from lab.heddle.captokens.token import CapabilityToken

__all__ = [
    "CapabilityError",
    "CapabilityMinter",
    "CapabilitySigner",
    "CapabilityToken",
    "FileRevocationStore",
    "InMemoryRevocationStore",
    "MalformedToken",
    "OverGrantError",
    "RevocationStore",
    "TokenAgentMismatch",
    "TokenExpired",
    "TokenRevoked",
    "TokenSignatureInvalid",
    "TokenToolMismatch",
]
