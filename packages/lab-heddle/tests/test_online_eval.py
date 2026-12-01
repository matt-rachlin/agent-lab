"""Continuous online eval — shadow-grade a sampled fraction of live interactions
(Wave-4 assurance, roadmap §36).

The headline guarantees, proven end-to-end:

* **Deterministic sampling** — a configurable fraction of interactions is selected by hashing
  ``(seed, interaction_id)``; the same seed reproduces the cohort, and a smaller pct is a
  strict subset of a larger one (audit stability).
* **Real grader on the actual output** — each sampled interaction is graded by the REAL
  ``lab.eval.builtin.not_empty`` evaluator (imported + resolved from the live registry) on the
  interaction's real response text. Degenerate/empty responses (a production regression) score
  0 through the grader's own code, not a mock.
* **Rolling signal + threshold trip** — grades fold into a per-(agent, model) rolling window;
  once warmed up, a rolling mean below the threshold trips an alert, delivered through an
  injected notifier.
* **Off-band / non-blocking** — the monitor reads the durable log AFTER the fact and appends
  NOTHING to the served run: the run's event count is identical before and after grading.
* **Durability** — the rolling signal round-trips through the atomic on-disk store, so it
  survives a process restart.

The stores are the same per-run gap-free in-memory store the interaction suite uses, so the
recorder + projection run the identical code path they run on Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lab.heddle.runs.events import Event
from lab.heddle.runs.interaction import (
    InteractionRecord,
    InteractionTrace,
    Usage,
    list_interactions,
)
from lab.heddle.runs.online_eval import (
    Alert,
    Grade,
    OnlineEvalConfig,
    OnlineEvalMonitor,
    QualitySignal,
    SignalStore,
    grade_interaction,
    resolve_evaluator,
    sample_interactions,
    signal_key,
)

# --------------------------------------------------------------------------- #
# Fixtures — an in-memory served-run log + a recording notifier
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
    """Wraps a store exposing ONLY replay — the read half the monitor is meant to hold.

    Passing this (not the writable store) makes the non-blocking property structural: the
    monitor has no append handle at all.
    """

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


def _record_interaction(
    store: _MemStore, run_id: str, iid: str, response: str, *, request: str = "do the thing"
) -> None:
    """Drive one DEPLOYED interaction through the recorder with the given final response.

    An empty ``response`` simulates a degraded model (the real ``not_empty`` grader will fail
    it); a non-empty one passes. Uses provider-exact usage so the projection is deterministic.
    """
    trace = InteractionTrace.begin(
        store,
        run_id,
        request=request,
        source="worker:assistant",
        interaction_id=iid,
        asb_digest="sha256:cafe",
        agent="assistant",
    )
    trace.record_llm(
        "claude-sonnet",
        [{"role": "user", "content": request}],
        response,
        usage=Usage(prompt_tokens=100, completion_tokens=len(response.split())),
        latency_ms=120.0,
        cost_usd=0.0003,
    )
    trace.finish(response)


# --------------------------------------------------------------------------- #
# 1. deterministic sampling fraction
# --------------------------------------------------------------------------- #


def _fake_records(n: int) -> list[InteractionRecord]:
    return [
        InteractionRecord(interaction_id=f"itx-{i:04d}", run_id="run-X", status="finished")
        for i in range(n)
    ]


def test_sampling_is_deterministic_and_proportional() -> None:
    records = _fake_records(2000)

    # pct extremes
    assert len(sample_interactions(records, sample_pct=100.0)) == 2000
    assert sample_interactions(records, sample_pct=0.0) == []

    # ~5% kept, generous tolerance for the hash spread
    at5 = sample_interactions(records, sample_pct=5.0, sample_seed=7)
    assert 60 <= len(at5) <= 160, f"expected ~100 of 2000, got {len(at5)}"

    # deterministic: same params → identical cohort
    at5_again = sample_interactions(records, sample_pct=5.0, sample_seed=7)
    assert [r.interaction_id for r in at5] == [r.interaction_id for r in at5_again]

    # stability: 5% cohort is a STRICT subset of the 10% cohort (same seed)
    at10 = {r.interaction_id for r in sample_interactions(records, sample_pct=10.0, sample_seed=7)}
    assert {r.interaction_id for r in at5} <= at10

    # a different seed selects a different cohort
    other = sample_interactions(records, sample_pct=5.0, sample_seed=99)
    assert {r.interaction_id for r in other} != {r.interaction_id for r in at5}


def test_sampling_excludes_running_spans() -> None:
    records = [
        InteractionRecord(interaction_id="itx-done", run_id="r", status="finished"),
        InteractionRecord(interaction_id="itx-live", run_id="r", status="running"),
    ]
    kept = sample_interactions(records, sample_pct=100.0)
    assert [r.interaction_id for r in kept] == ["itx-done"]  # in-flight span not graded


# --------------------------------------------------------------------------- #
# 2. real grader on the actual output
# --------------------------------------------------------------------------- #


def test_real_not_empty_grader_scores_actual_output() -> None:
    store = _MemStore()
    _record_interaction(store, "run-A", "itx-good", "here is a real answer")
    _record_interaction(store, "run-A", "itx-bad", "")

    records = {r.interaction_id: r for r in list_interactions(store, "run-A")}
    entry = resolve_evaluator("not_empty")
    assert entry.name == "not_empty"  # the REAL lab.eval builtin, resolved from the registry

    good = grade_interaction(records["itx-good"], entry)
    bad = grade_interaction(records["itx-bad"], entry)

    assert good.passed is True
    assert good.score == 1.0
    assert good.model == "claude-sonnet"  # derived from the interaction's LM call
    assert bad.passed is False  # empty response fails the real grader
    assert bad.score == 0.0


# --------------------------------------------------------------------------- #
# 3. rolling signal + threshold trip
# --------------------------------------------------------------------------- #


def test_quality_signal_warmup_and_trip() -> None:
    sig = QualitySignal(agent="a", model="m", window=10, threshold=0.9, min_samples=5)
    t0 = datetime(2026, 7, 22, tzinfo=UTC)

    def _grade(score: float, i: int) -> Grade:
        return Grade(
            interaction_id=f"itx-{i}",
            run_id="r",
            agent="a",
            model="m",
            evaluator="not_empty",
            evaluator_version="1.0",
            score=score,
            passed=score >= 1.0,
            skipped=False,
            reasoning=None,
            graded_at=t0 + timedelta(seconds=i),
        )

    # below min_samples → not warm → cannot trip even at score 0
    for i in range(4):
        sig.observe(_grade(0.0, i))
    assert sig.warm is False
    assert sig.tripped() is False

    # good scores warm it up above threshold → no trip
    sig = QualitySignal(agent="a", model="m", window=10, threshold=0.9, min_samples=5)
    for i in range(10):
        sig.observe(_grade(1.0, i))
    assert sig.warm is True
    assert sig.mean_recent == 1.0
    assert sig.tripped() is False

    # a run of bad scores evicts the good window → rolling mean drops below threshold → trip
    for i in range(10, 20):
        sig.observe(_grade(0.0, i))
    assert sig.mean_recent == 0.0
    assert sig.tripped() is True
    assert sig.n_total == 20  # cumulative counter survives window eviction
    assert sig.n_passed == 10


def test_signal_store_roundtrip(tmp_path: Path) -> None:
    store = SignalStore(tmp_path / "signals.json")
    sig = QualitySignal(agent="assistant", model="claude-sonnet", window=5, threshold=0.8)
    sig.observe(
        Grade(
            "itx-1",
            "r",
            "assistant",
            "claude-sonnet",
            "not_empty",
            "1.0",
            1.0,
            True,
            False,
            None,
            datetime(2026, 7, 22, tzinfo=UTC),
        )
    )
    store.save({signal_key("assistant", "claude-sonnet"): sig})

    reloaded = store.load()
    key = signal_key("assistant", "claude-sonnet")
    assert key in reloaded
    restored = reloaded[key]
    assert restored.threshold == 0.8
    assert restored.window == 5
    assert restored.n_total == 1
    assert restored.last_score == 1.0
    assert list(restored.scores) == [1.0]


# --------------------------------------------------------------------------- #
# 4. end-to-end monitor: off-band, non-blocking, real grader, alert on trip
# --------------------------------------------------------------------------- #


def test_monitor_offband_grades_and_trips_alert(tmp_path: Path) -> None:
    store = _MemStore()

    # A healthy run: 10 real responses.
    for i in range(10):
        _record_interaction(store, "run-healthy", f"itx-h{i}", f"answer number {i}")
    # A degraded run: 10 empty responses (model regression).
    for i in range(10):
        _record_interaction(store, "run-degraded", f"itx-d{i}", "")

    view = _ReadOnlyView(store)
    notifier = _RecordingNotifier()
    config = OnlineEvalConfig(
        sample_pct=100.0,  # grade all so the trip is deterministic in the test
        evaluator="not_empty",  # the REAL grader
        window=10,
        threshold=0.9,
        min_samples=5,
    )
    monitor = OnlineEvalMonitor(
        config,
        SignalStore(tmp_path / "signals.json"),
        notifier=notifier,
        ledger_path=tmp_path / "grades.jsonl",
    )

    # --- healthy run: mean 1.0, no trip, live path untouched ---
    before_healthy = len(store.replay("run-healthy"))
    res_h = monitor.process_run(view, "run-healthy", agent="assistant")
    assert res_h.n_sampled == 10
    assert all(g.passed for g in res_h.grades)
    assert res_h.alerts == ()
    # NON-BLOCKING PROOF: grading appended nothing to the served run's log.
    assert res_h.events_before == res_h.events_after == before_healthy
    assert res_h.live_path_untouched is True
    assert notifier.calls == []

    # --- degraded run: window fills with empties → rolling mean < threshold → alert ---
    before_deg = len(store.replay("run-degraded"))
    res_d = monitor.process_run(view, "run-degraded", agent="assistant")
    assert res_d.n_sampled == 10
    assert all(not g.passed for g in res_d.grades)
    assert res_d.events_before == res_d.events_after == before_deg  # still non-blocking
    assert len(res_d.alerts) == 1
    alert = res_d.alerts[0]
    assert isinstance(alert, Alert)
    assert alert.agent == "assistant"
    assert alert.model == "claude-sonnet"
    assert alert.mean_recent == 0.0
    assert alert.threshold == 0.9

    # the alert was delivered through the injected notifier under the "quality" kind
    assert len(notifier.calls) == 1
    kind, run_id, message = notifier.calls[0]
    assert kind == "quality"
    assert run_id == "run-degraded"
    assert "rolling quality" in message

    # --- durability: the tripped signal is persisted and reloads ---
    reloaded = SignalStore(tmp_path / "signals.json").load()
    sig = reloaded[signal_key("assistant", "claude-sonnet")]
    assert sig.n_total == 20  # 10 healthy + 10 degraded, cumulative
    assert sig.n_passed == 10
    assert sig.tripped() is True  # the persisted signal remembers it is below threshold

    # --- ledger: every grade recorded as JSONL evidence ---
    ledger_lines = (tmp_path / "grades.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(ledger_lines) == 20


def test_monitor_holds_no_write_handle(tmp_path: Path) -> None:
    """The monitor's read interface has no append_event — the non-blocking guarantee by type."""
    store = _MemStore()
    _record_interaction(store, "run-Z", "itx-1", "an answer")
    view = _ReadOnlyView(store)
    # _ReadOnlyView deliberately exposes only replay; assert it cannot write.
    assert not hasattr(view, "append_event")

    monitor = OnlineEvalMonitor(
        OnlineEvalConfig(sample_pct=100.0), SignalStore(tmp_path / "signals.json")
    )
    # process_run consumes the read-only view and never needs a write path.
    events_before = len(store.replay("run-Z"))
    result = monitor.process_run(view, "run-Z", agent="assistant")
    assert result.events_before == result.events_after == events_before


# --------------------------------------------------------------------------- #
# 5. a grader that SKIPS an interaction does not pollute the signal
# --------------------------------------------------------------------------- #


def test_skipped_grades_do_not_count(tmp_path: Path) -> None:
    store = _MemStore()
    _record_interaction(store, "run-S", "itx-1", "a real answer")
    record = list_interactions(store, "run-S")[0]

    # bfcl_ast_match SKIPS a non-BFCL interaction (no rubric) — a real skip path.
    from lab.eval.builtin import bfcl_ast_match  # noqa: F401  (registers the evaluator)
    from lab.eval.framework import get_registry

    entry = get_registry()["bfcl_ast_match"]
    grade = grade_interaction(record, entry)
    assert grade.skipped is True

    sig = QualitySignal(agent="assistant", model="m")
    sig.observe(grade)
    assert sig.n_total == 0  # a skip is not an observation
    assert sig.mean_recent is None
