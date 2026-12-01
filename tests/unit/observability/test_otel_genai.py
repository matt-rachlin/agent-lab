"""Unit tests for OTel GenAI attribute builder (otel_genai.py).

Pins: None-value dropping, total_tokens auto-derivation, cost_total
auto-derivation, and Decimal->float coercion for SDK/Redis compatibility.
"""

from __future__ import annotations

from decimal import Decimal

from lab.observability import otel_genai as og


def test_none_values_are_dropped() -> None:
    attrs = og.genai_attrs(request_model="gpt-4o-mini")
    assert attrs == {og.ATTR_REQUEST_MODEL: "gpt-4o-mini"}
    # No sentinel keys for the omitted fields.
    assert og.ATTR_USAGE_INPUT_TOKENS not in attrs


def test_total_tokens_auto_derived_from_in_plus_out() -> None:
    attrs = og.genai_attrs(input_tokens=100, output_tokens=250)
    assert attrs[og.ATTR_USAGE_TOTAL_TOKENS] == 350


def test_explicit_total_tokens_not_overwritten() -> None:
    attrs = og.genai_attrs(input_tokens=100, output_tokens=250, total_tokens=999)
    assert attrs[og.ATTR_USAGE_TOTAL_TOKENS] == 999


def test_total_not_derived_when_one_operand_missing() -> None:
    attrs = og.genai_attrs(input_tokens=100)
    assert og.ATTR_USAGE_TOTAL_TOKENS not in attrs


def test_cost_total_auto_derived() -> None:
    attrs = og.genai_attrs(cost_input=0.001, cost_output=0.002)
    # Derived as Decimal(0.001)+Decimal(0.002) then coerced to float.
    assert attrs[og.ATTR_COST_TOTAL] == 0.003


def test_decimal_costs_coerced_to_float() -> None:
    attrs = og.genai_attrs(cost_input=Decimal("0.5"), cost_output=Decimal("0.25"))
    assert isinstance(attrs[og.ATTR_COST_INPUT], float)
    assert attrs[og.ATTR_COST_INPUT] == 0.5
    assert attrs[og.ATTR_COST_TOTAL] == 0.75


def test_all_populated_keys_are_semconv_names() -> None:
    attrs = og.genai_attrs(
        system="ollama",
        request_model="qwen3-14b-q4",
        response_id="resp-1",
        input_tokens=10,
        output_tokens=20,
    )
    assert set(attrs).issubset(og.GENAI_ATTR_KEYS)
    assert attrs[og.ATTR_SYSTEM] == "ollama"
    assert attrs[og.ATTR_REQUEST_MODEL] == "qwen3-14b-q4"


def test_empty_call_returns_empty_dict() -> None:
    assert og.genai_attrs() == {}
