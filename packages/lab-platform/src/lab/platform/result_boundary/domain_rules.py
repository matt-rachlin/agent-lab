"""Per-vertical domain-rule entity layer (WS1-M3).

Spec of record: ``docs/plans/plan-result-minimization-boundary-2026-07-12.md``
§5.2 (the layered detector). This is the **domain-rule layer** that sits between
the deterministic pattern layer (:class:`~lab.platform.result_boundary.tokenizer.PatternEntityDetector`,
WS1-M2) and a future small local NER model.

The layer is a *mechanism*, not a set of production verticals: a
:class:`DomainRuleDetector` is driven by a registry of ``label -> matcher`` rules
that a vertical registers via :func:`register_domain_rules`. A matcher is either a
compiled regex or a callable returning ``(start, end)`` character spans; the
rule's label becomes the resulting :class:`~lab.platform.result_boundary.tokenizer.EntitySpan`
entity type (which is what the vault keys tokens on). Example rule sets — a
healthcare ``MRN``, an account / matter id, a ``named_insured`` — live in the
tests as fixtures, deliberately not shipped here as production verticals.

Composition is unchanged: a :class:`DomainRuleDetector` implements the existing
:class:`~lab.platform.result_boundary.tokenizer.EntityDetector` protocol, so a
pipeline stacks ``patterns -> domain -> NER`` through the existing
:class:`~lab.platform.result_boundary.tokenizer.CompositeEntityDetector` without
touching the tokenizer or the boundary.

**Seam for the NER layer (NOT in scope here):** a local NER model plugs in as a
third :class:`~lab.platform.result_boundary.tokenizer.EntityDetector` and composes
after this one. No NER model / heavy dependency ships in this module.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass

from lab.platform.result_boundary.tokenizer import EntitySpan

# A matcher returns the character spans it claims in a text. A compiled regex is
# matched via ``finditer``; a callable receives the text and yields ``(start,
# end)`` index pairs. The rule's label — not the matcher — names the entity type.
SpanMatcher = Callable[[str], Iterable[tuple[int, int]]]
Matcher = re.Pattern[str] | SpanMatcher


@dataclass(frozen=True)
class DomainRule:
    """One ``label -> matcher`` rule in a vertical's ruleset."""

    label: str
    matcher: Matcher

    def iter_spans(self, text: str) -> Iterator[tuple[int, int]]:
        """Yield the raw ``(start, end)`` spans this rule's matcher claims."""
        m = self.matcher
        if isinstance(m, re.Pattern):
            for mo in m.finditer(text):
                yield mo.start(), mo.end()
        else:
            yield from m(text)


def _normalize_rules(rules: Mapping[str, Matcher] | Sequence[DomainRule]) -> tuple[DomainRule, ...]:
    """Coerce a ``label -> matcher`` mapping or a rule sequence into rules.

    A :class:`Mapping` preserves insertion order (Python 3.7+), so the rule
    application order — which drives overlap precedence within this layer — is
    exactly the order the caller declared.
    """
    if isinstance(rules, Mapping):
        return tuple(DomainRule(label=label, matcher=matcher) for label, matcher in rules.items())
    return tuple(rules)


# --------------------------------------------------------------------------- #
# Registry — a vertical registers its ruleset once; detectors resolve by name.
# --------------------------------------------------------------------------- #

_REGISTRY: dict[str, tuple[DomainRule, ...]] = {}


def register_domain_rules(
    vertical: str, rules: Mapping[str, Matcher] | Sequence[DomainRule]
) -> tuple[DomainRule, ...]:
    """Register (replacing any prior set) the domain rules for ``vertical``.

    ``rules`` is a ``label -> matcher`` mapping (the primary form) or a sequence
    of :class:`DomainRule`. Returns the normalized ruleset.
    """
    if not vertical:
        raise ValueError("vertical must be a non-empty string")
    normalized = _normalize_rules(rules)
    _REGISTRY[vertical] = normalized
    return normalized


def get_domain_rules(vertical: str) -> tuple[DomainRule, ...]:
    """Return the registered ruleset for ``vertical`` (empty if none)."""
    return _REGISTRY.get(vertical, ())


def clear_domain_rules(vertical: str | None = None) -> None:
    """Clear one vertical's rules, or the whole registry (test hygiene)."""
    if vertical is None:
        _REGISTRY.clear()
    else:
        _REGISTRY.pop(vertical, None)


class DomainRuleDetector:
    """An :class:`EntityDetector` driven by a vertical's domain rules (WS1-M3).

    Construct either from an explicit ``rules`` mapping/sequence or from a
    registered ``vertical`` name — not both. Spans with out-of-range or
    non-increasing offsets are dropped defensively so a misbehaving callable
    matcher can never corrupt the tokenizer's substitution offsets.
    """

    def __init__(
        self,
        rules: Mapping[str, Matcher] | Sequence[DomainRule] | None = None,
        *,
        vertical: str | None = None,
    ) -> None:
        if rules is not None and vertical is not None:
            raise ValueError("pass either rules or vertical, not both")
        if vertical is not None:
            self._rules: tuple[DomainRule, ...] = get_domain_rules(vertical)
        elif rules is not None:
            self._rules = _normalize_rules(rules)
        else:
            self._rules = ()

    @property
    def rules(self) -> tuple[DomainRule, ...]:
        """The ordered rules this detector applies."""
        return self._rules

    def detect(self, text: str) -> list[EntitySpan]:
        spans: list[EntitySpan] = []
        n = len(text)
        for rule in self._rules:
            for start, end in rule.iter_spans(text):
                if 0 <= start < end <= n:
                    spans.append(EntitySpan(start, end, rule.label, text[start:end]))
        return spans


__all__ = [
    "DomainRule",
    "DomainRuleDetector",
    "Matcher",
    "SpanMatcher",
    "clear_domain_rules",
    "get_domain_rules",
    "register_domain_rules",
]
