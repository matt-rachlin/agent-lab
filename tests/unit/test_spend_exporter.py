"""Unit tests for the spend-ledger Prometheus exporter."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from lab.platform import spend_exporter


class _FakeCursor:
    def __init__(self) -> None:
        self._result: list[tuple[Any, ...]] = []
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.calls.append((sql, params))
        if "FROM actor_spend\n" in sql:
            self._result = [
                ('actor"one', 1, 1_250_000),
                ("unlimited", 0, 500_000),
            ]
        elif "FROM actor_spend_caps" in sql:
            self._result = [
                ("*", 0, None),
                ("*", 1, 2_000_000),
                ("configured", 2, 5_000_000),
            ]
        else:
            raise AssertionError(f"unexpected query: {sql}")

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._result

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _FakeCursor:
        return self._cursor

    def __enter__(self) -> _FakeConnection:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> _FakeCursor:
    cursor = _FakeCursor()
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(spend_exporter, "pg_connection", lambda: connection)
    return cursor


def test_spend_exporter_metric_names_labels_and_values(fake_db: _FakeCursor) -> None:
    metrics = spend_exporter.render_metrics(day=date(2026, 7, 10))

    assert "# TYPE lab_spend_usd gauge" in metrics
    assert 'lab_spend_usd{actor="actor\\"one",tier="1"} 1.25' in metrics
    assert 'lab_spend_cap_usd{actor="actor\\"one",tier="1"} 2' in metrics
    assert 'lab_spend_headroom_usd{actor="actor\\"one",tier="1"} 0.75' in metrics
    assert 'lab_spend_usd{actor="configured",tier="2"} 0' in metrics
    assert 'lab_spend_cap_usd{actor="configured",tier="2"} 5' in metrics
    assert 'lab_spend_headroom_usd{actor="configured",tier="2"} 5' in metrics

    assert fake_db.calls[0][1] == (date(2026, 7, 10),)


def test_spend_exporter_omits_cap_and_headroom_for_unlimited(fake_db: _FakeCursor) -> None:
    metrics = spend_exporter.render_metrics(day=date(2026, 7, 10))

    assert 'lab_spend_usd{actor="unlimited",tier="0"} 0.5' in metrics
    assert 'lab_spend_cap_usd{actor="unlimited",tier="0"}' not in metrics
    assert 'lab_spend_headroom_usd{actor="unlimited",tier="0"}' not in metrics


def test_spend_exporter_exposes_default_cap_series(fake_db: _FakeCursor) -> None:
    metrics = spend_exporter.render_metrics(day=date(2026, 7, 10))

    assert 'lab_spend_usd{actor="*",tier="1"} 0' in metrics
    assert 'lab_spend_cap_usd{actor="*",tier="1"} 2' in metrics
    assert 'lab_spend_headroom_usd{actor="*",tier="1"} 2' in metrics
