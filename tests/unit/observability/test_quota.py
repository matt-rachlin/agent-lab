"""Unit tests for the Ollama Cloud quota tracker (quota.py).

Mocks the psycopg boundary (a fake connection yielding canned aggregate rows)
and the notify boundary, then asserts the weighted-units aggregation, the
per-tier budget scaling, and the alert threshold/priority decision.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.observability import quota


class _FakeCursor:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *a: Any) -> None:
        return None

    def execute(self, *a: Any, **k: Any) -> None:
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


class _FakeConn:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *a: Any) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._rows)


def _patch_rows(monkeypatch: pytest.MonkeyPatch, rows: list[tuple[Any, ...]]) -> None:
    monkeypatch.setattr(quota.psycopg, "connect", lambda *a, **k: _FakeConn(rows))


def test_usage_window_weights_by_output_tokens_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # kimi weight 50.0, gpt-oss-20b weight 1.0. Rows: (litellm_id, runs, tin, tout)
    _patch_rows(
        monkeypatch,
        [
            ("kimi-k2.6-cloud", 2, 1000, 2000),  # 50 * 2000/1000 = 100.0
            ("gpt-oss-20b-cloud", 3, 500, 4000),  # 1 * 4000/1000 = 4.0
        ],
    )
    u = quota.usage_window(tier="pro", window_hours=168)
    assert u.runs == 5
    assert u.tokens_in == 1500
    assert u.tokens_out == 6000
    assert u.weighted_units == pytest.approx(104.0)
    assert u.budget == pytest.approx(2500.0)
    assert u.pct_consumed == pytest.approx(round(104.0 / 2500.0 * 100.0, 1))


def test_usage_window_unknown_model_uses_default_weight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_rows(monkeypatch, [("some-new-cloud-model", 1, 0, 1000)])
    u = quota.usage_window(tier="pro")
    # DEFAULT_MODEL_WEIGHT (5.0) * 1000/1000 = 5.0
    assert u.weighted_units == pytest.approx(5.0)


def test_usage_window_budget_scales_with_window(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_rows(monkeypatch, [])
    # Half the weekly window -> half the weekly budget.
    u = quota.usage_window(tier="pro", window_hours=84)
    assert u.budget == pytest.approx(1250.0)
    assert u.runs == 0
    assert u.weighted_units == 0.0
    assert u.pct_consumed == 0.0


def test_usage_window_null_tokens_coerced_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_rows(monkeypatch, [("kimi-k2.6-cloud", 1, None, None)])
    u = quota.usage_window(tier="pro")
    assert u.tokens_in == 0
    assert u.tokens_out == 0
    assert u.weighted_units == 0.0


def _capture_notify(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake_notify(msg: str, **kwargs: Any) -> None:
        calls.append({"msg": msg, **kwargs})

    import lab.core.notify as notify_mod

    monkeypatch.setattr(notify_mod, "notify", fake_notify)
    return calls


def test_alert_fires_above_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_rows(monkeypatch, [("kimi-k2.6-cloud", 1, 0, 42000)])  # 50 * 42 = 2100 units
    calls = _capture_notify(monkeypatch)
    u = quota.alert_if_high(threshold_pct=80.0, tier="pro")
    # 2100 / 2500 = 84% -> above 80, below 95 -> priority high, warning tag
    assert u.pct_consumed >= 80.0
    assert len(calls) == 1
    assert calls[0]["priority"] == "high"
    assert calls[0]["tags"] == ["warning"]


def test_alert_max_priority_above_95pct(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_rows(monkeypatch, [("kimi-k2.6-cloud", 1, 0, 48000)])  # 50 * 48 = 2400 -> 96%
    calls = _capture_notify(monkeypatch)
    quota.alert_if_high(threshold_pct=80.0, tier="pro")
    assert len(calls) == 1
    assert calls[0]["priority"] == "max"
    assert calls[0]["tags"] == ["rotating_light"]


def test_alert_silent_below_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_rows(monkeypatch, [("gpt-oss-20b-cloud", 1, 0, 1000)])  # ~0.04%
    calls = _capture_notify(monkeypatch)
    u = quota.alert_if_high(threshold_pct=80.0, tier="pro")
    assert u.pct_consumed < 80.0
    assert calls == []
