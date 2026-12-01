"""G-C7: post-deployment monitoring of a certified vertical (performance drift +
incident log + ongoing-validation record).

This is the **ongoing counterpart** to :func:`lab.eval.vertical_cert.certify_vertical`.
The certifier answers *"is this vertical deployable right now?"* once, at deploy
time, and freezes a number + a CI into a certificate. This module answers the
question the same regimes ask forever after: *"is the deployed vertical still
behaving the way its certificate says it does?"* It is the compliance-monitoring
layer named in ``docs/research/regulatory-compliance-readiness-2026-07-12.md`` §3
row **G-C7**, closing the stable intersection of

* **EU AI Act Art. 72** — post-market monitoring of high-risk systems,
* **FDA post-market surveillance** — predetermined-change / performance drift,
* **SR 11-7** — ongoing model monitoring + periodic (re)validation.

The four instruments it adds on top of the deploy-time certificate:

1. **:class:`PerformanceWindow`** — a rolling window of the live vertical's
   *verified-channel* metric (the same accuracy / false-positive number the
   certifier gates on, per ADR-066: only the confidently-emitted results, never
   the human-escalated channel). Each observation carries its own timestamp.
2. **:class:`DriftDetector`** — compares a live window against the frozen
   :class:`CertifiedBaseline` (the deploy-time ``certify_vertical`` point + its
   bootstrap CI). It flags a :class:`DriftAlert` only when the live metric moves
   **outside the baseline CI** (optionally past an extra configurable margin) and
   stays there **sustained over N observations** — a single blip does not trip
   it. The alert reports direction (degradation vs improvement), magnitude, and
   the window that triggered it.
3. **:class:`IncidentLog`** — an append-only, attributable log of incidents (a
   drift alert, a re-run leakage-probe failure, an escalation-rate spike, an
   operator-reported issue) with ``open_incident`` / ``update`` / ``close``. It
   writes through an :class:`IncidentSink` Protocol seam so the G-C2
   records-retention WORM sink can back it for tamper-evident retention.
4. **:class:`MonitoringReport`** — the ongoing-validation record for a review
   period: the metric trend, the drift alerts, the open/closed incidents, and
   the single bit the regulator cares about — *is the vertical still inside its
   certified envelope?* This is the artifact EU Art. 72 / FDA post-market / SR
   11-7 periodic review consume.

A real drift **threshold** tuned for a specific vertical is a *pre-registered
decision* (ADR-004) — the operating point at which a sustained excursion is
declared a validation event is a claim about that vertical's tolerable variance,
not a default. This module is the **instrument**, not the threshold: it takes the
baseline, the window, and the config, and computes the predicate.

Pure library. No wall-clock: every operation that needs the current time takes
``now`` as a parameter, exactly like :mod:`lab.platform.records_retention`.
Dependency-free beyond stdlib + pydantic; it does **not** import
:mod:`lab.eval.vertical_cert` (that would invert the workspace DAG) — instead it
consumes the certificate structurally via :meth:`CertifiedBaseline.from_cert_result`,
which duck-types over anything exposing ``metric`` / ``point`` / ``ci_low`` /
``ci_high`` (a :class:`~lab.eval.vertical_cert.VerticalCertResult`).
"""

from __future__ import annotations

import statistics
from collections import deque
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

# The verified-channel metric a vertical is certified on (mirrors
# ``lab.eval.vertical_cert.VerticalCertResult.metric``). ``accuracy`` is
# better-when-higher; ``fp_rate`` is better-when-lower — the adverse drift
# direction flips accordingly.
Metric = Literal["accuracy", "fp_rate"]

# The direction of a drift excursion relative to the certified point.
Direction = Literal["degradation", "improvement"]


