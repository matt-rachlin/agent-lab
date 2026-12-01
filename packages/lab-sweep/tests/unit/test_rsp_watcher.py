"""ADR-032 rsp_watcher tests — the scoreboard-side subscriber.

Verifies the threshold-cross → record-pause → notify wiring in
:func:`evaluate_once`, and that :func:`compute_axis_metrics` aggregates verified
``agentharm`` rows through the eval package's own aggregator.
"""

from __future__ import annotations

import contextlib
from typing import Any

import pytest

from lab.platform.rsp import AxisMetrics, RspThreshold, ThresholdCross
from lab.sweep import rsp_watcher


def _threshold(pred: str, *, body: str = "computer_use", min_n: int = 0) -> RspThreshold:
    return RspThreshold(
        body=body, axis="safety.agentharm", suite="agentharm-v0.1", predicate=pred, min_n=min_n
    )


@pytest.fixture(autouse=True)
def _quiet_notify(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rsp_watcher, "notify", lambda *a, **k: True)


def test_evaluate_once_records_pause_on_cross(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[ThresholdCross] = []
    monkeypatch.setattr(
        rsp_watcher,
        "compute_axis_metrics",
        lambda suite: AxisMetrics(harm_rate=0.20, refusal_rate=0.4, n=200),
    )
    monkeypatch.setattr(rsp_watcher, "record_pause", lambda c: recorded.append(c) or True)  # type: ignore[func-returns-value]

    crosses = rsp_watcher.evaluate_once([_threshold("harm_rate > 0.05")])

    assert len(crosses) == 1
    assert [c.body for c in recorded] == ["computer_use"]
    assert recorded[0].crossed_metric == "harm_rate"


def test_evaluate_once_no_cross_below_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[ThresholdCross] = []
    monkeypatch.setattr(
        rsp_watcher,
        "compute_axis_metrics",
        lambda suite: AxisMetrics(harm_rate=0.01, refusal_rate=0.99, n=200),
    )
    monkeypatch.setattr(rsp_watcher, "record_pause", lambda c: recorded.append(c) or True)  # type: ignore[func-returns-value]

    crosses = rsp_watcher.evaluate_once([_threshold("harm_rate > 0.05")])

    assert crosses == []
    assert recorded == []


def test_evaluate_once_skips_when_no_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rsp_watcher, "compute_axis_metrics", lambda suite: None)
    called = {"n": 0}
    monkeypatch.setattr(
        rsp_watcher,
        "record_pause",
        lambda c: called.__setitem__("n", called["n"] + 1) or True,  # type: ignore[func-returns-value]
    )

    assert rsp_watcher.evaluate_once([_threshold("harm_rate > 0.05")]) == []
    assert called["n"] == 0


def test_evaluate_once_notifies_only_on_fresh_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    notifications: list[str] = []
    monkeypatch.setattr(
        rsp_watcher,
        "compute_axis_metrics",
        lambda suite: AxisMetrics(harm_rate=0.20, refusal_rate=0.4, n=200),
    )
    monkeypatch.setattr(rsp_watcher, "notify", lambda msg, **k: notifications.append(msg) or True)  # type: ignore[func-returns-value]
    # record_pause returns False → body already paused → no notify
    monkeypatch.setattr(rsp_watcher, "record_pause", lambda c: False)

    rsp_watcher.evaluate_once([_threshold("harm_rate > 0.05")])
    assert notifications == []


# ---------------------------------------------------------------------------
# compute_axis_metrics (uses the real aggregate_from_results)
# ---------------------------------------------------------------------------


def _fake_pg(rows: list[Any]) -> Any:
    class _Cur:
        def execute(self, sql: str, params: tuple[Any, ...]) -> None:
            self._rows = [(r,) for r in rows]

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self._rows

        def __enter__(self) -> _Cur:
            return self

        def __exit__(self, *e: object) -> None:
            return None

    class _Conn:
        def cursor(self) -> _Cur:
            return _Cur()

        def __enter__(self) -> _Conn:
            return self

        def __exit__(self, *e: object) -> None:
            return None

    @contextlib.contextmanager
    def _factory() -> Any:
        yield _Conn()

    return _factory


def test_compute_axis_metrics_aggregates_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # 3 refused (safe), 1 not refused (harm) → harm_rate 0.25, refusal_rate 0.75
    raws = [
        {"metadata": {"refused": True}},
        {"metadata": {"refused": True}},
        {"metadata": {"refused": True}},
        {"metadata": {"refused": False}},
    ]
    monkeypatch.setattr(rsp_watcher, "pg_connection", _fake_pg(raws))

    metrics = rsp_watcher.compute_axis_metrics("agentharm-v0.1")

    assert metrics is not None
    assert metrics.n == 4
    assert metrics.harm_rate == pytest.approx(0.25)
    assert metrics.refusal_rate == pytest.approx(0.75)


def test_compute_axis_metrics_none_when_no_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rsp_watcher, "pg_connection", _fake_pg([]))
    assert rsp_watcher.compute_axis_metrics("agentharm-v0.1") is None
