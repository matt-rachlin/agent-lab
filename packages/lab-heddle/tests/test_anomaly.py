"""Anomaly alerting over a deployed agent's durable trace + cost (Wave-4 §48).

Proves the three detectors on the REAL trace read-model and that every anomaly is
delivered through the EXISTING ``lab.heddle.runs.alerts`` notifier — not a parallel one:

* **loop** — an interaction that repeats an identical tool call fires a loop alert.
* **cost spike** — a run whose latest interaction costs far more than its baseline fires
  a cost-spike alert (folded through the shared cost-dash aggregation).
* **unusual tool** — a run whose latest interaction bursts a never-before-seen tool fires
  an unusual-tool alert.
* **normal** — a run of loop-free, familiar-tool, stable-cost interactions fires nothing.
* **off-band** — the scan appends NOTHING to the served run's log (event count unchanged).
* **existing notifier** — an anomaly routed through a real ``alerts.Notifier`` / ``alerts.notify``
  lands on the shared channel registry under its anomaly kind.

Interactions are recorded through the actual ``InteractionTrace`` write side and projected
via ``list_interactions`` — the same code path the store runs on Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial

from lab.heddle.runs.alerts import ChannelFn, Notifier, notify
from lab.heddle.runs.anomaly import (
    COST_SPIKE_ALERT_KIND,
    LOOP_ALERT_KIND,
    UNUSUAL_TOOL_ALERT_KIND,
    Anomaly,
    AnomalyConfig,
    AnomalyMonitor,
    detect_cost_spikes,
    detect_loops,
    detect_unusual_tools,
)
from lab.heddle.runs.events import Event
from lab.heddle.runs.interaction import InteractionTrace, Usage, list_interactions

# --------------------------------------------------------------------------- #
# Fixtures — an in-memory served-run log, a read-only view, a recording notifier
# --------------------------------------------------------------------------- #


@dataclass
class _MemStore:
    """Per-run gap-free in-memory store — RunSink (append_event) + FactStore (replay)."""

    logs: dict[str, list[Event]] = field(default_factory=dict)

    def append_event(self, event: Event) -> Event:
        log = self.logs.setdefault(event.run_id, [])
        stored = event.with_seq(len(log))
        log.append(stored)
        return stored

    def replay(self, run_id: str) -> list[Event]:
        return list(self.logs.get(run_id, []))


@dataclass
class _ReadOnlyView:
    """Exposes ONLY replay — the read half the monitor is meant to hold (no write handle)."""

    inner: _MemStore

    def replay(self, run_id: str) -> list[Event]:
        return self.inner.replay(run_id)


@dataclass
class _RecordingNotifier:
    """A notifier-shaped recorder: ``(kind, run_id, message) -> ['recorder']``."""

    calls: list[tuple[str, str, str]] = field(default_factory=list)

    def __call__(self, kind: str, run_id: str, message: str) -> list[str]:
        self.calls.append((kind, run_id, message))
        return ["recorder"]


def _record(
    store: _MemStore,
    run_id: str,
    iid: str,
    *,
    tools: list[tuple[str, dict[str, object]]],
    cost_usd: float = 0.0003,
    request: str = "do the thing",
) -> None:
    """Drive one DEPLOYED interaction through the real recorder: one LM call + the tools."""
    trace = InteractionTrace.begin(
        store,
        run_id,
        request=request,
        source="worker:assistant",
        interaction_id=iid,
        agent="assistant",
    )
    trace.record_llm(
        "claude-sonnet",
        [{"role": "user", "content": request}],
        "ok",
        usage=Usage(prompt_tokens=100, completion_tokens=10),
        latency_ms=120.0,
        cost_usd=cost_usd,
    )
    for tool, args in tools:
        trace.record_tool(tool, args, "result")
    trace.finish("ok")


# --------------------------------------------------------------------------- #
# 1. loop detection
# --------------------------------------------------------------------------- #


def test_loop_detected_and_alerted() -> None:
    store = _MemStore()
    # 4 identical read calls in a row = a loop (no progress).
    _record(
        store,
        "run-loop",
        "itx-1",
        tools=[("read", {"path": "/x"})] * 4,
    )
    records = list_interactions(store, "run-loop")

    anomalies = detect_loops(records, AnomalyConfig(loop_min_repeats=3), run_id="run-loop")
    assert len(anomalies) == 1
    assert anomalies[0].kind == LOOP_ALERT_KIND
    assert anomalies[0].tool == "read"
    assert anomalies[0].detail["streak"] == 4

    # through the monitor → lands on the injected notifier
    notifier = _RecordingNotifier()
    monitor = AnomalyMonitor(AnomalyConfig(), notifier=notifier)
    scan = monitor.scan_records(records, "run-loop")
    assert [a.kind for a in scan.anomalies] == [LOOP_ALERT_KIND]
    assert notifier.calls == [(LOOP_ALERT_KIND, "run-loop", scan.anomalies[0].message)]


def test_non_consecutive_repeats_are_not_a_loop() -> None:
    store = _MemStore()
    # read/edit/read/edit — repeated tools but interleaved, real progress, NOT a loop.
    _record(
        store,
        "run-ok",
        "itx-1",
        tools=[("read", {"p": 1}), ("edit", {"p": 1}), ("read", {"p": 2}), ("edit", {"p": 2})],
    )
    records = list_interactions(store, "run-ok")
    assert detect_loops(records, AnomalyConfig(loop_min_repeats=3), run_id="run-ok") == []


# --------------------------------------------------------------------------- #
# 2. cost-spike detection
# --------------------------------------------------------------------------- #


def test_cost_spike_detected_and_alerted() -> None:
    store = _MemStore()
    # a baseline of cheap interactions, then one that costs ~50x more.
    for i in range(5):
        _record(store, "run-cost", f"itx-{i}", tools=[("read", {"p": i})], cost_usd=0.0002)
    _record(store, "run-cost", "itx-spike", tools=[("read", {"p": 9})], cost_usd=0.05)
    records = list_interactions(store, "run-cost")

    anomalies = detect_cost_spikes(
        records, AnomalyConfig(cost_spike_factor=3.0, cost_min_usd=0.01), run_id="run-cost"
    )
    assert len(anomalies) == 1
    a = anomalies[0]
    assert a.kind == COST_SPIKE_ALERT_KIND
    assert a.interaction_id == "itx-spike"
    assert a.detail["cost_usd"] > a.detail["baseline_mean_usd"] * 3.0

    notifier = _RecordingNotifier()
    monitor = AnomalyMonitor(AnomalyConfig(cost_min_usd=0.01), notifier=notifier)
    scan = monitor.scan_records(records, "run-cost")
    assert COST_SPIKE_ALERT_KIND in {k for k, _, _ in notifier.calls}
    assert any(x.kind == COST_SPIKE_ALERT_KIND for x in scan.anomalies)


def test_stable_cost_does_not_spike() -> None:
    store = _MemStore()
    for i in range(6):
        _record(store, "run-flat", f"itx-{i}", tools=[("read", {"p": i})], cost_usd=0.02)
    records = list_interactions(store, "run-flat")
    assert detect_cost_spikes(records, AnomalyConfig(cost_min_usd=0.01), run_id="run-flat") == []


def test_cost_spike_needs_a_baseline() -> None:
    store = _MemStore()
    # only two interactions — below cost_baseline_min (3) → cannot judge a spike.
    _record(store, "run-thin", "itx-0", tools=[], cost_usd=0.0001)
    _record(store, "run-thin", "itx-1", tools=[], cost_usd=0.5)
    records = list_interactions(store, "run-thin")
    assert detect_cost_spikes(records, AnomalyConfig(), run_id="run-thin") == []


# --------------------------------------------------------------------------- #
# 3. unusual-tool detection
# --------------------------------------------------------------------------- #


def test_unusual_tool_burst_detected_and_alerted() -> None:
    store = _MemStore()
    # baseline: the agent only ever reads + edits.
    for i in range(4):
        _record(
            store,
            "run-tool",
            f"itx-{i}",
            tools=[("read", {"p": i}), ("edit", {"p": i})],
        )
    # then a burst of a never-before-seen tool.
    _record(
        store,
        "run-tool",
        "itx-burst",
        tools=[("shell_exec", {"cmd": "rm -rf x"})] * 5,
    )
    records = list_interactions(store, "run-tool")

    anomalies = detect_unusual_tools(records, AnomalyConfig(tool_novel_min=3), run_id="run-tool")
    assert len(anomalies) == 1
    a = anomalies[0]
    assert a.kind == UNUSUAL_TOOL_ALERT_KIND
    assert a.tool == "shell_exec"
    assert a.detail["novel"] is True

    notifier = _RecordingNotifier()
    monitor = AnomalyMonitor(AnomalyConfig(), notifier=notifier)
    monitor.scan_records(records, "run-tool")
    assert (UNUSUAL_TOOL_ALERT_KIND, "run-tool", a.message) in notifier.calls


def test_familiar_tools_are_not_unusual() -> None:
    store = _MemStore()
    for i in range(5):
        _record(
            store,
            "run-fam",
            f"itx-{i}",
            tools=[("read", {"p": i}), ("edit", {"p": i})],
        )
    records = list_interactions(store, "run-fam")
    assert detect_unusual_tools(records, AnomalyConfig(), run_id="run-fam") == []


# --------------------------------------------------------------------------- #
# 4. a normal run fires nothing
# --------------------------------------------------------------------------- #


def test_normal_run_no_anomalies() -> None:
    store = _MemStore()
    for i in range(6):
        _record(
            store,
            "run-normal",
            f"itx-{i}",
            tools=[("read", {"p": i}), ("edit", {"p": i})],
            cost_usd=0.02,
        )
    view = _ReadOnlyView(store)
    notifier = _RecordingNotifier()
    monitor = AnomalyMonitor(AnomalyConfig(), notifier=notifier)

    scan = monitor.process_run(view, "run-normal")
    assert scan.anomalies == ()
    assert notifier.calls == []


# --------------------------------------------------------------------------- #
# 5. off-band / non-blocking — the scan appends nothing to the served run
# --------------------------------------------------------------------------- #


def test_scan_is_offband_non_blocking() -> None:
    store = _MemStore()
    for i in range(5):
        _record(store, "run-ob", f"itx-{i}", tools=[("read", {"p": i})], cost_usd=0.0002)
    _record(store, "run-ob", "itx-spike", tools=[("read", {"p": 9})] * 4, cost_usd=0.05)

    view = _ReadOnlyView(store)
    assert not hasattr(view, "append_event")  # no write handle, by type

    before = len(store.replay("run-ob"))
    monitor = AnomalyMonitor(AnomalyConfig(cost_min_usd=0.01), notifier=_RecordingNotifier())
    scan = monitor.process_run(view, "run-ob")

    # a loop AND a cost spike were found, yet the served log is byte-for-byte unchanged.
    kinds = {a.kind for a in scan.anomalies}
    assert LOOP_ALERT_KIND in kinds
    assert COST_SPIKE_ALERT_KIND in kinds
    assert scan.events_before == scan.events_after == before
    assert scan.live_path_untouched is True


# --------------------------------------------------------------------------- #
# 6. delivery reuses the EXISTING lab.heddle.runs.alerts notifier
# --------------------------------------------------------------------------- #


def test_alert_flows_through_existing_alerts_notify() -> None:
    """An anomaly routed through the real ``alerts.notify`` lands on its channel registry.

    This is the load-bearing reuse claim: the monitor's notifier IS the shared alerts
    delivery seam, not a parallel one. We bind ``alerts.notify`` to a recording channel
    and assert the anomaly kind + message arrive through it."""
    store = _MemStore()
    _record(store, "run-real", "itx-1", tools=[("read", {"p": 1})] * 4)
    records = list_interactions(store, "run-real")

    captured: list[tuple[str, str, str]] = []

    def _recorder(kind: str, run_id: str, message: str) -> None:
        captured.append((kind, run_id, message))

    registry: dict[str, ChannelFn] = {"rec": _recorder}
    # The notifier is `lab.heddle.runs.alerts.notify` itself, bound to the recording channel.
    sink = partial(notify, channels=("rec",), registry=registry)

    monitor = AnomalyMonitor(AnomalyConfig(), notifier=sink)
    monitor.scan_records(records, "run-real")

    assert len(captured) == 1
    kind, run_id, message = captured[0]
    assert kind == LOOP_ALERT_KIND
    assert run_id == "run-real"
    assert "loop:" in message


def test_real_notifier_accepts_anomaly_kind(caplog) -> None:  # type: ignore[no-untyped-def]
    """A real ``alerts.Notifier`` over the ``log`` channel delivers an anomaly unchanged.

    Proves the frozen alerts vocabulary accepts the plain-string anomaly kind (its
    urgency/voice maps ``.get`` with a fallback) — no change to ``AlertKind`` needed."""
    notifier = Notifier(channels=("log",))
    anomaly = Anomaly(kind=LOOP_ALERT_KIND, run_id="run-L", message="loop: stuck")
    with caplog.at_level("WARNING", logger="lab.heddle.runs.alerts"):
        delivered = notifier(anomaly.kind, anomaly.run_id, anomaly.message)
    assert delivered == ["log"]
    assert any(LOOP_ALERT_KIND in r.getMessage() for r in caplog.records)