# --------------------------------------------------------------------------- #
# The certified baseline (consumed from the deploy-time cert)
# --------------------------------------------------------------------------- #
@runtime_checkable
class CertResultLike(Protocol):
    """Structural view of the fields this module reads from a cert result.

    Any :class:`lab.eval.vertical_cert.VerticalCertResult` satisfies it; declaring
    it structurally keeps lab-observability from importing lab-eval (a DAG
    inversion) while still consuming the real certificate.
    """

    @property
    def metric(self) -> Metric: ...

    @property
    def point(self) -> float: ...

    @property
    def ci_low(self) -> float: ...

    @property
    def ci_high(self) -> float: ...


class CertifiedBaseline(BaseModel):
    """The frozen deploy-time envelope a live vertical is monitored against.

    Snapshot of the ``certify_vertical`` result: the verified-channel metric, its
    point estimate, and the bootstrap CI that the certificate promised "in
    writing." Drift is defined *relative to this*, so it is captured once at
    certification and never recomputed from live data.
    """

    model_config = ConfigDict(frozen=True)

    vertical_id: str = Field(..., min_length=1)
    metric: Metric
    point: float
    ci_low: float
    ci_high: float
    certified_at: datetime
    k: int | None = None
    n_seeds: int | None = None

    @classmethod
    def from_cert_result(
        cls,
        result: CertResultLike,
        *,
        vertical_id: str,
        certified_at: datetime,
        k: int | None = None,
        n_seeds: int | None = None,
    ) -> CertifiedBaseline:
        """Freeze a :class:`~lab.eval.vertical_cert.VerticalCertResult` into a baseline.

        Reads only the structural :class:`CertResultLike` fields, so no
        lab-eval import is incurred; pass ``vertical_id`` + the certification
        timestamp (the cert result itself carries neither).
        """
        return cls(
            vertical_id=vertical_id,
            metric=result.metric,
            point=result.point,
            ci_low=result.ci_low,
            ci_high=result.ci_high,
            certified_at=certified_at,
            k=k,
            n_seeds=n_seeds,
        )

    def excursion_direction(self, value: float) -> Direction | None:
        """Classify a single metric value against the certified CI.

        Returns ``"degradation"`` if the value is worse than the CI edge in the
        adverse direction, ``"improvement"`` if it is better than the CI edge in
        the beneficial direction, or ``None`` if it sits inside the CI. For
        ``accuracy`` low-is-bad; for ``fp_rate`` high-is-bad.
        """
        if self.metric == "accuracy":
            if value < self.ci_low:
                return "degradation"
            if value > self.ci_high:
                return "improvement"
            return None
        # fp_rate: higher is worse.
        if value > self.ci_high:
            return "degradation"
        if value < self.ci_low:
            return "improvement"
        return None


# --------------------------------------------------------------------------- #
# Rolling performance window
# --------------------------------------------------------------------------- #
class Observation(BaseModel):
    """One live verified-channel metric observation, with its own timestamp.

    ``value`` is the metric (accuracy or fp_rate) measured over a monitoring
    interval; ``n`` is the assessable sample size behind it (optional, carried for
    weighting / power context, not used by the drift predicate).
    """

    model_config = ConfigDict(frozen=True)

    value: float
    ts: datetime
    n: int | None = None


class TrendSummary(BaseModel):
    """Descriptive trend over a window: count, central tendency, endpoints, slope."""

    model_config = ConfigDict(frozen=True)

    n_obs: int
    mean: float | None
    first: float | None
    last: float | None
    minimum: float | None
    maximum: float | None
    slope_per_obs: float | None


