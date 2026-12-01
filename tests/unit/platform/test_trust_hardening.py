"""Tests for the trust-chain hardening (Codex CORRECTNESS trust.py:39/80/129/230)."""

from __future__ import annotations

from datetime import timedelta, timezone

from lab.platform.trust import (
    HASH_V2_EPOCH,
    _edge_allowed,
    _row_hash,
)

_TZ = timezone(timedelta(hours=-4))


# --- edge enforcement (trust.py:129) ---
def test_illegal_jump_rejected_for_non_human() -> None:
    assert not _edge_allowed("raw", "verified", is_human=False)
    assert not _edge_allowed("raw", "finding", is_human=False)
    assert not _edge_allowed("validity_passed", "verified", is_human=False)  # skips reliability


def test_downgrade_rejected_for_non_human() -> None:
    assert not _edge_allowed("verified", "raw", is_human=False)
    assert not _edge_allowed("reliability_confirmed", "validity_passed", is_human=False)


def test_legit_ladder_edges_allowed() -> None:
    assert _edge_allowed(None, "raw", is_human=False)
    assert _edge_allowed("raw", "validity_passed", is_human=False)
    assert _edge_allowed("validity_passed", "reliability_confirmed", is_human=False)
    assert _edge_allowed("reliability_confirmed", "verified", is_human=False)
    assert _edge_allowed("verified", "finding", is_human=False)
    assert _edge_allowed("validity_passed", "validity_passed", is_human=False)  # idempotent


def test_human_override_allows_any_edge() -> None:
    assert _edge_allowed("raw", "verified", is_human=True)
    assert _edge_allowed("verified", "raw", is_human=True)  # a human retraction


# --- v2 hash binds signature + created_at (trust.py:39) ---
def test_v2_hash_changes_when_signature_mutated() -> None:
    ca = HASH_V2_EPOCH + timedelta(minutes=1)
    a: dict[str, object] = {
        "prev_hash": "p",
        "run_id": "r",
        "from_level": "reliability_confirmed",
        "to_level": "verified",
        "actor": "v",
        "is_human": False,
        "evidence": None,
        "reason": None,
        "created_at": ca,
    }
    h_signed = _row_hash(**a, signature="sig-A")  # type: ignore[arg-type]
    h_tampered = _row_hash(**a, signature="sig-B")  # type: ignore[arg-type]
    assert h_signed != h_tampered  # mutating the signature breaks the hash (v2)


def test_v2_hash_changes_when_created_at_mutated() -> None:
    base: dict[str, object] = {
        "prev_hash": "p",
        "run_id": "r",
        "from_level": "raw",
        "to_level": "validity_passed",
        "actor": "v",
        "is_human": False,
        "evidence": None,
        "reason": None,
        "signature": "s",
    }
    ca1 = HASH_V2_EPOCH + timedelta(minutes=1)
    ca2 = HASH_V2_EPOCH + timedelta(hours=5)
    assert _row_hash(**base, created_at=ca1) != _row_hash(**base, created_at=ca2)  # type: ignore[arg-type]


def test_v1_hash_unchanged_ignores_signature() -> None:
    """Pre-epoch (v1) rows must hash EXACTLY as before — signature/created_at omitted —
    so the 27k historical chain keeps verifying."""
    ca = HASH_V2_EPOCH - timedelta(days=1)  # pre-epoch → v1
    base: dict[str, object] = {
        "prev_hash": "p",
        "run_id": "r",
        "from_level": "raw",
        "to_level": "validity_passed",
        "actor": "v",
        "is_human": False,
        "evidence": None,
        "reason": None,
    }
    h_no_sig = _row_hash(**base)  # type: ignore[arg-type]
    h_v1_with_sig = _row_hash(**base, signature="s", created_at=ca)  # type: ignore[arg-type]
    assert h_no_sig == h_v1_with_sig  # v1 ignores signature+created_at


# --- trust ceilings: pre-registration + cloud-actor (external audit CDX-01) ---
class _FakeCursor:
    """Minimal cursor returning one row for the ceiling join."""

    def __init__(self, row: tuple[object, object] | None) -> None:
        self._row = row

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, *_a: object, **_k: object) -> None:
        return None

    def fetchone(self) -> tuple[object, object] | None:
        return self._row


