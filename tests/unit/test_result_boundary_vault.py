"""Vault: run-scoped token↔value map, deterministic tokens (N3), local-only resolve.

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §5.2 + N3.
"""

from __future__ import annotations

import pytest

from lab.platform.result_boundary.envelope import Token
from lab.platform.result_boundary.vault import (
    InMemoryVaultSink,
    Vault,
    VaultMiss,
)


def test_store_and_resolve_roundtrip() -> None:
    v = Vault("run-1")
    tok = v.store("123-45-6789", "SSN")
    assert isinstance(tok, Token)
    assert v.resolve(tok) == "123-45-6789"
    assert v.resolve(tok.id) == "123-45-6789"  # resolve by id too


def test_token_scheme_is_type_index() -> None:
    v = Vault("run-1")
    assert v.store("a@b.com", "EMAIL").id == "EMAIL_1"
    assert v.store("c@d.com", "EMAIL").id == "EMAIL_2"
    assert v.store("111-11-1111", "SSN").id == "SSN_1"  # per-type index


def test_determinism_same_value_same_token_within_run() -> None:
    """N3: same (type, value) → identical token within a run."""
    v = Vault("run-1")
    t1 = v.store("secret@x.com", "EMAIL")
    t2 = v.store("secret@x.com", "EMAIL")
    assert t1.id == t2.id
    # A different value gets a distinct token.
    assert v.store("other@x.com", "EMAIL").id != t1.id


def test_tokens_opaque_across_runs() -> None:
    """N3: independent index space per run (no cross-run linkage by default)."""
    va = Vault("run-A")
    vb = Vault("run-B")
    # Same value, different runs → each allocates its own index from 1.
    assert va.store("dup@x.com", "EMAIL").id == "EMAIL_1"
    assert vb.store("dup@x.com", "EMAIL").id == "EMAIL_1"
    # And the vaults don't see each other's values.
    assert vb.try_resolve("EMAIL_1") == "dup@x.com"  # its own
    assert va.values() == ("dup@x.com",)


def test_resolve_missing_token_raises_vault_miss() -> None:
    v = Vault("run-1")
    with pytest.raises(VaultMiss):
        v.resolve("SSN_404")
    assert v.try_resolve("SSN_404") is None
    assert not v.contains("SSN_404")


def test_shared_sink_keeps_runs_isolated() -> None:
    """A shared persistence sink still partitions by run_id."""
    sink = InMemoryVaultSink()
    va = Vault("run-A", sink=sink)
    vb = Vault("run-B", sink=sink)
    ta = va.store("val", "TOK")
    assert vb.try_resolve(ta.id) is None  # run-B can't see run-A's token
    assert va.resolve(ta.id) == "val"


def test_empty_run_id_rejected() -> None:
    with pytest.raises(ValueError, match="run_id"):
        Vault("")


def test_values_lists_only_this_run() -> None:
    sink = InMemoryVaultSink()
    va = Vault("run-A", sink=sink)
    vb = Vault("run-B", sink=sink)
    va.store("a1", "TOK")
    vb.store("b1", "TOK")
    assert set(va.values()) == {"a1"}
    assert set(vb.values()) == {"b1"}
