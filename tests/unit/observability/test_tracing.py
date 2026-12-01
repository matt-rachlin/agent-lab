"""Unit tests for OTel span helpers (tracing.py).

Uses the module's in-memory test exporter to assert real span behavior:
GenAI-key dual-emit, attribute coercion, sample-ratio clamping, and error
status recording. No live OTLP collector is touched.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from lab.observability import tracing


@pytest.fixture
def exporter() -> Iterator[Any]:
    tracing._reset_for_tests()
    exp = tracing._install_test_exporter()
    yield exp
    tracing._reset_for_tests()


def test_resolve_sample_ratio_clamps() -> None:
    import os

    for raw, expected in [("0.5", 0.5), ("-1", 0.0), ("2.0", 1.0), ("garbage", 1.0)]:
        os.environ["LAB_OTEL_SAMPLE_RATIO"] = raw
        assert tracing._resolve_sample_ratio() == expected
    del os.environ["LAB_OTEL_SAMPLE_RATIO"]


def test_coerce_attr_types() -> None:
    assert tracing._coerce_attr("s") == "s"
    assert tracing._coerce_attr(3) == 3
    assert tracing._coerce_attr(None) == ""
    assert tracing._coerce_attr([1, 2]) == "[1, 2]"


def test_genai_mirror_maps_lab_keys() -> None:
    mirror = tracing._genai_mirror({"lab.model": "qwen3-14b-q4", "lab.tokens_in": 10})
    assert mirror == {
        "gen_ai.request.model": "qwen3-14b-q4",
        "gen_ai.usage.input_tokens": 10,
    }


def test_genai_mirror_skips_none_and_nonmapped() -> None:
    mirror = tracing._genai_mirror({"lab.model": None, "lab.run_id": "r1"})
    assert mirror == {}


def test_genai_mirror_does_not_override_caller_supplied_key() -> None:
    attrs = {"lab.model": "a", "gen_ai.request.model": "explicit"}
    assert tracing._genai_mirror(attrs) == {}


def test_span_emits_both_lab_and_genai_keys(exporter) -> None:  # type: ignore[no-untyped-def]
    with tracing.span("litellm_call", **{"lab.model": "qwen3-14b-q4", "lab.tokens_out": 42}):
        pass
    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    attrs = dict(spans[0].attributes)
    assert attrs["lab.model"] == "qwen3-14b-q4"
    assert attrs["gen_ai.request.model"] == "qwen3-14b-q4"
    assert attrs["gen_ai.usage.output_tokens"] == 42


def test_span_drops_none_attrs(exporter) -> None:  # type: ignore[no-untyped-def]
    with tracing.span("op", keep="x", drop=None):
        pass
    attrs = dict(exporter.get_finished_spans()[0].attributes)
    assert attrs["keep"] == "x"
    assert "drop" not in attrs


def test_span_records_error_status_and_reraises(exporter) -> None:  # type: ignore[no-untyped-def]
    from opentelemetry.trace import StatusCode

    with pytest.raises(ValueError, match="boom"), tracing.span("op"):
        raise ValueError("boom")
    span = exporter.get_finished_spans()[0]
    assert span.status.status_code == StatusCode.ERROR
    attrs = dict(span.attributes)
    assert attrs["error.type"] == "ValueError"
    assert attrs["error.message"] == "boom"


def test_current_span_attrs_noop_without_active_span(exporter) -> None:  # type: ignore[no-untyped-def]
    # No active span -> must not raise.
    tracing.current_span_attrs(**{"lab.model": "x"})
    assert exporter.get_finished_spans() == ()


def test_current_span_attrs_tags_active_span(exporter) -> None:  # type: ignore[no-untyped-def]
    with tracing.span("op"):
        tracing.current_span_attrs(**{"lab.tokens_in": 7})
    attrs = dict(exporter.get_finished_spans()[0].attributes)
    assert attrs["lab.tokens_in"] == 7
    assert attrs["gen_ai.usage.input_tokens"] == 7
