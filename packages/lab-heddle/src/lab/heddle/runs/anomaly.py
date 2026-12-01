"""Anomaly alerting over a deployed agent's durable trace + cost (Wave-4
assurance, roadmap §48 — *anomaly-alert*).

A deployed Bundle serves real requests; each request→response cycle is a durable
:class:`~lab.heddle.runs.interaction.InteractionRecord` on the run's append-only
event log. The sentinel (:mod:`lab.heddle.runs.sentinel`) already watches for the
*coarse* attention conditions — budget trip, stall, error, pending confirmation —
and the online-eval monitor (:mod:`lab.heddle.runs.online_eval`) watches *quality*.
This module adds the three behavioural anomalies §48 names — a **loop** (repeated
identical tool calls / no progress), a **cost spike** (this interaction's cost
jumps vs the run's baseline), and **unusual tool use** (a tool the agent rarely or
never uses, or a sudden burst of one) — and raises each through the SAME alert
seam every other assurance monitor already uses.

It is deliberately NOT a new alert system. Detection is pure functions over the
trace read-model; delivery is an injected :class:`~lab.heddle.runs.alerts.Notifier`
(the ``(kind, run_id, message) -> delivered_channels`` seam), fired under plain
string kinds — exactly the posture :mod:`lab.heddle.runs.online_eval` takes with its
``"quality"`` kind, so the frozen :class:`~lab.heddle.runs.alerts.AlertKind` enum is
untouched and one notifier config drives every heddle alert.

The load-bearing property is **off-band / non-blocking** (the online-eval
guarantee, applied to anomaly detection): :meth:`AnomalyMonitor.process_run`
consumes the READ interface (``replay(run_id) -> list[Event]``) *after* the serve
loop has durably committed the interaction. It NEVER appends to the served run's
log — :class:`AnomalyScan` carries the before/after event count so a caller can
assert the live path was untouched, and the test does.

Composition, not duplication:

* **loop** + **unusual-tool** read the trace via
  :func:`lab.heddle.runs.interaction.interactions_for_run` — the same projection
  cost-dash and online-eval consume.
* **cost spike** folds through :func:`lab.heddle.runs.cost_dash.summarize_interactions`
  (per-interaction group) — the exact-vs-estimated cost arithmetic lives in ONE
  place (its ``TokenTally``), so an anomaly's cost figure can never disagree with a
  cost-dash panel or a sentinel budget trip. This module adds only the time-series
  baseline comparison around that shared aggregation.

DAG (ADR-017): this lives in ``lab.heddle`` — the TOP of the package DAG — and
imports only sideways within ``lab.heddle`` (interaction, cost_dash) and, in the
CLI, the alerts + store seams. It never imports upward.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from statistics import fmean
from typing import TYPE_CHECKING, Any, Protocol

import typer
from lab.heddle.runs.cost_dash import summarize_interactions
from lab.heddle.runs.interaction import InteractionRecord, ToolCall, interactions_for_run

if TYPE_CHECKING:
    from lab.heddle.runs.events import Event

logger = logging.getLogger(__name__)

#: The alert-delivery seam: ``(kind, run_id, message) -> delivered_channels``. A real
#: :class:`~lab.heddle.runs.alerts.Notifier` satisfies this structurally (its ``__call__``
#: is ``(AlertKind | str, str, str) -> list[str]``), so the monitor accepts one directly;
#: a test injects a recording callable of the same shape. Kept a plain ``Callable`` so this
#: module takes no import edge on :mod:`lab.heddle.runs.alerts` just to type the seam —
#: exactly how :mod:`lab.heddle.runs.online_eval` types its ``AlertSink``.
AlertSink = Callable[[str, str, str], "list[str]"]

#: The anomaly alert kinds. Passed as plain strings to
#: :func:`lab.heddle.runs.alerts.notify` (whose ``kind`` accepts ``AlertKind | str`` and
#: whose urgency/voice maps ``.get`` with a fallback), so the frozen ``AlertKind`` enum is
#: left untouched — the same choice :mod:`lab.heddle.runs.online_eval` makes for ``"quality"``.
LOOP_ALERT_KIND = "anomaly-loop"
COST_SPIKE_ALERT_KIND = "anomaly-cost-spike"
UNUSUAL_TOOL_ALERT_KIND = "anomaly-tool"


# --------------------------------------------------------------------------- #
# Read interface — the OFF-BAND, read-only view the monitor consumes
# --------------------------------------------------------------------------- #


class InteractionSource(Protocol):
    """Structural read handle the monitor consumes — ``replay(run_id) -> list[Event]``.

    Declared here (not imported) so this module's off-band contract is legible on its
    own: the monitor is handed the READ half of a store (which the Postgres
    :class:`~lab.heddle.runs.store.EventStore` and the in-memory test store both satisfy)
    with NO ``append_event`` — the non-blocking guarantee is enforced by the type it
    accepts, not just by convention. The same ``Protocol`` posture
    :mod:`lab.heddle.runs.online_eval` takes for its off-band read interface.
    """

    def replay(self, run_id: str) -> list[Event]: ...


# --------------------------------------------------------------------------- #
# Config + anomaly value object
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class AnomalyConfig:
    """Tunable thresholds for the three detectors. Every knob has a safe default.

    LOOP — ``loop_min_repeats`` consecutive identical (tool, args) calls within one
    interaction is a loop (no progress).

    COST SPIKE — the most recent interaction is a spike when its cost is
    ``cost_spike_factor``x the mean of the run's prior interactions AND at least
    ``cost_min_usd`` in absolute terms (a floor, so a jump from a fraction of a cent
    never trips), given at least ``cost_baseline_min`` prior interactions to average.

    UNUSUAL TOOL — over the run's history (all interactions but the most recent as the
    baseline), a tool in the most recent interaction is unusual when it is either
    NOVEL (never in the baseline, used ``tool_novel_min``+ times now) or a BURST (used
    ``tool_burst_min``+ times AND ``tool_burst_factor``x its expected share of the
    recent interaction's tool calls). A baseline of at least ``tool_baseline_min`` tool
    calls is required before either judgement is made.
    """

    loop_min_repeats: int = 3

    cost_spike_factor: float = 3.0
    cost_min_usd: float = 0.01
    cost_baseline_min: int = 3

    tool_novel_min: int = 3
    tool_burst_min: int = 5
    tool_burst_factor: float = 3.0
    tool_baseline_min: int = 3


@dataclass(frozen=True)
class Anomaly:
    """One detected anomaly — the descriptor the monitor fires / returns.

    ``kind`` is the plain-string alert kind (one of the module's ``*_ALERT_KIND``
    constants); ``message`` is the human-readable line delivered to the notifier.
    ``interaction_id`` / ``tool`` are populated when the anomaly is scoped to one.
    """

    kind: str
    run_id: str
    message: str
    interaction_id: str | None = None
    tool: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "run_id": self.run_id,
            "message": self.message,
            "interaction_id": self.interaction_id,
            "tool": self.tool,
            "detail": self.detail,
        }


# --------------------------------------------------------------------------- #
# Detectors — pure functions over the trace read-model
# --------------------------------------------------------------------------- #


def _canonical_args(args: dict[str, Any]) -> str:
    """A stable string key for a tool call's args (order-independent)."""
    try:
        return json.dumps(args, sort_keys=True, default=str)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return repr(sorted(args.items()))


def _max_consecutive_repeat(tool_calls: Sequence[ToolCall]) -> tuple[int, ToolCall | None]:
    """The longest run of consecutive identical (tool, args) calls, and one such call."""
    best = 0
    best_call: ToolCall | None = None
    cur = 0
    prev_key: tuple[str, str] | None = None
    cur_call: ToolCall | None = None
    for call in tool_calls:
        key = (call.tool, _canonical_args(call.args))
        if key == prev_key:
            cur += 1
        else:
            cur = 1
            cur_call = call
            prev_key = key
        if cur > best:
            best = cur
            best_call = cur_call
    return best, best_call


def detect_loops(
    records: Sequence[InteractionRecord], config: AnomalyConfig, *, run_id: str
) -> list[Anomaly]:
    """Flag interactions that repeat an identical tool call with no progress.

    A loop is ``config.loop_min_repeats`` or more CONSECUTIVE identical (tool, args)
    calls within one interaction — the cleanest "the agent is stuck" signal. One
    anomaly per looping interaction (its longest streak)."""
    anomalies: list[Anomaly] = []
    for rec in records:
        streak, call = _max_consecutive_repeat(rec.tool_calls)
        if streak >= config.loop_min_repeats and call is not None:
            anomalies.append(
                Anomaly(
                    kind=LOOP_ALERT_KIND,
                    run_id=run_id,
                    interaction_id=rec.interaction_id,
                    tool=call.tool,
                    message=(
                        f"loop: tool {call.tool!r} called {streak} times consecutively with "
                        f"identical args in interaction {rec.interaction_id} (no progress)"
                    ),
                    detail={"streak": streak, "tool": call.tool},
                )
            )
    return anomalies


def detect_cost_spikes(
    records: Sequence[InteractionRecord], config: AnomalyConfig, *, run_id: str
) -> list[Anomaly]:
    """Flag the most recent interaction when its cost spikes vs the run's baseline.

    Folds per-interaction cost through
    :func:`lab.heddle.runs.cost_dash.summarize_interactions` (the shared exact-vs-estimated
    cost accumulator), orders interactions chronologically (``records`` are already in
    start order), and compares the latest interaction's cost against the mean of the
    prior ones. A spike needs ``config.cost_spike_factor``x the baseline mean AND at
    least ``config.cost_min_usd`` absolute (the floor), over ``config.cost_baseline_min``+
    prior interactions."""
    recs = list(records)
    if len(recs) < config.cost_baseline_min + 1:
        return []
    summary = summarize_interactions(recs, group_by="interaction")
    cost_by_iid = {g.key: g.cost_usd for g in summary.groups}
    # `records` come from interactions_for_run in START order → chronological already.
    series = [(r.interaction_id, cost_by_iid.get(r.interaction_id, 0.0)) for r in recs]
    *baseline, (cur_iid, cur_cost) = series
    baseline_costs = [c for _, c in baseline]
    if len(baseline_costs) < config.cost_baseline_min:
        return []
    if cur_cost < config.cost_min_usd:
        return []
    base_mean = fmean(baseline_costs)
    # base_mean == 0 (the run had been spending ~nothing) → any real spend above the
    # floor is a spike; treat the ratio as unbounded for the message.
    spiked = cur_cost > config.cost_spike_factor * base_mean if base_mean > 0 else True
    if not spiked:
        return []
    ratio_str = f"{cur_cost / base_mean:.1f}x" if base_mean > 0 else "infx"
    return [
        Anomaly(
            kind=COST_SPIKE_ALERT_KIND,
            run_id=run_id,
            interaction_id=cur_iid,
            message=(
                f"cost spike: interaction {cur_iid} cost ${cur_cost:.4f} is {ratio_str} the "
                f"baseline mean ${base_mean:.4f} over {len(baseline_costs)} prior interactions"
            ),
            detail={
                "cost_usd": cur_cost,
                "baseline_mean_usd": base_mean,
                "baseline_n": len(baseline_costs),
            },
        )
    ]


def detect_unusual_tools(
    records: Sequence[InteractionRecord], config: AnomalyConfig, *, run_id: str
) -> list[Anomaly]:
    """Flag a tool the agent rarely/never uses, or a sudden burst of one.

    Splits the run into a BASELINE (every interaction but the most recent) and the
    most recent interaction, both taken from the chronological ``records``. A tool in
    the recent interaction is unusual when it is NOVEL (absent from a non-trivial
    baseline, used ``config.tool_novel_min``+ times now) or a BURST (used
    ``config.tool_burst_min``+ times AND above ``config.tool_burst_factor``x its
    expected share of the recent interaction's tool calls). One anomaly per unusual
    tool."""
    recs = list(records)
    if len(recs) < 2:
        return []
    *baseline, recent = recs
    base = Counter(t.tool for r in baseline for t in r.tool_calls)
    base_total = sum(base.values())
    if base_total < config.tool_baseline_min:
        return []
    recent_counts = Counter(t.tool for t in recent.tool_calls)
    recent_total = sum(recent_counts.values())
    if recent_total == 0:
        return []

    anomalies: list[Anomaly] = []
    for tool, count in sorted(recent_counts.items()):
        if base[tool] == 0:
            if count >= config.tool_novel_min:
                anomalies.append(
                    Anomaly(
                        kind=UNUSUAL_TOOL_ALERT_KIND,
                        run_id=run_id,
                        interaction_id=recent.interaction_id,
                        tool=tool,
                        message=(
                            f"unusual tool: {tool!r} used {count}x in interaction "
                            f"{recent.interaction_id} but never in the prior {len(baseline)} "
                            f"interactions (novel tool)"
                        ),
                        detail={"count": count, "baseline_count": 0, "novel": True},
                    )
                )
            continue
        expected = base[tool] / base_total * recent_total
        if (
            count >= config.tool_burst_min
            and expected > 0
            and count > config.tool_burst_factor * (expected)
        ):
            anomalies.append(
                Anomaly(
                    kind=UNUSUAL_TOOL_ALERT_KIND,
                    run_id=run_id,
                    interaction_id=recent.interaction_id,
                    tool=tool,
                    message=(
                        f"unusual tool: {tool!r} used {count}x in interaction "
                        f"{recent.interaction_id}, {count / expected:.1f}x its baseline rate "
                        f"(burst)"
                    ),
                    detail={"count": count, "expected": expected, "burst": True},
                )
            )
    return anomalies


# --------------------------------------------------------------------------- #
# The monitor — off-band scan + alert emission through the existing notifier
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class AnomalyScan:
    """The outcome of one anomaly scan — the anomalies plus the non-blocking proof.

    ``events_before`` / ``events_after`` are the served run's event count immediately
    before and after the scan. They are EQUAL by construction (the monitor only reads);
    a caller asserts it to prove the live path was untouched."""

    run_id: str
    n_interactions: int
    anomalies: tuple[Anomaly, ...]
    events_before: int = 0
    events_after: int = 0

    @property
    def live_path_untouched(self) -> bool:
        return self.events_before == self.events_after


class AnomalyMonitor:
    """Watch a deployed agent's trace + cost off-band and raise behavioural anomalies.

    Constructed with an :class:`AnomalyConfig` and an optional
    :class:`~lab.heddle.runs.alerts.Notifier` (each anomaly is fired through it under its
    plain-string kind; with no notifier the anomalies are returned for the caller to
    route). Delivery reuses the existing alerts seam verbatim — this module owns the
    detectors, NOT a second notifier."""

    def __init__(self, config: AnomalyConfig, *, notifier: AlertSink | None = None) -> None:
        self.config = config
        self.notifier = notifier

    def scan_records(self, records: Sequence[InteractionRecord], run_id: str) -> AnomalyScan:
        """Run all three detectors over already-projected ``records`` and fire alerts.

        The pure core: a caller with records in hand (e.g. gathered across runs for a
        cross-run cost baseline) drives detection directly. :meth:`process_run` wraps
        this with the off-band read + non-blocking proof."""
        anomalies: list[Anomaly] = []
        anomalies.extend(detect_loops(records, self.config, run_id=run_id))
        anomalies.extend(detect_cost_spikes(records, self.config, run_id=run_id))
        anomalies.extend(detect_unusual_tools(records, self.config, run_id=run_id))
        for anomaly in anomalies:
            self._fire(anomaly)
        return AnomalyScan(
            run_id=run_id,
            n_interactions=len(records),
            anomalies=tuple(anomalies),
        )

    def process_run(self, source: InteractionSource, run_id: str) -> AnomalyScan:
        """Scan ``run_id``'s interactions OFF-BAND — read the durable log, never write.

        Reads via ``source.replay`` (the read-only interface — no write handle is held),
        projects the interactions, scans them, and re-reads to PROVE the pass appended
        nothing to the served run's log (``events_before == events_after``)."""
        events = source.replay(run_id)
        events_before = len(events)
        records = interactions_for_run(events)
        scan = self.scan_records(records, run_id)
        events_after = len(source.replay(run_id))
        return replace(scan, events_before=events_before, events_after=events_after)

    def _fire(self, anomaly: Anomaly) -> None:
        if self.notifier is None:
            return
        try:
            self.notifier(anomaly.kind, anomaly.run_id, anomaly.message)
        except Exception:  # a notifier must never crash the scan
            logger.warning("anomaly: alert delivery failed for %s", anomaly.kind, exc_info=True)


# --------------------------------------------------------------------------- #
# CLI — mounted onto the heddle app via register() (the fork.py seam)
# --------------------------------------------------------------------------- #


def register(app: typer.Typer) -> None:
    """Mount ``heddle anomaly scan`` on ``app`` (call from cli.py)."""
    anomaly_app = typer.Typer(
        no_args_is_help=True,
        help="Anomaly alerting: loop / cost-spike / unusual-tool over a run's durable trace.",
    )

    @anomaly_app.command("scan")
    def scan(
        run_id: str = typer.Argument(..., help="Run whose trace + cost to scan for anomalies."),
        loop_min: int = typer.Option(
            3, "--loop-min", help="Consecutive identical tool calls = loop."
        ),
        cost_factor: float = typer.Option(3.0, "--cost-factor", help="Spike = Nx baseline mean."),
        cost_min: float = typer.Option(0.01, "--cost-min", help="Spike floor in USD."),
        channels: list[str] = typer.Option(
            ["stdout"], "--channel", help="Alert channels (see heddle.alerts). Repeatable."
        ),
        as_json: bool = typer.Option(False, "--json", help="Emit anomalies as JSON."),
    ) -> None:
        """Scan one run's interactions for loop / cost-spike / unusual-tool anomalies.

        Off-band: reads the durable event log and NEVER writes to the run. Each anomaly
        is delivered through the shared ``lab.heddle.runs.alerts`` notifier."""
        from lab.heddle.runs.alerts import Notifier
        from lab.heddle.runs.store import EventStore

        config = AnomalyConfig(
            loop_min_repeats=loop_min, cost_spike_factor=cost_factor, cost_min_usd=cost_min
        )
        notifier = Notifier(tuple(channels))
        monitor = AnomalyMonitor(config, notifier=notifier)
        result = monitor.process_run(EventStore(), run_id)

        if as_json:
            typer.echo(
                json.dumps(
                    {
                        "run_id": result.run_id,
                        "n_interactions": result.n_interactions,
                        "anomalies": [a.as_dict() for a in result.anomalies],
                        "live_path_untouched": result.live_path_untouched,
                    },
                    indent=2,
                    default=str,
                )
            )
            return
        if not result.anomalies:
            typer.echo(f"no anomalies over {result.n_interactions} interactions in run {run_id}")
            return
        typer.echo(f"{len(result.anomalies)} anomaly(ies) in run {run_id}:")
        for a in result.anomalies:
            typer.echo(f"  {a.kind:20} {a.message}")

    app.add_typer(anomaly_app, name="anomaly")


__all__ = [
    "COST_SPIKE_ALERT_KIND",
    "LOOP_ALERT_KIND",
    "UNUSUAL_TOOL_ALERT_KIND",
    "AlertSink",
    "Anomaly",
    "AnomalyConfig",
    "AnomalyMonitor",
    "AnomalyScan",
    "InteractionSource",
    "detect_cost_spikes",
    "detect_loops",
    "detect_unusual_tools",
    "register",
]
