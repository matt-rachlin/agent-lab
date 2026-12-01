"""Per-call LLM usage sink + actor / stage profiling rollup.

The build-vs-adopt scan (``docs/runbooks/nemo-agent-toolkit.md``) found that the
lab already *computes* per-call latency / cost / tokens / actor / tier inside
:func:`lab.platform.litellm_client.lab_completion`, but only logs + returns
them — nothing persists them to a queryable sink. The single genuinely-additive
feature of NVIDIA's NeMo Agent Toolkit profiler is **token spend attributed per
agent node / composition stage** (its ``parent_function`` view). This module is
that view, lab-native:

* :class:`LLMCallUsage` — one call's usage record.
* :func:`record_usage` — opt-in Postgres writer for ``llm_call_trace``
  (migration 016). Soft-degrades to a no-op on connection failure, exactly like
  :func:`lab.platform.messaging.persist_message`.
* :func:`record_completion` — convenience the LLM entry points call: extracts
  usage from a raw response dict, folds in the ambient :func:`usage_context`,
  and writes. Gated by ``LAB_USAGE_TRACE`` at the call site (see
  ``litellm_client``) so the hot path is zero-cost by default.
* :func:`usage_context` — a context manager threading ``stage`` / ``trace_id`` /
  ``run_id`` onto calls made inside it (per-stage attribution without changing
  every ``lab_completion`` signature).
* :func:`profile_by_actor` / :func:`profile_by_stage` — the rollups. Each reads
  raw rows for a ``run_id`` / ``trace_id`` scope and aggregates via the pure
  :func:`aggregate_rows`, so the same aggregation is unit-testable over
  synthetic rows with no DB.

Cost is stored in **micros** (1 USD = 1_000_000), matching the ``actor_spend``
convention (migration 010). The module is import-side-effect free — no DB
connection at import time.
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import psycopg

from lab.core.settings import get_settings

logger = logging.getLogger(__name__)

_USD_MICROS = 1_000_000

#: Truthy values for the ``LAB_USAGE_TRACE`` opt-in flag.
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def usage_trace_enabled(env: str | None = None) -> bool:
    """True iff the per-call usage sink is enabled (``LAB_USAGE_TRACE``).

    Opt-in by design: writing a Postgres row per LLM call inside every sweep
    cell is a real coupling/latency cost the operator should choose. Default
    OFF keeps the hot ``lab_completion`` path unchanged. Pass ``env`` to
    override the live value (tests).
    """
    value = env if env is not None else os.environ.get("LAB_USAGE_TRACE", "")
    return value.strip().lower() in _TRUTHY


# --------------------------------------------------------------------------- #
# Ambient stage / trace / run context
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _UsageContext:
    stage: str | None = None
    trace_id: str | None = None
    run_id: str | None = None


#: Ambient usage context. Default ``None`` (not a mutable instance — ruff
#: B039) is normalized to an empty :class:`_UsageContext` by the accessors.
_CTX: ContextVar[_UsageContext | None] = ContextVar("lab_usage_context", default=None)


@contextmanager
def usage_context(
    *,
    stage: str | None = None,
    trace_id: str | None = None,
    run_id: str | None = None,
) -> Iterator[None]:
    """Attach ``stage`` / ``trace_id`` / ``run_id`` to usage recorded inside.

    Any :func:`record_completion` call made while this context is active
    inherits the fields it does not already carry. Composition stages / EXP
    cells wrap their work in this to get per-stage attribution without
    threading ids through every ``lab_completion`` call. contextvar-based, so
    it is coroutine- and thread-safe.
    """
    prev = _CTX.get() or _UsageContext()
    token = _CTX.set(
        _UsageContext(
            stage=stage if stage is not None else prev.stage,
            trace_id=trace_id if trace_id is not None else prev.trace_id,
            run_id=run_id if run_id is not None else prev.run_id,
        )
    )
    try:
        yield
    finally:
        _CTX.reset(token)


def current_usage_context() -> dict[str, str | None]:
    """Return the ambient ``{stage, trace_id, run_id}`` (all ``None`` if unset)."""
    ctx = _CTX.get() or _UsageContext()
    return {"stage": ctx.stage, "trace_id": ctx.trace_id, "run_id": ctx.run_id}


# --------------------------------------------------------------------------- #
# Per-call record + writer
# --------------------------------------------------------------------------- #


@dataclass
class LLMCallUsage:
    """One LLM call's usage, keyed for actor / stage attribution."""

    actor: str
    model: str
    layer: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    elapsed_ms: int = 0
    stage: str | None = None
    trace_id: str | None = None
    run_id: str | None = None
    purpose: str = ""

    @property
    def cost_usd_micros(self) -> int:
        return max(0, round(self.cost_usd * _USD_MICROS))


