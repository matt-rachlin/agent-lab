"""Per-interaction trace (Wave-4 assurance, roadmap §44).

The headline guarantees, proven end-to-end:

* **Full fidelity** — a deployed interaction captures every LM call (with exact
  provider usage/cost when supplied, else estimated), every tool call + result,
  every decision, and real per-call timing, as durable events.
* **Export round-trip** — one interaction exports to a ``heddle-bundle/1`` that
  re-lands + replays through the UNCHANGED :func:`lab.heddle.runs.bundle.import_bundle`
  with byte-identical fidelity (request hashes preserved → zero-respend replay).
* **Crash-survivable** — a span with no closing bracket still projects its
  recorded calls (the ExpRun incremental-persistence invariant).
* **Deployed integration** — a Bundle served through
  :func:`lab.heddle.bundle.serve.serve_bundle` produces a complete trace with the
  run's ``asb_digest`` on it, with no change to the frozen worker loop.

Offline tests use a per-run gap-free in-memory store; the append-gate + real
round-trip tests use the Postgres-backed :class:`EventStore` (skip cleanly with
no local ``heddle`` db, per conftest).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from lab.heddle.runs.bundle import BundleManifest, import_bundle
from lab.heddle.runs.events import Event, EventAppendError, EventType, validate_for_append
from lab.heddle.runs.interaction import (
    INTERACTION_ID_KEY,
    InteractionSink,
    InteractionTrace,
    Usage,
    export_interaction,
    get_interaction,
    interaction_aggregates,
    interactions_for_run,
    list_interactions,
)
from lab.heddle.runs.store import EventStore, RunStatus
from lab.heddle.runs.worker import AgentSpec, LLMResult, StubLLM, ToolCall, run_worker

STAMP = datetime(2026, 7, 22, 12, 0, 0, tzinfo=UTC)


@dataclass
class _MemStore:
    """Per-run gap-free in-memory store — EventStore's seq semantics, offline.

    Satisfies both ``RunSink`` (append_event) and ``FactStore`` (replay), so the
    recorder/projection/export run the identical code path they run on Postgres."""

    logs: dict[str, list[Event]] = field(default_factory=dict)

    def append_event(self, event: Event) -> Event:
        log = self.logs.setdefault(event.run_id, [])
        stored = event.with_seq(len(log))
        log.append(stored)
        return stored

    def replay(self, run_id: str) -> list[Event]:
        return list(self.logs.get(run_id, []))


@dataclass
class _FailOn(_MemStore):
    """A store that raises on appends of a given event type — to prove the
    interaction wrapper is failure-isolated (a tracing append that dies must never
    take the run down)."""

    fail_type: EventType | None = None

    def append_event(self, event: Event) -> Event:
        if self.fail_type is not None and event.type is self.fail_type:
            raise RuntimeError(f"transient store failure on {event.type.value}")
        return super().append_event(event)


def _record_fake_interaction(store: Any, run_id: str, iid: str = "itx-fixed-1") -> InteractionTrace:
    """Drive a fake DEPLOYED interaction through the recorder with FULL fidelity.

    Two LM calls (exact provider usage/cost/latency), one tool call, one explicit
    decision — the complete vocabulary a real interaction produces."""
    trace = InteractionTrace.begin(
        store,
        run_id,
        request="summarize the changelog",
        source="worker:assistant",
        interaction_id=iid,
        asb_digest="sha256:deadbeef",
        agent="assistant",
    )
    trace.record_llm(
        "claude-sonnet",
        [{"role": "user", "content": "summarize the changelog"}],
        "",
        tool_calls=[{"id": "c1", "name": "read_file", "arguments": {"path": "CHANGELOG.md"}}],
        usage=Usage(prompt_tokens=1200, completion_tokens=40),
        latency_ms=812.5,
        cost_usd=0.0042,
    )
    trace.record_decision("read_file", {"path": "CHANGELOG.md"})
    trace.record_tool(
        "read_file",
        {"path": "CHANGELOG.md"},
        "## Unreleased\n- shipped the trace",
        ok=True,
        latency_ms=3.1,
    )
    trace.record_llm(
        "claude-sonnet",
        [
            {"role": "user", "content": "summarize the changelog"},
            {"role": "tool", "content": "## Unreleased\n- shipped the trace"},
        ],
        "The changelog says the trace shipped.",
        usage=Usage(prompt_tokens=1300, completion_tokens=12),
        latency_ms=430.0,
        cost_usd=0.0021,
    )
    trace.finish("The changelog says the trace shipped.")
    return trace


# --------------------------------------------------------------------------- #
# 1. full fidelity via the recorder (the exact/deployed path)
# --------------------------------------------------------------------------- #


def test_recorder_captures_full_fidelity() -> None:
    store = _MemStore()
    _record_fake_interaction(store, "run-A")

    records = list_interactions(store, "run-A")
    assert len(records) == 1
    rec = records[0]

    # identity + provenance
    assert rec.interaction_id == "itx-fixed-1"
    assert rec.run_id == "run-A"
    assert rec.status == "finished"
    assert rec.request == "summarize the changelog"
    assert rec.response == "The changelog says the trace shipped."
    assert rec.agent == "assistant"
    assert rec.asb_digest == "sha256:deadbeef"

    # every LM call present, provider-EXACT usage + cost + latency (no estimate)
    assert len(rec.llm_calls) == 2
    c0, c1 = rec.llm_calls
    assert c0.exact is True
    assert c1.exact is True
    assert rec.exact_cost is True
    assert (c0.prompt_tokens, c0.completion_tokens) == (1200, 40)
    assert c0.tool_calls == [
        {"id": "c1", "name": "read_file", "arguments": {"path": "CHANGELOG.md"}}
    ]
    assert c0.cost_usd == 0.0042
    assert c0.latency_ms == 812.5
    assert c1.response == "The changelog says the trace shipped."

    # tool call present with its result + latency + ok
    assert len(rec.tool_calls) == 1
    t0 = rec.tool_calls[0]
    assert t0.tool == "read_file"
    assert t0.args == {"path": "CHANGELOG.md"}
    assert t0.result.startswith("## Unreleased")
    assert t0.ok is True
    assert t0.latency_ms == 3.1

    # decision present (the explicit one — the projection also surfaces it)
    assert any(d.detail == "read_file" for d in rec.decisions)

    # roll-up totals
    assert rec.tokens_in == 2500
    assert rec.tokens_out == 52
    assert rec.total_tokens == 2552
    assert rec.cost_usd == pytest.approx(0.0063)


def test_finish_bracket_rollup_agrees_with_projection() -> None:
    store = _MemStore()
    trace = _record_fake_interaction(store, "run-A")
    events = store.replay("run-A")
    finished = next(e for e in events if e.type is EventType.INTERACTION_FINISHED)

    rec = get_interaction(store, "run-A", trace.interaction_id)
    assert rec is not None
    # The roll-up persisted in the closing bracket == a fresh re-projection.
    assert finished.payload["llm_calls"] == len(rec.llm_calls) == 2
    assert finished.payload["tool_calls"] == len(rec.tool_calls) == 1
    assert finished.payload["tokens_in"] == rec.tokens_in == 2500
    assert finished.payload["tokens_out"] == rec.tokens_out == 52
    assert finished.payload["cost_usd"] == pytest.approx(rec.cost_usd)
    assert finished.payload["exact_cost"] is True


# --------------------------------------------------------------------------- #
# 2. export round-trips fidelity through the unchanged import_bundle
# --------------------------------------------------------------------------- #


def _fidelity_essence(rec: Any) -> tuple[Any, ...]:
    """The fidelity of an interaction, minus re-minted event identity."""
    return (
        rec.status,
        rec.request,
        rec.response,
        rec.agent,
        rec.asb_digest,
        [
            (
                c.model,
                c.prompt_tokens,
                c.completion_tokens,
                c.cost_usd,
                c.latency_ms,
                c.cached,
                c.exact,
                c.tool_calls,
                c.request_hash,
            )
            for c in rec.llm_calls
        ],
        [(t.tool, t.args, t.result, t.ok, t.latency_ms) for t in rec.tool_calls],
        [(d.kind, d.detail) for d in rec.decisions],
        rec.tokens_in,
        rec.tokens_out,
        rec.cost_usd,
    )


def test_export_interaction_round_trips_fidelity(tmp_path: Path) -> None:
    src = _MemStore()
    trace = _record_fake_interaction(src, "run-A")
    original = get_interaction(src, "run-A", trace.interaction_id)
    assert original is not None

    # export ONE interaction as a self-contained replay bundle
    bundle_dir = export_interaction(src, "run-A", trace.interaction_id, tmp_path, exported_at=STAMP)
    assert (bundle_dir / "events.jsonl").exists()
    manifest = BundleManifest.model_validate_json((bundle_dir / "manifest.json").read_text())
    assert manifest.run_id == trace.interaction_id
    assert manifest.asb_digest == "sha256:deadbeef"
    assert manifest.agent is not None
    assert manifest.agent.name == "assistant"

    # re-land into a DIFFERENT store via the UNCHANGED bundle importer
    dst = _MemStore()
    landed = import_bundle(dst, bundle_dir)
    assert landed == trace.interaction_id

    imported = list_interactions(dst, landed)
    assert len(imported) == 1
    # byte-for-byte fidelity survived export → import → replay
    assert _fidelity_essence(imported[0]) == _fidelity_essence(original)
    # request hashes are preserved verbatim (the zero-respend-replay property)
    assert [c.request_hash for c in imported[0].llm_calls] == [
        c.request_hash for c in original.llm_calls
    ]
    assert all(c.request_hash is not None for c in imported[0].llm_calls)


def test_export_tar_round_trips(tmp_path: Path) -> None:
    src = _MemStore()
    trace = _record_fake_interaction(src, "run-A")
    tar_path = export_interaction(
        src, "run-A", trace.interaction_id, tmp_path, tar=True, exported_at=STAMP
    )
    assert tar_path.suffix == ".gz"
    dst = _MemStore()
    landed = import_bundle(dst, tar_path)
    assert list_interactions(dst, landed)[0].interaction_id == trace.interaction_id


def test_export_unknown_interaction_raises(tmp_path: Path) -> None:
    from lab.heddle.runs.bundle import BundleError

    src = _MemStore()
    _record_fake_interaction(src, "run-A")
    with pytest.raises(BundleError):
        export_interaction(src, "run-A", "itx-nope", tmp_path)


def test_export_of_crashed_span_does_not_leak_following_interaction(tmp_path: Path) -> None:
    """Bug #2 regression: exporting a DANGLING (unfinished) interaction must stop at
    the next InteractionStarted — never swallow the following interaction's events."""
    store = _MemStore()
    # A: crashed — begin + one LM call, NO finish.
    a = InteractionTrace.begin(
        store, "run-multi", request="task A", source="worker:assistant", interaction_id="itx-A"
    )
    a.record_llm(
        "m",
        [{"role": "user", "content": "task A"}],
        "A-PARTIAL-ANSWER",
        usage=Usage(prompt_tokens=3, completion_tokens=2),
        cost_usd=0.0,
    )
    # B: a following, fully-finished interaction on the SAME run.
    b = InteractionTrace.begin(
        store, "run-multi", request="task B", source="worker:assistant", interaction_id="itx-B"
    )
    b.record_llm(
        "m",
        [{"role": "user", "content": "task B"}],
        "B-SECRET-CONTENT",
        usage=Usage(prompt_tokens=4, completion_tokens=3),
        cost_usd=0.0,
    )
    b.finish("B-SECRET-CONTENT")

    bundle_dir = export_interaction(store, "run-multi", "itx-A", tmp_path, exported_at=STAMP)
    exported_events = [
        Event.model_validate_json(line)
        for line in (bundle_dir / "events.jsonl").read_text().splitlines()
        if line.strip()
    ]
    # NONE of B's events crossed the boundary.
    iids = {str(e.payload.get("interaction_id", "")) for e in exported_events}
    assert "itx-B" not in iids
    raw = (bundle_dir / "events.jsonl").read_text()
    assert "B-SECRET-CONTENT" not in raw
    assert "task B" not in raw
    assert "A-PARTIAL-ANSWER" in raw  # A's own content is present

    # Re-imported, the bundle is exactly ONE interaction (A), still `running`.
    dst = _MemStore()
    landed = import_bundle(dst, bundle_dir)
    imported = list_interactions(dst, landed)
    assert len(imported) == 1
    assert imported[0].interaction_id == "itx-A"
    assert imported[0].status == "running"
    assert len(imported[0].llm_calls) == 1


