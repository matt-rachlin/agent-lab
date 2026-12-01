"""Cost backfill from the LiteLLM proxy spend ledger.

LiteLLM persists per-request spend to its own Postgres DB (table:
`LiteLLM_SpendLogs`). We don't have time-of-request correlation in our
experiment_runs rows beyond timestamp + model, so we join on (model,
started_at within ±5s).

This is a Phase 4 best-effort: cost numbers improve as LiteLLM's pricing
catalog gets richer. Until then, treat backfilled cost_usd as a lower bound.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import psycopg

from lab.core.settings import get_settings


@dataclass(frozen=True)
class BackfillReport:
    runs_examined: int
    spends_found: int
    runs_updated: int
    total_cost_usd: float


def match_spend(
    model: str,
    started: datetime,
    spend_idx: list[tuple[str, datetime, float]],
    *,
    window_sec: float = 30.0,
) -> float | None:
    """Cost of the nearest-in-time spend row with an EXACT model-id match.

    Returns ``None`` when no spend row for *this exact model* falls inside the
    ``±window_sec`` window, so the caller leaves ``cost_usd`` NULL rather than
    fabricating a value. Replaces the 2026-07-10 review HIGH: the old logic
    matched a loose prefix (``model.split("-")[0] in sm``) and took ``max()``,
    writing the most expensive nearby *different-model* spend into the ledger.
    """
    candidates = [
        (abs((st - started).total_seconds()), cost)
        for sm, st, cost in spend_idx
        if sm == model and abs((st - started).total_seconds()) < window_sec
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda c: c[0])[1]


_SQL = """
WITH candidates AS (
    SELECT r.run_id,
           m.litellm_id,
           r.started_at,
           r.cost_usd
    FROM experiment_runs r
    JOIN models m ON m.model_id = r.model_id
    WHERE r.status = 'done'
      AND r.cost_usd IS NULL
)
SELECT * FROM candidates;
"""

_SPENDS_SQL = """
SELECT model, spend, "startTime", "endTime"
FROM "LiteLLM_SpendLogs"
WHERE "startTime" BETWEEN %s AND %s
ORDER BY "startTime"
"""


def backfill(limit: int = 1000) -> BackfillReport:
    """Pull spend rows from the litellm DB and match them to experiment_runs."""
    lab_dsn = get_settings().pg_dsn
    # LiteLLM is a separate DB on the same host
    litellm_dsn = lab_dsn.replace("/lab", "/litellm")

    with psycopg.connect(lab_dsn) as lab_conn, lab_conn.cursor() as lab_cur:
        lab_cur.execute(_SQL)
        rows = lab_cur.fetchall()[:limit]

    if not rows:
        return BackfillReport(0, 0, 0, 0.0)

    # Window covering all candidate runs
    from datetime import timedelta

    times = [r[2] for r in rows]
    t_min = min(times) - timedelta(seconds=10)
    t_max = max(times) + timedelta(seconds=600)

    try:
        with psycopg.connect(litellm_dsn) as ll_conn, ll_conn.cursor() as ll_cur:
            ll_cur.execute(_SPENDS_SQL, (t_min, t_max))
            spends = ll_cur.fetchall()
    except psycopg.errors.UndefinedTable:
        # LiteLLM hasn't created the spend table yet (e.g. fresh install)
        return BackfillReport(len(rows), 0, 0, 0.0)

    # Index: list of (model, startTime, spend)
    spend_idx: list[tuple[str, datetime, float]] = [
        (str(s[0]), s[2], float(s[1] or 0.0)) for s in spends
    ]

    updated = 0
    total_cost = 0.0
    with psycopg.connect(lab_dsn) as lab_conn, lab_conn.cursor() as lab_cur:
        for run_id, model, started, _ in rows:
            cost = match_spend(model, started, spend_idx)
            if cost is None:
                continue  # no exact-model spend in window → leave cost_usd NULL
            lab_cur.execute(
                "UPDATE experiment_runs SET cost_usd = %s WHERE run_id = %s",
                (cost, run_id),
            )
            updated += 1
            total_cost += cost

    return BackfillReport(
        runs_examined=len(rows),
        spends_found=len(spend_idx),
        runs_updated=updated,
        total_cost_usd=round(total_cost, 6),
    )