def record_usage(usage: LLMCallUsage, *, conn: psycopg.Connection[Any] | None = None) -> bool:
    """Write one usage row to ``llm_call_trace``. Opt-in, soft-degrades.

    Returns ``True`` on success, ``False`` if the DB was unreachable (logged at
    warning). Never raises on connection errors — profiling is opt-in and must
    not break an LLM call. Pass ``conn=`` to reuse a connection (test fixtures).
    """
    sql = (
        "INSERT INTO llm_call_trace "
        "(trace_id, run_id, actor, stage, model, layer, prompt_tokens, "
        " completion_tokens, total_tokens, cost_usd_micros, elapsed_ms, purpose) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
    )
    params = (
        usage.trace_id,
        usage.run_id,
        usage.actor,
        usage.stage,
        usage.model,
        usage.layer,
        int(usage.prompt_tokens),
        int(usage.completion_tokens),
        int(usage.total_tokens),
        usage.cost_usd_micros,
        int(usage.elapsed_ms),
        usage.purpose,
    )
    try:
        if conn is not None:
            with conn.cursor() as cur:
                cur.execute(sql, params)
            return True
        with psycopg.connect(get_settings().pg_dsn) as owned, owned.cursor() as cur:
            cur.execute(sql, params)
            owned.commit()
        return True
    except psycopg.OperationalError as exc:
        logger.warning("record_usage: DB unreachable, skipping (%s)", exc)
        return False


def record_completion(
    *,
    actor: str,
    model: str,
    layer: str,
    response: dict[str, Any],
    elapsed_sec: float,
    purpose: str = "",
    conn: psycopg.Connection[Any] | None = None,
) -> bool:
    """Extract usage from a raw completion ``response`` and persist it.

    Reads ``response.usage.{prompt_tokens,completion_tokens,total_tokens,
    cost_usd}`` (all default 0 when absent — non-OpenAI shapes don't error),
    folds in the ambient :func:`usage_context`, and calls :func:`record_usage`.
    Returns its result. Callers gate this behind :func:`usage_trace_enabled`
    (the LLM entry points do) so it is a no-op unless opted in.
    """
    u = response.get("usage") or {}
    ctx = current_usage_context()
    usage = LLMCallUsage(
        actor=actor,
        model=model,
        layer=layer,
        prompt_tokens=int(u.get("prompt_tokens") or 0),
        completion_tokens=int(u.get("completion_tokens") or 0),
        total_tokens=int(u.get("total_tokens") or 0),
        cost_usd=float(u.get("cost_usd") or 0.0),
        elapsed_ms=max(0, round(elapsed_sec * 1000)),
        stage=ctx["stage"],
        trace_id=ctx["trace_id"],
        run_id=ctx["run_id"],
        purpose=purpose,
    )
    return record_usage(usage, conn=conn)


# --------------------------------------------------------------------------- #
# Rollup
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class UsageRollup:
    """Aggregated usage for one attribution key (an actor or a stage).

    Shapes the nvidia-nat per-operation rollup, lab-native: call count, latency
    (avg / p95 / max ms), token totals, total cost, and the key's share of the
    scope's total cost.
    """

    key: str
    call_count: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    total_cost_usd: float
    avg_latency_ms: float
    p95_latency_ms: float
    max_latency_ms: float
    cost_share: float


