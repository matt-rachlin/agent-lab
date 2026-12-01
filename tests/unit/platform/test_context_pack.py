"""CF-05 — canonical typed ContextPack schema tests.

Covers: round-trip JSON + schema-version gate, all four evidence-kind fixtures,
digest-tamper rejection, missing-provenance rejection, deterministic
ordering/rendering, budget over-draw rejection, and the exact assemble-time
truncation accounting. The kb_hit adapter is exercised against a *real*
``lab.rag.index.Hit`` (real-path, not a mock).
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from lab.platform.context_pack import (
    SCHEMA_VERSION,
    ContextPack,
    EvidenceItem,
    Provenance,
    Span,
    TokenBudget,
    content_digest,
    estimate_tokens,
)


def _item(item_id: str, kind: str, content: str, order: int = 0, tokens: int = 10) -> EvidenceItem:
    return EvidenceItem.create(
        item_id=item_id,
        kind=kind,  # type: ignore[arg-type]
        content=content,
        producer="test",
        order=order,
        est_tokens=tokens,
    )


# --------------------------------------------------------------------------- #
# Evidence-kind fixtures
# --------------------------------------------------------------------------- #


def test_all_four_evidence_kinds_construct() -> None:
    kinds = ["kb_hit", "working_memory", "episodic_memory", "tool_evidence"]
    items = [_item(f"i{n}", k, f"content {k}") for n, k in enumerate(kinds)]
    pack = ContextPack(
        pack_id="p1",
        items=items,
        budget=TokenBudget(limit=1000, used=sum(i.est_tokens for i in items), tokenizer="est"),
    )
    assert {i.kind for i in pack.items} == set(kinds)
    for kind in kinds:
        assert len(pack.items_of_kind(kind)) == 1  # type: ignore[arg-type]


def test_unknown_evidence_kind_rejected() -> None:
    with pytest.raises(ValidationError):
        _item("x", "not_a_kind", "hi")


# --------------------------------------------------------------------------- #
# Round-trip + schema version
# --------------------------------------------------------------------------- #


def test_json_round_trip_is_faithful() -> None:
    items = [_item("a", "kb_hit", "alpha", order=1), _item("b", "tool_evidence", "beta", order=0)]
    pack = ContextPack(
        pack_id="rt",
        items=items,
        budget=TokenBudget(limit=100, used=20, tokenizer="est"),
    )
    blob = pack.model_dump_json()
    restored = ContextPack.model_validate_json(blob)
    assert restored == pack
    assert restored.render() == pack.render()


def test_unknown_schema_version_rejected() -> None:
    items = [_item("a", "kb_hit", "alpha")]
    good = ContextPack(
        pack_id="v",
        items=items,
        budget=TokenBudget(limit=100, used=10, tokenizer="est"),
    )
    payload = json.loads(good.model_dump_json())
    payload["schema_version"] = "context-pack/v999"
    with pytest.raises(ValidationError, match="unknown ContextPack schema_version"):
        ContextPack.model_validate(payload)
    # sanity: the real version still loads
    assert ContextPack.model_validate(json.loads(good.model_dump_json())).schema_version == (
        SCHEMA_VERSION
    )


# --------------------------------------------------------------------------- #
# Integrity digest + provenance
# --------------------------------------------------------------------------- #


def test_digest_tamper_rejected_on_load() -> None:
    item = _item("a", "kb_hit", "the original content")
    payload = json.loads(item.model_dump_json())
    payload["content"] = "SECRETLY ALTERED content"  # digest not updated
    with pytest.raises(ValidationError, match="digest mismatch"):
        EvidenceItem.model_validate(payload)


def test_wrong_digest_rejected_on_construct() -> None:
    with pytest.raises(ValidationError, match="digest mismatch"):
        EvidenceItem(
            item_id="a",
            kind="kb_hit",
            content="hello",
            provenance=Provenance(producer="test"),
            est_tokens=1,
            digest=content_digest("goodbye"),  # digest of different content
        )


def test_missing_provenance_producer_rejected() -> None:
    with pytest.raises(ValidationError):
        Provenance()  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Provenance(producer="")  # empty producer


# --------------------------------------------------------------------------- #
# Deterministic ordering / rendering
# --------------------------------------------------------------------------- #


def test_ordering_is_deterministic_and_order_independent() -> None:
    a = _item("a", "kb_hit", "A", order=2)
    b = _item("b", "kb_hit", "B", order=1)
    c = _item("c", "kb_hit", "C", order=1)
    pack1 = ContextPack(
        pack_id="p", items=[a, b, c], budget=TokenBudget(limit=100, used=30, tokenizer="est")
    )
    pack2 = ContextPack(
        pack_id="p", items=[c, a, b], budget=TokenBudget(limit=100, used=30, tokenizer="est")
    )
    # (order, item_id): b(1,"b"), c(1,"c"), a(2,"a")
    assert [i.item_id for i in pack1.ordered_items()] == ["b", "c", "a"]
    assert pack1.render() == pack2.render()


# --------------------------------------------------------------------------- #
# Budget invariants
# --------------------------------------------------------------------------- #


def test_overdrawn_budget_rejected() -> None:
    with pytest.raises(ValidationError, match="over-drawn"):
        TokenBudget(limit=100, reserved=60, used=50, tokenizer="est")


def test_negative_budget_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        TokenBudget(limit=0, tokenizer="est")  # limit must be > 0
    with pytest.raises(ValidationError):
        TokenBudget(limit=100, used=-1, tokenizer="est")


def test_budget_remaining_computed() -> None:
    b = TokenBudget(limit=100, reserved=10, used=30, tokenizer="est")
    assert b.remaining == 60


def test_pack_used_must_match_items() -> None:
    items = [_item("a", "kb_hit", "A", tokens=10)]
    # used=50 is within the limit but does not match the kept items' 10 tokens
    with pytest.raises(ValidationError, match="accounting is inconsistent"):
        ContextPack(
            pack_id="p", items=items, budget=TokenBudget(limit=100, used=50, tokenizer="est")
        )


def test_assemble_truncates_over_budget_with_explicit_records() -> None:
    cands = [
        _item("a", "kb_hit", "A", order=0, tokens=40),
        _item("b", "kb_hit", "B", order=1, tokens=40),
        _item("c", "kb_hit", "C", order=2, tokens=40),  # would overflow 100
    ]
    pack = ContextPack.assemble(
        pack_id="asm", candidates=cands, limit=100, tokenizer="est", reserved=0
    )
    assert [i.item_id for i in pack.items] == ["a", "b"]
    assert pack.budget.used == 80
    assert pack.budget.remaining == 20
    assert [t.item_id for t in pack.truncations] == ["c"]
    assert pack.truncations[0].reason == "budget_exceeded"
    assert pack.truncations[0].dropped_tokens == 40


def test_assemble_respects_reservation() -> None:
    cands = [_item("a", "kb_hit", "A", tokens=40), _item("b", "kb_hit", "B", tokens=40)]
    # reserve 70 of 100 -> only 30 usable -> nothing fits
    pack = ContextPack.assemble(
        pack_id="r", candidates=cands, limit=100, tokenizer="est", reserved=70
    )
    assert pack.items == []
    assert pack.budget.used == 0
    assert len(pack.truncations) == 2


def test_assemble_reservation_over_limit_rejected() -> None:
    with pytest.raises(ValueError, match=r"reserved .* exceeds limit"):
        ContextPack.assemble(pack_id="x", candidates=[], limit=100, tokenizer="est", reserved=101)


# --------------------------------------------------------------------------- #
# Span
# --------------------------------------------------------------------------- #


def test_span_rejects_reversed() -> None:
    Span(start=5, end=10)  # ok
    with pytest.raises(ValidationError, match=r"end .* < start"):
        Span(start=10, end=5)


# --------------------------------------------------------------------------- #
# Real-path adapter: a genuine lab.rag.index.Hit -> kb_hit item
# --------------------------------------------------------------------------- #


def test_from_kb_hit_real_hit_object() -> None:
    from lab.rag.index import Hit

    hit = Hit(
        chunk_id="chunk-42",
        text="Hybrid retrieval fuses dense and BM25.",
        title="RAG stack",
        summary="",
        source_url="https://kb/lab-self/doc1",
        retrieved_at="2026-07-16T00:00:00+00:00",
        section_path=["Retrieval", "Fusion"],
        score=0.87,
        dense_score=0.9,
        sparse_score=0.6,
        authority="primary",
    )
    item = EvidenceItem.from_kb_hit(hit, order=3, run_id="run-1")
    assert item.kind == "kb_hit"
    assert item.item_id == "kb:chunk-42"
    assert item.content == hit.text
    assert item.source_uri == "https://kb/lab-self/doc1#Retrieval / Fusion"
    assert item.authority == "primary"
    assert item.score == pytest.approx(0.87)
    assert item.provenance.producer == "kb_query"
    assert item.provenance.tool == "kb_query"
    assert item.provenance.run_id == "run-1"
    assert item.provenance.retrieved_at == "2026-07-16T00:00:00+00:00"
    # digest is self-consistent (round-trips through validation)
    assert item.digest == content_digest(hit.text)
    EvidenceItem.model_validate_json(item.model_dump_json())


def test_estimate_tokens_helper() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("a" * 40) == 10
