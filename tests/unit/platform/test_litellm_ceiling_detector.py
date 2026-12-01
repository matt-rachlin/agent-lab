"""Tests for the ``finish_reason=length`` num_ctx-truncation detector.

Reference incident: gemma num_ctx=4096 silently truncates — tool results fill
the 4096 total budget so the completion turn gets ~1 token (finish_reason=length,
total_tokens≈4096). Load-dependent, masquerades as a prompt/capability bug. The
detector logs a WARNING (never raises) when a completion stops on ``length`` and
total_tokens sits within 2% of a round num_ctx.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from lab.platform.litellm_client import _warn_if_ceiling_truncation


def _resp(finish_reason: str, total_tokens: Any) -> dict[str, Any]:
    return {
        "choices": [{"finish_reason": finish_reason, "message": {"content": "x"}}],
        "usage": {"total_tokens": total_tokens},
    }


def test_warns_on_length_at_context_ceiling(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        _warn_if_ceiling_truncation(_resp("length", 4096), "gemma4-12b")
    assert any("num_ctx truncation" in r.getMessage() for r in caplog.records)
    assert any("gemma4-12b" in r.getMessage() for r in caplog.records)


def test_warns_within_two_percent_band(caplog: pytest.LogCaptureFixture) -> None:
    # 8100 is within 2% of 8192 (8192 * 0.98 = 8028).
    with caplog.at_level(logging.WARNING):
        _warn_if_ceiling_truncation(_resp("length", 8100), "qwen3-8b")
    assert any("context ceiling 8192" in r.getMessage() for r in caplog.records)


def test_no_warn_when_finish_reason_not_length(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        _warn_if_ceiling_truncation(_resp("stop", 4096), "gemma4-12b")
    assert not caplog.records


def test_no_warn_when_total_tokens_far_from_ceiling(caplog: pytest.LogCaptureFixture) -> None:
    # 5000 is not within 2% of any round ceiling (4096..8192 gap).
    with caplog.at_level(logging.WARNING):
        _warn_if_ceiling_truncation(_resp("length", 5000), "gemma4-12b")
    assert not caplog.records


def test_never_raises_on_malformed_response() -> None:
    # Missing choices / usage / non-numeric totals must not raise.
    _warn_if_ceiling_truncation({}, "m")
    _warn_if_ceiling_truncation({"choices": []}, "m")
    _warn_if_ceiling_truncation({"choices": [{"finish_reason": "length"}], "usage": None}, "m")
    _warn_if_ceiling_truncation(_resp("length", None), "m")
    _warn_if_ceiling_truncation(_resp("length", "not-a-number"), "m")