# --------------------------------------------------------------------------- #
# 3. crash-survivable — an open span still projects its recorded calls
# --------------------------------------------------------------------------- #


def test_open_span_is_running_and_keeps_recorded_calls() -> None:
    store = _MemStore()
    trace = InteractionTrace.begin(
        store, "run-crash", request="do work", source="worker:assistant", interaction_id="itx-open"
    )
    trace.record_llm(
        "local-model",
        [{"role": "user", "content": "do work"}],
        "partial answer",
        usage=Usage(prompt_tokens=10, completion_tokens=5),
        cost_usd=0.0,
    )
    # NO finish() — simulate a crash mid-interaction.
    rec = get_interaction(store, "run-crash", "itx-open")
    assert rec is not None
    assert rec.status == "running"  # no closing bracket
    assert len(rec.llm_calls) == 1  # but the durably-appended call survived
    assert rec.llm_calls[0].response == "partial answer"


# --------------------------------------------------------------------------- #
# 4. estimated fidelity from a plain worker via the zero-touch sink wrapper
# --------------------------------------------------------------------------- #


def _tool_script() -> list[LLMResult]:
    return [
        LLMResult(
            content="",
            tool_calls=(ToolCall(id="c1", name="shell_exec", arguments={"command": "echo hi"}),),
        ),
        LLMResult(content="done"),
    ]


