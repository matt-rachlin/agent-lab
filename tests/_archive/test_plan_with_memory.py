"""Unit tests for ``lab.bodies.plan_with_memory``.

Validates the Phase 2 composition that wraps ``plan_then_execute`` with
episodic recall + record (Phase 1 E / ADR-030) and uses ``Message[T]``
envelopes (Phase 1 B / ADR-033) for stage handoffs.

Strategy:

* Mock the LLM at the boundary the composition crosses — i.e. substitute
  ``plan_then_execute_fn`` with an in-test fake. No ``run_agent`` /
  LiteLLM calls.
* Mock the episodic store at ``psycopg.connect``, reusing the
  in-memory ``_FakeConn`` shape used by ``tests/unit/test_memory_store.py``.
* Capture every emitted ``Message`` via the ``on_message`` hook and
  assert envelope shape (sender / recipient / stage / typed payload /
  trace lineage).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from lab.bodies.plan_then_execute.body import PlanStep, PlanThenExecuteResult
from lab.bodies._archive.plan_with_memory import (
    MemoryRecallPayload,
    PlanWithMemoryResult,
    TrajectorySummaryPayload,
    plan_with_memory,
)
from lab.platform.memory_store import EpisodicEntry, remember
from lab.platform.messaging import Message

# --- Fake psycopg conn (mirrors tests/unit/test_memory_store.py) --------- #


class _Row:
    __slots__ = (
        "agent",
        "content",
        "created_at",
        "dedup_hash",
        "embedding",
        "episodic_id",
        "metadata",
        "retired_at",
        "role",
    )

    def __init__(
        self,
        episodic_id: int,
        agent: str,
        role: str,
        content: str,
        embedding: str | None,
        metadata: dict[str, Any],
        created_at: datetime,
        retired_at: datetime | None,
        dedup_hash: str,
    ) -> None:
        self.episodic_id = episodic_id
        self.agent = agent
        self.role = role
        self.content = content
        self.embedding = embedding
        self.metadata = metadata
        self.created_at = created_at
        self.retired_at = retired_at
        self.dedup_hash = dedup_hash


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn
        self._result: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        sql_norm = " ".join(sql.split())
        if sql_norm.startswith("SELECT episodic_id FROM episodic WHERE agent="):
            agent, role, h = params
            self._result = [
                (r.episodic_id,)
                for r in self._conn.rows
                if r.agent == agent
                and r.role == role
                and r.dedup_hash == h
                and r.retired_at is None
            ][:1]
            return
        if sql_norm.startswith("INSERT INTO episodic"):
            agent, role, content, embedding, metadata, h = params
            new_id = len(self._conn.rows) + 1
            row = _Row(
                episodic_id=new_id,
                agent=agent,
                role=role,
                content=content,
                embedding=embedding,
                metadata=getattr(metadata, "obj", metadata) or {},
                created_at=datetime.now(tz=UTC),
                retired_at=None,
                dedup_hash=h,
            )
            self._conn.rows.append(row)
            self._result = [(new_id,)]
            return
        if sql_norm.startswith(
            "SELECT episodic_id, agent, role, content, metadata, created_at "
            "FROM episodic WHERE agent="
        ):
            if "embedding <=>" in sql_norm and "ANY(%s)" in sql_norm:
                agent, role_list, _vec, k = params
                candidates = [
                    r
                    for r in self._conn.rows
                    if r.agent == agent and r.retired_at is None and r.role in set(role_list)
                ]
            elif "embedding <=>" in sql_norm:
                agent, _vec, k = params
                candidates = [
                    r for r in self._conn.rows if r.agent == agent and r.retired_at is None
                ]
            elif "LIKE %s" in sql_norm and "ANY(%s)" in sql_norm:
                agent, like, role_list, k = params
                needle = like.strip("%")
                candidates = [
                    r
                    for r in self._conn.rows
                    if r.agent == agent
                    and r.retired_at is None
                    and needle in r.content.lower()
                    and r.role in set(role_list)
                ]
                candidates.sort(key=lambda r: r.created_at, reverse=True)
            else:
                agent, like, k = params
                needle = like.strip("%")
                candidates = [
                    r
                    for r in self._conn.rows
                    if r.agent == agent and r.retired_at is None and needle in r.content.lower()
                ]
                candidates.sort(key=lambda r: r.created_at, reverse=True)
            self._result = [
                (r.episodic_id, r.agent, r.role, r.content, r.metadata, r.created_at)
                for r in candidates[:k]
            ]
            return
        if sql_norm.startswith("UPDATE episodic SET retired_at = now() WHERE episodic_id ="):
            (episodic_id,) = params
            for r in self._conn.rows:
                if r.episodic_id == episodic_id and r.retired_at is None:
                    r.retired_at = datetime.now(tz=UTC)
            self._result = []
            return
        if sql_norm.startswith("UPDATE episodic SET retired_at = now() WHERE agent ="):
            agent, days = params
            cutoff = datetime.now(tz=UTC) - timedelta(days=days)
            retired_ids: list[tuple[int]] = []
            for r in self._conn.rows:
                if r.agent == agent and r.retired_at is None and r.created_at < cutoff:
                    r.retired_at = datetime.now(tz=UTC)
                    retired_ids.append((r.episodic_id,))
            self._result = retired_ids
            return
        msg = f"unexpected SQL: {sql_norm}"
        raise AssertionError(msg)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._result[0] if self._result else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._result)


class _FakeConn:
    def __init__(self) -> None:
        self.rows: list[_Row] = []
        self.commits = 0

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1

    def close(self) -> None:
        return None

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def fake_conn(monkeypatch: pytest.MonkeyPatch) -> _FakeConn:
    """In-memory episodic-store stand-in. Patches psycopg.connect globally."""
    conn = _FakeConn()

    def _connect(*_a: Any, **_kw: Any) -> _FakeConn:
        return conn

    monkeypatch.setattr("lab.platform.memory_store.psycopg.connect", _connect)
    return conn


@pytest.fixture
def stub_embed() -> Any:
    """Deterministic 1024-dim embedder so memory_store doesn't soft-degrade."""

    def _embed(_text: str) -> list[float]:
        return [0.5] * 1024

    return _embed


