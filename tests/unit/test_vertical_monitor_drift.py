"""G-C7 post-deployment monitoring — performance window + drift detection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from lab.observability.vertical_monitor import (
    CertifiedBaseline,
    DriftConfig,
    DriftDetector,
    Metric,
    PerformanceWindow,
)


def _t(day: int) -> datetime:
    return datetime(2026, 7, 1, tzinfo=UTC) + timedelta(days=day)


def _accuracy_baseline() -> CertifiedBaseline:
    return CertifiedBaseline(
        vertical_id="credit-v1",
        metric="accuracy",
        point=0.90,
        ci_low=0.86,
        ci_high=0.94,
        certified_at=_t(0),
    )


def _fill(window: PerformanceWindow, values: list[float], start: int = 0) -> None:
    for i, v in enumerate(values):
        window.add(v, _t(start + i))


# --------------------------------------------------------------------------- #
# from_cert_result — consuming the certify_vertical baseline structurally
# --------------------------------------------------------------------------- #
@dataclass
class _FakeCertResult:
    metric: Metric
    point: float
    ci_low: float
    ci_high: float


def test_baseline_from_cert_result_reads_structural_fields() -> None:
    cert = _FakeCertResult(metric="accuracy", point=0.9, ci_low=0.86, ci_high=0.94)
    base = CertifiedBaseline.from_cert_result(
        cert, vertical_id="credit-v1", certified_at=_t(0), k=8, n_seeds=8
    )
    assert base.metric == "accuracy"
    assert base.point == 0.9
    assert base.ci_low == 0.86
    assert base.ci_high == 0.94
    assert base.k == 8


def test_from_cert_result_matches_real_vertical_cert_result() -> None:
    # The real certifier output satisfies CertResultLike (structural), no import
    # of it into the library required.
    from lab.eval.vertical_cert import ThreeWayTally, VerticalCertResult

    result = VerticalCertResult(
        verdict="CERTIFIED",
        metric="fp_rate",
        point=0.03,
        ci_low=0.01,
        ci_high=0.05,
        passk=1.0,
        k=8,
        n_seeds=8,
        n_items_assessable=120,
        n_verified=120,
        n_assessable=120,
        n_unassessable=0,
        tally=ThreeWayTally(),
        per_seed_pass=(True,) * 8,
        leakage=None,
        reasons=(),
    )
    base = CertifiedBaseline.from_cert_result(result, vertical_id="aml-v2", certified_at=_t(0))
    assert base.metric == "fp_rate"
    assert base.ci_high == 0.05


# --------------------------------------------------------------------------- #
# PerformanceWindow
# --------------------------------------------------------------------------- #
def test_window_is_bounded_and_trends() -> None:
    w = PerformanceWindow(maxlen=3)
    _fill(w, [0.80, 0.85, 0.90, 0.95])
    assert len(w) == 3
    # Oldest fell off.
    assert [o.value for o in w.observations()] == [0.85, 0.90, 0.95]
    trend = w.trend()
    assert trend.n_obs == 3
    assert trend.first == 0.85
    assert trend.last == 0.95
    assert trend.slope_per_obs is not None
    assert trend.slope_per_obs > 0
    assert trend.mean is not None
    assert abs(trend.mean - 0.90) < 1e-9


def test_empty_window_trend_is_none() -> None:
    w = PerformanceWindow()
    trend = w.trend()
    assert trend.n_obs == 0
    assert trend.mean is None
    assert trend.slope_per_obs is None


# --------------------------------------------------------------------------- #
# DriftDetector — stable stream, sustained drift, single blip
# --------------------------------------------------------------------------- #
def test_stable_stream_within_ci_no_alert() -> None:
    det = DriftDetector(_accuracy_baseline(), DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    _fill(w, [0.90, 0.88, 0.91, 0.89, 0.92, 0.90])  # all inside [0.86, 0.94]
    assert det.evaluate(w, now=_t(10)) is None


def test_sustained_downward_drift_raises_alert() -> None:
    det = DriftDetector(_accuracy_baseline(), DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    # Healthy, then a sustained slide below ci_low=0.86.
    _fill(w, [0.90, 0.89, 0.83, 0.82, 0.80])
    alert = det.evaluate(w, now=_t(20))
    assert alert is not None
    assert alert.direction == "degradation"
    assert alert.adverse is True
    assert alert.n_sustained == 3
    assert alert.live_mean < 0.86
    assert alert.magnitude > 0
    assert alert.window_start == _t(2)
    assert alert.window_end == _t(4)
    assert alert.baseline_point == 0.90


def test_single_outlier_does_not_trigger() -> None:
    det = DriftDetector(_accuracy_baseline(), DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    # One dip below CI, then recovery — trailing run is inside the CI.
    _fill(w, [0.90, 0.89, 0.70, 0.90, 0.91])
    assert det.evaluate(w, now=_t(20)) is None


def test_two_below_but_sustained_n_three_no_alert() -> None:
    det = DriftDetector(_accuracy_baseline(), DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    _fill(w, [0.90, 0.90, 0.82, 0.81])  # only 2 in the trailing run
    assert det.evaluate(w, now=_t(20)) is None


def test_margin_widens_tolerance() -> None:
    # Values dip just below ci_low but within the margin — not an alert.
    base = _accuracy_baseline()  # ci_low = 0.86
    w = PerformanceWindow()
    _fill(w, [0.855, 0.852, 0.851])
    assert (
        DriftDetector(base, DriftConfig(sustained_n=3, margin=0.02)).evaluate(w, now=_t(20)) is None
    )
    # With no margin the same run breaches.
    assert (
        DriftDetector(base, DriftConfig(sustained_n=3, margin=0.0)).evaluate(w, now=_t(20))
        is not None
    )


def test_fp_rate_metric_upward_drift_is_adverse() -> None:
    base = CertifiedBaseline(
        vertical_id="aml-v2",
        metric="fp_rate",
        point=0.03,
        ci_low=0.01,
        ci_high=0.05,
        certified_at=_t(0),
    )
    det = DriftDetector(base, DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    _fill(w, [0.03, 0.04, 0.08, 0.09, 0.10])  # fp rising above ci_high=0.05
    alert = det.evaluate(w, now=_t(20))
    assert alert is not None
    assert alert.metric == "fp_rate"
    assert alert.direction == "degradation"
    assert alert.adverse is True


def test_improvement_drift_suppressed_by_default_but_reported_when_enabled() -> None:
    det_default = DriftDetector(_accuracy_baseline(), DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    _fill(w, [0.90, 0.96, 0.97, 0.98])  # sustained ABOVE ci_high=0.94
    assert det_default.evaluate(w, now=_t(20)) is None  # adverse_only default

    det_both = DriftDetector(_accuracy_baseline(), DriftConfig(sustained_n=3, adverse_only=False))
    alert = det_both.evaluate(w, now=_t(20))
    assert alert is not None
    assert alert.direction == "improvement"
    assert alert.adverse is False


def test_too_few_observations_no_alert() -> None:
    det = DriftDetector(_accuracy_baseline(), DriftConfig(sustained_n=3))
    w = PerformanceWindow()
    _fill(w, [0.70, 0.70])  # below CI but fewer than sustained_n
    assert det.evaluate(w, now=_t(20)) is None
