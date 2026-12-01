"""Tokenizer pattern layer: entity detection, vault-backed redaction, determinism.

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §5.2 (WS1-M2
pattern layer). The NER + domain layers are WS1-M3 (seam tested via a stub
detector here).
"""

from __future__ import annotations

from lab.platform.result_boundary.tokenizer import (
    CompositeEntityDetector,
    EntityDetector,
    EntitySpan,
    PatternEntityDetector,
    Tokenizer,
)
from lab.platform.result_boundary.vault import Vault


def _tok() -> Tokenizer:
    return Tokenizer(Vault("run-1"))


def test_detects_and_redacts_common_patterns() -> None:
    tk = _tok()
    r = tk.tokenize("SSN 123-45-6789, email jane@acme.com, call 415-555-0132")
    assert "123-45-6789" not in r.redacted
    assert "jane@acme.com" not in r.redacted
    assert "415-555-0132" not in r.redacted
    # The token ids are present in the redacted text (structure preserved).
    assert any(t.id in r.redacted for t in r.tokens)
    assert r.summary.get("SSN") == 1
    assert r.summary.get("EMAIL") == 1
    assert r.summary.get("PHONE") == 1


def test_ein_and_card_and_account() -> None:
    tk = _tok()
    r = tk.tokenize("EIN 12-3456789 card 4111 1111 1111 1111 acct 900112233")
    assert "12-3456789" not in r.redacted
    assert "4111 1111 1111 1111" not in r.redacted
    assert "900112233" not in r.redacted
    assert r.summary.get("EIN") == 1
    assert r.summary.get("CARD") == 1


def test_no_entities_returns_text_unchanged() -> None:
    tk = _tok()
    r = tk.tokenize("the aggregate limit is not satisfied")
    assert r.redacted == "the aggregate limit is not satisfied"
    assert r.tokens == []
    assert r.summary == {}


def test_determinism_repeated_value_same_token() -> None:
    """N3: the same entity value redacts to the same token id."""
    tk = _tok()
    r1 = tk.tokenize("contact a@b.com now")
    r2 = tk.tokenize("again a@b.com please")
    assert r1.tokens[0].id == r2.tokens[0].id
    # Both redactions carry the identical token.
    assert r1.tokens[0].id in r1.redacted
    assert r1.tokens[0].id in r2.redacted


def test_two_occurrences_one_value_collapse_to_one_token() -> None:
    tk = _tok()
    r = tk.tokenize("x@y.com and x@y.com")
    ids = {t.id for t in r.tokens}
    assert len(ids) == 1  # same value → single token id
    assert r.redacted.count(next(iter(ids))) == 2


def test_overlap_resolution_no_offset_corruption() -> None:
    """A 16-digit card and its digit-run must not double-substitute / corrupt."""
    tk = _tok()
    r = tk.tokenize("card 4111111111111111 end")
    assert "4111111111111111" not in r.redacted
    assert r.redacted.startswith("card ")
    assert r.redacted.endswith(" end")


def test_detector_protocol_extension_seam() -> None:
    """WS1-M3 seam: a custom EntityDetector plugs in without touching Tokenizer."""

    class DomainDetector:
        def detect(self, text: str) -> list[EntitySpan]:
            spans = []
            idx = text.find("Acme Corp")
            if idx >= 0:
                spans.append(EntitySpan(idx, idx + len("Acme Corp"), "ORG", "Acme Corp"))
            return spans

    assert isinstance(DomainDetector(), EntityDetector)
    tk = Tokenizer(Vault("run-1"), detector=DomainDetector())
    r = tk.tokenize("the counterparty is Acme Corp today")
    assert "Acme Corp" not in r.redacted
    assert r.summary.get("ORG") == 1


def test_composite_detector_layers() -> None:
    """CompositeEntityDetector composes layers (patterns + a domain stub)."""

    class DomainDetector:
        def detect(self, text: str) -> list[EntitySpan]:
            i = text.find("MRN")
            return [EntitySpan(i, i + 6, "MRN", text[i : i + 6])] if i >= 0 else []

    composite = CompositeEntityDetector([PatternEntityDetector(), DomainDetector()])
    tk = Tokenizer(Vault("run-1"), detector=composite)
    r = tk.tokenize("MRN123 for patient with email p@q.com")
    assert "p@q.com" not in r.redacted
    assert "MRN123" not in r.redacted
    assert r.summary.get("EMAIL") == 1
    assert r.summary.get("MRN") == 1


def test_unavailable_ner_falls_back_to_patterns() -> None:
    """§8: detector/NER unavailable → fall back to the pattern layer (no crash)."""

    class NullNer:
        def detect(self, text: str) -> list[EntitySpan]:
            return []  # simulate an unavailable model returning nothing

    composite = CompositeEntityDetector([PatternEntityDetector(), NullNer()])
    tk = Tokenizer(Vault("run-1"), detector=composite)
    r = tk.tokenize("ssn 078-05-1120 remains covered")
    assert "078-05-1120" not in r.redacted  # pattern layer still fires
