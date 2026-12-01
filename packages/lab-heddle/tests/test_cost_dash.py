"""Cost / token / latency aggregation over deployed interactions (cost-dash, §47).

Proves the roll-up is correct end-to-end:

* **Real path** — interactions recorded through the actual
  :class:`~lab.heddle.runs.interaction.InteractionTrace` write side, projected via
  :func:`~lab.heddle.runs.interaction.list_interactions`, then aggregated. Asserts
  token sums, the billed-vs-estimated cost split, ``exact_cost`` flags, model +
  agent grouping, and per-LM-call latency percentiles.
* **Faithful fixture** — hand-built :class:`InteractionRecord`\\ s with controlled
  durations/timestamps, to pin interaction-duration p50/p95, time-window grouping,
  and the ``since``/``until`` + ``agent`` filters exactly.
* **Store path** — :func:`cost_summary` over a real Postgres
  :class:`~lab.heddle.runs.store.EventStore` (skips with no local ``heddle`` db).

The headline honesty guarantee — an estimate is NEVER presented as billed spend —
is asserted at both the aggregation and the render layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from lab.heddle.runs.cost_dash import (
    CostSummary,
    cost_summary,
    render_summary,
    summarize_interactions,
)
from lab.heddle.runs.events import SOURCE_ORCHESTRATOR, Event, EventType
from lab.heddle.runs.interaction import (
    InteractionRecord,
    InteractionTrace,
    LLMCall,
    Usage,
    list_interactions,
)
from lab.heddle.runs.stats import TokenTally


@dataclass
class _MemStore:
    """Per-run gap-free in-memory store — EventStore's seq semantics, offline
    (mirrors the one in test_interaction so the real write/project path runs)."""

    logs: dict[str, list[Event]] = field(default_factory=dict)

    def append_event(self, event: Event) -> Event:
        log = self.logs.setdefault(event.run_id, [])
        stored = event.with_seq(len(log))
        log.append(stored)
        return stored

    def replay(self, run_id: str) -> list[Event]:
        return list(self.logs.get(run_id, []))


def _call(
    model: str,
    ptok: int,
    ctok: int,
    cost: float,
    latency: float,
    *,
    exact: bool = True,
    cached: bool = False,
) -> LLMCall:
    return LLMCall(
        seq=0,
        model=model,
        messages=[],
        response="",
        tool_calls=[],
        prompt_tokens=ptok,
        completion_tokens=ctok,
        cost_usd=cost,
        latency_ms=latency,
        cached=cached,
        exact=exact,
        request_hash=None,
    )


def _rec(
    iid: str,
    agent: str,
    started: datetime,
    duration_ms: float,
    calls: list[LLMCall],
) -> InteractionRecord:
    return InteractionRecord(
        interaction_id=iid,
        run_id="run-fix",
        status="finished",
        agent=agent,
        started_at=started,
        finished_at=started + timedelta(milliseconds=duration_ms),
        llm_calls=calls,
    )


# --------------------------------------------------------------------------- #
# 1. Real path: recorder → projection → aggregation
# --------------------------------------------------------------------------- #


def _record_history(store: _MemStore) -> None:
    """Two runs, two agents, two models, an exact/estimated mix — full write path.

    run-A / agent 'assistant':
      itx1: 2 claude-sonnet calls (exact)   — usage/cost/latency provider-given
      itx2: 1 gpt-4o-mini call (ESTIMATED)  — no usage/cost → projection estimates
    run-B / agent 'coder':
      itx3: 1 claude-sonnet call (exact)
    """
    t1 = InteractionTrace.begin(
        store,
        "run-A",
        request="q1",
        source="worker:assistant",
        interaction_id="itx1",
        agent="assistant",
    )
    t1.record_llm(
        "claude-sonnet",
        [{"role": "user", "content": "hi"}],
        "a",
        usage=Usage(1200, 40),
        latency_ms=800.0,
        cost_usd=0.0042,
    )
    t1.record_llm(
        "claude-sonnet",
        [{"role": "user", "content": "more"}],
        "b",
        usage=Usage(1300, 12),
        latency_ms=400.0,
        cost_usd=0.0021,
    )
    t1.finish("done")

    t2 = InteractionTrace.begin(
        store,
        "run-A",
        request="q2",
        source="worker:assistant",
        interaction_id="itx2",
        agent="assistant",
    )
    # No usage/cost supplied → the projection estimates (exact=False).
    t2.record_llm(
        "gpt-4o-mini",
        [{"role": "user", "content": "x" * 400}],
        "y" * 200,
        latency_ms=250.0,
    )
    t2.finish("done")

    t3 = InteractionTrace.begin(
        store,
        "run-B",
        request="q3",
        source="worker:coder",
        interaction_id="itx3",
        agent="coder",
    )
    t3.record_llm(
        "claude-sonnet",
        [{"role": "user", "content": "yo"}],
        "c",
        usage=Usage(100, 50),
        latency_ms=1000.0,
        cost_usd=0.0010,
    )
    t3.finish("done")


def _all_records(store: _MemStore) -> list[InteractionRecord]:
    return list_interactions(store, "run-A") + list_interactions(store, "run-B")


def test_total_rollup_over_real_recorded_history() -> None:
    store = _MemStore()
    _record_history(store)
    records = _all_records(store)

    summ = summarize_interactions(records)
    tot = summ.total
    assert summ.group_by == "total"
    assert tot.interactions == 3
    assert tot.llm_calls == 4
    # tokens: claude 1200+1300+100 in, 40+12+50 out ; plus the estimated gpt call
    est = next(c for r in records for c in r.llm_calls if not c.exact)
    assert tot.tokens_in == 2600 + est.prompt_tokens
    assert tot.tokens_out == 102 + est.completion_tokens
    # cost honesty: billed is exactly the sum of provider-exact calls; the
    # estimated gpt-4o-mini call is quarantined in the estimated bucket.
    assert tot.cost_usd_exact == pytest.approx(0.0073)
    assert tot.cost_usd_estimated == pytest.approx(est.cost_usd)
    assert tot.cost_usd_estimated > 0
    assert tot.cost_usd == pytest.approx(0.0073 + est.cost_usd)
    assert tot.exact_cost is False  # mixed → not all billed


def test_group_by_model_splits_and_latency_percentiles() -> None:
    store = _MemStore()
    _record_history(store)
    records = _all_records(store)

    summ = summarize_interactions(records, group_by="model")
    assert summ.group_by == "model"
    by_key = {g.key: g for g in summ.groups}
    assert set(by_key) == {"claude-sonnet", "gpt-4o-mini"}

    sonnet = by_key["claude-sonnet"]
    # claude-sonnet touched two interactions (itx1, itx3) across two runs
    assert sonnet.interactions == 2
    assert sonnet.llm_calls == 3
    assert sonnet.tokens_in == 2600
    assert sonnet.tokens_out == 102
    assert sonnet.cost_usd_exact == pytest.approx(0.0073)
    assert sonnet.cost_usd_estimated == 0.0
    assert sonnet.exact_cost is True  # every claude call was provider-exact
    # per-LM-call latencies [400, 800, 1000] → p50=800, p95=980 (linear interp)
    assert sonnet.latency_unit == "llm_call"
    assert sonnet.latency_p50_ms == pytest.approx(800.0)
    assert sonnet.latency_p95_ms == pytest.approx(980.0)

    gpt = by_key["gpt-4o-mini"]
    assert gpt.exact_cost is False
    assert gpt.cost_usd_exact == 0.0
    assert gpt.cost_usd_estimated > 0.0

    # groups sorted by descending total cost — claude ($0.0073) before gpt (est)
    assert summ.groups[0].key == "claude-sonnet"


def test_group_by_agent() -> None:
    store = _MemStore()
    _record_history(store)
    records = _all_records(store)

    summ = summarize_interactions(records, group_by="agent")
    by_key = {g.key: g for g in summ.groups}
    assert set(by_key) == {"assistant", "coder"}
    assert by_key["assistant"].interactions == 2  # itx1 + itx2
    assert by_key["assistant"].llm_calls == 3
    assert by_key["coder"].interactions == 1
    assert by_key["coder"].cost_usd_exact == pytest.approx(0.0010)
    assert by_key["assistant"].latency_unit == "interaction"


def test_agent_filter_narrows() -> None:
    store = _MemStore()
    _record_history(store)
    records = _all_records(store)

    summ = summarize_interactions(records, agent="coder")
    assert summ.total.interactions == 1
    assert summ.total.llm_calls == 1
    assert summ.total.cost_usd_exact == pytest.approx(0.0010)


# --------------------------------------------------------------------------- #
# 2. Faithful fixture: precise interaction-duration percentiles + window/filters
# --------------------------------------------------------------------------- #


def _duration_fixture() -> list[InteractionRecord]:
    """Five interactions, durations 100..500ms, spread over two calendar days."""
    d20 = datetime(2026, 7, 20, 10, 0, 0, tzinfo=UTC)
    d21 = datetime(2026, 7, 21, 10, 0, 0, tzinfo=UTC)
    return [
        _rec("a", "svc", d20, 100.0, [_call("m", 10, 5, 0.001, 20.0)]),
        _rec("b", "svc", d20 + timedelta(minutes=1), 200.0, [_call("m", 10, 5, 0.001, 20.0)]),
        _rec("c", "svc", d20 + timedelta(minutes=2), 300.0, [_call("m", 10, 5, 0.001, 20.0)]),
        _rec("d", "svc", d21, 400.0, [_call("m", 10, 5, 0.001, 20.0)]),
        _rec("e", "svc", d21 + timedelta(minutes=1), 500.0, [_call("m", 10, 5, 0.001, 20.0)]),
    ]


def test_interaction_duration_percentiles() -> None:
    summ = summarize_interactions(_duration_fixture())
    # durations sorted [100,200,300,400,500]: p50=300, p95 at pos 3.8 → 480
    assert summ.total.latency_unit == "interaction"
    assert summ.total.latency_p50_ms == pytest.approx(300.0)
    assert summ.total.latency_p95_ms == pytest.approx(480.0)
    assert summ.total.interactions == 5


def test_group_by_window_buckets_by_day() -> None:
    summ = summarize_interactions(_duration_fixture(), group_by="window", window=timedelta(days=1))
    by_key = {g.key: g for g in summ.groups}
    assert set(by_key) == {"2026-07-20", "2026-07-21"}
    assert by_key["2026-07-20"].interactions == 3
    assert by_key["2026-07-21"].interactions == 2
    # 07-20 durations [100,200,300] → p50=200; 07-21 [400,500] → p50=450
    assert by_key["2026-07-20"].latency_p50_ms == pytest.approx(200.0)
    assert by_key["2026-07-21"].latency_p50_ms == pytest.approx(450.0)
    assert summ.window == "1d"


def test_since_until_window_filter() -> None:
    recs = _duration_fixture()
    since = datetime(2026, 7, 21, 0, 0, 0, tzinfo=UTC)
    summ = summarize_interactions(recs, since=since)
    assert summ.total.interactions == 2  # only the two on 07-21

    until = datetime(2026, 7, 20, 23, 59, 0, tzinfo=UTC)
    summ2 = summarize_interactions(recs, until=until)
    assert summ2.total.interactions == 3  # only the three on 07-20


def test_unknown_group_by_raises() -> None:
    with pytest.raises(ValueError, match="unknown group_by"):
        summarize_interactions([], group_by="run")  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# 3. Render honesty — billed vs estimated never conflated
# --------------------------------------------------------------------------- #


def test_render_separates_billed_and_estimated() -> None:
    store = _MemStore()
    _record_history(store)
    summ = summarize_interactions(_all_records(store), group_by="model")
    out = render_summary(summ)

    assert "group_by=model" in out
    assert "BILLED$" in out
    assert "~EST$" in out
    # the estimated model row is flagged not-exact and its billed column is zero
    gpt_line = next(ln for ln in out.splitlines() if "gpt-4o-mini" in ln)
    assert "0.000000" in gpt_line  # billed column is $0 for the estimated model
    assert "~" in gpt_line  # estimated dollars carry the ~ marker
    sonnet_line = next(ln for ln in out.splitlines() if "claude-sonnet" in ln)
    assert " yes " in f" {sonnet_line} "  # claude is fully billed → exact=yes


def test_no_drift_cost_dash_folds_through_tokentally() -> None:
    """cost-dash's per-model token/cost totals equal a TokenTally fold of the SAME
    events — the two accumulators are the same type, so they cannot drift.

    An estimated-only history (no provider usage/cost supplied) exercises the path
    where both sides estimate from text: the cost-dash read-side folds each
    projected :class:`LLMCall` through ``TokenTally.add_call`` while the metrics /
    sentinel events-side folds each raw event through ``TokenTally.add`` — and the
    per-model tokens *and* estimated cost land on identical figures."""
    store = _MemStore()
    t = InteractionTrace.begin(
        store, "run-N", request="q", source="worker:n", interaction_id="itxN", agent="n"
    )
    # Two models, three estimated calls (no usage/cost → projection estimates).
    t.record_llm("gpt-4o-mini", [{"role": "user", "content": "x" * 400}], "y" * 200)
    t.record_llm("claude-sonnet", [{"role": "user", "content": "z" * 120}], "w" * 84)
    t.record_llm("gpt-4o-mini", [{"role": "user", "content": "q" * 40}], "r" * 40)
    t.finish("done")

    records = list_interactions(store, "run-N")
    summ = summarize_interactions(records, group_by="model")
    cost_dash_by_model = {g.key: g for g in summ.groups}

    # Fold the SAME raw events per-model through TokenTally (the metrics path).
    tallies: dict[str, TokenTally] = {}
    for ev in store.replay("run-N"):
        if ev.type in (EventType.LLM_REQUESTED, EventType.LLM_RESPONDED):
            model = str(ev.payload.get("model", ""))
            tallies.setdefault(model, TokenTally()).add(ev)

    assert set(cost_dash_by_model) == set(tallies) == {"gpt-4o-mini", "claude-sonnet"}
    for model, tally in tallies.items():
        rollup = cost_dash_by_model[model]
        assert rollup.tokens_in == tally.tokens_in
        assert rollup.tokens_out == tally.tokens_out
        assert rollup.total_tokens == tally.total_tokens
        # estimated-only group → the whole spend is in the estimated bucket, and it
        # matches the events-side tally's cost to the cent (same estimator, one type).
        assert rollup.cost_usd_estimated == pytest.approx(tally.cost_usd)
        assert rollup.cost_usd_exact == 0.0
        assert rollup.llm_calls == tally.responses


def test_summary_as_dict_is_json_shaped() -> None:
    summ = summarize_interactions(_duration_fixture(), group_by="window")
    d = summ.as_dict()
    assert d["group_by"] == "window"
    assert d["total"]["latency_unit"] == "interaction"
    assert all("cost_usd_exact" in g and "cost_usd_estimated" in g for g in d["groups"])


# --------------------------------------------------------------------------- #
# 4. Store-backed path — cost_summary over a real EventStore (skips w/o PG)
# --------------------------------------------------------------------------- #


def test_cost_summary_over_real_store(store: object, run_id: str) -> None:
    from lab.heddle.runs.store import EventStore

    assert isinstance(store, EventStore)
    agent = f"cost-dash-{run_id}"  # unique so we can filter to just this test's data
    # A real deployed run: RunStarted (so find_runs discovers it by agent) + a
    # traced interaction with a provider-exact and an estimated call.
    store.append_event(
        Event.new(run_id, EventType.RUN_STARTED, SOURCE_ORCHESTRATOR, {"agent": agent, "goal": "g"})
    )
    tr = InteractionTrace.begin(
        store,
        run_id,
        request="q",
        source="worker:x",
        agent=agent,
    )
    tr.record_llm(
        "claude-sonnet",
        [{"role": "user", "content": "hi"}],
        "a",
        usage=Usage(100, 20),
        latency_ms=500.0,
        cost_usd=0.005,
    )
    tr.record_llm("gpt-4o-mini", [{"role": "user", "content": "hey"}], "z" * 40)  # estimated
    tr.finish("done")

    summ = cost_summary(agent=agent, group_by="model", store=store)
    assert isinstance(summ, CostSummary)
    assert summ.total.llm_calls == 2
    assert summ.total.interactions == 1
    assert summ.total.cost_usd_exact == pytest.approx(0.005)
    assert summ.total.cost_usd_estimated > 0.0
    assert summ.total.exact_cost is False
    by_key = {g.key: g for g in summ.groups}
    assert by_key["claude-sonnet"].exact_cost is True
    assert by_key["gpt-4o-mini"].cost_usd_exact == 0.0
