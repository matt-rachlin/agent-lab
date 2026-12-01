"""Unit tests for per-call USD cost resolution (cost.py).

Pins: exact + case-insensitive price lookup, the "unknown -> None (don't
fabricate)" contract, None-token handling, local-model zero cost, and the
NUMERIC(10,6) quantization the DB column requires.
"""

from __future__ import annotations

from decimal import Decimal

from lab.observability import cost


def test_resolve_price_exact_match() -> None:
    p = cost.resolve_price("claude-opus-4-7")
    assert p is not None
    assert p.input_per_1m == Decimal("15.00")
    assert p.output_per_1m == Decimal("75.00")


def test_resolve_price_case_insensitive_fallback() -> None:
    assert cost.resolve_price("Claude-Opus-4-7") is cost.MODEL_PRICES["claude-opus-4-7"]


def test_resolve_price_unknown_returns_none() -> None:
    """Unknown model must return None so the caller skips rather than fabricates."""
    assert cost.resolve_price("totally-made-up-model") is None


def test_resolve_price_empty_string_returns_none() -> None:
    assert cost.resolve_price("") is None


def test_compute_cost_known_hosted_model() -> None:
    # gpt-4o-mini: 0.15 in / 0.60 out per 1M tokens.
    # 1000 in -> 0.00015 ; 2000 out -> 0.0012 ; total 0.00135
    c = cost.compute_cost_usd("gpt-4o-mini", 1000, 2000)
    assert c == Decimal("0.001350")


def test_compute_cost_local_model_is_zero_not_none() -> None:
    """A known-free local model with real tokens returns Decimal('0'), not None."""
    c = cost.compute_cost_usd("qwen3-14b-q4", 5000, 5000)
    assert c == Decimal("0.000000")


def test_compute_cost_unknown_model_returns_none() -> None:
    assert cost.compute_cost_usd("no-such-model", 100, 100) is None


def test_compute_cost_none_tokens_treated_as_zero() -> None:
    assert cost.compute_cost_usd("gpt-4o-mini", None, None) == Decimal("0.000000")
    # Only output tokens present.
    assert cost.compute_cost_usd("gpt-4o-mini", None, 1_000_000) == Decimal("0.600000")


def test_compute_cost_quantized_to_six_places() -> None:
    """The result must be quantized so psycopg never gets an over-precise value."""
    c = cost.compute_cost_usd("deepseek-v4-pro-cloud", 1, 1)
    assert c is not None
    assert c.as_tuple().exponent == -6


def test_price_table_all_local_entries_are_zero() -> None:
    """Every 'local' note entry must carry 0/0 pricing (no marginal cost invariant)."""
    for mid, price in cost.MODEL_PRICES.items():
        if price.note.startswith("local"):
            assert price.input_per_1m == 0
            assert price.output_per_1m == 0, mid
