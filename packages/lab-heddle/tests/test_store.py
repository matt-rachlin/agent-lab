"""Store: append→replay round-trip, gap-free seq, projection, post-commit publish.

Skips cleanly when no local `heddle` Postgres is reachable (see conftest).
"""

from __future__ import annotations

import psycopg
import pytest
from lab.heddle.runs.events import Event, EventAppendError, EventType, worker_source
from lab.heddle.runs.store import WRITER_ROLE, EventStore, RunStatus, project


def _seed(store: EventStore, run_id: str) -> list[Event]:
    e1 = store.append_event(
        Event.new(run_id, EventType.RUN_STARTED, "orchestrator", {"agent": "a", "goal": "g"})
    )
    e2 = store.append_event(
        Event.new(
            run_id,
            EventType.ACTION_PROPOSED,
            worker_source("w1"),
            {"action": "echo", "args": {"t": "x"}},
            caused_by=e1.id,
        )
    )
    e3 = store.append_event(
        Event.new(run_id, EventType.OBSERVATION_RECEIVED, worker_source("w1"), {"observation": "x"})
    )
    e4 = store.append_event(
        Event.new(run_id, EventType.RUN_FINISHED, "orchestrator", {"result": "ok"}, caused_by=e3.id)
    )
    return [e1, e2, e3, e4]


def test_append_replay_round_trip(store: EventStore, run_id: str) -> None:
    seeded = _seed(store, run_id)
    replayed = store.replay(run_id)
    assert [e.id for e in replayed] == [e.id for e in seeded]
    assert replayed[0].payload == {"agent": "a", "goal": "g"}
    assert replayed[1].caused_by == seeded[0].id


def test_seq_is_gap_free_and_ordered(store: EventStore, run_id: str) -> None:
    _seed(store, run_id)
    seqs = [e.seq for e in store.replay(run_id)]
    assert seqs == [0, 1, 2, 3]


def test_append_ignores_incoming_seq(store: EventStore, run_id: str) -> None:
    # Even if the caller sets a bogus seq, the store reassigns gap-free.
    store.append_event(
        Event.new(run_id, EventType.RUN_STARTED, "orchestrator", {"agent": "a"}).with_seq(999)
    )
    assert store.replay(run_id)[0].seq == 0


def test_projection_correctness(store: EventStore, run_id: str) -> None:
    _seed(store, run_id)
    state = store.project(run_id)
    assert state.status == RunStatus.FINISHED
    assert state.agent == "a"
    assert state.goal == "g"
    assert state.last_action == {"action": "echo", "args": {"t": "x"}}
    assert state.last_observation == "x"
    assert state.result == "ok"
    assert state.event_count == 4
    assert state.last_seq == 3


def test_projection_pause_resume() -> None:
    run = "r-local"
    events = [
        Event.new(run, EventType.RUN_STARTED, "orchestrator", {"agent": "a"}).with_seq(0),
        Event.new(run, EventType.MESSAGE_EMITTED, "human", {"role": "user", "text": "hi"}).with_seq(
            1
        ),
        Event.new(run, EventType.RUN_PAUSED, "human", {"reason": "look"}).with_seq(2),
        Event.new(run, EventType.RUN_RESUMED, "human").with_seq(3),
    ]
    state = project(events)
    assert state.status == RunStatus.RUNNING
    assert state.messages == [{"role": "user", "text": "hi"}]


def test_project_empty_is_idle() -> None:
    state = project([])
    assert state.status == RunStatus.IDLE
    assert state.event_count == 0


def test_request_hash_persisted(store: EventStore, run_id: str) -> None:
    req = store.append_event(
        Event.new(
            run_id, EventType.LLM_REQUESTED, "orchestrator", {"model": "kimi", "messages": []}
        )
    )
    got = store.replay(run_id)[0]
    assert got.request_hash == req.request_hash
    assert got.request_hash is not None


