"""Cloud tier — approval-gated request broker + RunPod adapter (ADR-076 rule 7).

Anything over the 12 GB budget routes to cloud, and **every cloud call is a human
spend decision** (plan §8.3: $25/mo cap, per-job approval). MCP tools (OpenArt) are
not callable from library code, so cloud submission is implemented as a **request
broker**, not a live call:

* :meth:`CloudBroker.submit` enforces the monthly cap, then writes a ``gen_jobs``
  row ``status='pending_approval'`` carrying the request + a ``cost_usd`` estimate,
  and returns a handle. Nothing is spent yet.
* :meth:`CloudBroker.poll` reads the row back.
* :meth:`CloudBroker.approve` flips the row ``pending_approval -> queued`` and marks
  ``backend='cloud-manual'`` with a note that an operator executes it via the
  OpenArt MCP in an operator/orchestrator session (the actual MCP loop is not a
  library concern). :meth:`CloudBroker.deny` flips it to ``denied``.

:class:`RunPodAdapter` is a second, HTTP-shaped executor behind the same interface,
scaffolded for a real serverless endpoint (config from env) — **no live calls**;
its request-building is unit-tested with a mocked ``httpx``. The approval broker
gates it exactly like OpenArt.

Torch-less; the DB connection is injected (``conn_factory``) so the whole broker is
unit-testable against a fake connection with no live Postgres.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from lab.diffusion.request import GenerationRequest, JobState

__all__ = [
    "MONTHLY_CAP_USD",
    "CloudBroker",
    "CloudBrokerError",
    "CloudCapExceeded",
    "CloudExecutor",
    "CloudHandle",
    "RunPodAdapter",
]

_log = logging.getLogger("lab.diffusion.backends.cloud")

#: Monthly cloud spend cap in USD (plan §8.3). Enforced over the current month's
#: non-denied cloud rows before a submit is accepted.
MONTHLY_CAP_USD = 25.0

#: A cloud row's status while it waits for a human (not in the 022 CHECK — added
#: by migration 023_gen_jobs_cloud_approval).
PENDING = "pending_approval"
DENIED = "denied"


class CloudBrokerError(RuntimeError):
    """A cloud broker operation failed (DB error, unknown/already-decided job)."""


class CloudCapExceeded(CloudBrokerError):
    """Submitting would push this month's cloud spend past :data:`MONTHLY_CAP_USD`."""


@dataclass(frozen=True, slots=True)
class CloudHandle:
    """An opaque reference to a brokered cloud job."""

    job_id: int
    status: str
    provider: str
    cost_usd: float
    backend: str = "cloud"
    note: str | None = None


#: A DB connection factory (psycopg-shaped: ``.cursor()``, ``.commit()``,
#: context-manager). Injected for tests.
ConnFactory = Callable[[], Any]


def _default_conn_factory() -> Any:
    import psycopg

    return psycopg.connect(os.environ.get("LAB_PG_DSN", "postgresql:///lab"), connect_timeout=5)