def test_interaction_sink_brackets_a_plain_worker_run() -> None:
    inner = _MemStore()
    spec = AgentSpec(name="w", system_prompt="t", tools=("shell_exec",), model_id="stub")
    sink = InteractionSink(inner, request="say hi", asb_digest="sha256:abc")
    state = run_worker(
        spec,
        "say hi",
        sink,
        llm=StubLLM(_tool_script()),
        run_id="run-W",
        unattended_confirm="allow",
    )
    assert state.status is RunStatus.FINISHED

    records = list_interactions(inner, "run-W")
    assert len(records) == 1
    rec = records[0]
    assert rec.status == "finished"
    assert rec.asb_digest == "sha256:abc"
    assert rec.request == "say hi"
    # the worker did not report provider usage → cost/usage is ESTIMATED, timing REAL
    assert len(rec.llm_calls) >= 1
    assert rec.exact_cost is False
    assert all(c.exact is False for c in rec.llm_calls)
    # a real tool executed and was captured with its result
    assert len(rec.tool_calls) == 1
    assert rec.tool_calls[0].tool == "shell_exec"
    # every response event was stamped with the span id (direct filterability)
    for ev in inner.replay("run-W"):
        if ev.type in (EventType.LLM_RESPONDED, EventType.TOOL_RESPONDED):
            assert ev.payload.get(INTERACTION_ID_KEY) == rec.interaction_id
    # a request payload is NEVER stamped (would change the content address)
    for ev in inner.replay("run-W"):
        if ev.type is EventType.LLM_REQUESTED:
            assert INTERACTION_ID_KEY not in ev.payload


