"""labjobs v2 client: v1 shim compatibility, fail-soft, client-side status machine.

No live services — Valkey is pointed at a dead port and Postgres is either
monkeypatched to fail (fail-soft path) or replaced by an in-memory fake (status
machine + event recording).
"""

from __future__ import annotations

import contextlib
from typing import Any

import psycopg
import pytest

from lab.platform.labjobs import Job, current_job
from lab.platform.labjobs import _protocol as P
from lab.platform.labjobs._client import Job as JobClass


@pytest.fixture(autouse=True)
def _dead_valkey(monkeypatch: pytest.MonkeyPatch) -> None:
    # Port 1 refuses connections → Live disables itself on construction.
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("LAB_VALKEY_PASSWORD", raising=False)


# ── fail-soft: both stores down, the workload never crashes ───────────────────
@pytest.fixture
def dead_pg(monkeypatch: pytest.MonkeyPatch) -> None:
    @contextlib.contextmanager
    def _boom() -> Any:
        raise psycopg.OperationalError("connection refused")
        yield  # pragma: no cover

    def _factory() -> Any:
        return _boom()

    monkeypatch.setattr("lab.platform.labjobs._store.pg_connection", _factory)


@pytest.mark.usefixtures("dead_pg")
def test_v1_shim_both_down_never_raises() -> None:
    # The exact v1 call shape must keep working (and never raise) with no stores.
    with Job("EXP-047b sweep") as job:
        assert current_job() is job
        assert job.status == P.STATUS_RUNNING
        assert job.degraded is True  # PG failure flipped the degraded flag
        bar = job.bar("cells", total=10)
        for i in range(10):
            bar.update(i + 1, message=f"cell-{i}")
        bar.advance()
        bar.fail(1, message="bad cell")
        job.log("done")
    assert current_job() is None


@pytest.mark.usefixtures("dead_pg")
def test_v2_submit_both_down_never_raises() -> None:
    with Job.submit(
        title="EXP-078 fault sweep",
        kind="experiment",
        description="grounds H2/H3",
        links={"exp": "EXP-078"},
        est_seconds=120,
    ) as job:
        assert job.title == "EXP-078 fault sweep"
        assert job.kind == "experiment"
        assert len(job.id) == 26  # a fresh ULID was minted
        job.wait_if_paused()  # no pause pending → returns immediately
        job.set_link("mlflow_run", "abc123")
    assert job.links["mlflow_run"] == "abc123"


@pytest.mark.usefixtures("dead_pg")
def test_attach_shim_constructs() -> None:
    # v1 attach: add bars/logs, does not own lifecycle → must not raise.
    with Job.attach("PARENTJOBID", "child") as job:
        assert job.id == "PARENTJOBID"
        job.bar("sub", total=3).advance()


# ── client-side status machine + event recording (in-memory fake store) ───────
class _FakeStore:
    def __init__(self) -> None:
        self.statuses: list[str] = []
        self.events: list[tuple[str, str, dict[str, Any]]] = []
        self.jobs: dict[str, Any] = {}

    def submit_job(self, **kw: Any) -> None:
        self.jobs[kw["job_id"]] = kw

    def append_event(self, job_id: str, type_: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append((job_id, type_, payload or {}))

    def set_status(self, job_id: str, status: str, **kw: Any) -> None:
        self.statuses.append(status)

    def set_links(self, job_id: str, links: dict[str, Any]) -> None: ...
    def heartbeat(self, job_id: str) -> None: ...
    def adopt_info(self, job_id: str) -> None:
        return None


@pytest.fixture
def fake_store(monkeypatch: pytest.MonkeyPatch) -> _FakeStore:
    fake = _FakeStore()

    def _get_store() -> _FakeStore:
        return fake

    monkeypatch.setattr(JobClass, "_store", staticmethod(_get_store))
    return fake


def test_illegal_transition_records_rejection(fake_store: _FakeStore) -> None:
    job = Job.submit(title="t", kind="adhoc")
    with job:
        assert job.status == P.STATUS_RUNNING
        # Drive to a terminal state, then attempt an illegal resurrection.
        job._transition(P.STATUS_DONE)
        assert job.status == P.STATUS_DONE
        job._transition(P.STATUS_RUNNING)  # illegal from a terminal state
        assert job.status == P.STATUS_DONE  # unchanged
    rejects = [e for e in fake_store.events if e[1] == P.EVT_TRANSITION_REJECTED]
    assert len(rejects) == 1
    assert rejects[0][2] == {"from": P.STATUS_DONE, "to": P.STATUS_RUNNING}


def test_legal_transitions_recorded(fake_store: _FakeStore) -> None:
    job = Job.submit(title="t", kind="adhoc")
    with job:
        job._transition(P.STATUS_PAUSED)
        job._transition(P.STATUS_RUNNING)
    # job.start on enter, then update events for paused/running/done (on exit).
    updates = [e for e in fake_store.events if e[1] == P.EVT_JOB_UPDATE]
    seen = [e[2].get("status") for e in updates]
    assert P.STATUS_PAUSED in seen
    assert P.STATUS_DONE in seen  # clean __exit__ completes the job
    starts = [e for e in fake_store.events if e[1] == P.EVT_JOB_START]
    assert len(starts) == 1


def test_submit_rejects_disallowed_command_callback(fake_store: _FakeStore) -> None:
    # ValueError is a security boundary (command allowlist) — it must propagate
    # at submission, not be silently dropped (verifier Finding B).
    with pytest.raises(ValueError, match="argv\\[0\\]"):
        Job.submit(
            title="t",
            kind="adhoc",
            callback=[{"kind": "command", "argv": ["/tmp/claude/not_allowed.sh"]}],
        )