class CloudBroker:
    """Approval-gated cloud submission broker over the ``gen_jobs`` table."""

    def __init__(
        self,
        *,
        conn_factory: ConnFactory | None = None,
        monthly_cap_usd: float = MONTHLY_CAP_USD,
        actor: str = "diffusion_cloud_broker",
    ) -> None:
        self._conn_factory = conn_factory or _default_conn_factory
        self._cap = monthly_cap_usd
        self._actor = actor

    # ── cap ──────────────────────────────────────────────────────────────────
    def month_spend(self) -> float:
        """Sum of ``cost_usd`` over this month's non-denied cloud rows.

        Counts ``pending_approval`` too — a pile of unapproved submits cannot
        collectively exceed the cap, so the cap bounds *committed + requested*
        spend, not just realized spend.
        """
        sql = (
            "SELECT COALESCE(SUM(cost_usd), 0) FROM gen_jobs "
            "WHERE backend LIKE 'cloud%%' AND status <> %s "
            "AND created_at >= date_trunc('month', now())"
        )
        with self._conn_factory() as conn, conn.cursor() as cur:
            cur.execute(sql, (DENIED,))
            row = cur.fetchone()
        return float(row[0]) if row and row[0] is not None else 0.0

    # ── submit / poll ────────────────────────────────────────────────────────
    def submit(
        self,
        request: GenerationRequest,
        *,
        provider: str,
        cost_estimate_usd: float,
    ) -> CloudHandle:
        """Broker a cloud job: cap-check, then durably record it pending approval.

        Raises :class:`CloudCapExceeded` when ``month_spend + cost_estimate`` would
        breach the monthly cap — nothing is written in that case.
        """
        if cost_estimate_usd < 0:
            raise CloudBrokerError(f"cost estimate must be >= 0, got {cost_estimate_usd}")
        projected = self.month_spend() + cost_estimate_usd
        if projected > self._cap:
            raise CloudCapExceeded(
                f"cloud submit refused: projected month spend ${projected:.2f} exceeds "
                f"${self._cap:.2f} cap (estimate ${cost_estimate_usd:.2f}). Approve/deny "
                "or wait for the month to roll over."
            )

        req = request.model_dump(mode="json")
        req["approval_state"] = PENDING
        req["provider"] = provider
        req["cost_estimate_usd"] = cost_estimate_usd

        from psycopg.types.json import Json

        sql = (
            "INSERT INTO gen_jobs (request_json, backend, model_id, seed, status, cost_usd) "
            "VALUES (%s, 'cloud', %s, %s, %s, %s) RETURNING id"
        )
        seed = request.seeds[0] if request.seeds else None
        try:
            with self._conn_factory() as conn, conn.cursor() as cur:
                cur.execute(sql, (Json(req), request.model_id, seed, PENDING, cost_estimate_usd))
                row = cur.fetchone()
                conn.commit()
        except Exception as exc:
            raise CloudBrokerError(f"cloud submit insert failed: {exc}") from exc
        if row is None:
            raise CloudBrokerError("cloud submit insert returned no id")
        job_id = int(row[0])
        self._audit("cloud_submit", job_id, {"provider": provider, "cost_usd": cost_estimate_usd})
        return CloudHandle(
            job_id=job_id, status=PENDING, provider=provider, cost_usd=cost_estimate_usd
        )

    def poll(self, job_id: int) -> CloudHandle:
        """Read a brokered job's current state."""
        sql = "SELECT status, backend, cost_usd, request_json FROM gen_jobs WHERE id = %s"
        with self._conn_factory() as conn, conn.cursor() as cur:
            cur.execute(sql, (int(job_id),))
            row = cur.fetchone()
        if row is None:
            raise CloudBrokerError(f"unknown cloud job {job_id}")
        status, backend, cost_usd, req = row
        req = req if isinstance(req, dict) else {}
        return CloudHandle(
            job_id=int(job_id),
            status=str(status),
            provider=str(req.get("provider", "unknown")),
            cost_usd=float(cost_usd) if cost_usd is not None else 0.0,
            backend=str(backend),
        )

    # ── approve / deny ───────────────────────────────────────────────────────
    def approve(self, job_id: int, *, approved_by: str = "operator") -> CloudHandle:
        """Approve a pending cloud job: ``pending_approval -> queued``, cloud-manual.

        For now the actual provider execution (OpenArt MCP) is an operator /
        orchestrator concern — the row is marked ``backend='cloud-manual'`` with a
        note so an operator session picks it up and runs it via the OpenArt MCP.
        """
        note = (
            "approved — execute via the OpenArt MCP in an operator session; the row "
            "is backend=cloud-manual and status=queued for pickup."
        )
        sql = (
            "UPDATE gen_jobs SET status='queued', backend='cloud-manual', "
            "request_json = jsonb_set(request_json, '{approval_state}', '\"approved\"'::jsonb) "
            "WHERE id = %s AND status = %s RETURNING id"
        )
        updated = self._decide(job_id, sql)
        if not updated:
            raise CloudBrokerError(
                f"cloud job {job_id} is not pending_approval (already decided or unknown)"
            )
        self._audit("cloud_approve", job_id, {}, approved_by=approved_by)
        return CloudHandle(
            job_id=int(job_id),
            status="queued",
            provider="",
            cost_usd=0.0,
            backend="cloud-manual",
            note=note,
        )

    def deny(self, job_id: int, *, approved_by: str = "operator") -> CloudHandle:
        """Deny a pending cloud job: ``pending_approval -> denied`` (no spend)."""
        sql = (
            "UPDATE gen_jobs SET status=%s, "
            "request_json = jsonb_set(request_json, '{approval_state}', '\"denied\"'::jsonb) "
            "WHERE id = %s AND status = %s RETURNING id"
        )
        updated = self._decide(job_id, sql, extra_head=(DENIED,))
        if not updated:
            raise CloudBrokerError(
                f"cloud job {job_id} is not pending_approval (already decided or unknown)"
            )
        self._audit("cloud_deny", job_id, {}, approved_by=approved_by)
        return CloudHandle(
            job_id=int(job_id), status=DENIED, provider="", cost_usd=0.0, backend="cloud"
        )

    def list_pending(self, *, limit: int = 100) -> list[CloudHandle]:
        """Recent cloud jobs (newest first) for the CLI ``jobs list`` view."""
        sql = (
            "SELECT id, status, backend, cost_usd, request_json FROM gen_jobs "
            "WHERE backend LIKE 'cloud%%' ORDER BY id DESC LIMIT %s"
        )
        with self._conn_factory() as conn, conn.cursor() as cur:
            cur.execute(sql, (int(limit),))
            rows = cur.fetchall()
        out: list[CloudHandle] = []
        for jid, status, backend, cost, req in rows:
            req = req if isinstance(req, dict) else {}
            out.append(
                CloudHandle(
                    job_id=int(jid),
                    status=str(status),
                    provider=str(req.get("provider", "unknown")),
                    cost_usd=float(cost) if cost is not None else 0.0,
                    backend=str(backend),
                )
            )
        return out

    # ── internals ────────────────────────────────────────────────────────────
    def _decide(self, job_id: int, sql: str, *, extra_head: tuple[Any, ...] = ()) -> bool:
        try:
            with self._conn_factory() as conn, conn.cursor() as cur:
                cur.execute(sql, (*extra_head, int(job_id), PENDING))
                row = cur.fetchone()
                conn.commit()
        except Exception as exc:
            raise CloudBrokerError(f"cloud decide failed: {exc}") from exc
        return row is not None

    def _audit(
        self, action: str, job_id: int, args: dict[str, Any], *, approved_by: str | None = None
    ) -> None:
        try:  # audit is best-effort; a down ledger never blocks the broker
            from lab.platform.control import record_action

            record_action(
                actor=self._actor,
                action=action,
                args={"job_id": job_id, **args},
                approved_by=approved_by,
            )
        except Exception:
            _log.debug("cloud broker audit skipped", exc_info=True)