def _percentile(values: Sequence[float], pct: float) -> float:
    """Linear-interpolation percentile (numpy default method); ``pct`` in [0,1]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * pct
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(ordered[lo])
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo))


@dataclass
class _Acc:
    latencies: list[float] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_micros: int = 0


def aggregate_rows(rows: Sequence[dict[str, Any]], *, key: str) -> list[UsageRollup]:
    """Aggregate raw usage rows by ``key`` (``"actor"`` or ``"stage"``).

    Each row needs: the ``key`` column, ``elapsed_ms``, ``prompt_tokens``,
    ``completion_tokens``, ``total_tokens``, ``cost_usd_micros``. Rows whose
    ``key`` value is ``None`` are grouped under ``"(none)"`` (e.g. calls made
    outside any composition stage). Pure — no DB — so the DB rollups and unit
    tests share one code path. Returns rollups sorted by total cost then key.
    """
    groups: dict[str, _Acc] = {}
    grand_total_micros = 0
    for row in rows:
        bucket = row.get(key)
        bucket_key = str(bucket) if bucket is not None else "(none)"
        acc = groups.setdefault(bucket_key, _Acc())
        acc.latencies.append(float(row.get("elapsed_ms") or 0))
        acc.prompt_tokens += int(row.get("prompt_tokens") or 0)
        acc.completion_tokens += int(row.get("completion_tokens") or 0)
        acc.total_tokens += int(row.get("total_tokens") or 0)
        micros = int(row.get("cost_usd_micros") or 0)
        acc.cost_micros += micros
        grand_total_micros += micros

    rollups: list[UsageRollup] = []
    for bucket_key, acc in groups.items():
        count = len(acc.latencies)
        rollups.append(
            UsageRollup(
                key=bucket_key,
                call_count=count,
                prompt_tokens=acc.prompt_tokens,
                completion_tokens=acc.completion_tokens,
                total_tokens=acc.total_tokens,
                total_cost_usd=acc.cost_micros / _USD_MICROS,
                avg_latency_ms=(sum(acc.latencies) / count) if count else 0.0,
                p95_latency_ms=_percentile(acc.latencies, 0.95),
                max_latency_ms=max(acc.latencies) if acc.latencies else 0.0,
                cost_share=(acc.cost_micros / grand_total_micros) if grand_total_micros else 0.0,
            )
        )
    rollups.sort(key=lambda r: (-r.total_cost_usd, r.key))
    return rollups


_ROLLUP_COLUMNS = (
    "actor",
    "stage",
    "elapsed_ms",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cost_usd_micros",
)


def _fetch_rows(
    *,
    run_id: str | None,
    trace_id: str | None,
    conn: psycopg.Connection[Any] | None,
) -> list[dict[str, Any]]:
    """Read raw usage rows scoped by ``run_id`` / ``trace_id``. Soft-degrades to []."""
    where: list[str] = []
    params: list[Any] = []
    if run_id is not None:
        where.append("run_id = %s")
        params.append(run_id)
    if trace_id is not None:
        where.append("trace_id = %s")
        params.append(trace_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    sql = f"SELECT {', '.join(_ROLLUP_COLUMNS)} FROM llm_call_trace{clause}"

    def _rows(cur: psycopg.Cursor[Any]) -> list[dict[str, Any]]:
        # Injection-safe: the only interpolated pieces are the module-level
        # _ROLLUP_COLUMNS constant and a WHERE clause built from fixed literal
        # fragments ("run_id = %s" / "trace_id = %s"); all values bind via %s
        # params. mypy infers LiteralString here; pyright widens to str, so
        # suppress on the pyright side only (a cast trips mypy's redundant-cast).
        cur.execute(sql, tuple(params))  # pyright: ignore[reportArgumentType]
        return [dict(zip(_ROLLUP_COLUMNS, row, strict=True)) for row in cur.fetchall()]

    try:
        if conn is not None:
            with conn.cursor() as cur:
                return _rows(cur)
        with psycopg.connect(get_settings().pg_dsn) as owned, owned.cursor() as cur:
            return _rows(cur)
    except psycopg.OperationalError as exc:
        logger.warning("usage_trace rollup: DB unreachable, returning [] (%s)", exc)
        return []


def profile_by_actor(
    *,
    run_id: str | None = None,
    trace_id: str | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> list[UsageRollup]:
    """Roll up per-call usage by ``actor`` (agent node) for a run / trace scope.

    Pass ``run_id`` and/or ``trace_id`` to scope; pass neither to roll up the
    whole table. Soft-degrades to ``[]`` when the DB is unreachable.
    """
    rows = _fetch_rows(run_id=run_id, trace_id=trace_id, conn=conn)
    return aggregate_rows(rows, key="actor")


def profile_by_stage(
    *,
    trace_id: str | None = None,
    run_id: str | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> list[UsageRollup]:
    """Roll up per-call usage by composition ``stage`` for a trace / run scope.

    ``trace_id`` is the primary key for a composition run (ADR-033); ``run_id``
    scopes to an EXP cell. Calls made outside any stage group under
    ``"(none)"``. Soft-degrades to ``[]`` when the DB is unreachable.
    """
    rows = _fetch_rows(run_id=run_id, trace_id=trace_id, conn=conn)
    return aggregate_rows(rows, key="stage")


# --------------------------------------------------------------------------- #
# Health check (mirrors messaging.check_messaging_health)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class UsageTraceHealth:
    """Result of :func:`check_usage_trace_health`."""

    ok: bool
    table_exists: bool
    missing_columns: tuple[str, ...]
    reason: str


_PERSIST_COLUMNS: tuple[str, ...] = (
    "trace_id",
    "run_id",
    "actor",
    "stage",
    "model",
    "layer",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cost_usd_micros",
    "elapsed_ms",
    "purpose",
)


def check_usage_trace_health(*, conn: psycopg.Connection[Any] | None = None) -> UsageTraceHealth:
    """Verify migration 016 (``llm_call_trace``) is applied and column-complete."""
    sql = "SELECT column_name FROM information_schema.columns WHERE table_name = 'llm_call_trace'"

    def _columns(cur: psycopg.Cursor[Any]) -> set[str]:
        cur.execute(sql)
        return {row[0] for row in cur.fetchall()}

    try:
        if conn is not None:
            with conn.cursor() as cur:
                present = _columns(cur)
        else:
            with psycopg.connect(get_settings().pg_dsn) as owned, owned.cursor() as cur:
                present = _columns(cur)
    except psycopg.OperationalError as exc:
        return UsageTraceHealth(
            ok=False,
            table_exists=False,
            missing_columns=_PERSIST_COLUMNS,
            reason=f"DB unreachable: {exc}",
        )

    if not present:
        return UsageTraceHealth(
            ok=False,
            table_exists=False,
            missing_columns=_PERSIST_COLUMNS,
            reason=(
                "llm_call_trace table missing — apply migration "
                "016_llm_call_trace.sql (lab-core/src/lab/migrations/)"
            ),
        )
    missing = tuple(c for c in _PERSIST_COLUMNS if c not in present)
    if missing:
        return UsageTraceHealth(
            ok=False,
            table_exists=True,
            missing_columns=missing,
            reason=f"llm_call_trace schema drift — missing columns: {', '.join(missing)}",
        )
    return UsageTraceHealth(ok=True, table_exists=True, missing_columns=(), reason="")


__all__ = [
    "LLMCallUsage",
    "UsageRollup",
    "UsageTraceHealth",
    "aggregate_rows",
    "check_usage_trace_health",
    "current_usage_context",
    "profile_by_actor",
    "profile_by_stage",
    "record_completion",
    "record_usage",
    "usage_context",
    "usage_trace_enabled",
]