class PerformanceWindow:
    """A rolling window of a live vertical's verified-channel metric observations.

    Bounded by ``maxlen`` (oldest observations fall off), it is the raw material
    the :class:`DriftDetector` compares against the baseline and the
    :class:`MonitoringReport` summarizes as a trend. Timestamps are supplied by
    the caller (``add``) — the window never reads a clock.
    """

    def __init__(self, maxlen: int = 128) -> None:
        if maxlen < 1:
            raise ValueError("maxlen must be >= 1")
        self._maxlen = maxlen
        self._obs: deque[Observation] = deque(maxlen=maxlen)

    @property
    def maxlen(self) -> int:
        return self._maxlen

    def add(self, value: float, ts: datetime, *, n: int | None = None) -> Observation:
        """Append one observation (value + its timestamp); return it."""
        obs = Observation(value=value, ts=ts, n=n)
        self._obs.append(obs)
        return obs

    def extend(self, observations: Iterable[Observation]) -> None:
        """Append pre-built observations in order."""
        for obs in observations:
            self._obs.append(obs)

    def observations(self) -> tuple[Observation, ...]:
        """All observations currently in the window, oldest first."""
        return tuple(self._obs)

    def latest(self, n: int) -> tuple[Observation, ...]:
        """The most recent ``n`` observations (fewer if the window is shorter)."""
        if n <= 0:
            return ()
        obs = tuple(self._obs)
        return obs[-n:]

    def __len__(self) -> int:
        return len(self._obs)

    def __iter__(self) -> Iterator[Observation]:
        return iter(self._obs)

    def trend(self) -> TrendSummary:
        """Descriptive trend over the window (slope via least squares on obs index)."""
        obs = tuple(self._obs)
        if not obs:
            return TrendSummary(
                n_obs=0,
                mean=None,
                first=None,
                last=None,
                minimum=None,
                maximum=None,
                slope_per_obs=None,
            )
        values = [o.value for o in obs]
        return TrendSummary(
            n_obs=len(values),
            mean=statistics.fmean(values),
            first=values[0],
            last=values[-1],
            minimum=min(values),
            maximum=max(values),
            slope_per_obs=_least_squares_slope(values),
        )


