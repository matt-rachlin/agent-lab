"""Approval-broker round-trip tests (migration 021 / ADR-071).

These exercise :class:`lab.platform.approvals.BrokerApprover` and the module
funcs ``resolve_request`` / ``list_pending`` against the real ``lab`` Postgres
db (the table lives there). They skip cleanly when Postgres is unreachable —
same posture as ``packages/lab-heddle/tests/conftest.py``.

Every row inserted carries a unique ``test-<uuid>`` ``run_ref`` so concurrent
runs never collide; the ``lab_dsn`` fixture deletes ``run_ref LIKE 'test-%'``
rows on teardown.
"""

from __future__ import annotations

import contextlib
import threading
import time
import uuid
from collections.abc import Iterator

import psycopg
import pytest

from lab.platform.approvals import (
    BrokerApprover,
    _lab_dsn,
    list_pending,
    resolve_request,
)


def _reachable(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn, connect_timeout=2):
            return True
    except Exception:
        return False


def _resolve_lab_dsn() -> str | None:
    for dsn in (_lab_dsn(), "postgresql:///lab", "host=127.0.0.1 dbname=lab user=m"):
        if dsn and _reachable(dsn):
            return dsn
    return None


@pytest.fixture
def lab_dsn() -> Iterator[str]:
    dsn = _resolve_lab_dsn()
    if dsn is None:
        pytest.skip("lab Postgres not reachable; skipping approval-broker tests")
    yield dsn
    with contextlib.suppress(Exception), psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("DELETE FROM approval_requests WHERE run_ref LIKE 'test-%'")
        conn.commit()


def _make_request(run_ref: str) -> dict[str, object]:
    return {
        "actor": "test-agent",
        "tool": "shell_exec",
        "side_effect": "write",
        "capability": "fs.write",
        "args": {"cmd": "echo hi"},
        "context": {"conversation": [{"role": "user", "content": "do it"}]},
        "run_ref": run_ref,
    }


