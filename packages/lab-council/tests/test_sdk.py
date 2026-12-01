"""Lab-agent SDK shim: ``agent_run`` + ``Consultation`` (R30-R31, design §7).

Two layers, mirroring ``test_engine`` (mock the ``lab_completion`` boundary)
and ``test_ledger`` (throwaway ``council_test_<rand>`` schema):

* Unit tests stub the :class:`Bus` and no-op the ledger writes to assert the
  ``lab.agent.*`` event spine, session-id generation, consult nesting
  (``parent_id`` = run id), the target-selection of ``.outcome``, and the
  before-``.ask`` guard — all offline.
* Integration tests route the engine's ledger writes into a throwaway schema
  to prove ``.ask`` persists a ``consultations`` row indistinguishable from a
  CLI consult and ``.outcome`` writes the ``outcomes`` row (R31).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from psycopg import sql
from psycopg_pool import ConnectionPool

import lab.council.litellm as council_litellm
from lab.council.ledger import migrate, queries
from lab.council.registry import load_registry
from lab.council.sdk import Consultation, ConsultationError, agent_run


def _make_completion() -> Any:
    def fake(*, model: str, messages: list[dict[str, str]], **kw: Any) -> dict[str, Any]:
        return {
            "choices": [{"message": {"content": f"answer from {model}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 7, "cost_usd": 0.001},
        }

    return fake


@pytest.fixture
def reg(registry_path: Path):  # type: ignore[no-untyped-def]
    return load_registry(registry_path)


@pytest.fixture(autouse=True)
def _mock_transport(monkeypatch: pytest.MonkeyPatch, registry_path: Path) -> None:
    """Mock the LiteLLM transport for every SDK test; keep the engine's
    default registry load pointed at the real seed registry."""
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion())


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Replace ``sdk.Bus`` with a recorder so every emitted :class:`Event`
    (from ``agent_run``, ``engine.consult``, and ``Consultation.ask``) lands
    in one list, in emission order."""
    events: list[Any] = []

    class _RecordingBus:
        def __init__(self) -> None:
            self.enabled = True

        def emit(self, event: Any) -> None:
            events.append(event)

        def set_consult_state(self, consult_id: str, state: dict[str, Any]) -> None:
            pass

    monkeypatch.setattr("lab.council.sdk.Bus", _RecordingBus)
    return events


@pytest.fixture
def no_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    """No-op the durable writes so unit tests never touch Postgres."""
    monkeypatch.setattr(queries, "insert_consultation", lambda **kw: kw["consultation_id"])
    monkeypatch.setattr(queries, "insert_event", lambda *a, **kw: None)


def _by_type(events: list[Any], type_: str) -> list[Any]:
    return [e for e in events if e.type == type_]


# --- session id + nesting -------------------------------------------------


def test_agent_run_generates_session_id() -> None:
    run = agent_run("stats_consultant")
    with run:
        assert run.session_id.startswith("lab-stats_consultant-")
        assert run.id.startswith("lab-agent-")


def test_agent_run_honors_explicit_session_id() -> None:
    with agent_run("a", session_id="cc-supplied") as run:
        assert run.session_id == "cc-supplied"


def test_consultation_nests_under_run(reg: Any) -> None:
    with agent_run("stats_consultant", role="delegate") as run:
        c = Consultation(mode="advise", tag="math", session_id=run.session_id)
        # inherits the run's session_id, stitches beneath the run's node id
        assert c.session_id == run.session_id
        assert c.parent_id == run.id


def test_consultation_without_run_has_no_spine() -> None:
    c = Consultation(mode="advise", tag="math")
    assert c.session_id is None
    assert c.parent_id is None


def test_explicit_parent_id_not_overridden() -> None:
    with agent_run("a") as run:
        c = Consultation(mode="advise", tag="math", parent_id="explicit-parent")
        assert c.parent_id == "explicit-parent"
        assert c.session_id == run.session_id  # session still inherited


# --- events emitted -------------------------------------------------------


def test_lifecycle_and_consult_events(captured: list[Any], no_ledger: None, reg: Any) -> None:
    with (
        agent_run("stats_consultant", role="delegate") as run,
        Consultation(mode="advise", tag="math", session_id=run.session_id) as c,
    ):
        answer = c.ask("Is this estimator unbiased?")

    assert answer == "answer from deepseek-v4-pro-cloud"

    start = _by_type(captured, "lab.agent.start")
    assert len(start) == 1
    assert start[0].payload == {
        "agent_name": "stats_consultant",
        "role": "delegate",
        "agent_id": run.id,
    }
    assert start[0].session_id == run.session_id
    assert start[0].parent_id is None

    end = _by_type(captured, "lab.agent.end")
    assert len(end) == 1
    assert end[0].payload["agent_name"] == "stats_consultant"
    assert end[0].payload["role"] == "delegate"
    assert end[0].payload["ok"] is True
    assert isinstance(end[0].payload["duration_ms"], int)
    assert end[0].payload["agent_id"] == run.id

    # engine emitted the CLI-identical consult.* pair, nested under the run
    consult_end = _by_type(captured, "consult.end")
    assert len(consult_end) == 1
    assert consult_end[0].parent_id == run.id
    assert consult_end[0].session_id == run.session_id

    agent_consult = _by_type(captured, "lab.agent.consult")
    assert len(agent_consult) == 1
    p = agent_consult[0].payload
    assert p["consultation_id"] == str(c.id)
    assert p["model_ids"] == ["deepseek-v4-pro"]
    assert p["mode"] == "advise"
    assert p["tag"] == "math"
    assert p["ok"] is True
    # agent context rides along (design §4: consult.end shape + agent context)
    assert p["agent_name"] == "stats_consultant"
    assert p["role"] == "delegate"
    assert p["agent_id"] == run.id
    assert agent_consult[0].parent_id == run.id


