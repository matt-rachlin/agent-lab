"""The approval broker — the human-in-the-loop channel for containerized bodies.

``run_agent``'s ``approver`` callback (:data:`lab.platform.authz.ApprovalCallback`)
already blocks synchronously inside ``_execute_tool``: that IS the yield point.
:class:`BrokerApprover` is an ``approver`` that, instead of fail-closed denying,
writes a ``pending`` row to ``approval_requests`` (migration 021) and blocks until
a human resolves it through the Heddle GUI — then returns the verdict. The decision
still flows through the existing ADR-013 gate downstream and lands in
``agent_action_log`` via ``record_action`` (this is the coordination surface, not
the authoritative audit). Gate-not-bypass at the schema level: the agent role can
INSERT + SELECT its request but cannot UPDATE it — only the GUI's control path
(owner ``m``) resolves.

Design: ``design-heddle-2026-07-14`` §6. Spec: §5 A2, §6.

Fail-closed everywhere it matters:
- unresolved past ``timeout_s`` → the broker writes a ``timeout`` resolution and
  returns ``False`` (deny), matching ``deny_approver``'s default posture;
- any DB error (can't insert, can't read back) → return ``False``, never block a
  gate open;
- the Valkey wake key is a latency optimization only; the poll loop is the
  authoritative wait, so a down Valkey degrades to slower, never to wrong.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from typing import Any

import psycopg

from lab.platform.authz import ApprovalCallback, deny_approver

# Poll cadence for the pending row (the Valkey BRPOP fast-path wakes sooner).
_POLL_INTERVAL_S = 1.0
# Default wait before auto-deny — long enough for a human, bounded so an
# unattended run never wedges forever.
_DEFAULT_TIMEOUT_S = 300.0


def _lab_dsn() -> str:
    # Inside the container the scoped DSN is LAB_PG_DSN (lab_agent_runtime role).
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


def _wake_key(request_id: int) -> str:
    return f"heddle:approval:{request_id}"


class BrokerApprover:
    """An ``ApprovalCallback`` that parks require_approval calls for a human.

    Construct one per run (``run_ref`` correlates the request to the Heddle
    fleet entity). ``enabled`` gates the whole mechanism: unset ⇒ this object is
    never used (callers keep ``deny_approver``); the container opts in by setting
    ``HEDDLE_APPROVALS=1``, which the dispatch path passes through.
    """

    def __init__(
        self,
        *,
        run_ref: str | None = None,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        dsn: str | None = None,
    ) -> None:
        self.run_ref = run_ref
        self.timeout_s = timeout_s
        self._dsn = dsn or _lab_dsn()

    @classmethod
    def enabled(cls) -> bool:
        return os.environ.get("HEDDLE_APPROVALS", "").strip() in ("1", "true", "yes")

    def __call__(self, request: dict[str, Any]) -> bool:
        """Park the request, block until resolved, return approved?/False."""
        try:
            request_id = self._insert_pending(request)
        except Exception:
            # Can't even record the request → fail closed (deny), never open.
            return False
        self._publish_pending(request_id)
        return self._await_resolution(request_id)

    # -- internals -----------------------------------------------------------
    def _insert_pending(self, request: dict[str, Any]) -> int:
        context = {"conversation": request.get("context", {})}
        with psycopg.connect(self._dsn, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO approval_requests
                    (run_ref, actor, tool, side_effect, capability, args, context)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    self.run_ref,
                    str(request.get("actor", "unknown")),
                    str(request.get("tool", "unknown")),
                    str(request.get("side_effect", "unknown")),
                    request.get("capability"),
                    json.dumps(request.get("args", {})),
                    json.dumps(context),
                ),
            )
            row = cur.fetchone()
            conn.commit()
        if row is None:
            raise RuntimeError("approval_requests insert returned no id")
        return int(row[0])

    def _publish_pending(self, request_id: int) -> None:
        # Best-effort live nudge so the GUI surfaces the request without waiting
        # for its poll; failure is fine (the GUI's approvals adapter also polls).
        with contextlib.suppress(Exception):
            import redis

            url = os.environ.get("LAB_REDIS_URL") or os.environ.get("LABJOBS_REDIS_URL")
            if not url:
                return
            r: Any = redis.Redis.from_url(url, socket_timeout=2)
            r.publish("heddle:approvals", json.dumps({"id": request_id, "run_ref": self.run_ref}))

    def _await_resolution(self, request_id: int) -> bool:
        deadline = time.monotonic() + self.timeout_s
        while True:
            status = self._read_status(request_id)
            if status == "approved":
                return True
            if status in ("denied", "timeout"):
                return False
            if time.monotonic() >= deadline:
                self._mark_timeout(request_id)
                return False
            self._wait_wake(request_id)

    def _read_status(self, request_id: int) -> str:
        try:
            with psycopg.connect(self._dsn, connect_timeout=5) as conn, conn.cursor() as cur:
                cur.execute("SELECT status FROM approval_requests WHERE id = %s", (request_id,))
                row = cur.fetchone()
            return str(row[0]) if row else "pending"
        except Exception:
            return "pending"  # transient DB error → keep waiting, never mis-approve

    def _mark_timeout(self, request_id: int) -> None:
        # The agent role can't UPDATE (schema gate); a timeout is recorded by the
        # broker only when it holds a writer DSN. When it doesn't (the container
        # case), the row stays pending and the return value (False) is what gates
        # the tool — the GUI shows it as an expired pending request.
        with (
            contextlib.suppress(Exception),
            psycopg.connect(self._dsn, connect_timeout=5) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                """
                UPDATE approval_requests
                SET status = 'timeout', resolved_at = now(), resolution_source = 'timeout'
                WHERE id = %s AND status = 'pending'
                """,
                (request_id,),
            )
            conn.commit()

    def _wait_wake(self, request_id: int) -> None:
        # Valkey BRPOP as a wake fast-path; falls back to a plain sleep. The wake
        # is a latency optimization only — the poll loop is authoritative, so a
        # Valkey error just means we sleep and re-poll (never mis-resolve).
        try:
            import redis

            url = os.environ.get("LAB_REDIS_URL") or os.environ.get("LABJOBS_REDIS_URL")
            if url:
                r: Any = redis.Redis.from_url(url, socket_timeout=_POLL_INTERVAL_S + 1)
                r.blpop(_wake_key(request_id), timeout=int(_POLL_INTERVAL_S))
                return
        except Exception:  # noqa: S110 — wake is best-effort; poll loop is the real wait
            pass
        time.sleep(_POLL_INTERVAL_S)


def default_approver(run_ref: str | None = None) -> ApprovalCallback:
    """The deployed-path default approver: durable broker when enabled, else fail-closed deny.

    This is the *single* place both enforcement sites resolve their default
    human-in-the-loop hook, so the ``run_agent`` runtime
    (:func:`lab.platform.agent_runtime._default_approver`) and the Tool SDK
    (:meth:`lab.heddle.toolsdk.context.InvocationContext.for_run`) route a
    ``require_approval`` tier to the *same* channel. When ``HEDDLE_APPROVALS=1``
    (the dispatch property) is set, that channel is the durable
    :class:`BrokerApprover` — it parks a ``pending`` row in ``approval_requests``
    (migration 021), surfaces in the Heddle inbox (``/api/approvals``), and blocks
    on a human's :func:`resolve_request`. Otherwise, and on any broker-import
    failure, the historical fail-closed :func:`~lab.platform.authz.deny_approver`
    posture is preserved exactly — never a silent allow.

    ``run_ref`` correlates the parked request to the caller's run/actor.
    """
    with contextlib.suppress(Exception):
        if BrokerApprover.enabled():
            return BrokerApprover(run_ref=run_ref)
    return deny_approver


def resolve_request(
    request_id: int,
    *,
    approved: bool,
    resolved_by: str,
    note: str | None = None,
    dsn: str | None = None,
) -> bool:
    """Resolve a pending request (the GUI control path; owner-role DSN).

    Returns True if a pending row was transitioned, False if it was already
    resolved or absent. Also drops the Valkey wake key so the broker returns
    promptly. Idempotent: a second resolve is a no-op.
    """
    status = "approved" if approved else "denied"
    with psycopg.connect(dsn or _lab_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE approval_requests
            SET status = %s, resolved_at = now(), resolved_by = %s,
                note = %s, resolution_source = 'human'
            WHERE id = %s AND status = 'pending'
            """,
            (status, resolved_by, note, request_id),
        )
        changed = cur.rowcount
        conn.commit()
    if changed:
        with contextlib.suppress(Exception):
            import redis

            url = os.environ.get("LAB_REDIS_URL") or os.environ.get("LABJOBS_REDIS_URL")
            if url:
                r: Any = redis.Redis.from_url(url, socket_timeout=2)
                r.rpush(_wake_key(request_id), status)
                r.expire(_wake_key(request_id), 30)
    return bool(changed)


def list_pending(*, limit: int = 100, dsn: str | None = None) -> list[dict[str, Any]]:
    """Pending approval requests, newest first (the GUI inbox reader)."""
    with psycopg.connect(dsn or _lab_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, created_at, run_ref, actor, tool, side_effect, capability, args, context
            FROM approval_requests WHERE status = 'pending'
            ORDER BY id DESC LIMIT %s
            """,
            (limit,),
        )
        rows = cur.fetchall()
    return [
        {
            "id": r[0],
            "created_at": r[1].isoformat() if r[1] else None,
            "run_ref": r[2],
            "actor": r[3],
            "tool": r[4],
            "side_effect": r[5],
            "capability": r[6],
            "args": r[7],
            "context": r[8],
        }
        for r in rows
    ]
