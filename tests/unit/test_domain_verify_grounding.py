"""Tests for V1 Document-grounding (WS2-M2): the pluggable-backend component.

Covers the tri-state contract — a claim clearly present in a span → supported
(with that span cited as evidence); an absent claim → ABSTAIN; a contradicted
claim → refuted (the default backend detects negation-polarity flips); the two
accepted source shapes ((source_id, location, exact_text) triples and a plain
list of strings, incl. the real ``resolve_span`` output); max-over-spans
aggregation and threshold behaviour; and an injected mock ``GroundingBackend`` /
``ContradictionBackend`` to prove the backend seam.

No accuracy number is asserted here — that is WS2-M3 (a pre-registered EXP with
labelled claim↔span data). These tests pin *behaviour*, not reliability.
"""

from __future__ import annotations

from dataclasses import dataclass

from lab.platform.domain_verify import get
from lab.platform.domain_verify.document_grounding import (
    ContradictionBackend,
    DocumentGroundingVerifier,
    GroundingBackend,
    LexicalOverlapBackend,
)
from lab.rag.ingest import ingest
from lab.rag.provenance_chunk import provenance_chunks, resolve_span

# --- registration -------------------------------------------------------------


def test_registered_under_canonical_name() -> None:
    v = get("document_grounding")
    assert v.name == "document_grounding"


def test_default_backend_is_lexical() -> None:
    v = DocumentGroundingVerifier()
    assert isinstance(v.backend, LexicalOverlapBackend)


# --- the three states with the default backend --------------------------------


def test_claim_in_span_supported_with_evidence() -> None:
    v = DocumentGroundingVerifier()
    r = v.verify(
        "The Eiffel Tower is in Paris.",
        ["The Eiffel Tower is located in Paris, France, on the Champ de Mars."],
    )
    assert r.supported is True
    # cite-or-abstain: the grounding span is attached verbatim, never fabricated.
    assert len(r.evidence) == 1
    assert "Eiffel Tower" in (r.evidence[0].span or "")
    assert r.evidence[0].detail["grounding_score"] >= v.support_threshold
    assert r.confidence is not None
    assert r.confidence >= v.support_threshold


def test_claim_absent_abstains() -> None:
    v = DocumentGroundingVerifier()
    r = v.verify(
        "The company reported record quarterly profits.",
        ["The weather in Paris is mild and pleasant during the spring months."],
    )
    assert r.supported is None
    assert "no cited span grounds" in r.reason
    # abstain may still carry the near-miss span for the reviewer.
    assert r.evidence
    assert r.evidence[0].detail["grounding_score"] < v.support_threshold


def test_claim_contradicted_refuted() -> None:
    v = DocumentGroundingVerifier()
    r = v.verify(
        "The bridge is safe for heavy traffic.",
        ["Inspectors concluded the bridge is not safe for heavy traffic."],
    )
    assert r.supported is False
    assert r.evidence[0].detail["contradiction_score"] >= v.refute_threshold
    assert "bridge" in (r.evidence[0].span or "")


def test_no_sources_abstains() -> None:
    v = DocumentGroundingVerifier()
    assert v.verify("Anything at all.", []).supported is None
    assert v.verify("Anything at all.", None).supported is None


def test_empty_claim_abstains() -> None:
    v = DocumentGroundingVerifier()
    assert v.verify("   ", ["Some source text."]).supported is None
    assert v.verify("", ["Some source text."]).supported is None


# --- source-shape acceptance --------------------------------------------------


@dataclass(frozen=True)
class _FakeLocation:
    """Stand-in for the WS4 ``Location`` (dataclass path of ``_dump_location``)."""

    block_index: int
    char_start: int
    char_end: int


def test_resolve_span_triple_shape() -> None:
    v = DocumentGroundingVerifier()
    triple = (
        "doc-42",
        _FakeLocation(block_index=1, char_start=0, char_end=48),
        "Photosynthesis converts sunlight into chemical energy.",
    )
    r = v.verify("Photosynthesis converts sunlight into chemical energy.", triple)
    assert r.supported is True
    ev = r.evidence[0]
    assert ev.source == "doc-42"
    assert ev.span == "Photosynthesis converts sunlight into chemical energy."
    assert ev.detail["location"]["block_index"] == 1


def test_list_of_triples_shape() -> None:
    v = DocumentGroundingVerifier()
    sources = [
        ("doc-A", _FakeLocation(0, 0, 10), "Unrelated preamble about nothing much."),
        ("doc-B", _FakeLocation(2, 40, 90), "Mount Everest is the tallest mountain on Earth."),
    ]
    r = v.verify("Mount Everest is the tallest mountain on Earth.", sources)
    assert r.supported is True
    # max-over-spans picks the grounding span, not the preamble.
    assert r.evidence[0].source == "doc-B"


def test_list_of_strings_fallback_shape() -> None:
    v = DocumentGroundingVerifier()
    r = v.verify(
        "Water boils at one hundred degrees Celsius.",
        [
            "Ice melts at zero degrees Celsius under standard pressure.",
            "Water boils at one hundred degrees Celsius at sea level.",
        ],
    )
    assert r.supported is True
    assert r.evidence[0].source == "span[1]"


def test_single_string_shape() -> None:
    v = DocumentGroundingVerifier()
    r = v.verify(
        "Honey never spoils.",
        "Archaeologists found that honey never spoils, even after millennia.",
    )
    assert r.supported is True
    assert r.evidence[0].source == "span[0]"


