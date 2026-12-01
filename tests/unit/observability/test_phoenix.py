"""Unit tests for the Arize Phoenix integration (phoenix.py).

arize-phoenix is NOT installed here, so the not-installed contract is asserted
directly. The composed span path (genai_span / tag_current_span_with_genai) is
verified against the tracing module's in-memory exporter — Phoenix consumes the
same OTel spans, so we assert the GenAI semconv keys land on the span even with
Phoenix absent (fail-soft mirror to jobs_status is suppressed).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from lab.observability import phoenix, tracing


@pytest.fixture
def exporter() -> Iterator[Any]:
    phoenix._reset_for_tests()
    tracing._reset_for_tests()
    exp = tracing._install_test_exporter()
    yield exp
    tracing._reset_for_tests()
    phoenix._reset_for_tests()


def test_try_import_raises_when_absent() -> None:
    with pytest.raises(RuntimeError, match="not installed"):
        phoenix._try_import_phoenix()


def test_is_available_false_when_not_installed() -> None:
    assert phoenix.is_available() is False


def test_init_phoenix_raises_when_absent() -> None:
    with pytest.raises(RuntimeError):
        phoenix.init_phoenix()


def test_ping_closed_port_false() -> None:
    assert phoenix._ping("http://127.0.0.1:9", timeout=0.2) is False


def test_genai_span_stamps_semconv_keys(exporter) -> None:  # type: ignore[no-untyped-def]
    with phoenix.genai_span(
        "litellm_call",
        system="ollama",
        request_model="qwen3-14b-q4",
        input_tokens=10,
        output_tokens=20,
    ):
        pass
    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    attrs = dict(spans[0].attributes)
    assert attrs["gen_ai.system"] == "ollama"
    assert attrs["gen_ai.request.model"] == "qwen3-14b-q4"
    assert attrs["gen_ai.usage.input_tokens"] == 10
    assert attrs["gen_ai.usage.total_tokens"] == 30  # auto-derived


def test_genai_span_caller_extras_win_on_collision(exporter) -> None:  # type: ignore[no-untyped-def]
    extra: dict[str, Any] = {"gen_ai.request.model": "from-extra", "lab.run_id": "r1"}
    with phoenix.genai_span("op", request_model="from-semconv", **extra):
        pass
    attrs = dict(exporter.get_finished_spans()[0].attributes)
    # extra overrides the semconv-built value.
    assert attrs["gen_ai.request.model"] == "from-extra"
    assert attrs["lab.run_id"] == "r1"


def test_tag_current_span_with_genai(exporter) -> None:  # type: ignore[no-untyped-def]
    with tracing.span("op"):
        phoenix.tag_current_span_with_genai(request_model="qwen3-14b-q4", output_tokens=5)
    attrs = dict(exporter.get_finished_spans()[0].attributes)
    assert attrs["gen_ai.request.model"] == "qwen3-14b-q4"
    assert attrs["gen_ai.usage.output_tokens"] == 5
