"""Unit tests for ``lab.observability.otel_genai`` + the Phoenix shim
that emits the full GenAI semconv set onto spans Phoenix consumes.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

import lab.observability.phoenix as phoenix_module
import lab.observability.tracing as tracing_module
from lab.observability.otel_genai import (
    ATTR_COST_INPUT,
    ATTR_COST_OUTPUT,
    ATTR_COST_TOTAL,
    ATTR_REQUEST_MODEL,
    ATTR_RESPONSE_ID,
    ATTR_SYSTEM,
    ATTR_USAGE_INPUT_TOKENS,
    ATTR_USAGE_OUTPUT_TOKENS,
    ATTR_USAGE_TOTAL_TOKENS,
    GENAI_ATTR_KEYS,
    genai_attrs,
)

# ---------------------------------------------------------------------------
# genai_attrs builder
# ---------------------------------------------------------------------------


def test_genai_attrs_drops_none_values() -> None:
    out = genai_attrs(system="anthropic", request_model="claude-sonnet-4-5")
    assert ATTR_SYSTEM in out
    assert ATTR_REQUEST_MODEL in out
    # untouched keys are absent, not present as None
    assert ATTR_RESPONSE_ID not in out
    assert ATTR_USAGE_INPUT_TOKENS not in out


def test_genai_attrs_derives_total_tokens() -> None:
    out = genai_attrs(input_tokens=100, output_tokens=50)
    assert out[ATTR_USAGE_INPUT_TOKENS] == 100
    assert out[ATTR_USAGE_OUTPUT_TOKENS] == 50
    assert out[ATTR_USAGE_TOTAL_TOKENS] == 150


def test_genai_attrs_derives_cost_total() -> None:
    out = genai_attrs(cost_input=0.5, cost_output=1.25)
    assert out[ATTR_COST_INPUT] == 0.5
    assert out[ATTR_COST_OUTPUT] == 1.25
    # Sum lands as a float-coerced Decimal.
    assert float(out[ATTR_COST_TOTAL]) == pytest.approx(1.75)


def test_genai_attrs_coerces_decimal_to_float() -> None:
    out = genai_attrs(cost_total=Decimal("1.5"))
    assert isinstance(out[ATTR_COST_TOTAL], float)
    assert out[ATTR_COST_TOTAL] == 1.5


def test_genai_attr_keys_set_covers_all_constants() -> None:
    expected = {
        ATTR_SYSTEM,
        ATTR_REQUEST_MODEL,
        ATTR_RESPONSE_ID,
        ATTR_USAGE_INPUT_TOKENS,
        ATTR_USAGE_OUTPUT_TOKENS,
        ATTR_USAGE_TOTAL_TOKENS,
        ATTR_COST_INPUT,
        ATTR_COST_OUTPUT,
        ATTR_COST_TOTAL,
    }
    assert expected == GENAI_ATTR_KEYS


# ---------------------------------------------------------------------------
# Phoenix exporter shim — spans emit the GenAI semconv set
# ---------------------------------------------------------------------------


@pytest.fixture
def exporter() -> object:
    """Install an in-memory exporter so we can inspect span attributes."""
    tracing_module._reset_for_tests()
    ex = tracing_module._install_test_exporter()
    yield ex
    tracing_module._reset_for_tests()


def test_phoenix_genai_span_sets_full_semconv(exporter: object) -> None:
    with phoenix_module.genai_span(
        "llm.call",
        system="anthropic",
        request_model="claude-sonnet-4-5",
        response_id="msg_abc",
        input_tokens=120,
        output_tokens=30,
        cost_input=0.36,
        cost_output=0.45,
    ):
        pass

    spans = exporter.get_finished_spans()  # type: ignore[attr-defined]
    assert len(spans) == 1
    attrs = spans[0].attributes

    assert attrs[ATTR_SYSTEM] == "anthropic"
    assert attrs[ATTR_REQUEST_MODEL] == "claude-sonnet-4-5"
    assert attrs[ATTR_RESPONSE_ID] == "msg_abc"
    assert attrs[ATTR_USAGE_INPUT_TOKENS] == 120
    assert attrs[ATTR_USAGE_OUTPUT_TOKENS] == 30
    assert attrs[ATTR_USAGE_TOTAL_TOKENS] == 150
    assert attrs[ATTR_COST_INPUT] == pytest.approx(0.36)
    assert attrs[ATTR_COST_OUTPUT] == pytest.approx(0.45)
    assert attrs[ATTR_COST_TOTAL] == pytest.approx(0.81)


def test_phoenix_genai_span_carries_extra_lab_keys(exporter: object) -> None:
    with phoenix_module.genai_span(
        "llm.call",
        system="ollama",
        request_model="qwen3-4b",
        input_tokens=10,
        output_tokens=5,
        **{"lab.run_id": "r-42", "lab.seed": 7},
    ):
        pass
    spans = exporter.get_finished_spans()  # type: ignore[attr-defined]
    attrs = spans[0].attributes
    assert attrs["lab.run_id"] == "r-42"
    assert attrs["lab.seed"] == 7
    assert attrs[ATTR_SYSTEM] == "ollama"


def test_phoenix_tag_current_span_with_genai(exporter: object) -> None:
    with tracing_module.span("outer"):
        phoenix_module.tag_current_span_with_genai(
            system="ollama",
            request_model="qwen3-4b",
            input_tokens=42,
            output_tokens=8,
        )
    spans = exporter.get_finished_spans()  # type: ignore[attr-defined]
    attrs = spans[0].attributes
    assert attrs[ATTR_SYSTEM] == "ollama"
    assert attrs[ATTR_USAGE_INPUT_TOKENS] == 42
    assert attrs[ATTR_USAGE_TOTAL_TOKENS] == 50


def test_phoenix_tag_current_span_no_active_is_noop() -> None:
    # No span active — must not raise.
    phoenix_module.tag_current_span_with_genai(system="ollama", request_model="qwen3-4b")