def test_consumes_real_resolve_span_output() -> None:
    """End-to-end: feed the exact 3-tuple ``resolve_span`` produces (WS4)."""
    text = (
        "# Photosynthesis\n\n"
        "Photosynthesis is the process by which green plants convert sunlight, "
        "water, and carbon dioxide into glucose and oxygen. It is the primary "
        "source of energy for nearly all life on Earth.\n"
    )
    doc = ingest(text.encode("utf-8"), "bio-notes", format="markdown")
    pchunks = provenance_chunks(doc)
    assert pchunks
    spans = [resolve_span(pc) for pc in pchunks]
    v = DocumentGroundingVerifier()
    r = v.verify(
        "Photosynthesis converts sunlight, water, and carbon dioxide into glucose.",
        spans,
    )
    assert r.supported is True
    assert r.evidence[0].source == "bio-notes"
    # The cited span is the verbatim source slice (proves no fabrication).
    cited = r.evidence[0].span
    assert cited is not None
    assert cited in doc.text


# --- threshold / aggregation behaviour ----------------------------------------


def test_support_threshold_flips_supported_to_abstain() -> None:
    # Mid-range grounding score (~0.75: full unigram, partial bigram) so the same
    # claim/span pair flips supported↔abstain purely on the threshold.
    claim = "The Eiffel Tower is in Paris."
    span = ["The Eiffel Tower is located in Paris, France."]
    lo = DocumentGroundingVerifier(support_threshold=0.3)
    hi = DocumentGroundingVerifier(support_threshold=0.99)
    assert lo.verify(claim, span).supported is True
    assert hi.verify(claim, span).supported is None


def test_max_over_spans_selects_best() -> None:
    v = DocumentGroundingVerifier()
    r = v.verify(
        "The treaty was signed in 1815.",
        [
            "The delegates argued for weeks over minor procedural points.",
            "A banquet was held to celebrate the occasion.",
            "The treaty was signed in 1815 after long negotiations.",
        ],
    )
    assert r.supported is True
    assert r.evidence[0].source == "span[2]"


def test_refute_threshold_gate() -> None:
    # Partial overlap → contradiction signal ~0.6 (3 of 5 claim content tokens).
    claim = "The main reactor is operating normally today."
    span = ["The reactor is not operating normally."]
    lenient = DocumentGroundingVerifier(refute_threshold=0.5)
    assert lenient.verify(claim, span).supported is False
    # A refute_threshold above the contradiction signal downgrades to abstain
    # (the polarity flip still suppresses grounding, so it is not supported).
    strict = DocumentGroundingVerifier(refute_threshold=0.7)
    assert strict.verify(claim, span).supported is None


def test_invalid_thresholds_raise() -> None:
    import pytest

    with pytest.raises(ValueError, match="support_threshold"):
        DocumentGroundingVerifier(support_threshold=1.5)
    with pytest.raises(ValueError, match="refute_threshold"):
        DocumentGroundingVerifier(refute_threshold=-0.1)


# --- backend seam (injected mocks) --------------------------------------------


class _MockGroundingBackend:
    """A grounding-only backend (no contradiction): proves the seam and that a
    grounding-only backend can never refute — it abstains instead."""

    name = "mock_grounding"

    def __init__(self, table: dict[str, float]) -> None:
        self._table = table

    def score(self, claim: str, span: str) -> float:
        return self._table.get(span, 0.0)


class _MockContradictionBackend(_MockGroundingBackend):
    """Adds a contradiction channel to prove the refute seam."""

    name = "mock_contradiction"

    def __init__(self, table: dict[str, float], contra: dict[str, float]) -> None:
        super().__init__(table)
        self._contra = contra

    def contradiction(self, claim: str, span: str) -> float:
        return self._contra.get(span, 0.0)


def test_mock_backend_satisfies_protocol() -> None:
    assert isinstance(_MockGroundingBackend({}), GroundingBackend)
    assert not isinstance(_MockGroundingBackend({}), ContradictionBackend)
    assert isinstance(_MockContradictionBackend({}, {}), ContradictionBackend)


def test_injected_backend_drives_support_and_abstain() -> None:
    backend = _MockGroundingBackend({"HIT": 0.95, "MISS": 0.05})
    v = DocumentGroundingVerifier(backend=backend, support_threshold=0.6)
    assert v.verify("q", ["MISS", "HIT"]).supported is True
    # grounding-only backend + low scores everywhere → abstain (never refute).
    assert v.verify("q", ["MISS", "MISS"]).supported is None


def test_injected_contradiction_backend_drives_refute() -> None:
    backend = _MockContradictionBackend(
        table={"SPAN": 0.1},
        contra={"SPAN": 0.9},
    )
    v = DocumentGroundingVerifier(backend=backend, support_threshold=0.6, refute_threshold=0.6)
    r = v.verify("q", ["SPAN"])
    assert r.supported is False
    assert r.evidence[0].detail["contradiction_score"] == 0.9
    assert r.evidence[0].detail["backend"] == "mock_contradiction"


def test_injected_backend_max_over_spans() -> None:
    backend = _MockGroundingBackend({"low": 0.2, "mid": 0.5, "high": 0.8})
    v = DocumentGroundingVerifier(backend=backend, support_threshold=0.7)
    r = v.verify("q", ["low", "mid", "high"])
    assert r.supported is True
    assert r.confidence == 0.8
    assert r.evidence[0].span == "high"
