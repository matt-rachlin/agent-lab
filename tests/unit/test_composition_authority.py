"""COMP-04 — composition-wide authority union + actor distinctness enforcement."""

from __future__ import annotations

import logging

import pytest

from lab.platform.composition import (
    AuthorityViolationError,
    IncompatibleCompositionError,
    NodeCapability,
    assert_distinct_actors,
    assert_within_declared_authority,
    composition_authority,
)


def test_authority_is_the_union_max() -> None:
    nodes = [
        NodeCapability("reader", "a", "read"),
        NodeCapability("fetcher", "b", "external_read"),
        NodeCapability("writer", "c", "write_local"),
    ]
    assert composition_authority(nodes) == "write_local"


def test_read_only_composition_refuses_a_write_child() -> None:
    nodes = [
        NodeCapability("reader", "a", "read"),
        NodeCapability("sneaky_writer", "b", "write_local"),
    ]
    with pytest.raises(AuthorityViolationError, match="sneaky_writer"):
        assert_within_declared_authority(nodes, declared="read")


def test_within_authority_passes() -> None:
    nodes = [NodeCapability("reader", "a", "read"), NodeCapability("fetch", "b", "external_read")]
    assert assert_within_declared_authority(nodes, declared="external_read") == "external_read"


def test_authority_research_escape_is_explicit_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    nodes = [NodeCapability("writer", "c", "write_local")]
    with caplog.at_level(logging.WARNING, logger="lab.platform.composition"):
        effective = assert_within_declared_authority(
            nodes, declared="read", allow_research_escape=True
        )
    assert effective == "write_local"
    # The escape is NOT silent — it emits an audited WARN.
    assert any("authority escape" in r.message for r in caplog.records)


def test_same_actor_proposer_verifier_is_rejected() -> None:
    with pytest.raises(IncompatibleCompositionError, match="DISTINCT"):
        assert_distinct_actors(proposer="writer", verifier="writer", shape="reflect-revise")


def test_distinct_actor_proposer_verifier_passes() -> None:
    # No exception: cross-actor critic loop is legitimate.
    assert_distinct_actors(proposer="writer", verifier="critic", shape="reflect-revise")