class _FakeConn:
    def __init__(self, row: tuple[object, object] | None) -> None:
        self._row = row

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._row)


def test_ceiling_not_preregistered_is_capped() -> None:
    from lab.platform.trust import _ceiling_violation

    # (plan_git_sha=None, model="qwen3-4b-ft-toolcall" local) -> capped: no pre-reg
    v = _ceiling_violation(_FakeConn((None, "qwen3-4b-ft-toolcall")), "run-x")  # type: ignore[arg-type]
    assert v is not None
    assert "not pre-registered" in v


def test_ceiling_cloud_actor_is_capped() -> None:
    from lab.platform.trust import _ceiling_violation

    # pre-registered but a cloud actor -> capped by ADR-050 cloud ceiling
    v = _ceiling_violation(_FakeConn(("abc123sha", "glm-5.2-cloud")), "run-x")  # type: ignore[arg-type]
    assert v is not None
    assert "cloud-tier actor" in v


def test_ceiling_prereg_local_actor_allowed() -> None:
    from lab.platform.trust import _ceiling_violation

    # pre-registered AND a local (tier-0) actor -> no violation, may promote
    v = _ceiling_violation(_FakeConn(("abc123sha", "qwen3-14b-q4")), "run-x")  # type: ignore[arg-type]
    assert v is None


def test_ceiling_missing_run_fails_closed() -> None:
    from lab.platform.trust import _ceiling_violation

    v = _ceiling_violation(_FakeConn(None), "run-x")  # type: ignore[arg-type]
    assert v is not None  # unknown run → refuse promotion (fail closed)


# --- upper-rung signing gate now covers `verified` too (TS-07) ---
# These refusal paths raise in record_transition BEFORE any DB connection, so
# they need no Postgres. A valid-signature round-trip is proven via
# _verify_signature; the full DB two-hop lives in test_certification.
import pytest  # noqa: E402


def _keyfile_with(tmp_path, pub_hex: str):  # type: ignore[no-untyped-def]
    p = tmp_path / "keys.txt"
    p.write_text(f"# authorized promoter\npromoter {pub_hex}\n", encoding="utf-8")
    return str(p)


def _keypair():  # type: ignore[no-untyped-def]
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    sk = Ed25519PrivateKey.generate()
    pk = sk.public_key()
    from cryptography.hazmat.primitives import serialization

    raw = pk.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return sk, raw.hex()


def test_verified_unsigned_refused_keyless(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A non-human `verified` with no signature and no keyring is refused (was
    finding-only before TS-07)."""
    from lab.platform.trust import record_transition

    monkeypatch.delenv("LAB_TRUST_SIGNING_KEYS", raising=False)
    with pytest.raises(ValueError, match="verified"):
        record_transition("run-x", "verified", actor="system:x", is_human=False)


def test_verified_bad_signature_refused_with_keyring(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from lab.platform.trust import record_transition

    _sk, pub_hex = _keypair()
    monkeypatch.setenv("LAB_TRUST_SIGNING_KEYS", _keyfile_with(tmp_path, pub_hex))
    with pytest.raises(ValueError, match="does not verify"):
        record_transition(
            "run-x", "verified", actor="system:x", is_human=False, signature="00" * 64
        )


def test_verify_signature_roundtrip(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from lab.platform.trust import _signing_payload, _verify_signature

    sk, pub_hex = _keypair()
    monkeypatch.setenv("LAB_TRUST_SIGNING_KEYS", _keyfile_with(tmp_path, pub_hex))
    payload = _signing_payload("run-x", "verified", "system:x", False, {"e": 1}, "why")
    sig = sk.sign(payload).hex()
    assert _verify_signature(payload, sig) is True
    # A signature over a different payload does not verify.
    other = _signing_payload("run-y", "verified", "system:x", False, {"e": 1}, "why")
    assert _verify_signature(other, sig) is False


def test_finding_still_gated(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Regression: `finding` remains signing-gated."""
    from lab.platform.trust import record_transition

    monkeypatch.delenv("LAB_TRUST_SIGNING_KEYS", raising=False)
    with pytest.raises(ValueError, match="finding"):
        record_transition("run-x", "finding", actor="system:x", is_human=False)