# --------------------------------------------------------------------------- #
# Provider executors (behind one interface) — scaffolded, gated by the broker
# --------------------------------------------------------------------------- #
@runtime_checkable
class CloudExecutor(Protocol):
    """A provider that can execute an approved cloud job. Approval is the broker's."""

    @property
    def provider(self) -> str:
        """Stable provider id (e.g. ``runpod``, ``openart``)."""
        ...

    def estimate_cost(self, request: GenerationRequest) -> float:
        """A pre-submit USD cost estimate for ``request`` (drives the cap check)."""
        ...

    def execute(self, request: GenerationRequest, *, job_id: int) -> dict[str, Any]:
        """Run the (already-approved) job on the provider; return a raw result."""
        ...


@dataclass(slots=True)
class RunPodAdapter:
    """RunPod serverless executor — scaffolded, config from env, no live calls here.

    Endpoint + key come from ``RUNPOD_ENDPOINT_ID`` / ``RUNPOD_API_KEY``. The
    request-building + parsing are real; the actual HTTP is done via ``httpx`` and
    is exercised only under mocks in the unit tests (this adapter never makes a
    live call in the gate).
    """

    endpoint_id: str = field(default_factory=lambda: os.environ.get("RUNPOD_ENDPOINT_ID", ""))
    api_key: str = field(default_factory=lambda: os.environ.get("RUNPOD_API_KEY", ""))
    timeout_sec: float = 120.0
    #: Flat per-image estimate (USD) until a real per-endpoint price is wired.
    price_per_image_usd: float = 0.02

    @property
    def provider(self) -> str:
        return "runpod"

    def estimate_cost(self, request: GenerationRequest) -> float:
        n = len(request.seeds) or 1
        return round(self.price_per_image_usd * n, 4)

    def _endpoint_url(self) -> str:
        if not self.endpoint_id:
            raise CloudBrokerError("RUNPOD_ENDPOINT_ID is not set")
        return f"https://api.runpod.ai/v2/{self.endpoint_id}/runsync"

    def _payload(self, request: GenerationRequest) -> dict[str, Any]:
        return {
            "input": {
                "prompt": request.prompt,
                "negative_prompt": request.negative_prompt,
                "num_inference_steps": request.steps,
                "width": request.width,
                "height": request.height,
                "seed": request.seeds[0] if request.seeds else None,
            }
        }

    def execute(self, request: GenerationRequest, *, job_id: int) -> dict[str, Any]:
        """POST the approved job to RunPod's runsync endpoint (real HTTP; mocked in tests)."""
        import httpx

        resp = httpx.post(
            self._endpoint_url(),
            json=self._payload(request),
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "job_id": job_id,
            "provider": self.provider,
            "status": JobState.SUCCEEDED.value if data.get("status") == "COMPLETED" else "running",
            "raw": data,
        }