def test_sink_does_not_alter_request_content_address() -> None:
    """The sink-wrapped run's LLMRequested hashes == an un-wrapped run's."""
    spec = AgentSpec(name="w", system_prompt="t", tools=("shell_exec",), model_id="stub")

    plain = _MemStore()
    run_worker(
        spec, "hi", plain, llm=StubLLM(_tool_script()), run_id="r", unattended_confirm="allow"
    )
    plain_hashes = [e.request_hash for e in plain.replay("r") if e.type is EventType.LLM_REQUESTED]

    inner = _MemStore()
    run_worker(
        spec,
        "hi",
        InteractionSink(inner),
        llm=StubLLM(_tool_script()),
        run_id="r",
        unattended_confirm="allow",
    )
    wrapped_hashes = [
        e.request_hash for e in inner.replay("r") if e.type is EventType.LLM_REQUESTED
    ]
    assert plain_hashes == wrapped_hashes
    assert all(h is not None for h in wrapped_hashes)


def test_span_close_failure_never_crashes_a_finished_run() -> None:
    """Bug #1 regression: the closing-bracket append failing (transient store error,
    AFTER RunFinished is committed) must be swallowed + logged, never propagated —
    a run that finished stays finished, and the span degrades to `running`."""
    inner = _FailOn(fail_type=EventType.INTERACTION_FINISHED)
    spec = AgentSpec(name="w", system_prompt="t", tools=("shell_exec",), model_id="stub")
    # The run itself SUCCEEDS even though the closing-bracket append will raise.
    state = run_worker(
        spec,
        "hi",
        InteractionSink(inner, request="hi"),
        llm=StubLLM(_tool_script()),
        run_id="run-F",
        unattended_confirm="allow",
    )
    assert state.status is RunStatus.FINISHED  # NOT a raise — the run's own facts landed
    events = inner.replay("run-F")
    # RunFinished is durably committed; the InteractionFinished bracket is absent.
    assert any(e.type is EventType.RUN_FINISHED for e in events)
    assert not any(e.type is EventType.INTERACTION_FINISHED for e in events)
    # The span degrades to `running` (crash-survivable projection), never lost.
    records = list_interactions(inner, "run-F")
    assert len(records) == 1
    assert records[0].status == "running"
    assert len(records[0].llm_calls) >= 1  # all the mid-run fidelity survived


