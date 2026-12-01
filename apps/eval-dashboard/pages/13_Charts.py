"""Showcase for the dashboard's reusable native chart specifications."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import charts, db  # noqa: E402

st.set_page_config(page_title="Charts", layout="wide")
st.title("Evaluation charts")
st.caption(
    "Live Postgres views rendered with Streamlit's native Vega-Lite support. "
    "Chart helpers accept DataFrames and can be reused by other pages."
)


@st.cache_data(ttl=60)
def _seed_outcomes() -> pd.DataFrame:
    """One conservative pass/fail outcome per model, task, and seed."""
    return db.pg_query(
        """
        SELECT
            m.litellm_id AS model,
            t.task_id,
            r.seed,
            BOOL_AND(er.passed) AS passed
        FROM experiment_runs r
        JOIN models m       ON m.model_id = r.model_id
        JOIN tasks t        ON t.task_id = r.task_id
        JOIN eval_results er ON er.run_id = r.run_id
        WHERE r.status = 'done'
          AND er.passed IS NOT NULL
        GROUP BY m.litellm_id, t.task_id, r.seed
        ORDER BY m.litellm_id, t.task_id, r.seed
        """
    )


@st.cache_data(ttl=60)
def _leaderboard_trends() -> pd.DataFrame:
    return db.pg_query(
        """
        WITH run_outcomes AS (
            SELECT
                r.run_id,
                m.litellm_id AS model,
                r.completed_at::date AS date,
                BOOL_AND(er.passed) AS passed
            FROM experiment_runs r
            JOIN models m        ON m.model_id = r.model_id
            JOIN eval_results er ON er.run_id = r.run_id
            WHERE r.status = 'done'
              AND r.completed_at IS NOT NULL
              AND er.passed IS NOT NULL
            GROUP BY r.run_id, m.litellm_id, r.completed_at::date
        )
        SELECT
            date,
            model,
            AVG(passed::int)::float AS score,
            COUNT(*)::int AS samples
        FROM run_outcomes
        GROUP BY date, model
        ORDER BY date, model
        """
    )


@st.cache_data(ttl=60)
def _stratum_breakdown() -> pd.DataFrame:
    return db.pg_query(
        """
        WITH run_outcomes AS (
            SELECT
                r.run_id,
                m.litellm_id AS model,
                COALESCE(NULLIF(t.category, ''), NULLIF(t.difficulty, ''), t.suite) AS stratum,
                BOOL_AND(er.passed) AS passed
            FROM experiment_runs r
            JOIN models m        ON m.model_id = r.model_id
            JOIN tasks t         ON t.task_id = r.task_id
            JOIN eval_results er ON er.run_id = r.run_id
            WHERE r.status = 'done'
              AND er.passed IS NOT NULL
            GROUP BY r.run_id, m.litellm_id, stratum
        )
        SELECT
            stratum,
            model,
            AVG(passed::int)::float AS score,
            COUNT(*)::int AS samples
        FROM run_outcomes
        GROUP BY stratum, model
        ORDER BY stratum, model
        """
    )


@st.cache_data(ttl=30)
def _trust_distribution() -> pd.DataFrame:
    return db.pg_query(
        """
        SELECT trust_level, COUNT(*)::int AS runs
        FROM experiment_runs
        GROUP BY trust_level
        ORDER BY trust_level
        """
    )


def _pass_caret_k(passes: list[bool], k: int) -> float | None:
    """Empirical probability that all k draws without replacement pass."""
    n = len(passes)
    if k > n:
        return None
    passed = sum(passes)
    if passed < k:
        return 0.0
    return math.comb(passed, k) / math.comb(n, k)


def _bootstrap_mean(
    values: list[float], *, seed: int, resamples: int = 2_000
) -> tuple[float, float, float]:
    """Deterministic percentile bootstrap CI over task-level pass^k values."""
    if not values:
        return 0.0, 0.0, 0.0
    rng = np.random.default_rng(seed)
    n = len(values)
    samples = rng.choice(values, size=(resamples, n), replace=True).mean(axis=1)
    lower, upper = np.quantile(samples, [0.025, 0.975])
    return float(np.mean(values)), float(lower), float(upper)


def _pass_k_summary(data: pd.DataFrame, k: int) -> pd.DataFrame:
    """Aggregate seed outcomes to per-model pass^k and task-bootstrap CIs."""
    if data.empty or "_error" in data.columns:
        return pd.DataFrame(columns=["model", "pass_k", "ci_lower", "ci_upper", "tasks"])
    rows: list[dict[str, object]] = []
    for model, model_data in data.groupby("model", sort=True):
        task_values: list[float] = []
        for _, task_data in model_data.groupby("task_id"):
            value = _pass_caret_k(task_data["passed"].astype(bool).tolist(), k)
            if value is not None:
                task_values.append(value)
        if task_values:
            point, lower, upper = _bootstrap_mean(task_values, seed=42)
            rows.append(
                {
                    "model": str(model),
                    "pass_k": point,
                    "ci_lower": lower,
                    "ci_upper": upper,
                    "tasks": len(task_values),
                }
            )
    return pd.DataFrame(rows)


def _render_or_explain(
    data: pd.DataFrame,
    chart_factory,
    *,
    empty_message: str,
) -> None:
    """Render a chart, a database error, or an honest no-data state."""
    if "_error" in data.columns:
        st.warning(f"Database query unavailable: {data['_error'].iloc[0]}")
    elif data.empty:
        st.info(empty_message)
    else:
        st.vega_lite_chart(chart_factory(data), use_container_width=True)


st.header("pass^k reliability")
k = st.number_input("Reliability draw count (k)", min_value=1, max_value=32, value=8, step=1)
seed_outcomes = _seed_outcomes()
pass_k = _pass_k_summary(seed_outcomes, int(k))
if "_error" in seed_outcomes.columns:
    st.warning(f"Database query unavailable: {seed_outcomes['_error'].iloc[0]}")
elif pass_k.empty:
    st.info(f"No model/task groups have at least {int(k)} evaluated seeds yet.")
else:
    st.vega_lite_chart(
        charts.pass_at_k_chart(pass_k, title=f"pass^{int(k)} by model"),
        use_container_width=True,
    )
    st.caption(
        "pass^k is computed per task from seed outcomes; intervals are a deterministic "
        "2,000-resample task-level bootstrap (seed 42)."
    )

st.header("Leaderboard trend")
_render_or_explain(
    _leaderboard_trends(),
    charts.leaderboard_trend_chart,
    empty_message="No dated, evaluated runs are available for a leaderboard trend.",
)

st.header("Per-stratum breakdown")
_render_or_explain(
    _stratum_breakdown(),
    charts.stratum_breakdown_chart,
    empty_message="No evaluated runs have task strata yet.",
)

st.header("Trust-level distribution")
_render_or_explain(
    _trust_distribution(),
    charts.trust_distribution_chart,
    empty_message="No experiment runs are available to summarize by trust level.",
)