class _OrderSpyBus:
    """A stand-in bus that asserts the row is already committed when published."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.published: list[str] = []
        self.visible_at_publish: list[bool] = []

    def publish(self, event: Event) -> None:
        # If publish runs strictly post-commit, the row must be readable in a
        # fresh connection at this moment.
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM events WHERE id = %s", (event.id,))
            self.visible_at_publish.append(cur.fetchone() is not None)
        self.published.append(event.id)


def test_publish_fires_after_commit(store: EventStore, run_id: str) -> None:
    spy = _OrderSpyBus(store.dsn)
    s = EventStore(dsn=store.dsn, bus=spy)  # type: ignore[arg-type]
    ev = s.append_event(Event.new(run_id, EventType.RUN_STARTED, "orchestrator", {"agent": "a"}))
    assert spy.published == [ev.id]
    assert spy.visible_at_publish == [True]  # committed before the publish fired


# --- HEDDLE-01: the durable fact boundary (real-Postgres proofs) ------------- #


def test_append_rejects_forged_source(store: EventStore, run_id: str) -> None:
    """A malformed/forged source is refused before any row is written."""
    forged = Event.new(run_id, EventType.RUN_STARTED, "attacker", {"agent": "a"})
    with pytest.raises(EventAppendError, match="forged/malformed source"):
        store.append_event(forged)
    assert store.replay(run_id) == []  # nothing was written


def test_append_rejects_malformed_payload(store: EventStore, run_id: str) -> None:
    """A payload missing a required typed field is refused at append."""
    # RunErrored requires ``error``; an empty payload must not enter the log.
    bad = Event.new(run_id, EventType.RUN_ERRORED, "orchestrator", {})
    with pytest.raises(EventAppendError, match="malformed RunErrored payload"):
        store.append_event(bad)
    assert store.replay(run_id) == []


def test_append_only_blocks_update_and_delete(store: EventStore, run_id: str) -> None:
    """The DB triggers make UPDATE/DELETE/TRUNCATE fail even for the owner."""
    _seed(store, run_id)
    for sql in (
        "UPDATE events SET payload = '{}'::jsonb WHERE run_id = %s",
        "DELETE FROM events WHERE run_id = %s",
    ):
        with (
            psycopg.connect(store.dsn) as conn,
            conn.cursor() as cur,
            pytest.raises(psycopg.errors.RaiseException, match="append-only violation"),
        ):
            cur.execute(sql, (run_id,))
    # TRUNCATE is statement-level, no run filter.
    with (
        psycopg.connect(store.dsn) as conn,
        conn.cursor() as cur,
        pytest.raises(psycopg.errors.RaiseException, match="append-only violation"),
    ):
        cur.execute("TRUNCATE events")
    # The seeded rows survived every rejected mutation.
    assert len(store.replay(run_id)) == 4


def test_replay_tolerates_historical_extra_fields(store: EventStore, run_id: str) -> None:
    """A row carrying a retired/unknown payload field still replays (extra=ignore)."""
    # Insert a valid RunStarted then a raw row with an extra field the current
    # typed model does not declare, bypassing the append gate the way a
    # historical writer's row would already sit in the table.
    store.append_event(Event.new(run_id, EventType.RUN_STARTED, "orchestrator", {"agent": "a"}))
    with psycopg.connect(store.dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO events (run_id, seq, id, type, source, ts, payload)
            VALUES (%s, 1, %s, %s, 'orchestrator', now(),
                    '{"result": "ok", "retired_field": 1}'::jsonb)
            """,
            (run_id, f"{run_id}-legacy", EventType.RUN_FINISHED.value),
        )
    replayed = store.replay(run_id)
    assert len(replayed) == 2
    assert store.project(run_id).status == RunStatus.FINISHED  # parses despite the extra key


def test_writer_role_grant_matrix(store: EventStore) -> None:
    """The least-privilege writer role holds INSERT+SELECT but not UPDATE/DELETE."""
    store.ensure_writer_role()
    with psycopg.connect(store.dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              has_table_privilege(%s, 'events', 'INSERT'),
              has_table_privilege(%s, 'events', 'SELECT'),
              has_table_privilege(%s, 'events', 'UPDATE'),
              has_table_privilege(%s, 'events', 'DELETE')
            """,
            (WRITER_ROLE, WRITER_ROLE, WRITER_ROLE, WRITER_ROLE),
        )
        insert_ok, select_ok, update_ok, delete_ok = cur.fetchone()  # type: ignore[misc]
    assert insert_ok
    assert select_ok
    assert not update_ok
    assert not delete_ok
