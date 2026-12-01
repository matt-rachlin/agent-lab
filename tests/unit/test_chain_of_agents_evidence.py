"""C4-C / COMP-08 — exact source-span provenance + grounding verifier."""

from __future__ import annotations

from lab.bodies.chain_of_agents.body import (
    SOURCE_ID,
    chunk_with_offsets,
    verify_source_spans,
)
from lab.platform.composition_evidence import SourceSpan


def test_offsets_round_trip_paragraph() -> None:
    text = "para one\n\npara two\n\npara three body"
    chunks = chunk_with_offsets(text, chunk_chars=12)
    assert len(chunks) >= 2
    for c in chunks:
        assert text[c.start : c.end] == c.text
    # Contiguous coverage — nothing dropped between chunks.
    assert "".join(c.text for c in chunks) == text


def test_offsets_round_trip_hard_cut() -> None:
    text = "x" * 100  # no paragraph boundary → hard cuts
    chunks = chunk_with_offsets(text, chunk_chars=30)
    assert len(chunks) == 4
    for c in chunks:
        assert text[c.start : c.end] == c.text
    assert chunks[-1].end == 100


def test_offsets_round_trip_unicode() -> None:
    text = "héllo wörld — 日本語テキスト\n\n続きの段落 café"
    chunks = chunk_with_offsets(text, chunk_chars=10)
    for c in chunks:
        # Codepoint offsets round-trip cleanly through slicing.
        assert text[c.start : c.end] == c.text
    assert "".join(c.text for c in chunks) == text


def test_verifier_accepts_valid_spans() -> None:
    source = "the quick brown fox"
    spans = [SourceSpan(source_id=SOURCE_ID, start=4, end=9, quote="quick")]
    verdict = verify_source_spans(spans, source_text=source)
    assert verdict.valid is True
    assert verdict.verifier_actor == "chain_span_verifier"


def test_verifier_refuses_out_of_range_span() -> None:
    source = "short"
    spans = [SourceSpan(source_id=SOURCE_ID, start=100, end=200, quote="")]
    verdict = verify_source_spans(spans, source_text=source)
    assert verdict.valid is False
    assert "out of source bounds" in verdict.reason


def test_verifier_refuses_fabricated_quote() -> None:
    source = "the quick brown fox"
    # In-bounds offsets but the recorded quote does not match the source slice.
    spans = [SourceSpan(source_id=SOURCE_ID, start=0, end=3, quote="cat")]
    verdict = verify_source_spans(spans, source_text=source)
    assert verdict.valid is False
    assert "does not match source" in verdict.reason
