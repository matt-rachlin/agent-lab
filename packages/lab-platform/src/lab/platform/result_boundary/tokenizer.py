"""The tokenizer — pattern-layer entity detection + vault-backed redaction.

Spec of record §5.2. This is **WS1-M2's pattern layer only**: a high-precision,
deterministic regex detector for common sensitive patterns (SSN, EIN, email,
phone, credit card, generic account/id numbers). It replaces each detected span
with its vault token id, so the redacted text carries the *structure* of the
original without any raw value.

Extension seam for **WS1-M3** (NOT in scope here): the detector is the
:class:`EntityDetector` protocol. The layered design the spec calls for —
patterns → per-vertical domain rules → a small local NER model — plugs new
layers in by composing detectors (see :class:`CompositeEntityDetector`). Only the
pattern layer ships now; the NER + domain-rule layers are WS1-M3.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from lab.platform.result_boundary.envelope import Token
from lab.platform.result_boundary.vault import Vault


@dataclass(frozen=True)
class EntitySpan:
    """A detected sensitive span: ``text[start:end]`` is of type ``entity_type``."""

    start: int
    end: int
    entity_type: str
    text: str


@runtime_checkable
class EntityDetector(Protocol):
    """The pluggable detector interface (§5.2). WS1-M3 adds NER + domain layers."""

    def detect(self, text: str) -> list[EntitySpan]:
        """Return the sensitive spans found in ``text`` (may overlap; the
        tokenizer resolves overlaps deterministically)."""
        ...


# --------------------------------------------------------------------------- #
# Pattern layer (WS1-M2). High-precision regexes only — recall is deliberately
# incomplete here; the NER + domain layers (WS1-M3) raise it. Ordered by
# specificity so a longer/more-specific match wins overlap resolution.
# --------------------------------------------------------------------------- #

# Each entry: (entity_type, compiled regex). Order matters for overlap tie-break
# (earlier = more specific / preferred).
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # US SSN: 3-2-4 with separators (avoid matching bare 9-digit runs, which the
    # ACCOUNT rule handles). Excludes obviously invalid area 000/666/9xx.
    ("SSN", re.compile(r"\b(?!000|666|9\d{2})\d{3}[- ]\d{2}[- ]\d{4}\b")),
    # US EIN: 2-7 with a hyphen.
    ("EIN", re.compile(r"\b\d{2}-\d{7}\b")),
    # Credit card: 13-16 digits, optionally in 4-groups separated by space/hyphen.
    ("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b")),
    # Phone: US-style, permissive on separators / country code.
    (
        "PHONE",
        re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)"),
    ),
    # Generic account / id number: a run of 6+ digits not already claimed above.
    ("ACCOUNT", re.compile(r"\b\d{6,}\b")),
)


class PatternEntityDetector:
    """Deterministic regex entity detector (the WS1-M2 layer)."""

    def __init__(self, patterns: Sequence[tuple[str, re.Pattern[str]]] | None = None) -> None:
        self._patterns = tuple(patterns) if patterns is not None else _PATTERNS

    def detect(self, text: str) -> list[EntitySpan]:
        spans: list[EntitySpan] = []
        for entity_type, pat in self._patterns:
            for m in pat.finditer(text):
                spans.append(EntitySpan(m.start(), m.end(), entity_type, m.group(0)))
        return spans


class CompositeEntityDetector:
    """Compose ordered detector layers (patterns → domain → NER, WS1-M3 seam).

    Earlier layers win overlaps. Only the pattern layer is wired now; this class
    exists so WS1-M3 can add layers without changing the tokenizer or boundary.
    """

    def __init__(self, layers: Iterable[EntityDetector]) -> None:
        self._layers = tuple(layers)

    def detect(self, text: str) -> list[EntitySpan]:
        spans: list[EntitySpan] = []
        for layer in self._layers:
            spans.extend(layer.detect(text))
        return spans


@dataclass
class TokenizeResult:
    """The outcome of tokenizing one string."""

    redacted: str
    tokens: list[Token] = field(default_factory=list)
    # entity_type -> count of spans redacted (the provenance redaction summary).
    summary: dict[str, int] = field(default_factory=dict)


class Tokenizer:
    """Replace detected sensitive spans with vault tokens (§5.2)."""

    def __init__(self, vault: Vault, detector: EntityDetector | None = None) -> None:
        self._vault = vault
        self._detector: EntityDetector = (
            detector if detector is not None else PatternEntityDetector()
        )

    def tokenize(self, text: str) -> TokenizeResult:
        """Vault every detected entity and return ``text`` with tokens substituted.

        Deterministic within the run (N3): the same entity value yields the same
        token id, so a repeated value produces the same redacted text.
        """
        spans = _resolve_overlaps(self._detector.detect(text))
        if not spans:
            return TokenizeResult(redacted=text)

        tokens: list[Token] = []
        counts: Counter[str] = Counter()
        # Replace right-to-left so earlier offsets stay valid.
        out = text
        for span in sorted(spans, key=lambda s: s.start, reverse=True):
            token = self._vault.store(span.text, entity_type=span.entity_type)
            out = out[: span.start] + token.id + out[span.end :]
            tokens.append(token)
            counts[span.entity_type] += 1

        tokens.reverse()  # restore left-to-right order for readability
        return TokenizeResult(redacted=out, tokens=tokens, summary=dict(counts))


def _resolve_overlaps(spans: list[EntitySpan]) -> list[EntitySpan]:
    """Drop overlapping spans deterministically: keep the longest, then the
    earliest-detected (detector order = precedence). Guarantees a stable,
    non-overlapping cover so substitution offsets never corrupt each other."""
    # Sort by start asc, then length desc so the widest span at a position wins.
    ordered = sorted(spans, key=lambda s: (s.start, -(s.end - s.start)))
    kept: list[EntitySpan] = []
    last_end = -1
    for span in ordered:
        if span.start >= last_end:
            kept.append(span)
            last_end = span.end
    return kept


__all__ = [
    "CompositeEntityDetector",
    "EntityDetector",
    "EntitySpan",
    "PatternEntityDetector",
    "TokenizeResult",
    "Tokenizer",
]
