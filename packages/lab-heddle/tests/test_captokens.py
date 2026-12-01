"""Capability-token contract tests (Wave-4 auth-scopes, roadmap §51).

Proves the token is a real, enforced authority over the real Tool SDK gate path:

* mint -> verify -> the granted scopes flow into an ``invoke_tool`` that succeeds;
* an expired token is rejected (fail-closed);
* a revoked token is rejected — in-memory and durable (file) stores;
* a token minted for tool A cannot authorize tool B;
* minting a scope the tool does not declare is refused at mint (over-grant);
* a tampered / wrong-key / wrong-agent token is rejected;
* the authorized ``granted_scopes`` are exactly the token's — no ambient authority.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from lab.heddle.bundle.manifest import ToolGrant
from lab.heddle.captokens import (
    CapabilityMinter,
    CapabilitySigner,
    CapabilityToken,
    FileRevocationStore,
    InMemoryRevocationStore,
    MalformedToken,
    OverGrantError,
    TokenAgentMismatch,
    TokenExpired,
    TokenRevoked,
    TokenSignatureInvalid,
    TokenToolMismatch,
)
from lab.heddle.toolsdk import (
    FileReadTool,
    FileWriteTool,
    OverScopeError,
    ToolCapabilities,
    invoke_tool,
)
from lab.heddle.toolsdk.tool import Tool

AGENT = "asb:coder@3"


def _signer() -> CapabilitySigner:
    # A fixed key so a wrong-key signer is a distinct, second key below.
    return CapabilitySigner.from_hex("00" * 32)


def _read_tool(tmp_path: Path) -> FileReadTool:
    (tmp_path / "hello.txt").write_text("hi there", encoding="utf-8")
    return FileReadTool(tmp_path)


# --------------------------------------------------------------------------- #
# mint -> verify -> scopes flow into a succeeding tool-sdk invocation
# --------------------------------------------------------------------------- #


def test_mint_verify_authorize_invoke_succeeds(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())

    wire = minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"})
    assert wire.startswith("capt1.")

    # verify returns the trusted claims
    token = minter.verify(wire, agent=AGENT, tool="file_read")
    assert token.agent == AGENT
    assert token.tool == "file_read"
    assert token.granted_scopes == frozenset({"fs:read"})

    # the token's scopes become the InvocationContext.granted_scopes the SDK checks
    ctx = minter.authorize(wire, tool=tool)
    assert ctx.actor == AGENT
    assert ctx.granted_scopes == frozenset({"fs:read"})

    result = invoke_tool(tool, {"path": "hello.txt"}, ctx)
    assert result["ok"] is True
    assert result["value"]["content"] == "hi there"  # type: ignore[index]


def test_granted_scopes_seam_matches_authorize(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())
    wire = minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"})
    assert minter.granted_scopes(wire, tool=tool, agent=AGENT) == frozenset({"fs:read"})


def test_authority_is_exactly_the_token_no_ambient_scopes(tmp_path: Path) -> None:
    # A token granting a *subset* of the tool's declared scopes: the SDK's
    # authority gate refuses a call that reaches past the token even though the
    # tool itself declares that scope. Proves the token — not the tool — bounds
    # authority. file_write declares fs:write; we mint an (empty) grant.
    tool = FileWriteTool(tmp_path)
    minter = CapabilityMinter(_signer())
    wire = minter.mint(agent=AGENT, tool=tool, scopes=set())  # grant nothing
    ctx = minter.authorize(wire, tool=tool, containerized=True)
    assert ctx.granted_scopes == frozenset()
    with pytest.raises(OverScopeError, match="not granted"):
        invoke_tool(tool, {"path": "out.txt", "content": "x"}, ctx)


# --------------------------------------------------------------------------- #
# expiry rejection (fail-closed)
# --------------------------------------------------------------------------- #


def test_expired_token_rejected(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())
    past = datetime.now(UTC) - timedelta(hours=1)
    wire = minter.mint(
        agent=AGENT, tool=tool, scopes={"fs:read"}, ttl=timedelta(minutes=1), now=past
    )
    with pytest.raises(TokenExpired):
        minter.verify(wire, agent=AGENT, tool="file_read")
    # and authorize (the wiring seam) refuses it too
    with pytest.raises(TokenExpired):
        minter.authorize(wire, tool=tool)


def test_token_valid_before_expiry_at_explicit_now(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())
    issued = datetime(2026, 1, 1, tzinfo=UTC)
    wire = minter.mint(
        agent=AGENT, tool=tool, scopes={"fs:read"}, ttl=timedelta(hours=1), now=issued
    )
    ok_now = issued + timedelta(minutes=30)
    token = minter.verify(wire, agent=AGENT, tool="file_read", now=ok_now)
    assert token.granted_scopes == frozenset({"fs:read"})
    late = issued + timedelta(hours=2)
    with pytest.raises(TokenExpired):
        minter.verify(wire, agent=AGENT, tool="file_read", now=late)


# --------------------------------------------------------------------------- #
# revocation rejection — in-memory and durable file store
# --------------------------------------------------------------------------- #


def test_revoked_token_rejected_inmemory(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    store = InMemoryRevocationStore()
    minter = CapabilityMinter(_signer(), revocations=store)
    wire = minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"})

    # valid before revoke
    assert minter.verify(wire, agent=AGENT, tool="file_read").tool == "file_read"

    token_id = minter.revoke(wire)
    assert store.is_revoked(token_id)
    with pytest.raises(TokenRevoked):
        minter.verify(wire, agent=AGENT, tool="file_read")
    with pytest.raises(TokenRevoked):
        minter.authorize(wire, tool=tool)


def test_revoked_token_rejected_durable_file_store(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    revfile = tmp_path / "revoked.jsonl"
    minter = CapabilityMinter(_signer(), revocations=FileRevocationStore(revfile))
    wire = minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"})
    minter.revoke(wire)

    # a *fresh* minter over the same durable file still sees the revocation
    reloaded = CapabilityMinter(_signer(), revocations=FileRevocationStore(revfile))
    with pytest.raises(TokenRevoked):
        reloaded.verify(wire, agent=AGENT, tool="file_read")


def test_revoke_is_idempotent_and_survives_expiry(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())
    past = datetime.now(UTC) - timedelta(hours=2)
    wire = minter.mint(
        agent=AGENT, tool=tool, scopes={"fs:read"}, ttl=timedelta(minutes=1), now=past
    )
    # an already-expired but authentic token can still be revoked (no raise)
    tid1 = minter.revoke(wire)
    tid2 = minter.revoke(wire)  # idempotent
    assert tid1 == tid2


# --------------------------------------------------------------------------- #
# wrong-tool: a token for tool A cannot authorize tool B
# --------------------------------------------------------------------------- #


def test_token_for_tool_a_cannot_authorize_tool_b(tmp_path: Path) -> None:
    read_tool = _read_tool(tmp_path)
    write_tool = FileWriteTool(tmp_path)
    minter = CapabilityMinter(_signer())

    wire = minter.mint(agent=AGENT, tool=read_tool, scopes={"fs:read"})
    # verifying it against the *other* tool's name is refused
    with pytest.raises(TokenToolMismatch):
        minter.verify(wire, agent=AGENT, tool="file_write")
    with pytest.raises(TokenToolMismatch):
        minter.authorize(wire, tool=write_tool)


# --------------------------------------------------------------------------- #
# wrong-agent
# --------------------------------------------------------------------------- #


def test_wrong_agent_rejected(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())
    wire = minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"})
    with pytest.raises(TokenAgentMismatch):
        minter.verify(wire, agent="asb:someone-else@1", tool="file_read")
    with pytest.raises(TokenAgentMismatch):
        minter.authorize(wire, tool=tool, agent="asb:someone-else@1")


# --------------------------------------------------------------------------- #
# over-grant refused at mint
# --------------------------------------------------------------------------- #


def test_over_grant_refused_at_mint(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)  # declares only fs:read
    minter = CapabilityMinter(_signer())
    with pytest.raises(OverGrantError, match="declared capability"):
        minter.mint(agent=AGENT, tool=tool, scopes={"fs:read", "fs:write"})
    # a subset (or exact) grant is fine
    assert minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"}).startswith("capt1.")
    assert minter.mint(agent=AGENT, tool=tool, scopes=set()).startswith("capt1.")


# --------------------------------------------------------------------------- #
# tamper / wrong key / malformed
# --------------------------------------------------------------------------- #


def test_tampered_body_rejected(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())
    wire = minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"})
    version, body, sig = wire.split(".")
    # flip a character in the signed body -> signature no longer matches
    tampered_body = body[:-1] + ("A" if body[-1] != "A" else "B")
    tampered = f"{version}.{tampered_body}.{sig}"
    with pytest.raises((TokenSignatureInvalid, MalformedToken)):
        minter.verify(tampered)


def test_wrong_key_rejected(tmp_path: Path) -> None:
    tool = _read_tool(tmp_path)
    minter = CapabilityMinter(_signer())
    wire = minter.mint(agent=AGENT, tool=tool, scopes={"fs:read"})
    other = CapabilityMinter(CapabilitySigner.from_hex("11" * 32))
    with pytest.raises(TokenSignatureInvalid):
        other.verify(wire, agent=AGENT, tool="file_read")


@pytest.mark.parametrize(
    "bad", ["", "not-a-token", "capt1.only-two", "capt2.aaa.bbb", "capt1..bbb"]
)
def test_malformed_wire_rejected(bad: str) -> None:
    minter = CapabilityMinter(_signer())
    with pytest.raises(MalformedToken):
        minter.verify(bad)


# --------------------------------------------------------------------------- #
# signer + token model units
# --------------------------------------------------------------------------- #


def test_signer_requires_correct_key_length() -> None:
    with pytest.raises(ValueError, match="must be 32 bytes"):
        CapabilitySigner(b"too-short")


def test_from_env_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LAB_CAPABILITY_TOKEN_KEY", raising=False)
    with pytest.raises(ValueError, match="unset"):
        CapabilitySigner.from_env()
    monkeypatch.setenv("LAB_CAPABILITY_TOKEN_KEY", "ab" * 32)
    assert isinstance(CapabilitySigner.from_env(), CapabilitySigner)


def test_token_timestamps_must_be_tz_aware() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        CapabilityToken(
            token_id="capt_x",
            agent=AGENT,
            tool="file_read",
            scopes=("fs:read",),
            issued_at=datetime(2026, 1, 1),  # naive
            expires_at=datetime(2026, 1, 2, tzinfo=UTC),
        )


def test_over_grant_on_a_custom_tool() -> None:
    # A tool with two declared scopes; a token may grant either or both, never a third.
    class _MultiTool(Tool):
        _CAPS = ToolCapabilities(
            grant=ToolGrant(
                name="multi", scopes=("db:read", "db:write"), reversibility="reversible"
            ),
            side_effect="read",
        )

        @property
        def capabilities(self) -> ToolCapabilities:
            return self._CAPS

        def run(self, args: object, context: object) -> object:  # pragma: no cover
            return None

    tool = _MultiTool()
    minter = CapabilityMinter(_signer())
    assert minter.mint(agent=AGENT, tool=tool, scopes={"db:read", "db:write"}).startswith("capt1.")
    with pytest.raises(OverGrantError):
        minter.mint(agent=AGENT, tool=tool, scopes={"db:read", "net:send"})
