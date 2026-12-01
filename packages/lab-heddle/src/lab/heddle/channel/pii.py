"""PII detection + redaction as Channel-SDK ingress/egress filters (Wave-4 §56).

The Channel SDK (:mod:`lab.heddle.channel.sdk`) advertises PII-redaction as one of
its two security-filter insertion points: an ingress filter that **transforms**
(redacts) the inbound text before the agent sees it, and/or an egress filter that
redacts the agent's reply before it leaves the box. Both TRANSFORM rather than
BLOCK — a redacted message still reaches the agent / the wire, just with the
sensitive spans masked or dropped. This module supplies both filters plus the
redactor they share.

Reuse over reinvention:

* **Detection reuses the boundary's pattern layer.** The lab already ships a
  high-precision regex detector for the common PII shapes — EMAIL / SSN / EIN /
  CARD / PHONE / ACCOUNT — as
  :class:`lab.platform.result_boundary.tokenizer.PatternEntityDetector` (WS1-M2 of
  the result-minimization boundary). We reuse it verbatim as the detection layer,
  and add ONE new layer for API-keys / secrets (which the pattern layer does not
  cover) by feeding secret regexes to a second ``PatternEntityDetector`` and
  composing the two through the existing
  :class:`~lab.platform.result_boundary.tokenizer.CompositeEntityDetector`. The
  detector, span, and composite types are all reused; only the secret *patterns*
  are new here.
* **Redaction is mask/drop, not vault-tokenize.** The boundary's
  :class:`~lab.platform.result_boundary.tokenizer.Tokenizer` substitutes each span
  with a *reversible vault token id* (a different redaction style, tied to a
  :class:`~lab.platform.result_boundary.vault.Vault`). A channel filter wants a
  simple, irreversible mask (``[EMAIL]``) or a drop (removal), configurable per
  deployment — so the substitution is implemented here over the reused detection,
  rather than pulling in the vault. :func:`redaction_recall` /
  :class:`~lab.platform.result_boundary.leakage_probe.LabelledSpan` from the
  boundary's leakage-probe harness measure this detector's coverage in the tests.

DAG: ``lab.heddle`` is the top of the ADR-017 package DAG, so importing
``lab.platform.result_boundary`` is a downward import (allowed). No new external
dependency is added.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from lab.heddle.channel.sdk import (
    AgentResponse,
    EgressResult,
    FilterOutcome,
    IngressResult,
    NormalizedMessage,
)

from lab.platform.result_boundary.tokenizer import (
    CompositeEntityDetector,
    EntityDetector,
    EntitySpan,
    PatternEntityDetector,
)

# --------------------------------------------------------------------------- #
# The secret / API-key layer — the ONE detection gap the boundary's pattern
# layer leaves. High-precision, prefix-anchored regexes only (no generic
# "looks like base64" heuristic) so the false-positive rate on ordinary prose
# stays near zero. Fed to a second PatternEntityDetector (reuse) and composed
# after the boundary's own pattern layer.
# --------------------------------------------------------------------------- #

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # OpenAI / Anthropic-style keys: sk-… and sk-ant-… (the latter is covered by
    # the same prefix + body class).
    ("API_KEY", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}\b")),
    # AWS access key id.
    ("API_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    # GitHub personal-access tokens (classic + fine-grained).
    ("API_KEY", re.compile(r"\bghp_[A-Za-z0-9]{36}\b")),
    ("API_KEY", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    # Slack tokens.
    ("API_KEY", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    # Google API key.
    ("API_KEY", re.compile(r"\bAIza[A-Za-z0-9_-]{35}\b")),
)

#: Every PII kind this module can redact — the boundary pattern layer's kinds
#: plus the secret layer added here. A :class:`PiiPolicy` restricting ``kinds``
#: draws from this set.
PII_KINDS: frozenset[str] = frozenset(
    {"EMAIL", "SSN", "EIN", "CARD", "PHONE", "ACCOUNT", "API_KEY"}
)


def secret_pattern_detector() -> PatternEntityDetector:
    """The API-key / secret detection layer (reuses ``PatternEntityDetector``)."""
    return PatternEntityDetector(_SECRET_PATTERNS)


def default_pii_detector() -> EntityDetector:
    """The default composed detector: boundary pattern layer + secret layer.

    Reuses :class:`~lab.platform.result_boundary.tokenizer.PatternEntityDetector`
    (the boundary's EMAIL/SSN/EIN/CARD/PHONE/ACCOUNT layer) and stacks the
    :func:`secret_pattern_detector` layer after it via the existing
    :class:`~lab.platform.result_boundary.tokenizer.CompositeEntityDetector`.
    """
    return CompositeEntityDetector([PatternEntityDetector(), secret_pattern_detector()])


# --------------------------------------------------------------------------- #
# Policy — which kinds, and how to redact them
# --------------------------------------------------------------------------- #


class RedactionStyle(StrEnum):
    """How a detected span is redacted.

    ``MASK`` substitutes a typed placeholder that keeps the *shape* legible
    (``my ssn is [SSN]``); ``DROP`` removes the span entirely
    (``my ssn is ``). ``MASK`` is the default — a masked reply still reads as a
    coherent sentence, which is what a chat surface wants.
    """

    MASK = "mask"
    DROP = "drop"


@dataclass(frozen=True, slots=True)
class PiiPolicy:
    """What to redact and how.

    ``kinds`` selects which detected PII kinds to redact; ``None`` (the default)
    redacts every kind in :data:`PII_KINDS`. ``style`` picks mask vs drop.
    ``mask_template`` formats the ``MASK`` placeholder from the span's entity type
    (``"[{kind}]"`` → ``[EMAIL]``); it is ignored for ``DROP``.
    """

    kinds: frozenset[str] | None = None
    style: RedactionStyle = RedactionStyle.MASK
    mask_template: str = "[{kind}]"

    def selects(self, entity_type: str) -> bool:
        """Whether this policy redacts spans of ``entity_type``."""
        return self.kinds is None or entity_type in self.kinds

    def replacement(self, entity_type: str) -> str:
        """The text a span of ``entity_type`` is replaced with under this policy."""
        if self.style is RedactionStyle.DROP:
            return ""
        return self.mask_template.format(kind=entity_type)


# --------------------------------------------------------------------------- #
# The redactor — detect, resolve overlaps, substitute
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class RedactionResult:
    """The outcome of redacting one string.

    ``redacted`` is the transformed text; ``spans`` are the redacted spans
    (left-to-right, over the ORIGINAL text); ``summary`` maps each kind to how
    many spans of it were redacted. ``spans`` empty ⇒ nothing matched and
    ``redacted is text`` unchanged.
    """

    redacted: str
    spans: tuple[EntitySpan, ...] = ()
    summary: Mapping[str, int] = field(default_factory=dict)

    @property
    def any_pii(self) -> bool:
        """Whether any PII was detected + redacted."""
        return bool(self.spans)


def _resolve_overlaps(spans: list[EntitySpan]) -> list[EntitySpan]:
    """Drop overlapping spans deterministically: keep the widest at each position.

    Mirrors the boundary tokenizer's own overlap resolution so a phone number
    that also matches the generic ACCOUNT rule is redacted once, as a PHONE, and
    the substitution offsets can never corrupt each other.
    """
    ordered = sorted(spans, key=lambda s: (s.start, -(s.end - s.start)))
    kept: list[EntitySpan] = []
    last_end = -1
    for span in ordered:
        if span.start >= last_end:
            kept.append(span)
            last_end = span.end
    return kept


@dataclass
class PiiRedactor:
    """Detect PII and produce a redacted copy of a string.

    Composes a reused detection layer (:func:`default_pii_detector`) with a
    :class:`PiiPolicy`. :meth:`redact` returns the transformed text plus what it
    touched — the filters below feed that back onto the SDK's ``with_text``
    redaction primitive. Stateless per call and deterministic.
    """

    policy: PiiPolicy = field(default_factory=PiiPolicy)
    detector: EntityDetector = field(default_factory=default_pii_detector)

    def redact(self, text: str) -> RedactionResult:
        """Return a :class:`RedactionResult` for ``text`` under this redactor."""
        selected = [s for s in self.detector.detect(text) if self.policy.selects(s.entity_type)]
        spans = _resolve_overlaps(selected)
        if not spans:
            return RedactionResult(redacted=text)

        counts: Counter[str] = Counter()
        out = text
        # Substitute right-to-left so earlier offsets stay valid.
        for span in sorted(spans, key=lambda s: s.start, reverse=True):
            out = out[: span.start] + self.policy.replacement(span.entity_type) + out[span.end :]
            counts[span.entity_type] += 1

        ordered = tuple(sorted(spans, key=lambda s: s.start))
        return RedactionResult(redacted=out, spans=ordered, summary=dict(counts))


# --------------------------------------------------------------------------- #
# The filters — the SDK ingress/egress insertion points
# --------------------------------------------------------------------------- #


@dataclass
class PiiIngressFilter:
    """An ingress filter that redacts PII BEFORE the agent sees the message.

    Runs on the normalized inbound message; on a hit it returns a copy whose text
    is the redacted form (via :meth:`NormalizedMessage.with_text`, the SDK's
    inbound redaction primitive) so the agent run receives masked text. A clean
    message is returned unchanged (the bare-value allow shorthand). This
    TRANSFORMS — it never blocks; the agent still runs.
    """

    redactor: PiiRedactor = field(default_factory=PiiRedactor)
    name: str = "pii-redact-ingress"

    def __call__(self, message: NormalizedMessage) -> IngressResult:
        result = self.redactor.redact(message.text)
        if not result.any_pii:
            return message
        return FilterOutcome.allow(message.with_text(result.redacted), filter_name=self.name)


@dataclass
class PiiEgressFilter:
    """An egress filter that redacts PII BEFORE the reply leaves the box.

    Runs on the agent's response; on a hit it returns a copy whose text is the
    redacted form (via :meth:`AgentResponse.with_text`, the SDK's outbound
    redaction primitive) so no PII the agent emitted reaches the wire. A clean
    reply is returned unchanged. TRANSFORMS — it never blocks the reply.
    """

    redactor: PiiRedactor = field(default_factory=PiiRedactor)
    name: str = "pii-redact-egress"

    def __call__(self, response: AgentResponse) -> EgressResult:
        result = self.redactor.redact(response.text)
        if not result.any_pii:
            return response
        return FilterOutcome.allow(response.with_text(result.redacted), filter_name=self.name)


__all__ = [
    "PII_KINDS",
    "PiiEgressFilter",
    "PiiIngressFilter",
    "PiiPolicy",
    "PiiRedactor",
    "RedactionResult",
    "RedactionStyle",
    "default_pii_detector",
    "secret_pattern_detector",
]
