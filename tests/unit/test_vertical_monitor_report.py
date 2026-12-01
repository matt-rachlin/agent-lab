"""G-C7 post-deployment monitoring — the ongoing-validation record."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from lab.observability.vertical_monitor import (
    CertifiedBaseline,
    DriftConfig,
    DriftDetector,
    IncidentKind,
    IncidentLog,
    PerformanceWindow,
    Severity,
    build_monitoring_report,
)


def _t(day: int) -> datetime:
    return datetime(2026, 7, 1, tzinfo=UTC) + timedelta(days=day)


def _baseline() -> CertifiedBaseline:
    return CertifiedBaseline(
        vertical_id="credit-v1",
        metric="accuracy",
        point=0.90,
        ci_low=0.86,
        ci_high=0.94,
        certified_at=_t(0),
    )


def _window(values: list[float]) -> PerformanceWindow:
    w = PerformanceWindow()
    for i, v in enumerate(values):
        w.add(v, _t(i + 1))
    return w


def test_report_within_envelope_when_stable_and_no_incidents() -> None:
    base = _baseline()
    w = _window([0.90, 0.89, 0.91, 0.88, 0.92])
    det = DriftDetector(base, DriftConfig(sustained_n=3))
    log = IncidentLog()

    report = build_monitoring_report(
        base, w, det, log, period_start=_t(0), period_end=_t(30), now=_t(30)
    )
    assert report.within_certified_envelope is True
    assert report.drift_alerts == []
    assert report.n_observations == 5
    assert report.trend.n_obs == 5
    assert report.trend.mean is not None
    assert any("within certified envelope" in r for r in report.reasons)


def test_report_flags_envelope_breach_on_sustained_drift() -> None:
    base = _baseline()
    w = _window([0.90, 0.89, 0.83, 0.82, 0.80])
    det = DriftDetector(base, DriftConfig(sustained_n=3))
    log = IncidentLog()

    report = build_monitoring_report(
        base, w, det, log, period_start=_t(0), period_end=_t(30), now=_t(30)
    )
    assert report.within_certified_envelope is False
    assert len(report.drift_alerts) == 1
    assert report.drift_alerts[0].adverse is True
    assert any("ADVERSE DRIFT" in r for r in report.reasons)


def test_report_open_high_incident_breaks_envelope() -> None:
    base = _baseline()
    w = _window([0.90, 0.90, 0.91])  # metric stable
    det = DriftDetector(base, DriftConfig(sustained_n=3))
    log = IncidentLog()
    log.open_incident(
        "INC-1",
        kind=IncidentKind.LEAKAGE_PROBE_FAILURE,
        title="re-run leakage probe crossed",
        severity=Severity.HIGH,
        actor="monitor-bot",
        now=_t(5),
        vertical_id="credit-v1",
    )

    report = build_monitoring_report(
        base, w, det, log, period_start=_t(0), period_end=_t(30), now=_t(30)
    )
    # Metric is fine, but an open high-severity incident is outside the envelope.
    assert report.drift_alerts == []
    assert report.within_certified_envelope is False
    assert len(report.open_incidents) == 1
    assert any("OPEN HIGH incident" in r for r in report.reasons)


def test_report_low_open_incident_is_non_blocking() -> None:
    base = _baseline()
    w = _window([0.90, 0.90, 0.91])
    det = DriftDetector(base, DriftConfig(sustained_n=3))
    log = IncidentLog()
    log.open_incident(
        "INC-1",
        kind=IncidentKind.ESCALATION_RATE_SPIKE,
        title="minor escalation uptick",
        severity=Severity.LOW,
        actor="monitor-bot",
        now=_t(5),
        vertical_id="credit-v1",
    )
    report = build_monitoring_report(
        base, w, det, log, period_start=_t(0), period_end=_t(30), now=_t(30)
    )
    assert report.within_certified_envelope is True
    assert len(report.open_incidents) == 1
    assert any("non-blocking" in r for r in report.reasons)


def test_report_summarizes_closed_incidents_in_period() -> None:
    base = _baseline()
    w = _window([0.90, 0.90, 0.91])
    det = DriftDetector(base, DriftConfig(sustained_n=3))
    log = IncidentLog()
    log.open_incident(
        "INC-1",
        kind=IncidentKind.DRIFT_ALERT,
        title="earlier drift, resolved",
        severity=Severity.HIGH,
        actor="monitor-bot",
        now=_t(2),
        vertical_id="credit-v1",
    )
    log.close("INC-1", actor="analyst", now=_t(8), resolution="recovered after rollback")

    report = build_monitoring_report(
        base, w, det, log, period_start=_t(0), period_end=_t(30), now=_t(30)
    )
    assert len(report.closed_incidents) == 1
    assert report.open_incidents == []
    # A closed high-severity incident does not break the current envelope.
    assert report.within_certified_envelope is True


def test_report_excludes_incidents_outside_period() -> None:
    base = _baseline()
    w = _window([0.90, 0.90, 0.91])
    det = DriftDetector(base, DriftConfig(sustained_n=3))
    log = IncidentLog()
    log.open_incident(
        "INC-OLD",
        kind=IncidentKind.OPERATOR_REPORTED,
        title="from a prior period",
        severity=Severity.HIGH,
        actor="op",
        now=_t(200),  # opened after period_end
        vertical_id="credit-v1",
    )
    report = build_monitoring_report(
        base, w, det, log, period_start=_t(0), period_end=_t(30), now=_t(30)
    )
    assert report.open_incidents == []
    assert report.within_certified_envelope is True