@pytest.fixture
def message_bus() -> list[Message[Any]]:
    """Typed message-bus fixture — a flat list the test asserts against."""
    return []


def _mk_inner_result(
    *,
    final_answer: str = "unified",
    steps: list[PlanStep] | None = None,
    parse_ok: bool = True,
) -> PlanThenExecuteResult:
    if steps is None:
        steps = [
            PlanStep(step_id="s1", instruction="find X", output="X-result", ok=True),
            PlanStep(step_id="s2", instruction="find Y", output="Y-result", ok=True),
        ]
    return PlanThenExecuteResult(
        final_answer=final_answer,
        plan_raw='{"steps":[...]}',
        plan_parse_ok=parse_ok,
        steps=steps,
        planner_stop="stop",
        synthesizer_stop="stop",
    )


# --- 1. memory is queried before plan ----------------------------------- #


def test_recall_runs_before_plan_then_execute(
    fake_conn: _FakeConn,
    stub_embed: Any,
    message_bus: list[Message[Any]],
) -> None:
    """Stage 1 (recall) must complete before Stage 2 (plan) is invoked.

    We assert two things:

    * The fake plan_then_execute sees the recalled memories via the
      ``prior_memory`` kwarg (the 2026-06-19 standard convention —
      previously ``plan_with_memory`` pre-formatted the preamble into
      the ``task`` string; with ``plan_then_execute`` now accepting the
      kwarg directly the composition hands the raw memories through).
    * The first envelope on the bus is the recall envelope, emitted
      before the plan envelope.
    """
    # Seed a prior episode the recall stage should pick up.
    remember(
        EpisodicEntry(
            agent="planner_x",
            role="observation",
            content="prior fact about widgets",
        ),
        embed_fn=stub_embed,
    )

    captured_tasks: list[str] = []
    captured_prior: list[Any] = []

    def fake_pte(*, task: str, prior_memory: Any = None, **_kwargs: Any) -> PlanThenExecuteResult:
        captured_tasks.append(task)
        captured_prior.append(prior_memory)
        return _mk_inner_result()

    plan_with_memory(
        task="solve widget problem",
        agent="planner_x",
        k=3,
        embed_fn=stub_embed,
        on_message=message_bus.append,
        plan_then_execute_fn=fake_pte,
    )

    # Inner planner sees the raw task; the recalled memory rides on the
    # standard ``prior_memory`` kwarg per ``lab.bodies._episodic_types``.
    assert captured_tasks == ["solve widget problem"]
    assert len(captured_prior) == 1
    prior = captured_prior[0]
    assert prior is not None
    assert len(prior) == 1
    assert prior[0].content == "prior fact about widgets"
    assert prior[0].agent == "planner_x"

    # Bus ordering: recall envelope first, then plan envelope.
    stages_in_order = [m.stage for m in message_bus]
    assert stages_in_order[0] == "recall"
    assert "plan" in stages_in_order
    assert stages_in_order.index("recall") < stages_in_order.index("plan")


# --- 2. summary is written after execute --------------------------------- #


def test_trajectory_summary_persisted_after_execute(
    fake_conn: _FakeConn,
    stub_embed: Any,
    message_bus: list[Message[Any]],
) -> None:
    """Stage 3 (record) writes a summary row keyed by ``agent``."""

    def fake_pte(*, task: str, **_kwargs: Any) -> PlanThenExecuteResult:
        return _mk_inner_result(final_answer="the widget answer")

    res = plan_with_memory(
        task="solve widget problem",
        agent="planner_y",
        k=3,
        embed_fn=stub_embed,
        on_message=message_bus.append,
        plan_then_execute_fn=fake_pte,
    )
    assert isinstance(res, PlanWithMemoryResult)
    assert res.summary_episodic_id is not None

    # The persisted row is on the fake conn, owned by planner_y, role
    # "observation" (success path), content includes the final answer.
    recorded = [r for r in fake_conn.rows if r.agent == "planner_y"]
    assert len(recorded) == 1
    row = recorded[0]
    assert row.role == "observation"
    assert "the widget answer" in row.content
    # Metadata carries trace_id + task + success bookkeeping.
    assert row.metadata.get("trace_id") == res.trace_id
    assert row.metadata.get("task") == "solve widget problem"
    assert row.metadata.get("succeeded") is True
    assert row.metadata.get("step_count") == 2


