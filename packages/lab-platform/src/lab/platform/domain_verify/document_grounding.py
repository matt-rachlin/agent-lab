"""V1 Document-grounding domain verifier (WS2-M2, pluggable-backend COMPONENT).

Given a *claim* (free text) and the *sources* it cites (retrieved spans), decide
whether the claim is **grounded in** those spans on the tri-state cite-or-abstain
contract:

* ``supported=True`` — some cited span *grounds* the claim (entailment strong
  enough); the grounding span is returned as :class:`Evidence` (cite-or-abstain:
  a span is *always* attached, never fabricated).
* ``supported=False`` — a cited span *contradicts* the claim.
* ``supported=None`` — **ABSTAIN**: the spans do not settle the question (the
  topic is absent, or the signal is between the thresholds) → route to review.

This family is *fuzzy* (unlike V2/V4, which settle arithmetic/keys deterministically),
so the grounding decision is delegated to a **pluggable backend**
(:class:`GroundingBackend`): the real deployment drops in a MiniCheck / NLI model
or an LLM judge (the EXP-053 citation-grounding path). The component ships a
**deterministic, zero-dependency default backend**
(:class:`LexicalOverlapBackend`) so it works and is testable fully offline.

**No reliability number is claimed here.** Precision / recall / abstain-rate of
this verifier (and of any real backend) are measured in **WS2-M3**, a separate
pre-registered EXP with labelled claim↔span data (ADR-004 discipline: N≥8 seeds,
paired eval). This module is the *component only*; do not cite an accuracy figure
from it until WS2-M3 grounds one.

Aggregation mirrors the EXP-053 citation aggregation: the backend scores the claim
against each span independently and the verifier takes the **max over spans** as
the grounding signal, compared against a configurable ``support_threshold``. An
optional contradiction signal (backends that implement
:class:`ContradictionBackend`) is aggregated the same way against ``refute_threshold``;
a grounding-only backend cannot refute and therefore abstains when nothing
grounds the claim.

Consumes the WS4 provenance shape directly: a source produced by
:func:`lab.rag.provenance_chunk.resolve_span` is the 3-tuple
``(source_id, location, exact_text)`` — pass one, a list of them, a plain string,
or a list of strings. The verifier does **not** import ``lab.rag`` (it duck-types
the tuple), so it stays decoupled and offline-testable.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, is_dataclass
from itertools import pairwise
from typing import Any, Protocol, runtime_checkable

from lab.platform.domain_verify.base import Ctx, Evidence, VerifierResult

# --- pluggable grounding backend ------------------------------------------


@runtime_checkable
class GroundingBackend(Protocol):
    """Scores how strongly a single ``span`` grounds (entails) a ``claim``.

    ``score`` returns a float in ``[0, 1]``: ``1.0`` the span fully supports the
    claim, ``0.0`` the span provides no support. The verifier aggregates these
    per-span scores (max over spans) and thresholds the result. The real
    deployment implements this with a MiniCheck / NLI model or an LLM judge."""

    name: str

    def score(self, claim: str, span: str) -> float: ...


@runtime_checkable
class ContradictionBackend(GroundingBackend, Protocol):
    """A :class:`GroundingBackend` that can *also* detect contradiction.

    ``contradiction`` returns a float in ``[0, 1]``: how strongly the span
    *refutes* the claim (a same-topic span asserting the opposite). Backends that
    do not implement this cannot produce a ``supported=False`` verdict — the
    verifier abstains instead (a grounding-only signal cannot distinguish
    "absent" from "contradicted")."""

    def contradiction(self, claim: str, span: str) -> float: ...


# --- default deterministic backend (lexical / entailment-lite) ------------

# Deliberately small, closed-class stopword set — enough to stop function words
# from inflating token overlap without pretending to be a real tokenizer.
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "and",
        "or",
        "as",
        "by",
        "with",
        "that",
        "this",
        "these",
        "those",
        "it",
        "its",
        "from",
        "into",
        "than",
        "then",
        "so",
        "such",
        "there",
        "here",
        "we",
        "you",
        "they",
        "he",
        "she",
    }
)

# Negation cues; the regex also catches ``n't`` contractions ("isn't", "don't").
_NEGATION_RE = re.compile(
    r"\bnot\b|\bno\b|\bnever\b|\bcannot\b|\bwithout\b|\bnone\b|\bnor\b|\bneither\b|n't"
)
_WORD_RE = re.compile(r"[a-z0-9]+")


def _content_tokens(text: str) -> list[str]:
    """Lowercased alphanumeric tokens minus stopwords. Negation cues are dropped
    here (they carry polarity, not topic) and handled separately."""
    return [t for t in _WORD_RE.findall(text.lower()) if t not in _STOPWORDS]


def _has_negation(text: str) -> bool:
    return _NEGATION_RE.search(text.lower()) is not None


def _bigrams(tokens: list[str]) -> list[tuple[str, str]]:
    return list(pairwise(tokens))


class LexicalOverlapBackend:
    """Deterministic, dependency-free grounding backend (entailment-lite).

    ``score`` blends **unigram containment** (fraction of the claim's content
    tokens present in the span) with **bigram containment** (fraction of the
    claim's content bigrams present) — the bigram term rewards contiguous-phrase
    grounding, not just a bag-of-words hit. When the claim and span are clearly
    about the same thing (high containment) but disagree on **negation polarity**,
    ``score`` collapses to ``0.0`` (the span asserts the opposite, so it does not
    *ground* the claim) and ``contradiction`` reports the overlap as a refutation
    signal.

    This is a floor, not the intended production backend: it is lexical, so it
    cannot detect paraphrase or semantic entailment. Its reliability is *not*
    asserted — see the module docstring (WS2-M3 measures it)."""

    def __init__(self, name: str = "lexical_overlap", *, contra_coverage: float = 0.6) -> None:
        if not 0.0 <= contra_coverage <= 1.0:
            raise ValueError("contra_coverage must be in [0, 1]")
        self.name = name
        self.contra_coverage = contra_coverage

    def _containment(self, claim: str, span: str) -> tuple[float, float]:
        """Return (unigram_containment, blended_raw_score) for claim⊆span."""
        c = _content_tokens(claim)
        s = _content_tokens(span)
        if not c:
            return 0.0, 0.0
        s_set = set(s)
        uni = sum(1 for t in c if t in s_set) / len(c)
        if len(c) >= 2 and len(s) >= 2:
            c_bigrams = _bigrams(c)
            s_bigrams = set(_bigrams(s))
            big = sum(1 for b in c_bigrams if b in s_bigrams) / len(c_bigrams) if c_bigrams else 0.0
            raw = 0.5 * uni + 0.5 * big
        else:
            raw = uni
        return uni, raw

    def _polarity_mismatch(self, claim: str, span: str, coverage: float) -> bool:
        """True when claim and span are about the same thing (coverage high) but
        disagree on negation polarity — the signal this backend reads as
        contradiction."""
        if coverage < self.contra_coverage:
            return False
        return _has_negation(claim) != _has_negation(span)

    def score(self, claim: str, span: str) -> float:
        uni, raw = self._containment(claim, span)
        if self._polarity_mismatch(claim, span, uni):
            return 0.0
        return raw

    def contradiction(self, claim: str, span: str) -> float:
        uni, _ = self._containment(claim, span)
        if self._polarity_mismatch(claim, span, uni):
            return uni
        return 0.0


# --- source-span normalization (consumes WS4 resolve_span output) ---------


@dataclass(frozen=True)
class _Span:
    """A citable span the verifier scores against: an identifier, the exact text,
    and optional provenance detail (e.g. the WS4 ``Location``)."""

    source_id: str
    text: str
    detail: dict[str, Any]


def _is_span_triple(x: Any) -> bool:
    """A resolve_span 3-tuple ``(source_id, location, exact_text)`` — a length-3
    tuple whose first and third elements are strings."""
    return isinstance(x, tuple) and len(x) == 3 and isinstance(x[0], str) and isinstance(x[2], str)


def _dump_location(location: Any) -> dict[str, Any] | None:
    """Best-effort structured dump of a WS4 ``Location`` (pydantic model or
    dataclass) without importing ``lab.rag``. Never raises."""
    if location is None:
        return None
    model_dump = getattr(location, "model_dump", None)
    if callable(model_dump):
        try:
            dumped: Any = model_dump()
        except Exception:
            dumped = None
        if isinstance(dumped, dict):
            return dumped
    if is_dataclass(location) and not isinstance(location, type):
        return asdict(location)
    if isinstance(location, dict):
        return location
    return {"repr": repr(location)}


def _span_from_triple(triple: tuple[Any, Any, Any], index: int) -> _Span:
    source_id, location, exact_text = triple
    detail: dict[str, Any] = {}
    loc = _dump_location(location)
    if loc is not None:
        detail["location"] = loc
    sid = source_id if isinstance(source_id, str) and source_id else f"span[{index}]"
    return _Span(source_id=sid, text=str(exact_text), detail=detail)


def _normalize_sources(sources: Any) -> list[_Span]:
    """Normalize the accepted source shapes into a flat list of :class:`_Span`.

    Accepts (see module docstring): a single ``(source_id, location, exact_text)``
    resolve_span triple; a list of such triples; a plain string; a list of plain
    strings; or a mixed list. A bare string that is empty (after strip) is dropped.
    """
    if sources is None:
        return []
    if isinstance(sources, str):
        text = sources.strip()
        return [_Span(source_id="span[0]", text=text, detail={})] if text else []
    if _is_span_triple(sources):
        return [_span_from_triple(sources, 0)]
    if isinstance(sources, list | tuple):
        spans: list[_Span] = []
        for i, item in enumerate(sources):
            if isinstance(item, str):
                text = item.strip()
                if text:
                    spans.append(_Span(source_id=f"span[{i}]", text=text, detail={}))
            elif _is_span_triple(item):
                spans.append(_span_from_triple(item, i))
            else:
                text = str(item).strip()
                if text:
                    spans.append(_Span(source_id=f"span[{i}]", text=text, detail={}))
        return spans
    # Unknown scalar — fall back to its string form.
    text = str(sources).strip()
    return [_Span(source_id="span[0]", text=text, detail={})] if text else []


def _claim_text(claim: Any) -> str:
    """Coerce the claim to trimmed text. Non-strings are stringified so a caller
    passing a rendered value still works; empty → abstain upstream."""
    if isinstance(claim, str):
        return claim.strip()
    if claim is None:
        return ""
    return str(claim).strip()


# --- the verifier ----------------------------------------------------------


class DocumentGroundingVerifier:
    """Grounds a free-text claim in its cited source spans via a pluggable
    :class:`GroundingBackend`.

    ``support_threshold`` gates the (max-over-spans) grounding score;
    ``refute_threshold`` gates the (max-over-spans) contradiction score for
    backends that implement :class:`ContradictionBackend`. A grounding score that
    clears neither threshold is an **ABSTAIN**. Cite-or-abstain is enforced: a
    ``supported=True`` verdict always carries the concrete grounding span as
    :class:`Evidence`, never a fabricated one.

    The default backend is :class:`LexicalOverlapBackend`; inject a real
    MiniCheck / NLI / LLM-judge backend for deployment (its reliability is the
    subject of WS2-M3, not asserted here)."""

    def __init__(
        self,
        name: str = "document_grounding",
        *,
        backend: GroundingBackend | None = None,
        support_threshold: float = 0.6,
        refute_threshold: float = 0.6,
    ) -> None:
        if not 0.0 <= support_threshold <= 1.0:
            raise ValueError("support_threshold must be in [0, 1]")
        if not 0.0 <= refute_threshold <= 1.0:
            raise ValueError("refute_threshold must be in [0, 1]")
        self.name = name
        self.backend: GroundingBackend = backend if backend is not None else LexicalOverlapBackend()
        self.support_threshold = support_threshold
        self.refute_threshold = refute_threshold

    def verify(self, claim: Any, sources: Any, ctx: Ctx = None) -> VerifierResult:
        """Ground ``claim`` in ``sources``. ABSTAIN when no sources are cited, the
        claim is empty, or the aggregated signal falls between the thresholds."""
        text = _claim_text(claim)
        if not text:
            return VerifierResult.abstain("claim is empty — nothing to ground (needs review)")
        spans = _normalize_sources(sources)
        if not spans:
            return VerifierResult.abstain(
                "no sources cited — cannot ground the claim (needs review)"
            )

        # Grounding: max over spans (EXP-053 citation aggregation).
        scored = [(sp, self.backend.score(text, sp.text)) for sp in spans]
        best_span, best_score = max(scored, key=lambda pair: pair[1])
        if best_score >= self.support_threshold:
            return VerifierResult.support(
                f"cited span grounds the claim (score={best_score:.3f} "
                f">= support_threshold={self.support_threshold:.3f}) via {self.backend.name!r}",
                evidence=[self._evidence(best_span, best_score, "grounding_score")],
                confidence=best_score,
            )

        # Contradiction: only when the backend can express it.
        if isinstance(self.backend, ContradictionBackend):
            contra_scored = [(sp, self.backend.contradiction(text, sp.text)) for sp in spans]
            contra_span, contra_score = max(contra_scored, key=lambda pair: pair[1])
            if contra_score >= self.refute_threshold:
                return VerifierResult.refute(
                    f"cited span contradicts the claim (contradiction={contra_score:.3f} "
                    f">= refute_threshold={self.refute_threshold:.3f}) via {self.backend.name!r}",
                    evidence=[self._evidence(contra_span, contra_score, "contradiction_score")],
                    confidence=contra_score,
                )

        # Neither threshold cleared → the spans do not settle it.
        return VerifierResult.abstain(
            f"no cited span grounds the claim (best score={best_score:.3f} "
            f"< support_threshold={self.support_threshold:.3f}) via {self.backend.name!r}",
            evidence=[self._evidence(best_span, best_score, "grounding_score")],
        )

    def _evidence(self, span: _Span, score: float, score_key: str) -> Evidence:
        """Build a cited :class:`Evidence` pointing at the concrete span — the
        span text is copied verbatim from the source, never synthesized."""
        detail: dict[str, Any] = {
            score_key: score,
            "backend": self.backend.name,
            "support_threshold": self.support_threshold,
            "refute_threshold": self.refute_threshold,
        }
        detail.update(span.detail)
        return Evidence(source=span.source_id, span=span.text, detail=detail)
