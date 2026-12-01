"""End-to-end approval WIRING: toolsdk irreversible action → broker → inbox → resolve → gate.

This is the Wave-4 ``approval-wire`` seam. It does NOT re-test the broker (that
is ``packages/lab-platform/tests/test_approvals.py``) or the gate ladder (that is
``test_toolsdk.py``). It proves the *connection*: a deployed agent's irreversible
Tool SDK invocation, built through :meth:`InvocationContext.for_run` with the
Heddle approval broker enabled (``HEDDLE_APPROVALS=1``), routes its
``require_approval`` tier to the DURABLE broker so that

1. the call BLOCKS inside :func:`invoke_tool`, pending a human;
2. a ``pending`` row lands in ``approval_requests`` (migration 021) and surfaces
   through :func:`lab.platform.approvals.list_pending` — the exact reader the
   ``/api/approvals`` inbox uses;
3. a fake human resolving it via :func:`lab.platform.approvals.resolve_request`
   — the exact writer ``/api/approvals/{id}/resolve`` calls — unblocks the gate:
   *approved* → the tool RUNS (file written); *denied* → :class:`ApprovalDenied`.

Reused wholesale (not rebuilt): the 021 store, ``BrokerApprover``,
``list_pending``/``resolve_request``, ``FileWriteTool`` (the irreversible
reference tool), and the shared ``tool_gate.resolve_tier`` verdict. The only new
thing exercised here is the wiring: ``for_run`` defaulting the approver to
:func:`lab.platform.approvals.default_approver`.

Skips cleanly when the ``lab`` Postgres is unreachable (same posture as
``test_approvals.py``); every row carries a unique ``test-<uuid>`` ``run_ref``.
"""

from __future__ import annotations

import contextlib
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from lab.heddle.toolsdk import (
    ApprovalDenied,
    FileWriteTool,
    InvocationContext,
    invoke_tool,
)

from lab.platform.approvals import _lab_dsn, list_pending, resolve_request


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
        pytest.skip("lab Postgres not reachable; skipping approval-wire tests")
    yield dsn
    with contextlib.suppress(Exception), psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("DELETE FROM approval_requests WHERE run_ref LIKE 'test-%'")
        conn.commit()


@pytest.fixture
def broker_env(lab_dsn: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """Deployed-agent posture: broker on, containerized, and the broker's DSN is
    the reachable lab db (so ``for_run``'s default approver writes real rows)."""
    monkeypatch.setenv("HEDDLE_APPROVALS", "1")
    monkeypatch.setenv("LAB_AGENT_CONTAINERIZED", "1")
    monkeypatch.setenv("LAB_PG_DSN", lab_dsn)
    return lab_dsn


def _wait_for_pending(dsn: str, run_ref: str, timeout: float = 5.0) -> dict[str, Any]:
    """Poll the inbox reader (``list_pending``) until the parked request appears."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for row in list_pending(dsn=dsn):
            if row["run_ref"] == run_ref:
                return row
        time.sleep(0.05)
    raise AssertionError(f"pending request for {run_ref!r} never appeared in the inbox")


def _fake_human(
    dsn: str, run_ref: str, *, approved: bool
) -> tuple[threading.Thread, dict[str, Any]]:
    """A background 'human' watching the inbox; resolves the request when it shows."""
    seen: dict[str, Any] = {}

    def _watch() -> None:
        row = _wait_for_pending(dsn, run_ref)
        seen["request_id"] = int(row["id"])
        seen["tool"] = row["tool"]
        seen["side_effect"] = row["side_effect"]
        resolve_request(
            int(row["id"]),
            approved=approved,
            resolved_by="fake-human",
            dsn=dsn,
        )
        seen["resolved"] = True

    thread = threading.Thread(target=_watch, name="fake-human", daemon=True)
    thread.start()
    return thread, seen


def _write_context(run_ref: str) -> InvocationContext:
    """A deployed-run context for an irreversible ``file_write`` grant.

    No explicit approver: ``for_run`` must default it to the broker (the wiring
    under test). ``authorizer`` is the fail-closed default, which resolves an
    irreversible tool to ``require_approval``.
    """
    return InvocationContext.for_run(
        actor=run_ref,
        granted_scopes={"fs:write"},
        workflow="approval-wire-e2e",
    )


def test_approved_irreversible_tool_runs_after_human_resolves(
    broker_env: str, tmp_path: Path
) -> None:
    dsn = broker_env
    run_ref = f"test-{uuid.uuid4()}"
    tool = FileWriteTool(tmp_path)
    target = tmp_path / "out.txt"

    # The fake human approves once the request surfaces in the inbox.
    human, seen = _fake_human(dsn, run_ref, approved=True)
    try:
        # invoke_tool BLOCKS in the broker until the human resolves — then runs.
        result = invoke_tool(
            tool,
            {"path": "out.txt", "content": "wired!"},
            _write_context(run_ref),
        )
    finally:
        human.join(timeout=10.0)

    # The request really flowed through the broker/inbox as an irreversible ask.
    assert seen.get("resolved") is True
    assert seen["tool"] == "file_write"
    assert seen["side_effect"] == "irreversible"
    # Approved → the tool actually executed the real-world action.
    assert result["ok"] is True
    assert result["value"]["written"] is True  # type: ignore[index]
    assert target.read_text() == "wired!"


def test_denied_irreversible_tool_is_refused_and_never_runs(
    broker_env: str, tmp_path: Path
) -> None:
    dsn = broker_env
    run_ref = f"test-{uuid.uuid4()}"
    tool = FileWriteTool(tmp_path)
    target = tmp_path / "out.txt"

    human, seen = _fake_human(dsn, run_ref, approved=False)
    try:
        with pytest.raises(ApprovalDenied):
            invoke_tool(
                tool,
                {"path": "out.txt", "content": "should not land"},
                _write_context(run_ref),
            )
    finally:
        human.join(timeout=10.0)

    assert seen.get("resolved") is True
    # Denied → the gate refused; the real-world action never happened.
    assert not target.exists()
