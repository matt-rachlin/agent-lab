"""Fail-safe cost and token aggregates for the Cost & Spend page."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from lib import db


def _empty(columns: Sequence[str]) -> pd.DataFrame:
    """Return an empty frame with a predictable schema."""
    return pd.DataFrame(columns=list(columns))


def _query(sql: str, columns: Sequence[str]) -> pd.DataFrame:
    """Run a read-only aggregate, degrading to an empty frame on failure."""
    try:
        frame = db.pg_query(sql)
    except Exception:
        return _empty(columns)
    if frame.empty or "_error" in frame.columns:
        return _empty(columns)
    return frame.reindex(columns=columns)


def headline_totals() -> dict[str, int | float]:
    """Return total dollars, tokens, and GPU seconds across all runs."""
    columns = ("cost_usd", "tokens", "gpu_seconds")
    frame = _query(
        """
        SELECT
            COALESCE(SUM(cost_usd), 0)::float AS cost_usd,
            COALESCE(SUM(tokens_in), 0)::bigint
                + COALESCE(SUM(tokens_out), 0)::bigint AS tokens,
            COALESCE(SUM(cost_gpu_sec), 0)::float AS gpu_seconds
        FROM experiment_runs
        """,
        columns,
    )
    if frame.empty:
        return {"cost_usd": 0.0, "tokens": 0, "gpu_seconds": 0.0}
    try:
        row = frame.iloc[0].fillna(0)
        return {
            "cost_usd": float(row["cost_usd"]),
            "tokens": int(row["tokens"]),
            "gpu_seconds": float(row["gpu_seconds"]),
        }
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"cost_usd": 0.0, "tokens": 0, "gpu_seconds": 0.0}


def spend_by_experiment() -> pd.DataFrame:
    """Aggregate dollar spend and token usage by experiment slug."""
    columns = ("experiment", "runs", "tokens_in", "tokens_out", "cost_usd")
    return _query(
        """
        SELECT
            COALESCE(e.slug, 'unknown') AS experiment,
            COUNT(*)::bigint AS runs,
            COALESCE(SUM(r.tokens_in), 0)::bigint AS tokens_in,
            COALESCE(SUM(r.tokens_out), 0)::bigint AS tokens_out,
            COALESCE(SUM(r.cost_usd), 0)::float AS cost_usd
        FROM experiment_runs r
        LEFT JOIN experiments e ON e.experiment_id = r.experiment_id
        GROUP BY e.slug
        ORDER BY cost_usd DESC, experiment
        """,
        columns,
    )


def spend_by_model() -> pd.DataFrame:
    """Aggregate dollar spend and token usage by LiteLLM model ID."""
    columns = ("model", "runs", "tokens_in", "tokens_out", "cost_usd")
    return _query(
        """
        SELECT
            COALESCE(m.litellm_id, 'unknown') AS model,
            COUNT(*)::bigint AS runs,
            COALESCE(SUM(r.tokens_in), 0)::bigint AS tokens_in,
            COALESCE(SUM(r.tokens_out), 0)::bigint AS tokens_out,
            COALESCE(SUM(r.cost_usd), 0)::float AS cost_usd
        FROM experiment_runs r
        LEFT JOIN models m ON m.model_id = r.model_id
        GROUP BY m.litellm_id
        ORDER BY cost_usd DESC, model
        """,
        columns,
    )


def spend_by_day() -> pd.DataFrame:
    """Aggregate completed-run spend and tokens by calendar day."""
    columns = ("day", "runs", "tokens_in", "tokens_out", "cost_usd")
    return _query(
        """
        SELECT
            r.completed_at::date AS day,
            COUNT(*)::bigint AS runs,
            COALESCE(SUM(r.tokens_in), 0)::bigint AS tokens_in,
            COALESCE(SUM(r.tokens_out), 0)::bigint AS tokens_out,
            COALESCE(SUM(r.cost_usd), 0)::float AS cost_usd
        FROM experiment_runs r
        WHERE r.completed_at IS NOT NULL
        GROUP BY r.completed_at::date
        ORDER BY day
        """,
        columns,
    )


def gpu_seconds_by_experiment() -> pd.DataFrame:
    """Aggregate GPU seconds by experiment slug."""
    columns = ("experiment", "runs", "gpu_seconds")
    return _query(
        """
        SELECT
            COALESCE(e.slug, 'unknown') AS experiment,
            COUNT(*)::bigint AS runs,
            COALESCE(SUM(r.cost_gpu_sec), 0)::float AS gpu_seconds
        FROM experiment_runs r
        LEFT JOIN experiments e ON e.experiment_id = r.experiment_id
        GROUP BY e.slug
        ORDER BY gpu_seconds DESC, experiment
        """,
        columns,
    )


def spend_breakdown() -> pd.DataFrame:
    """Return the sortable experiment/model summary used by the page."""
    columns = (
        "experiment",
        "model",
        "runs",
        "tokens_in",
        "tokens_out",
        "cost_usd",
        "gpu_seconds",
        "last_completed_at",
    )
    return _query(
        """
        SELECT
            COALESCE(e.slug, 'unknown') AS experiment,
            COALESCE(m.litellm_id, 'unknown') AS model,
            COUNT(*)::bigint AS runs,
            COALESCE(SUM(r.tokens_in), 0)::bigint AS tokens_in,
            COALESCE(SUM(r.tokens_out), 0)::bigint AS tokens_out,
            COALESCE(SUM(r.cost_usd), 0)::float AS cost_usd,
            COALESCE(SUM(r.cost_gpu_sec), 0)::float AS gpu_seconds,
            MAX(r.completed_at) AS last_completed_at
        FROM experiment_runs r
        LEFT JOIN experiments e ON e.experiment_id = r.experiment_id
        LEFT JOIN models m ON m.model_id = r.model_id
        GROUP BY e.slug, m.litellm_id
        ORDER BY cost_usd DESC, experiment, model
        """,
        columns,
    )
