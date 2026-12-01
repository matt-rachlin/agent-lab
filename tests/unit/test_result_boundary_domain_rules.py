"""Domain-rule entity layer (WS1-M3): detection, composition ordering, registry.

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §5.2. Example
rule sets (a healthcare MRN, an account/matter id, a callable named-insured
matcher) live here as fixtures — deliberately not shipped as production verticals.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

import pytest

from lab.platform.result_boundary.domain_rules import (
    DomainRule,
    DomainRuleDetector,
    clear_domain_rules,
    get_domain_rules,
    register_domain_rules,
)
from lab.platform.result_boundary.tokenizer import (
    CompositeEntityDetector,
    EntityDetector,
    PatternEntityDetector,
    Tokenizer,
)
from lab.platform.result_boundary.vault import Vault

# --- example rule sets (fixtures, NOT production verticals) --------------- #

_MRN_RE = re.compile(r"\bMRN[- ]?\d{6,}\b")
_MATTER_RE = re.compile(r"\bMAT-\d{4,}\b")


def _named_insured(text: str) -> Iterator[tuple[int, int]]:
    """A callable matcher: the token after 'Insured:' is the named insured."""
    for mo in re.finditer(r"Insured:\s*(\S+)", text):
        yield mo.start(1), mo.end(1)


HEALTHCARE_RULES = {"MRN": _MRN_RE, "matter_id": _MATTER_RE}
INSURANCE_RULES = {"named_insured": _named_insured}


@pytest.fixture(autouse=True)
def _clean_registry() -> Iterable[None]:
    clear_domain_rules()
    yield
    clear_domain_rules()


# --- detection ------------------------------------------------------------ #


def test_domain_rule_detector_is_entity_detector() -> None:
    det = DomainRuleDetector(HEALTHCARE_RULES)
    assert isinstance(det, EntityDetector)


def test_detects_regex_rules() -> None:
    det = DomainRuleDetector(HEALTHCARE_RULES)
    spans = det.detect("patient MRN 123456 on matter MAT-7788 today")
    kinds = {s.entity_type for s in spans}
    assert kinds == {"MRN", "matter_id"}
    mrn = next(s for s in spans if s.entity_type == "MRN")
    assert mrn.text == "MRN 123456"


def test_detects_callable_rule() -> None:
    det = DomainRuleDetector(INSURANCE_RULES)
    spans = det.detect("The Insured: Acme-Corp is covered")
    assert len(spans) == 1
    assert spans[0].entity_type == "named_insured"
    assert spans[0].text == "Acme-Corp"


def test_callable_out_of_range_spans_are_dropped() -> None:
    def bad(_text: str) -> list[tuple[int, int]]:
        return [(5, 3), (-1, 2), (0, 999)]  # inverted, negative, out-of-bounds

    det = DomainRuleDetector({"BAD": bad})
    assert det.detect("short text") == []


def test_domain_rule_iter_spans_regex_and_callable() -> None:
    rule = DomainRule(label="MRN", matcher=_MRN_RE)
    assert list(rule.iter_spans("MRN 123456")) == [(0, 10)]
    crule = DomainRule(label="named_insured", matcher=_named_insured)
    assert list(crule.iter_spans("Insured: Bob")) == [(9, 12)]


# --- composition (pattern + domain via CompositeEntityDetector) ----------- #


def test_pattern_plus_domain_composition_redacts_both() -> None:
    composite = CompositeEntityDetector(
        [PatternEntityDetector(), DomainRuleDetector(HEALTHCARE_RULES)]
    )
    tk = Tokenizer(Vault("run-1"), detector=composite)
    r = tk.tokenize("email p@q.com for MRN 654321")
    assert "p@q.com" not in r.redacted
    assert "MRN 654321" not in r.redacted
    assert r.summary.get("EMAIL") == 1
    assert r.summary.get("MRN") == 1


def test_longer_domain_span_wins_over_shorter_pattern() -> None:
    """Overlap resolution keeps the longest span regardless of layer order."""
    composite = CompositeEntityDetector(
        [PatternEntityDetector(), DomainRuleDetector(HEALTHCARE_RULES)]
    )
    tk = Tokenizer(Vault("run-1"), detector=composite)
    # Pattern ACCOUNT matches "123456"; the MRN rule matches the longer "MRN 123456".
    r = tk.tokenize("MRN 123456")
    assert r.summary.get("MRN") == 1
    assert "ACCOUNT" not in r.summary


def test_equal_length_overlap_earlier_layer_wins() -> None:
    """On an exact-span tie, the earlier composite layer takes precedence."""
    same_span = {"acct6": re.compile(r"\b\d{6}\b")}  # same span as pattern ACCOUNT

    pattern_first = CompositeEntityDetector(
        [PatternEntityDetector(), DomainRuleDetector(same_span)]
    )
    r1 = Tokenizer(Vault("run-a"), detector=pattern_first).tokenize("id 123456")
    assert r1.summary.get("ACCOUNT") == 1
    assert "acct6" not in r1.summary

    domain_first = CompositeEntityDetector([DomainRuleDetector(same_span), PatternEntityDetector()])
    r2 = Tokenizer(Vault("run-b"), detector=domain_first).tokenize("id 123456")
    assert r2.summary.get("acct6") == 1
    assert "ACCOUNT" not in r2.summary


# --- registry ------------------------------------------------------------- #


def test_register_and_resolve_by_vertical() -> None:
    register_domain_rules("healthcare", HEALTHCARE_RULES)
    det = DomainRuleDetector(vertical="healthcare")
    assert len(det.rules) == 2
    spans = det.detect("MRN 998877")
    assert spans
    assert spans[0].entity_type == "MRN"


def test_register_replaces_and_clear_removes() -> None:
    register_domain_rules("v", HEALTHCARE_RULES)
    assert len(get_domain_rules("v")) == 2
    register_domain_rules("v", INSURANCE_RULES)  # replaces
    assert [r.label for r in get_domain_rules("v")] == ["named_insured"]
    clear_domain_rules("v")
    assert get_domain_rules("v") == ()


def test_unknown_vertical_is_empty() -> None:
    det = DomainRuleDetector(vertical="does-not-exist")
    assert det.rules == ()
    assert det.detect("MRN 123456") == []


def test_rules_and_vertical_are_mutually_exclusive() -> None:
    with pytest.raises(ValueError, match="either rules or vertical"):
        DomainRuleDetector(HEALTHCARE_RULES, vertical="healthcare")


def test_register_rejects_empty_vertical() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        register_domain_rules("", HEALTHCARE_RULES)


def test_rule_order_preserved_from_mapping() -> None:
    det = DomainRuleDetector({"A": re.compile("a"), "B": re.compile("b")})
    assert [r.label for r in det.rules] == ["A", "B"]