def _wait_for_pending(dsn: str, run_ref: str, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for row in list_pending(dsn=dsn):
            if row["run_ref"] == run_ref:
                return int(row["id"])
        time.sleep(0.05)
    raise AssertionError(f"pending request for {run_ref!r} never appeared")


def _status_of(dsn: str, run_ref: str) -> str | None:
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        row = conn.execute(
            "SELECT status FROM approval_requests WHERE run_ref = %s ORDER BY id DESC LIMIT 1",
            (run_ref,),
        ).fetchone()
    return None if row is None else str(row[0])


def _run_in_thread(
    approver: BrokerApprover, request: dict[str, object]
) -> tuple[threading.Thread, dict[str, bool]]:
    result: dict[str, bool] = {}

    def _call() -> None:
        result["verdict"] = approver(request)

    thread = threading.Thread(target=_call, name="broker-call")
    thread.start()
    return thread, result


def test_broker_roundtrip_approve_unblocks_and_returns_true(lab_dsn: str) -> None:
    run_ref = f"test-{uuid.uuid4()}"
    approver = BrokerApprover(run_ref=run_ref, timeout_s=30.0, dsn=lab_dsn)
    thread, result = _run_in_thread(approver, _make_request(run_ref))
    try:
        request_id = _wait_for_pending(lab_dsn, run_ref)
        # list_pending surfaces the parked request to the GUI inbox.
        assert any(row["run_ref"] == run_ref for row in list_pending(dsn=lab_dsn))
        # Resolving a pending row transitions it and returns True.
        assert resolve_request(request_id, approved=True, resolved_by="tester", dsn=lab_dsn) is True
        thread.join(timeout=10.0)
        assert not thread.is_alive(), "broker call did not unblock after resolution"
        assert result["verdict"] is True
    finally:
        thread.join(timeout=10.0)


def test_broker_roundtrip_deny_returns_false(lab_dsn: str) -> None:
    run_ref = f"test-{uuid.uuid4()}"
    approver = BrokerApprover(run_ref=run_ref, timeout_s=30.0, dsn=lab_dsn)
    thread, result = _run_in_thread(approver, _make_request(run_ref))
    try:
        request_id = _wait_for_pending(lab_dsn, run_ref)
        assert (
            resolve_request(request_id, approved=False, resolved_by="tester", dsn=lab_dsn) is True
        )
        thread.join(timeout=10.0)
        assert not thread.is_alive()
        assert result["verdict"] is False
    finally:
        thread.join(timeout=10.0)


def test_resolve_request_absent_id_returns_false(lab_dsn: str) -> None:
    # No such row → nothing transitioned.
    assert (
        resolve_request(9_223_372_036_854_775_000, approved=True, resolved_by="tester", dsn=lab_dsn)
        is False
    )


def test_broker_timeout_returns_false_and_marks_status_timeout(lab_dsn: str) -> None:
    run_ref = f"test-{uuid.uuid4()}"
    # timeout_s ~0 → the very first poll is already past the deadline: fast deny.
    approver = BrokerApprover(run_ref=run_ref, timeout_s=0.01, dsn=lab_dsn)
    verdict = approver(_make_request(run_ref))
    assert verdict is False
    # The broker holds a writer DSN here, so it records the timeout resolution.
    assert _status_of(lab_dsn, run_ref) == "timeout"


def test_broker_fails_closed_on_db_error(lab_dsn: str) -> None:
    # Unreachable DSN (nothing listens on port 1) → can't insert the request.
    # The broker must deny (False) without raising, never leave a gate open.
    bad = BrokerApprover(
        run_ref="test-bad", timeout_s=1.0, dsn="host=127.0.0.1 port=1 dbname=lab user=nobody"
    )
    assert bad(_make_request("test-bad")) is False


def test_agent_role_can_ask_but_cannot_self_resolve(lab_dsn: str) -> None:
    """HEDDLE-04 schema gate: the containerized agent role can INSERT/SELECT its
    request but is DENIED UPDATE — it can ask, never self-approve (migration 021).

    Proven via the grant matrix (has_table_privilege) so no agent credential is
    needed; skips if the least-privilege role is not provisioned in this db."""
    with psycopg.connect(lab_dsn, connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime'")
        if cur.fetchone() is None:
            pytest.skip("lab_agent_runtime role not provisioned (migration 019)")
        cur.execute(
            """
            SELECT
              has_table_privilege('lab_agent_runtime', 'approval_requests', 'INSERT'),
              has_table_privilege('lab_agent_runtime', 'approval_requests', 'SELECT'),
              has_table_privilege('lab_agent_runtime', 'approval_requests', 'UPDATE'),
              has_table_privilege('lab_agent_runtime', 'approval_requests', 'DELETE')
            """
        )
        insert_ok, select_ok, update_ok, delete_ok = cur.fetchone()  # type: ignore[misc]
    assert insert_ok  # can ask
    assert select_ok  # can observe resolution
    assert not update_ok  # cannot self-resolve — the gate-not-bypass rule
    assert not delete_ok


def test_broker_enabled_only_on_explicit_dispatch_property(monkeypatch: pytest.MonkeyPatch) -> None:
    """HEDDLE-04: the broker activates only on the explicit HEDDLE_APPROVALS
    dispatch property, and is fail-closed OFF by default (never ambiently on)."""
    monkeypatch.delenv("HEDDLE_APPROVALS", raising=False)
    assert BrokerApprover.enabled() is False
    for falsey in ("", "0", "no", "off"):
        monkeypatch.setenv("HEDDLE_APPROVALS", falsey)
        assert BrokerApprover.enabled() is False, falsey
    for truthy in ("1", "true", "yes"):
        monkeypatch.setenv("HEDDLE_APPROVALS", truthy)
        assert BrokerApprover.enabled() is True, truthy
