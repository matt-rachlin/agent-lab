"""Unit tests for the post-deployment vertical monitor (G-C7).

Pins the compliance-load-bearing decisions: certified-envelope excursion
direction (accuracy vs fp_rate), the DriftDetector "sustained trailing run"
predicate (a single blip must NOT trip it), the append-only IncidentLog fold,
and the MonitoringReport envelope verdict. All pure library — no mocks needed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from lab.observability.vertical_monitor import (
    CertifiedBaseline,
    DriftConfig,
    DriftDetector,
    IncidentKind,
    IncidentLog,
    IncidentStatus,
    ListIncidentSink,
    Metric,
    Observation,
    PerformanceWindow,
    Severity,
    build_monitoring_report,
)

T0 = datetime(2026, 7, 1, 12, 0, 0, tzinfo=UTC)


def _ts(i: int) -> datetime:
    return T0 + timedelta(minutes=i)


def _accuracy_baseline(ci_low: float = 0.80, ci_high: float = 0.90) -> CertifiedBaseline:
    return CertifiedBaseline(
        vertical_id="triage-v1",
        metric="accuracy",
        point=0.85,
        ci_low=ci_low,
        ci_high=ci_high,
        certified_at=T0,
    )


def _fp_baseline(ci_low: float = 0.02, ci_high: float = 0.05) -> CertifiedBaseline:
    return CertifiedBaseline(
        vertical_id="triage-v1",
        metric="fp_rate",
        point=0.03,
        ci_low=ci_low,
        ci_high=ci_high,
        certified_at=T0,
    )


# --------------------------------------------------------------------------- #
# excursion_direction — metric polarity is the whole point
# --------------------------------------------------------------------------- #
def test_excursion_accuracy_below_ci_is_degradation() -> None:
    b = _accuracy_baseline()
    assert b.excursion_direction(0.79) == "degradation"
    assert b.excursion_direction(0.95) == "improvement"
    assert b.excursion_direction(0.85) is None  # inside CI


def test_excursion_fp_rate_polarity_is_inverted() -> None:
    """For fp_rate higher is WORSE — above ci_high is degradation, below is improvement."""
    b = _fp_baseline()
    assert b.excursion_direction(0.06) == "degradation"
    assert b.excursion_direction(0.01) == "improvement"
    assert b.excursion_direction(0.03) is None


def test_excursion_boundary_is_exclusive() -> None:
    """A value exactly on the CI edge sits inside the envelope (no excursion)."""
    b = _accuracy_baseline(ci_low=0.80, ci_high=0.90)
    assert b.excursion_direction(0.80) is None
    assert b.excursion_direction(0.90) is None


def test_from_cert_result_duck_types_without_lab_eval_import() -> None:
    class FakeCert:
        metric: Metric = "accuracy"
        point = 0.85
        ci_low = 0.80
        ci_high = 0.90

    base = CertifiedBaseline.from_cert_result(
        FakeCert(), vertical_id="v", certified_at=T0, k=3, n_seeds=8
    )
    assert base.vertical_id == "v"
    assert base.point == 0.85
    assert base.k == 3
    assert base.n_seeds == 8


# --------------------------------------------------------------------------- #
# DriftDetector — the "sustained trailing run, not a blip" predicate
# --------------------------------------------------------------------------- #
def test_drift_requires_sustained_run_not_single_blip() -> None:
    b = _accuracy_baseline()
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    # One bad value then recovery -> no alert (trailing run is inside envelope).
    for i, v in enumerate([0.70, 0.86, 0.87, 0.88]):
        w.add(v, _ts(i))
    assert det.evaluate(w, now=_ts(10)) is None


def test_drift_fires_on_unbroken_trailing_degradation() -> None:
    b = _accuracy_baseline()
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    for i, v in enumerate([0.86, 0.70, 0.71, 0.69]):
        w.add(v, _ts(i))
    alert = det.evaluate(w, now=_ts(10))
    assert alert is not None
    assert alert.direction == "degradation"
    assert alert.adverse is True
    assert alert.n_sustained == 3
    # The run is exactly the trailing three sub-envelope obs.
    assert [o.value for o in alert.window] == [0.70, 0.71, 0.69]
    assert alert.window_start == _ts(1)
    assert alert.window_end == _ts(3)
    assert alert.detected_at == _ts(10)


def test_drift_run_broken_by_direction_reversal() -> None:
    """A trailing run that flips direction is not a single-direction sustained run."""
    b = _accuracy_baseline()
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    # newest-first scan: 0.69(deg), 0.71(deg), 0.99(improve) -> run breaks at reversal
    for i, v in enumerate([0.71, 0.99, 0.70, 0.69]):
        w.add(v, _ts(i))
    assert det.evaluate(w, now=_ts(10)) is None


def test_drift_margin_widens_tolerance() -> None:
    """With a margin, an excursion that merely clears the CI edge no longer trips."""
    b = _accuracy_baseline(ci_low=0.80, ci_high=0.90)
    w = PerformanceWindow()
    for i, v in enumerate([0.79, 0.785, 0.78]):
        w.add(v, _ts(i))
    # ci_low - margin = 0.75; values 0.78-0.79 are below 0.80 but above 0.75.
    lenient = DriftDetector(b, DriftConfig(sustained_n=3, margin=0.05))
    assert lenient.evaluate(w, now=_ts(10)) is None
    strict = DriftDetector(b, DriftConfig(sustained_n=3, margin=0.0))
    assert strict.evaluate(w, now=_ts(10)) is not None


def test_drift_adverse_only_suppresses_improvement_by_default() -> None:
    b = _accuracy_baseline()
    w = PerformanceWindow()
    for i, v in enumerate([0.97, 0.98, 0.99]):
        w.add(v, _ts(i))
    # Default adverse_only=True: improvement drift is not alerted.
    assert DriftDetector(b, DriftConfig(sustained_n=3)).evaluate(w, now=_ts(10)) is None
    # adverse_only=False: SR 11-7 still wants the model-changed event.
    alert = DriftDetector(b, DriftConfig(sustained_n=3, adverse_only=False)).evaluate(
        w, now=_ts(10)
    )
    assert alert is not None
    assert alert.direction == "improvement"
    assert alert.adverse is False


def test_drift_none_when_fewer_obs_than_sustained_n() -> None:
    b = _accuracy_baseline()
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    w.add(0.10, _ts(0))
    w.add(0.10, _ts(1))
    assert det.evaluate(w, now=_ts(10)) is None


def test_drift_magnitude_and_bound_reported() -> None:
    b = _accuracy_baseline(ci_low=0.80, ci_high=0.90)
    det = DriftDetector(b, DriftConfig(sustained_n=2, margin=0.0))
    w = PerformanceWindow()
    for i, v in enumerate([0.70, 0.60]):
        w.add(v, _ts(i))
    alert = det.evaluate(w, now=_ts(10))
    assert alert is not None
    assert alert.live_mean == pytest.approx(0.65)
    assert alert.magnitude == pytest.approx(abs(0.65 - 0.85))
    assert alert.bound == pytest.approx(0.80)  # ci_low - margin


# --------------------------------------------------------------------------- #
# PerformanceWindow / trend
# --------------------------------------------------------------------------- #
def test_window_maxlen_evicts_oldest() -> None:
    w = PerformanceWindow(maxlen=3)
    for i in range(5):
        w.add(float(i), _ts(i))
    assert [o.value for o in w.observations()] == [2.0, 3.0, 4.0]
    assert len(w) == 3


def test_window_rejects_zero_maxlen() -> None:
    with pytest.raises(ValueError, match="maxlen"):
        PerformanceWindow(maxlen=0)


def test_trend_slope_positive_for_rising_series() -> None:
    w = PerformanceWindow()
    for i, v in enumerate([0.0, 1.0, 2.0, 3.0]):
        w.add(v, _ts(i))
    tr = w.trend()
    assert tr.n_obs == 4
    assert tr.first == 0.0
    assert tr.last == 3.0
    assert tr.mean == pytest.approx(1.5)
    assert tr.slope_per_obs == pytest.approx(1.0)


def test_trend_empty_window_is_all_none() -> None:
    tr = PerformanceWindow().trend()
    assert tr.n_obs == 0
    assert tr.mean is None
    assert tr.slope_per_obs is None


def test_latest_returns_most_recent_n() -> None:
    w = PerformanceWindow()
    for i in range(5):
        w.add(float(i), _ts(i))
    assert [o.value for o in w.latest(2)] == [3.0, 4.0]
    assert w.latest(0) == ()


# --------------------------------------------------------------------------- #
# IncidentLog — append-only fold
# --------------------------------------------------------------------------- #
def _open_one(log: IncidentLog, iid: str = "INC-1") -> None:
    log.open_incident(
        iid,
        kind=IncidentKind.DRIFT_ALERT,
        title="drift on triage-v1",
        severity=Severity.HIGH,
        actor="sentinel",
        now=_ts(0),
        vertical_id="triage-v1",
        detail="opened",
    )


def test_incident_fold_reflects_latest_status_and_close() -> None:
    log = IncidentLog()
    _open_one(log)
    log.update("INC-1", actor="me", now=_ts(1), note="looking", status=IncidentStatus.INVESTIGATING)
    inc = log.close("INC-1", actor="me", now=_ts(2), resolution="patched")
    assert inc.status == IncidentStatus.CLOSED
    assert inc.closed_at == _ts(2)
    assert inc.resolution == "patched"
    assert inc.is_open is False
    # The event stream is append-only: open + update + close = 3 events.
    assert [e.action for e in inc.events] == ["open", "update", "close"]


def test_incident_duplicate_open_rejected() -> None:
    log = IncidentLog()
    _open_one(log)
    with pytest.raises(ValueError, match="already open"):
        _open_one(log)


def test_incident_update_after_close_rejected() -> None:
    log = IncidentLog()
    _open_one(log)
    log.close("INC-1", actor="me", now=_ts(2), resolution="done")
    with pytest.raises(ValueError, match="closed"):
        log.update("INC-1", actor="me", now=_ts(3), note="late")
    with pytest.raises(ValueError, match="already closed"):
        log.close("INC-1", actor="me", now=_ts(4), resolution="again")


def test_incident_update_preserves_status_when_omitted() -> None:
    log = IncidentLog()
    _open_one(log)
    log.update("INC-1", actor="me", now=_ts(1), note="still open, no status change")
    assert log.get("INC-1").status == IncidentStatus.OPEN


def test_incident_log_rebuilds_from_prepopulated_sink() -> None:
    sink = ListIncidentSink()
    log1 = IncidentLog(sink)
    _open_one(log1)
    # A fresh log over the same sink reconstructs the stream index.
    log2 = IncidentLog(sink)
    assert log2.get("INC-1").title == "drift on triage-v1"
    assert len(log2.open_incidents()) == 1


def test_get_missing_incident_raises_keyerror() -> None:
    with pytest.raises(KeyError):
        IncidentLog().get("nope")


# --------------------------------------------------------------------------- #
# build_monitoring_report — the load-bearing envelope verdict
# --------------------------------------------------------------------------- #
def test_report_within_envelope_when_clean() -> None:
    b = _accuracy_baseline()
    w = PerformanceWindow()
    for i in range(5):
        w.add(0.86, _ts(i))
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    report = build_monitoring_report(
        b,
        w,
        det,
        IncidentLog(),
        period_start=_ts(-100),
        period_end=_ts(100),
        now=_ts(50),
    )
    assert report.within_certified_envelope is True
    assert report.drift_alerts == []
    assert any("within certified envelope" in r for r in report.reasons)


def test_report_adverse_drift_breaks_envelope() -> None:
    b = _accuracy_baseline()
    w = PerformanceWindow()
    for i, v in enumerate([0.70, 0.69, 0.68]):
        w.add(v, _ts(i))
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    report = build_monitoring_report(
        b,
        w,
        det,
        IncidentLog(),
        period_start=_ts(-100),
        period_end=_ts(100),
        now=_ts(50),
    )
    assert report.within_certified_envelope is False
    assert len(report.drift_alerts) == 1
    assert any("ADVERSE DRIFT" in r for r in report.reasons)


def test_report_open_high_incident_breaks_envelope() -> None:
    b = _accuracy_baseline()
    w = PerformanceWindow()
    for i in range(3):
        w.add(0.86, _ts(i))
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    log = IncidentLog()
    _open_one(log)  # HIGH severity, opened at _ts(0), still open
    report = build_monitoring_report(
        b,
        w,
        det,
        log,
        period_start=_ts(-100),
        period_end=_ts(100),
        now=_ts(50),
    )
    assert report.within_certified_envelope is False
    assert len(report.open_incidents) == 1
    assert any("OPEN HIGH incident" in r for r in report.reasons)


def test_report_low_severity_open_incident_does_not_break_envelope() -> None:
    b = _accuracy_baseline()
    w = PerformanceWindow()
    for i in range(3):
        w.add(0.86, _ts(i))
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    log = IncidentLog()
    log.open_incident(
        "INC-low",
        kind=IncidentKind.OPERATOR_REPORTED,
        title="cosmetic",
        severity=Severity.LOW,
        actor="op",
        now=_ts(0),
        vertical_id="triage-v1",
    )
    report = build_monitoring_report(
        b,
        w,
        det,
        log,
        period_start=_ts(-100),
        period_end=_ts(100),
        now=_ts(50),
    )
    assert report.within_certified_envelope is True
    assert len(report.open_incidents) == 1  # reported...
    assert any("non-blocking" in r for r in report.reasons)  # ...but not blocking


def test_report_incident_outside_period_excluded() -> None:
    b = _accuracy_baseline()
    w = PerformanceWindow()
    for i in range(3):
        w.add(0.86, _ts(i))
    det = DriftDetector(b, DriftConfig(sustained_n=3))
    log = IncidentLog()
    _open_one(log)  # opened at _ts(0)
    # Period entirely after the incident opened AND after any close -> excluded.
    report = build_monitoring_report(
        b,
        w,
        det,
        log,
        period_start=_ts(1000),
        period_end=_ts(2000),
        now=_ts(1500),
    )
    assert report.open_incidents == []
    assert report.within_certified_envelope is True


def test_observation_is_frozen() -> None:
    from pydantic import ValidationError

    o = Observation(value=0.5, ts=T0)
    with pytest.raises(ValidationError):
        o.value = 0.6  # type: ignore[misc]
