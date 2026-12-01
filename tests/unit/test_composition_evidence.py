"""COMP-01 — the common composition evidence envelope contract.

Proves: immutable round-trip, stable lineage/merge, dedup, actor binding, all
five evidence families, and the three honest states (present / not_applicable /
unavailable) — with the load-bearing honesty invariant that an empty evidence
list is never ``verified``.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from lab.platform.agent_runtime import ToolReceipt
from lab.platform.composition_evidence import (
    ALL_FAMILIES,
    EMPTY,
    ActorIdentity,
    Envelope,
    EvidenceFamily,
    EvidenceItem,
    EvidenceStatus,
    PostActionState,
    SourceSpan,
    ToolReceiptEvidence,
    VerdictEvidence,
    as_envelope,
)

# --------------------------------------------------------------------------
# Five families construct with PRESENT payloads.
# --------------------------------------------------------------------------


def test_all_five_families_present() -> None:
    span = EvidenceItem.source(
        SourceSpan(source_id="s1", start=0, end=5, quote="hello"), actor="reader"
    )
    receipt = EvidenceItem.receipt(
        ToolReceiptEvidence(
            call_id="c1", tool_name="grep", actor="worker", outcome="success", audit_row_hash="ab"
        )
    )
    ident = EvidenceItem.identity(ActorIdentity(actor="worker", role="proposer"))
    verdict = EvidenceItem.verdict_present(
        VerdictEvidence(valid=True, reason="grounded", verifier_actor="judge")
    )
    post = EvidenceItem.post_state(
        PostActionState(action_id="a1", observed=True, digest="deadbeef"), actor="executor"
    )
    families = {i.family for i in (span, receipt, ident, verdict, post)}
    assert families == set(ALL_FAMILIES)
    for item in (span, receipt, ident, verdict, post):
        assert item.status is EvidenceStatus.PRESENT
        assert item.payload is not None


# --------------------------------------------------------------------------
# Honest three-state semantics on the item.
# --------------------------------------------------------------------------


def test_unavailable_requires_reason() -> None:
    with pytest.raises(ValidationError):
        EvidenceItem(family=EvidenceFamily.VERDICT, status=EvidenceStatus.UNAVAILABLE, reason="  ")
    ok = EvidenceItem.unavailable(EvidenceFamily.TOOL_RECEIPT, reason="runtime dropped receipts")
    assert ok.status is EvidenceStatus.UNAVAILABLE
    assert ok.payload is None


def test_not_applicable_carries_no_payload() -> None:
    na = EvidenceItem.not_applicable(EvidenceFamily.SOURCE_SPAN, reason="pure transform")
    assert na.status is EvidenceStatus.NOT_APPLICABLE
    assert na.payload is None


def test_present_item_rejects_mismatched_payload() -> None:
    # A VERDICT-family item may not carry a source_span payload.
    with pytest.raises(ValidationError):
        EvidenceItem(
            family=EvidenceFamily.VERDICT,
            status=EvidenceStatus.PRESENT,
            source_span=SourceSpan(source_id="s", start=0, end=1),
        )


def test_present_item_requires_its_payload() -> None:
    with pytest.raises(ValidationError):
        EvidenceItem(family=EvidenceFamily.VERDICT, status=EvidenceStatus.PRESENT)


def test_unobserved_post_state_cannot_be_present() -> None:
    with pytest.raises(ValueError, match="observed=True"):
        EvidenceItem.post_state(PostActionState(action_id="a", observed=False))


def test_source_span_offsets_validated() -> None:
    with pytest.raises(ValidationError):
        SourceSpan(source_id="s", start=5, end=2)
    span = SourceSpan(source_id="s", start=6, end=11)
    assert span.slice_of("hello world") == "world"
    assert span.in_bounds("hello world")
    assert not span.in_bounds("hi")


# --------------------------------------------------------------------------
# Envelope: actor binding + lineage.
# --------------------------------------------------------------------------


def test_envelope_of_binds_actor_and_lineage() -> None:
    env = Envelope.of("draft", actor="writer")
    assert env.actor == "writer"
    assert env.lineage == ("writer",)
    # An ACTOR_IDENTITY evidence item is auto-seeded for distinctness reads.
    assert env.family_status(EvidenceFamily.ACTOR_IDENTITY) is EvidenceStatus.PRESENT


def test_extend_lineage_is_ordered_and_immutable() -> None:
    env = Envelope.of("x", actor="a")
    env2 = env.extend_lineage("b").extend_lineage("c")
    assert env2.lineage == ("a", "b", "c")
    assert env2.actor == "c"
    # original untouched (immutable)
    assert env.lineage == ("a",)
    assert env.actor == "a"


# --------------------------------------------------------------------------
# Dedup + merge stability.
# --------------------------------------------------------------------------


def test_dedup_collapses_identical_items() -> None:
    item = EvidenceItem.source(SourceSpan(source_id="s", start=0, end=1))
    env = Envelope(items=(item, item, item))
    assert len(env.items) == 1
    env2 = env.add(item)
    assert len(env2.items) == 1


def test_merge_unions_evidence_and_lineage() -> None:
    a = Envelope.of("A", actor="left").add(
        EvidenceItem.source(SourceSpan(source_id="doc", start=0, end=3))
    )
    b = Envelope.of("B", actor="right").add(
        EvidenceItem.verdict_present(VerdictEvidence(valid=True, verifier_actor="judge"))
    )
    merged = a.merge(b, content="reduced")
    assert merged.content == "reduced"
    assert merged.lineage == ("left", "right")
    assert merged.family_status(EvidenceFamily.SOURCE_SPAN) is EvidenceStatus.PRESENT
    assert merged.family_status(EvidenceFamily.VERDICT) is EvidenceStatus.PRESENT
    # Idempotent under a self-merge (dedup): merging a into itself adds nothing.
    assert len(a.merge(a).items) == len(a.items)


def test_merge_defaults_to_self_content() -> None:
    a = Envelope.of("keep", actor="l")
    b = Envelope.of("drop", actor="r")
    assert a.merge(b).content == "keep"
    # explicit None content is honored (distinguishable from default)
    assert a.merge(b, content=None).content is None


# --------------------------------------------------------------------------
# The load-bearing honesty invariant: empty != verified.
# --------------------------------------------------------------------------


def test_empty_envelope_is_not_verified() -> None:
    assert EMPTY.verified is False
    assert Envelope.of("x", actor="a").verified is False


def test_not_applicable_and_unavailable_verdicts_are_not_verified() -> None:
    na = Envelope.of("x", actor="a").add(
        EvidenceItem.not_applicable(EvidenceFamily.VERDICT, reason="no claim")
    )
    unavail = Envelope.of("x", actor="a").add(
        EvidenceItem.unavailable(EvidenceFamily.VERDICT, reason="verifier stripped")
    )
    assert na.verified is False
    assert unavail.verified is False


def test_present_invalid_verdict_is_not_verified() -> None:
    env = Envelope.of("x", actor="a").add(
        EvidenceItem.verdict_present(
            VerdictEvidence(valid=False, reason="rejected", verifier_actor="j")
        )
    )
    assert env.verified is False


def test_present_valid_verdict_is_verified() -> None:
    env = Envelope.of("x", actor="a").add(
        EvidenceItem.verdict_present(VerdictEvidence(valid=True, verifier_actor="j"))
    )
    assert env.verified is True


def test_distinct_actor_verification() -> None:
    # Same-actor "self-verification" does not count as distinct-actor verified.
    self_v = Envelope.of("x", actor="a").add(
        EvidenceItem.verdict_present(VerdictEvidence(valid=True, verifier_actor="a"))
    )
    assert self_v.verified is True
    assert self_v.verified_by_distinct_actor() is False
    cross = Envelope.of("x", actor="a").add(
        EvidenceItem.verdict_present(VerdictEvidence(valid=True, verifier_actor="b"))
    )
    assert cross.verified_by_distinct_actor() is True


# --------------------------------------------------------------------------
# family_status aggregation.
# --------------------------------------------------------------------------


def test_family_status_present_dominates() -> None:
    env = Envelope(
        items=(
            EvidenceItem.unavailable(EvidenceFamily.SOURCE_SPAN, reason="x"),
            EvidenceItem.source(SourceSpan(source_id="s", start=0, end=1)),
        )
    )
    assert env.family_status(EvidenceFamily.SOURCE_SPAN) is EvidenceStatus.PRESENT


def test_family_status_unavailable_beats_not_applicable() -> None:
    env = Envelope(
        items=(
            EvidenceItem.not_applicable(EvidenceFamily.TOOL_RECEIPT),
            EvidenceItem.unavailable(EvidenceFamily.TOOL_RECEIPT, reason="no instrumentation"),
        )
    )
    assert env.family_status(EvidenceFamily.TOOL_RECEIPT) is EvidenceStatus.UNAVAILABLE


def test_family_status_none_when_undeclared() -> None:
    assert EMPTY.family_status(EvidenceFamily.POST_ACTION_STATE) is None


# --------------------------------------------------------------------------
# Immutable JSON round-trip.
# --------------------------------------------------------------------------


def test_round_trip_preserves_everything() -> None:
    env = (
        Envelope.of({"answer": 42}, actor="a")
        .extend_lineage("b")
        .add(
            EvidenceItem.source(SourceSpan(source_id="doc", start=1, end=4, quote="bcd")),
            EvidenceItem.receipt(
                ToolReceiptEvidence(
                    call_id="c", tool_name="t", actor="b", outcome="success", audit_row_hash="h"
                )
            ),
            EvidenceItem.verdict_present(VerdictEvidence(valid=True, verifier_actor="j")),
        )
    )
    round_tripped = Envelope.from_dict(env.to_dict())
    assert round_tripped == env
    assert round_tripped.verified is True
    assert round_tripped.lineage == ("a", "b")


def test_envelope_is_frozen() -> None:
    env = Envelope.of("x", actor="a")
    with pytest.raises(ValidationError):
        env.content = "mutated"  # type: ignore[misc]


def test_from_runtime_tool_receipt_adapter() -> None:
    rt = ToolReceipt(
        call_id="c9", tool_name="shell", actor="agent", outcome="success", audit_row_hash="ffff"
    )
    ev = ToolReceiptEvidence.from_runtime(rt)
    assert ev.call_id == "c9"
    assert ev.tool_name == "shell"
    item = EvidenceItem.receipt(ev)
    assert item.actor == "agent"


# --------------------------------------------------------------------------
# as_envelope coercion is idempotent.
# --------------------------------------------------------------------------


def test_as_envelope_wraps_and_passes_through() -> None:
    wrapped = as_envelope("bare", actor="a")
    assert isinstance(wrapped, Envelope)
    assert wrapped.content == "bare"
    assert as_envelope(wrapped) is wrapped