def test_ask_tracks_ids(captured: list[Any], no_ledger: None, reg: Any) -> None:
    with agent_run("a") as run:
        c = Consultation(mode="advise", tag="math", session_id=run.session_id)
        c.ask("q1")
        first = c.id
        c.ask("q2")
    assert c.ids == [first, c.id]
    assert first != c.id
    assert len(c.ids) == 2


def test_exception_in_run_marks_end_not_ok(captured: list[Any]) -> None:
    with pytest.raises(ValueError, match="boom"), agent_run("a", role="delegate"):
        raise ValueError("boom")
    end = _by_type(captured, "lab.agent.end")
    assert len(end) == 1
    assert end[0].payload["ok"] is False


# --- outcome selection + guard --------------------------------------------


def test_outcome_before_ask_raises() -> None:
    c = Consultation(mode="advise", tag="math")
    with pytest.raises(ConsultationError, match="nothing to mark"):
        c.outcome(changed=True)


def test_outcome_targets_latest_or_override(
    captured: list[Any], no_ledger: None, monkeypatch: pytest.MonkeyPatch, reg: Any
) -> None:
    marked: list[tuple[uuid.UUID, bool, str | None]] = []
    monkeypatch.setattr(
        queries,
        "mark_outcome",
        lambda **kw: marked.append((kw["consultation_id"], kw["changed"], kw["note"])),
    )
    with agent_run("a") as run:
        c = Consultation(mode="advise", tag="math", session_id=run.session_id)
        c.ask("q1")
        first = c.id
        c.ask("q2")
        latest = c.id
        c.outcome(changed=True, note="acted")  # latest by default
        c.outcome(changed=False, consultation_id=first)  # explicit override
    assert marked[0] == (latest, True, "acted")
    assert marked[1] == (first, False, None)


# --- integration: real ledger via a throwaway schema ----------------------


@pytest.fixture
def routed_ledger(
    pg_schema: tuple[str, ConnectionPool[Any]], monkeypatch: pytest.MonkeyPatch
) -> tuple[str, ConnectionPool[Any]]:
    """Route the engine's default-schema ledger writes into the throwaway
    schema so ``.ask`` / ``.outcome`` persist there (the engine takes no
    schema argument — this proves the *real* write path, R31)."""
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)

    def _route(name: str) -> None:
        orig = getattr(queries, name)

        def wrapped(*a: Any, **kw: Any) -> Any:
            kw.setdefault("schema", schema)
            kw.setdefault("pool", pool)
            return orig(*a, **kw)

        monkeypatch.setattr(queries, name, wrapped)

    for n in ("insert_consultation", "insert_event", "mark_outcome"):
        _route(n)
    return schema, pool


@pytest.mark.integration
def test_ask_persists_consultation_row(
    routed_ledger: tuple[str, ConnectionPool[Any]], reg: Any
) -> None:
    schema, pool = routed_ledger
    with (
        agent_run("agent-x", role="delegate") as run,
        Consultation(mode="advise", tag="math", session_id=run.session_id) as c,
    ):
        c.ask("Is this estimator unbiased?")
    assert c.id is not None
    row = queries.get_consultation(c.id, schema=schema, pool=pool)
    assert row is not None
    # Indistinguishable from a CLI consult: same engine, same row shape (R31).
    assert row.mode == "advise"
    assert row.tag == "math"
    assert row.model_ids == ["deepseek-v4-pro"]
    assert row.session_id == run.session_id
    assert row.parent_id == run.id
    assert row.ok is True


@pytest.mark.integration
def test_outcome_writes_outcomes_row(
    routed_ledger: tuple[str, ConnectionPool[Any]], reg: Any
) -> None:
    schema, pool = routed_ledger
    with (
        agent_run("agent-x") as run,
        Consultation(mode="advise", tag="math", session_id=run.session_id) as c,
    ):
        c.ask("q")
    # ``.outcome`` is usable after both context managers have exited.
    c.outcome(changed=True, note="switched to the robust estimator")
    assert c.id is not None
    with pool.connection() as conn:
        row = conn.execute(
            sql.SQL(
                "select consultation_id, changed, note from {}.outcomes where consultation_id = %s"
            ).format(sql.Identifier(schema)),
            (c.id,),
        ).fetchone()
    assert row is not None
    assert row[0] == c.id
    assert row[1] is True
    assert row[2] == "switched to the robust estimator"

    # hit-rate join sees the marked consult (R25)
    rates = queries.hit_rates(schema=schema, pool=pool)
    hit = next(r for r in rates if r.model_id == "deepseek-v4-pro" and r.tag == "math")
    assert hit.n_marked == 1
    assert hit.hit_rate == pytest.approx(1.0)