def test_failure_path_persists_as_failure_role(
    fake_conn: _FakeConn,
    stub_embed: Any,
    message_bus: list[Message[Any]],
) -> None:
    """A failed trajectory is recorded with role='failure' for Reflexion."""
    failed_steps = [
        PlanStep(step_id="s1", instruction="find X", output="ok", ok=True),
        PlanStep(
            step_id="s2",
            instruction="find Y",
            output="",
            ok=False,
            error="ValueError: bad input",
        ),
    ]

    def fake_pte(*, task: str, **_kwargs: Any) -> PlanThenExecuteResult:
        return _mk_inner_result(steps=failed_steps, final_answer="partial")

    res = plan_with_memory(
        task="solve",
        agent="planner_fail",
        embed_fn=stub_embed,
        on_message=message_bus.append,
        plan_then_execute_fn=fake_pte,
    )

    recorded = [r for r in fake_conn.rows if r.agent == "planner_fail"]
    assert len(recorded) == 1
    row = recorded[0]
    assert row.role == "failure"
    assert "ValueError: bad input" in row.content
    assert row.metadata.get("succeeded") is False
    assert row.metadata.get("failed_step_count") == 1
    # The summary the result exposes mirrors what was persisted.
    assert "ValueError: bad input" in res.summary_text


# --- 3. message envelopes carry the right types -------------------------- #


def test_message_envelopes_have_typed_payloads_and_share_trace(
    fake_conn: _FakeConn,
    stub_embed: Any,
    message_bus: list[Message[Any]],
) -> None:
    """All three envelopes share a trace_id, chain parent_id, and carry the
    declared payload types (ADR-033 invariants)."""

    def fake_pte(*, task: str, **_kwargs: Any) -> PlanThenExecuteResult:
        return _mk_inner_result()

    res = plan_with_memory(
        task="t",
        agent="planner_z",
        embed_fn=stub_embed,
        on_message=message_bus.append,
        plan_then_execute_fn=fake_pte,
    )

    # Exactly 3 envelopes — recall, plan, record.
    assert len(message_bus) == 3
    recall_env, plan_env, record_env = message_bus

    # Stage labels are stable and declarative.
    assert recall_env.stage == "recall"
    assert plan_env.stage == "plan"
    assert record_env.stage == "record"

    # Trace lineage: same trace_id across all three; parent_id chained.
    assert recall_env.trace_id == plan_env.trace_id == record_env.trace_id == res.trace_id
    assert recall_env.parent_id is None  # head of trace
    assert plan_env.parent_id == recall_env.message_id
    assert record_env.parent_id == plan_env.message_id

    # Envelope version is the v1 literal — guards against silent bumps.
    assert recall_env.envelope_version == "v1"

    # Sender/recipient direction flips at the reply boundary.
    assert recall_env.sender == "memory_store"
    assert recall_env.recipient == "planner"
    assert plan_env.sender == "planner"
    assert plan_env.recipient == "memory_store"
    assert record_env.sender == "planner"
    assert record_env.recipient == "memory_store"

    # Typed payloads — the declared envelope types are what the bus sees.
    assert isinstance(recall_env.payload, MemoryRecallPayload)
    assert recall_env.payload.task == "t"
    assert isinstance(plan_env.payload, PlanThenExecuteResult)
    assert isinstance(record_env.payload, TrajectorySummaryPayload)
    assert record_env.payload.succeeded is True
    assert record_env.payload.step_count == 2


# --- 4. empty-memory short-circuit (cold-start path) --------------------- #


def test_cold_start_with_no_prior_memory_passes_task_through(
    fake_conn: _FakeConn,
    stub_embed: Any,
    message_bus: list[Message[Any]],
) -> None:
    """First run for a fresh agent: no preamble; raw task reaches the planner."""
    captured: list[str] = []

    def fake_pte(*, task: str, **_kwargs: Any) -> PlanThenExecuteResult:
        captured.append(task)
        return _mk_inner_result()

    res = plan_with_memory(
        task="fresh task",
        agent="never_seen",
        embed_fn=stub_embed,
        on_message=message_bus.append,
        plan_then_execute_fn=fake_pte,
    )

    assert res.recalled_count == 0
    # No memory preamble means the planner sees just the bare task.
    assert captured == ["fresh task"]
    # The recall envelope still fires (the stage runs; it just returns
    # an empty list); that's required for trace continuity.
    assert message_bus[0].stage == "recall"
    assert message_bus[0].payload.memories == []