def test_span_open_failure_never_crashes_a_run() -> None:
    """The opener bracket failing must likewise degrade: the run's own facts still
    land and complete; the run is simply un-bracketed (synthetic-interaction view)."""
    inner = _FailOn(fail_type=EventType.INTERACTION_STARTED)
    spec = AgentSpec(name="w", system_prompt="t", tools=(), model_id="stub")
    state = run_worker(
        spec,
        "hi",
        InteractionSink(inner, request="hi"),
        llm=StubLLM([LLMResult(content="hello")]),
        run_id="run-O",
        unattended_confirm="allow",
    )
    assert state.status is RunStatus.FINISHED
    events = inner.replay("run-O")
    assert any(e.type is EventType.RUN_STARTED for e in events)
    assert not any(e.type is EventType.INTERACTION_STARTED for e in events)


# --------------------------------------------------------------------------- #
# 5. query: multiple interactions + aggregates + synthetic view
# --------------------------------------------------------------------------- #


def test_aggregates_over_multiple_interactions() -> None:
    store = _MemStore()
    _record_fake_interaction(store, "run-multi", iid="itx-1")
    _record_fake_interaction(store, "run-multi", iid="itx-2")

    agg = interaction_aggregates(store, "run-multi")
    assert agg["interaction_count"] == 2
    assert agg["total_llm_calls"] == 4
    assert agg["total_tool_calls"] == 2
    assert agg["total_tokens_in"] == 5000
    assert agg["total_tokens_out"] == 104
    assert agg["total_cost_usd"] == pytest.approx(0.0126)
    assert agg["exact_cost"] is True
    # both spans are recovered independently, in start order
    ids = [i["interaction_id"] for i in agg["interactions"]]
    assert ids == ["itx-1", "itx-2"]


def test_unbracketed_run_yields_one_synthetic_interaction() -> None:
    inner = _MemStore()
    spec = AgentSpec(name="w", system_prompt="t", tools=(), model_id="stub")
    run_worker(spec, "hi", inner, llm=StubLLM([LLMResult(content="hello")]), run_id="run-plain")

    records = interactions_for_run(inner.replay("run-plain"))
    assert len(records) == 1
    assert records[0].interaction_id == "run:run-plain"
    assert records[0].status == "finished"
    assert len(records[0].llm_calls) == 1


# --------------------------------------------------------------------------- #
# 6. the new event types pass the durable append gate (HEDDLE-01)
# --------------------------------------------------------------------------- #


def test_interaction_events_pass_and_fail_the_append_gate() -> None:
    ok_start = Event.new(
        "r", EventType.INTERACTION_STARTED, "worker:x", {"interaction_id": "itx", "request": "hi"}
    )
    validate_for_append(ok_start)  # no raise
    ok_finish = Event.new(
        "r", EventType.INTERACTION_FINISHED, "worker:x", {"interaction_id": "itx", "cost_usd": 0.1}
    )
    validate_for_append(ok_finish)  # no raise
    # a forged source is still refused for the new types
    forged = Event.new("r", EventType.INTERACTION_STARTED, "attacker", {"interaction_id": "itx"})
    with pytest.raises(EventAppendError):
        validate_for_append(forged)


# --------------------------------------------------------------------------- #
# 7. real Postgres round-trip — proves the new types survive the true append
#    gate + content-addressed cache (skips cleanly with no local `heddle` db)
# --------------------------------------------------------------------------- #


def test_real_store_export_import_round_trip(store: EventStore, tmp_path: Path) -> None:
    from ulid import ULID

    run_id = f"itx-test-{ULID()}"
    trace = _record_fake_interaction(store, run_id, iid=f"itx-{ULID()}")
    original = get_interaction(store, run_id, trace.interaction_id)
    assert original is not None
    assert len(original.llm_calls) == 2
    assert original.exact_cost is True

    bundle_dir = export_interaction(store, run_id, trace.interaction_id, tmp_path)
    # re-land under a fresh id in the SAME real store (proves the append gate
    # accepts every re-landed event, incl. the interaction brackets)
    new_id = f"reland-{ULID()}"
    landed = import_bundle(store, bundle_dir, new_run_id=new_id)
    assert landed == new_id

    imported = get_interaction(store, new_id, trace.interaction_id)
    assert imported is not None
    assert _fidelity_essence(imported) == _fidelity_essence(original)