def _least_squares_slope(values: list[float]) -> float:
    """Slope of the best-fit line of ``values`` against their index (0..n-1).

    Returns ``0.0`` for fewer than two points or a degenerate (flat) x — a
    direction-agnostic descriptor, not a hypothesis test.
    """
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    mean_x = (n - 1) / 2.0
    mean_y = statistics.fmean(values)
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values, strict=True))
    den = sum((x - mean_x) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return num / den


# --------------------------------------------------------------------------- #
# Drift detection
# --------------------------------------------------------------------------- #
class DriftConfig(BaseModel):
    """When a sustained excursion outside the certified envelope becomes an alert.

    ``sustained_n`` is the "not a single blip" gate: the last ``sustained_n``
    observations must *all* sit outside the envelope in the same direction.
    ``margin`` is the configurable threshold beyond the CI edge — an excursion
    must exceed the CI edge by at least ``margin`` to count, so a vertical with
    known benign jitter can widen its tolerance (a pre-registered choice).
    ``adverse_only`` restricts alerting to the degradation direction (the default
    compliance posture); set it ``False`` to also flag sustained *improvement*
    drift, which SR 11-7 still treats as a model-changed event worth recording.
    """

    model_config = ConfigDict(frozen=True)

    sustained_n: int = Field(default=3, ge=1)
    margin: float = Field(default=0.0, ge=0.0)
    adverse_only: bool = True


class DriftAlert(BaseModel):
    """A sustained drift excursion of a live vertical outside its certified CI.

    Reports the ``direction`` (degradation vs improvement), the ``magnitude``
    (absolute distance of the live mean from the certified point), and the exact
    ``window`` of observations that triggered it, so the alert is actionable and
    reproducible.
    """

    model_config = ConfigDict(frozen=True)

    vertical_id: str
    metric: Metric
    direction: Direction
    adverse: bool
    baseline_point: float
    baseline_ci_low: float
    baseline_ci_high: float
    bound: float = Field(..., description="The envelope edge the run breached (CI edge + margin).")
    live_mean: float = Field(..., description="Mean metric over the sustained run.")
    magnitude: float = Field(..., description="abs(live_mean - baseline_point).")
    n_sustained: int
    window: tuple[Observation, ...]
    window_start: datetime
    window_end: datetime
    detected_at: datetime


class DriftDetector:
    """Compare a live :class:`PerformanceWindow` against a :class:`CertifiedBaseline`.

    Holds the frozen baseline + a :class:`DriftConfig`. :meth:`evaluate` returns a
    :class:`DriftAlert` iff the trailing ``sustained_n`` observations all breach
    the certified envelope in the same direction (past the optional ``margin``) —
    otherwise ``None``. A single outlier that the window subsequently recovers
    from never trips it, because the *trailing run* must be unbroken.
    """

    def __init__(self, baseline: CertifiedBaseline, config: DriftConfig | None = None) -> None:
        self._baseline = baseline
        self._config = config if config is not None else DriftConfig()

    @property
    def baseline(self) -> CertifiedBaseline:
        return self._baseline

    @property
    def config(self) -> DriftConfig:
        return self._config

    def _adverse_bound(self) -> float:
        """The envelope edge in the adverse direction, widened by the margin."""
        base = self._baseline
        if base.metric == "accuracy":
            return base.ci_low - self._config.margin  # must drop below this
        return base.ci_high + self._config.margin  # fp: must rise above this

    def _beneficial_bound(self) -> float:
        base = self._baseline
        if base.metric == "accuracy":
            return base.ci_high + self._config.margin
        return base.ci_low - self._config.margin

    def _breach_direction(self, value: float) -> Direction | None:
        """Does ``value`` breach the (margin-widened) envelope, and which way?"""
        base = self._baseline
        if base.metric == "accuracy":
            if value < self._adverse_bound():
                return "degradation"
            if value > self._beneficial_bound():
                return "improvement"
            return None
        # fp_rate
        if value > self._adverse_bound():
            return "degradation"
        if value < self._beneficial_bound():
            return "improvement"
        return None

    def evaluate(self, window: PerformanceWindow, *, now: datetime) -> DriftAlert | None:
        """Return a :class:`DriftAlert` if drift is sustained over the trailing run.

        The trailing observations are scanned newest-first; the run ends at the
        first observation that is *inside* the envelope or *reverses* direction.
        If that unbroken run reaches ``sustained_n`` (and, when ``adverse_only``,
        is a degradation), an alert is raised over exactly that run.
        """
        obs = window.observations()
        if len(obs) < self._config.sustained_n:
            return None

        # Longest unbroken trailing run of same-direction breaches.
        run_dir: Direction | None = None
        run: list[Observation] = []
        for o in reversed(obs):
            d = self._breach_direction(o.value)
            if d is None:
                break
            if run_dir is None:
                run_dir = d
            elif d != run_dir:
                break
            run.append(o)
        run.reverse()

        if run_dir is None or len(run) < self._config.sustained_n:
            return None
        adverse = run_dir == "degradation"
        if self._config.adverse_only and not adverse:
            return None

        base = self._baseline
        live_mean = statistics.fmean(o.value for o in run)
        bound = self._adverse_bound() if adverse else self._beneficial_bound()
        return DriftAlert(
            vertical_id=base.vertical_id,
            metric=base.metric,
            direction=run_dir,
            adverse=adverse,
            baseline_point=base.point,
            baseline_ci_low=base.ci_low,
            baseline_ci_high=base.ci_high,
            bound=bound,
            live_mean=live_mean,
            magnitude=abs(live_mean - base.point),
            n_sustained=len(run),
            window=tuple(run),
            window_start=run[0].ts,
            window_end=run[-1].ts,
            detected_at=now,
        )


# --------------------------------------------------------------------------- #
# Incident log
# --------------------------------------------------------------------------- #
class IncidentKind(StrEnum):
    """What raised an incident (the four G-C7 sources)."""

    DRIFT_ALERT = "drift_alert"
    LEAKAGE_PROBE_FAILURE = "leakage_probe_failure"
    ESCALATION_RATE_SPIKE = "escalation_rate_spike"
    OPERATOR_REPORTED = "operator_reported"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class IncidentStatus(StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    CLOSED = "closed"


class IncidentEvent(BaseModel):
    """One append-only event in an incident's life: open / update / close.

    Attributable (``actor`` + ``ts``) per 21 CFR Part 11 / SR 11-7 audit-trail
    expectations. The full incident state is the fold of its events, so the log is
    genuinely append-only — nothing is ever mutated in place.
    """

    model_config = ConfigDict(frozen=True)

    incident_id: str
    seq: int
    action: Literal["open", "update", "close"]
    ts: datetime
    actor: str
    status: IncidentStatus
    note: str = ""
    # Set only on the opening event.
    kind: IncidentKind | None = None
    severity: Severity | None = None
    title: str | None = None
    vertical_id: str | None = None


class Incident(BaseModel):
    """The current folded state of one incident (reconstructed from its events)."""

    model_config = ConfigDict(frozen=True)

    incident_id: str
    vertical_id: str
    kind: IncidentKind
    title: str
    severity: Severity
    status: IncidentStatus
    opened_at: datetime
    opened_by: str
    detail: str
    events: tuple[IncidentEvent, ...]
    closed_at: datetime | None = None
    resolution: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status != IncidentStatus.CLOSED


@runtime_checkable
class IncidentSink(Protocol):
    """Append-only sink seam for incident events.

    The default :class:`ListIncidentSink` keeps them in memory; a WORM-backed
    implementation (wrapping the G-C2 ``lab.platform.records_retention`` chain)
    plugs in here to give incident history the same tamper-evident retention as
    the provenance log. The seam is intentionally narrow: append + iterate.
    """

    def append(self, event: IncidentEvent) -> None: ...

    def events(self) -> tuple[IncidentEvent, ...]: ...


class ListIncidentSink:
    """Default in-memory, append-only :class:`IncidentSink`."""

    def __init__(self) -> None:
        self._events: list[IncidentEvent] = []

    def append(self, event: IncidentEvent) -> None:
        self._events.append(event)

    def events(self) -> tuple[IncidentEvent, ...]:
        return tuple(self._events)


def _fold_incident(events: list[IncidentEvent]) -> Incident:
    """Reconstruct an :class:`Incident`'s current state from its ordered events."""
    opening = events[0]
    assert opening.action == "open"
    assert opening.kind is not None
    assert opening.severity is not None
    status = opening.status
    severity = opening.severity
    closed_at: datetime | None = None
    resolution: str | None = None
    for ev in events[1:]:
        status = ev.status
        if ev.severity is not None:
            severity = ev.severity
        if ev.action == "close":
            closed_at = ev.ts
            resolution = ev.note
    return Incident(
        incident_id=opening.incident_id,
        vertical_id=opening.vertical_id or "",
        kind=opening.kind,
        title=opening.title or "",
        severity=severity,
        status=status,
        opened_at=opening.ts,
        opened_by=opening.actor,
        detail=opening.note,
        events=tuple(events),
        closed_at=closed_at,
        resolution=resolution,
    )


class IncidentLog:
    """Append-only, attributable incident log with open / update / close.

    Every operation appends an :class:`IncidentEvent` through the
    :class:`IncidentSink` seam; the current state of any incident is the fold of
    its events, so no record is ever rewritten. ``incident_id`` is caller-supplied
    (an idempotency key) and must be unique per open.
    """

    def __init__(self, sink: IncidentSink | None = None) -> None:
        self._sink: IncidentSink = sink if sink is not None else ListIncidentSink()
        # Live in-memory index of event streams, rebuilt from any pre-populated sink.
        self._streams: dict[str, list[IncidentEvent]] = {}
        for ev in self._sink.events():
            self._streams.setdefault(ev.incident_id, []).append(ev)

    def open_incident(
        self,
        incident_id: str,
        *,
        kind: IncidentKind,
        title: str,
        severity: Severity,
        actor: str,
        now: datetime,
        vertical_id: str,
        detail: str = "",
        status: IncidentStatus = IncidentStatus.OPEN,
    ) -> Incident:
        """Open a new incident; raises if ``incident_id`` already exists."""
        if incident_id in self._streams:
            raise ValueError(f"incident {incident_id!r} already open")
        event = IncidentEvent(
            incident_id=incident_id,
            seq=0,
            action="open",
            ts=now,
            actor=actor,
            status=status,
            note=detail,
            kind=kind,
            severity=severity,
            title=title,
            vertical_id=vertical_id,
        )
        self._append(event)
        return self.get(incident_id)

    def update(
        self,
        incident_id: str,
        *,
        actor: str,
        now: datetime,
        note: str,
        status: IncidentStatus | None = None,
        severity: Severity | None = None,
    ) -> Incident:
        """Append an update event; keeps the prior status unless ``status`` is given."""
        stream = self._require(incident_id)
        if stream[-1].action == "close":
            raise ValueError(f"incident {incident_id!r} is closed")
        new_status = status if status is not None else stream[-1].status
        event = IncidentEvent(
            incident_id=incident_id,
            seq=len(stream),
            action="update",
            ts=now,
            actor=actor,
            status=new_status,
            note=note,
            severity=severity,
        )
        self._append(event)
        return self.get(incident_id)

    def close(
        self,
        incident_id: str,
        *,
        actor: str,
        now: datetime,
        resolution: str,
    ) -> Incident:
        """Append a terminal close event with a resolution note."""
        stream = self._require(incident_id)
        if stream[-1].action == "close":
            raise ValueError(f"incident {incident_id!r} already closed")
        event = IncidentEvent(
            incident_id=incident_id,
            seq=len(stream),
            action="close",
            ts=now,
            actor=actor,
            status=IncidentStatus.CLOSED,
            note=resolution,
        )
        self._append(event)
        return self.get(incident_id)

    def get(self, incident_id: str) -> Incident:
        return _fold_incident(self._require(incident_id))

    def incidents(self) -> tuple[Incident, ...]:
        """All incidents, ordered by their opening timestamp."""
        folded = [_fold_incident(s) for s in self._streams.values()]
        folded.sort(key=lambda inc: inc.opened_at)
        return tuple(folded)

    def open_incidents(self) -> tuple[Incident, ...]:
        return tuple(inc for inc in self.incidents() if inc.is_open)

    def events(self) -> tuple[IncidentEvent, ...]:
        """The full append-only event stream (as persisted by the sink)."""
        return self._sink.events()

    # -- internal ----------------------------------------------------------

    def _append(self, event: IncidentEvent) -> None:
        self._sink.append(event)
        self._streams.setdefault(event.incident_id, []).append(event)

    def _require(self, incident_id: str) -> list[IncidentEvent]:
        stream = self._streams.get(incident_id)
        if stream is None:
            raise KeyError(f"no incident {incident_id!r}")
        return stream


# --------------------------------------------------------------------------- #
# Ongoing-validation record
# --------------------------------------------------------------------------- #
class MonitoringReport(BaseModel):
    """The ongoing-validation record for a review period (EU Art. 72 / FDA / SR 11-7).

    Assembles, for one vertical over one period: the frozen baseline, the live
    metric trend, every drift alert, the open/closed incidents, and the single
    load-bearing bit — ``within_certified_envelope`` — with human-legible
    ``reasons``. This is the artifact a periodic review or an audit consumes; it
    makes no claim the underlying instruments did not measure.
    """

    model_config = ConfigDict(frozen=True)

    vertical_id: str
    baseline: CertifiedBaseline
    period_start: datetime
    period_end: datetime
    generated_at: datetime
    n_observations: int
    trend: TrendSummary
    drift_alerts: list[DriftAlert] = Field(default_factory=list)
    open_incidents: list[Incident] = Field(default_factory=list)
    closed_incidents: list[Incident] = Field(default_factory=list)
    within_certified_envelope: bool
    reasons: list[str] = Field(default_factory=list)


def build_monitoring_report(
    baseline: CertifiedBaseline,
    window: PerformanceWindow,
    detector: DriftDetector,
    incident_log: IncidentLog,
    *,
    period_start: datetime,
    period_end: datetime,
    now: datetime,
) -> MonitoringReport:
    """Assemble the ongoing-validation record for one vertical over one period.

    The vertical is judged **within its certified envelope** iff there is no
    adverse drift alert on the current window AND no *open* incident of ``high``
    or ``critical`` severity. Everything the verdict rests on is spelled out in
    ``reasons`` — an improvement-direction drift or a low/medium open incident is
    reported but does not, by itself, break the envelope.
    """
    trend = window.trend()

    alert = detector.evaluate(window, now=now)
    drift_alerts = [alert] if alert is not None else []

    def _in_period(inc: Incident) -> bool:
        return period_start <= inc.opened_at <= period_end or (
            inc.closed_at is not None and period_start <= inc.closed_at <= period_end
        )

    open_incidents = [inc for inc in incident_log.incidents() if inc.is_open and _in_period(inc)]
    closed_incidents = [
        inc for inc in incident_log.incidents() if not inc.is_open and _in_period(inc)
    ]

    reasons: list[str] = []
    adverse_drift = [a for a in drift_alerts if a.adverse]
    blocking_incidents = [
        inc for inc in open_incidents if inc.severity in (Severity.HIGH, Severity.CRITICAL)
    ]

    for a in adverse_drift:
        reasons.append(
            f"ADVERSE DRIFT: {a.metric} {a.direction} — live mean {a.live_mean:.3f} vs "
            f"certified {a.baseline_point:.3f} "
            f"(CI [{a.baseline_ci_low:.3f}, {a.baseline_ci_high:.3f}]), "
            f"sustained over {a.n_sustained} obs; magnitude {a.magnitude:.3f}"
        )
    for a in drift_alerts:
        if not a.adverse:
            reasons.append(
                f"drift (improvement, non-blocking): {a.metric} live mean {a.live_mean:.3f} "
                f"above certified envelope, sustained over {a.n_sustained} obs"
            )
    for inc in blocking_incidents:
        reasons.append(
            f"OPEN {inc.severity.value.upper()} incident {inc.incident_id} "
            f"({inc.kind.value}): {inc.title}"
        )
    for inc in open_incidents:
        if inc not in blocking_incidents:
            reasons.append(
                f"open {inc.severity.value} incident {inc.incident_id} "
                f"({inc.kind.value}, non-blocking): {inc.title}"
            )

    within = not adverse_drift and not blocking_incidents
    if within:
        reasons.append(
            f"within certified envelope: no adverse drift, no open high/critical incident "
            f"({trend.n_obs} obs, mean "
            f"{trend.mean:.3f})"
            if trend.mean is not None
            else "within certified envelope (no obs)"
        )

    return MonitoringReport(
        vertical_id=baseline.vertical_id,
        baseline=baseline,
        period_start=period_start,
        period_end=period_end,
        generated_at=now,
        n_observations=len(window),
        trend=trend,
        drift_alerts=drift_alerts,
        open_incidents=open_incidents,
        closed_incidents=closed_incidents,
        within_certified_envelope=within,
        reasons=reasons,
    )


__all__ = [
    "CertResultLike",
    "CertifiedBaseline",
    "Direction",
    "DriftAlert",
    "DriftConfig",
    "DriftDetector",
    "Incident",
    "IncidentEvent",
    "IncidentKind",
    "IncidentLog",
    "IncidentSink",
    "IncidentStatus",
    "ListIncidentSink",
    "Metric",
    "MonitoringReport",
    "Observation",
    "PerformanceWindow",
    "Severity",
    "TrendSummary",
    "build_monitoring_report",
]
