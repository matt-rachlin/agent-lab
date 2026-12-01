"""labjobs v2 PG store: schema, CRUD, transitions, clear/retention, events.

Runs against the real ``lab`` Postgres and skips cleanly when it is unreachable —
the same posture as ``test_approvals.py``. Every job id is prefixed ``TESTLJ-``
so the teardown can delete just this run's rows (events cascade).
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import psycopg
import pytest

from lab.platform.labjobs import _protocol as P
from lab.platform.labjobs import _store


def _reachable(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn, connect_timeout=2):
            return True
    except Exception:
        return False


def _resolve_dsn() -> str | None:
    from lab.core.settings import get_settings

    for dsn in (get_settings().pg_dsn, "postgresql:///lab", "host=127.0.0.1 dbname=lab user=m"):
        if dsn and _reachable(dsn):
            return dsn
    return None


@pytest.fixture(scope="module")
def pg() -> Iterator[str]:
    dsn = _resolve_dsn()
    if dsn is None:
        pytest.skip("lab Postgres not reachable; skipping labjobs store tests")
    _store.ensure_schema()
    yield dsn
    with contextlib.suppress(Exception), psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("DELETE FROM labjob WHERE job_id LIKE 'TESTLJ-%'")
        conn.commit()


def _jid() -> str:
    return f"TESTLJ-{uuid.uuid4().hex[:12]}"


def test_submit_get_roundtrip(pg: str) -> None:
    jid = _jid()
    _store.submit_job(
        job_id=jid,
        title="store roundtrip",
        kind="experiment",
        description="desc",
        issuer="tester",
        links={"exp": "EXP-000", "pueue_task": 42},
        est_seconds=99,
        status=P.STATUS_QUEUED,
    )
    job = _store.get_job(jid)
    assert job is not None
    assert job.title == "store roundtrip"
    assert job.kind == "experiment"
    assert job.links["pueue_task"] == 42
    assert job.status == P.STATUS_QUEUED
    assert job.started_at is None  # queued jobs aren't started yet


def test_submit_idempotent(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="first", status=P.STATUS_QUEUED)
    _store.submit_job(job_id=jid, title="second", status=P.STATUS_RUNNING)  # ON CONFLICT DO NOTHING
    job = _store.get_job(jid)
    assert job is not None
    assert job.title == "first"


def test_status_and_links(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="t", status=P.STATUS_RUNNING)
    _store.set_links(jid, {"mlflow_run": "run-abc"})
    _store.set_status(jid, P.STATUS_DONE)
    job = _store.get_job(jid)
    assert job is not None
    assert job.status == P.STATUS_DONE
    assert job.links["mlflow_run"] == "run-abc"
    assert job.finished_at is not None  # terminal stamps finished_at


def test_list_filters(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="listme", kind="pipeline", status=P.STATUS_RUNNING)
    ids = {j.job_id for j in _store.list_jobs(kind="pipeline")}
    assert jid in ids
    assert jid not in {j.job_id for j in _store.list_jobs(cleared=True)}


def test_events_roundtrip(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="evented", status=P.STATUS_RUNNING)
    _store.append_event(jid, P.EVT_JOB_START, {"a": 1})
    _store.append_event(jid, P.EVT_JOB_UPDATE, {"status": "done"})
    evs = _store.events_for(jid)
    types = {e.type for e in evs}
    assert P.EVT_JOB_START in types
    assert P.EVT_JOB_UPDATE in types


def test_clear_and_clear_done(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="clearme", status=P.STATUS_RUNNING)
    _store.set_status(jid, P.STATUS_DONE)
    assert _store.clear_job(jid, "tester") is True
    assert _store.clear_job(jid, "tester") is False  # idempotent
    job = _store.get_job(jid)
    assert job is not None
    assert job.cleared_by == "tester"
    # clear_done sweeps terminal-uncleared jobs — SCOPED BY KIND.
    #
    # This assertion used to call clear_done(older_than_seconds=None) with no
    # scope at all. `pg` is the REAL lab database, so every run of this test
    # swept the live board: on 2026-07-15 it cleared 409 real jobs, 30 of them
    # unreconciled failures a human still needed to see. A test must never
    # mutate state it does not own.
    kind = "TESTLJ-clear"
    jid2 = _jid()
    _store.submit_job(job_id=jid2, title="c2", kind=kind, status=P.STATUS_RUNNING)
    _store.set_status(jid2, P.STATUS_FAILED, error="boom")
    n = _store.clear_done(older_than_seconds=None, by="tester", kind=kind)
    assert n == 1
    assert _store.get_job(jid2) is not None  # still queryable, just cleared


def test_clear_done_kind_scope_spares_other_jobs(pg: str) -> None:
    """Regression: an unscoped clear_done swept 409 live jobs from a test run."""
    mine, bystander = _jid(), _jid()
    _store.submit_job(job_id=mine, title="mine", kind="TESTLJ-scoped", status=P.STATUS_RUNNING)
    _store.submit_job(
        job_id=bystander, title="not mine", kind="TESTLJ-other", status=P.STATUS_RUNNING
    )
    for jid in (mine, bystander):
        _store.set_status(jid, P.STATUS_FAILED, error="boom")
    assert _store.clear_done(older_than_seconds=None, by="tester", kind="TESTLJ-scoped") == 1
    other = _store.get_job(bystander)
    assert other is not None
    assert other.cleared_at is None, "clear_done reached outside its kind scope"


def test_callback_delivery_guard(pg: str) -> None:
    jid = _jid()
    _store.submit_job(
        job_id=jid,
        title="cb",
        status=P.STATUS_RUNNING,
        callback=[{"kind": "crew-msg", "to": "m"}],
    )
    _store.set_status(jid, P.STATUS_DONE)
    pending = {j.job_id for j in _store.undelivered_terminal()}
    assert jid in pending
    _store.mark_callback_delivered(jid)
    assert jid not in {j.job_id for j in _store.undelivered_terminal()}


def test_purge_cleared_leaves_recent(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="recent", status=P.STATUS_RUNNING)
    _store.set_status(jid, P.STATUS_DONE)
    _store.clear_job(jid, "tester")
    # Just-cleared rows are far younger than the retention window → untouched.
    _store.purge_cleared(days=P.RETENTION_DAYS)
    assert _store.get_job(jid) is not None


# ── the board is live work (ADR-077 amendments) ───────────────────────────────
def test_succeeded_job_clears_itself(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="clean run", status=P.STATUS_RUNNING)
    _store.set_status(jid, P.STATUS_DONE)
    assert _store.autoclear_finished() >= 1
    job = _store.get_job(jid)
    assert job is not None
    assert job.cleared_at is not None
    assert job.cleared_by == "auto:done"
    assert jid not in {j.job_id for j in _store.list_jobs(cleared=False)}


def test_failed_and_terminated_also_clear_off_the_board(pg: str) -> None:
    """Every ending leaves the board — the board is live work, not an outbox.

    This asserted the opposite until 2026-07-15: failures used to stay until a
    human reconciled them. They now clear too, because the TUI's job-log pane
    reads finished jobs out of Postgres, so a failure is visible where history
    belongs instead of squatting on the live surface. `cleared_by` still says
    how it ended.
    """
    failed, killed = _jid(), _jid()
    for jid, status in ((failed, P.STATUS_FAILED), (killed, P.STATUS_TERMINATED)):
        _store.submit_job(job_id=jid, title="ended badly", status=P.STATUS_RUNNING)
        _store.set_status(jid, status)
    _store.autoclear_finished()
    board = {j.job_id for j in _store.list_jobs(cleared=False)}
    assert failed not in board
    assert killed not in board
    # Cleared is not deleted: both are still queryable, and say how they ended.
    assert _store.get_job(failed).cleared_by == "auto:failed"  # type: ignore[union-attr]
    assert _store.get_job(killed).cleared_by == "auto:terminated"  # type: ignore[union-attr]


def test_autoclear_waits_for_callback_delivery(pg: str) -> None:
    """Clearing puts a row on the path to purge; doing that with a callback still
    owed would delete the row before anyone was told the job finished.

    This matters more for a failure than it ever did for a success — a failure's
    callback is the one somebody is actually waiting on.
    """
    jid = _jid()
    _store.submit_job(
        job_id=jid,
        title="calls back",
        status=P.STATUS_RUNNING,
        callback={"kind": "crew_msg", "to": "someone"},
    )
    _store.set_status(jid, P.STATUS_FAILED, error="boom")
    _store.autoclear_finished()
    job = _store.get_job(jid)
    assert job is not None
    assert job.cleared_at is None, "cleared with its callback undelivered"
    # It is still visible to the callback sweep — clearing early would hide it.
    assert jid in {j.job_id for j in _store.undelivered_terminal()}
    _store.mark_callback_delivered(jid)
    _store.autoclear_finished()
    job = _store.get_job(jid)
    assert job is not None
    assert job.cleared_at is not None


def test_running_job_is_never_autocleared(pg: str) -> None:
    jid = _jid()
    _store.submit_job(job_id=jid, title="still going", status=P.STATUS_RUNNING)
    _store.autoclear_finished()
    job = _store.get_job(jid)
    assert job is not None
    assert job.cleared_at is None


def test_board_reads_in_queue_order_archive_reads_newest_first(pg: str) -> None:
    """The board is work (oldest first, the order it runs); the archive is a log."""
    first, second = _jid(), _jid()
    _store.submit_job(job_id=first, title="queued first", kind="ordertest")
    _store.submit_job(job_id=second, title="queued second", kind="ordertest")
    board = [j.job_id for j in _store.list_jobs(cleared=False, kind="ordertest")]
    assert board.index(first) < board.index(second), "board must read in run order"

    for jid in (first, second):
        _store.set_status(jid, P.STATUS_DONE)
        _store.clear_job(jid, "tester")
    archive = [j.job_id for j in _store.list_jobs(cleared=True, kind="ordertest")]
    assert archive.index(second) < archive.index(first), "archive should be newest-first"


def test_services_are_not_on_the_board(pg: str) -> None:
    """A service never finishes, so it could never clear itself off the board.

    Left in, a server is a permanent resident of a surface whose whole point is
    "these things want attention" — three of them were sitting on the live board
    when this was found.
    """
    svc, work = _jid(), _jid()
    _store.submit_job(
        job_id=svc, title="some server :8080", kind=P.KIND_SERVICE, status=P.STATUS_RUNNING
    )
    _store.submit_job(job_id=work, title="real work", kind="TESTLJ-work", status=P.STATUS_RUNNING)
    board = {j.job_id for j in _store.list_jobs(cleared=False)}
    assert work in board
    assert svc not in board, "a service leaked onto the board"
    # Naming the kind explicitly still returns them — excluded, not hidden.
    assert svc in {j.job_id for j in _store.list_jobs(cleared=False, kind=P.KIND_SERVICE)}
