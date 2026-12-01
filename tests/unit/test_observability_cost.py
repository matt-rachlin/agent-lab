"""Unit tests for ``lab.observability.cost``.

Synthetic prices keep the tests deterministic against price-table
churn. We monkeypatch :data:`lab.observability.cost.MODEL_PRICES`
inside each test rather than asserting on the real catalogue.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from lab.observability import cost as cost_module
from lab.observability.cost import ModelPrice, compute_cost_usd, resolve_price


@pytest.fixture
def synthetic_prices(monkeypatch: pytest.MonkeyPatch) -> dict[str, ModelPrice]:
    """Replace MODEL_PRICES with a small synthetic table for the test."""
    table = {
        "synthetic-paid": ModelPrice(
            input_per_1m=Decimal("3.00"),
            output_per_1m=Decimal("15.00"),
            note="test",
        ),
        "synthetic-free": ModelPrice(
            input_per_1m=Decimal("0"),
            output_per_1m=Decimal("0"),
            note="local",
        ),
    }
    monkeypatch.setattr(cost_module, "MODEL_PRICES", table)
    return table


def test_compute_cost_paid_model(synthetic_prices: object) -> None:
    cost = compute_cost_usd("synthetic-paid", 1_000_000, 500_000)
    # 1M input @ 3.00 + 500k output @ 15.00 = 3.00 + 7.50
    assert cost == Decimal("10.500000")


def test_compute_cost_free_model_returns_zero(synthetic_prices: object) -> None:
    cost = compute_cost_usd("synthetic-free", 100, 200)
    assert cost == Decimal("0.000000")


def test_compute_cost_unknown_model_returns_none(synthetic_prices: object) -> None:
    assert compute_cost_usd("does-not-exist", 100, 200) is None


def test_compute_cost_none_tokens_treated_as_zero(synthetic_prices: object) -> None:
    cost = compute_cost_usd("synthetic-paid", None, None)
    assert cost == Decimal("0.000000")


def test_compute_cost_quantizes_to_six_decimals(synthetic_prices: object) -> None:
    cost = compute_cost_usd("synthetic-paid", 1, 1)
    # (1 * 3 + 1 * 15) / 1_000_000 = 0.000018
    assert cost == Decimal("0.000018")


def test_resolve_price_case_insensitive(synthetic_prices: object) -> None:
    assert resolve_price("SYNTHETIC-PAID") is not None
    assert resolve_price("Synthetic-Free") is not None


def test_resolve_price_empty_returns_none() -> None:
    assert resolve_price("") is None


def test_module_table_covers_required_identifiers() -> None:
    """Smoke: the live table must cover the identifiers F-030 backfills."""
    required = {
        "kimi-k2.6-cloud",
        "gpt-4o-mini",
        "qwen3-4b",
        "qwen3-4b-ft-toolcall-q4-latest",
        "qwen3-14b-q4",
        "llama3.1-8b-q4",
        "claude-sonnet-4-5",
    }
    missing = required - set(cost_module.MODEL_PRICES)
    assert missing == set(), f"price table missing identifiers: {missing}"
