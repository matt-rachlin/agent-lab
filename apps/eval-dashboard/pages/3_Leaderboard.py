"""Model leaderboard.

Per-model aggregates from experiment_runs joined with the per-turn
score_breakdown in agent_logs.turns. Sortable; one row per litellm_id.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import db  # noqa: E402

st.set_page_config(page_title="Leaderboard", layout="wide")
st.title("Model leaderboard")


# ADR-035 layer classification — local / cloud / frontier. Kept in sync
# with packages/lab-platform/src/lab/platform/litellm_client.py
# classify_layer; duplicated here so the dashboard doesn't need to
# import from the lab venv (Streamlit runs under its own).
_LOCAL_HINTS = (
    "qwen3-",
    "gemma",
    "deepseek-r1-7b",
    "deepseek-r1-14b",
    "llama-",
    "-q4",
    "-q5",
    "-q8",
    "-gguf",
    "-local",
)
_FRONTIER_HINTS = (
    "claude-opus",
    "claude-sonnet",
    "claude-haiku",
    "claude-fable",
    "gpt-5",
    "gpt-4.5",
    "o1-",
    "o3-",
    "gemini-2",
    "gemini-3",
    "qwen3-coder-480b-cloud",
)


def _classify_tier(model_id: str) -> str:
    """Match ADR-035 layer classification by string-prefix hints."""
    if not model_id:
        return "unknown"
    if any(h in model_id for h in _FRONTIER_HINTS):
        return "frontier"
    if "-cloud" in model_id:
        return "cloud"
    if any(h in model_id for h in _LOCAL_HINTS):
        return "local"
    return "cloud"


@st.cache_data(ttl=60)
def _leaderboard() -> pd.DataFrame:
    """One row per model with aggregates over completed runs.

    end_state and tool_correctness live in agent_logs.turns per turn as
    a JSON array; we average the score_breakdown across each run's last
    turn (the typical "final verdict" turn).
    """
    return db.pg_query(
        """
        WITH last_turn AS (
            SELECT
                a.run_id,
                (a.turns -> -1) AS last
            FROM agent_logs a
            WHERE jsonb_typeof(a.turns) = 'array'
              AND jsonb_array_length(a.turns) > 0
        )
        SELECT
            m.litellm_id AS model,
            m.publisher,
            m.backend,
            COUNT(r.run_id)                                                       AS runs,
            AVG((lt.last -> 'score_breakdown' ->> 'end_state')::float)            AS mean_end_state,
            AVG((lt.last -> 'score_breakdown' ->> 'tool_correctness')::float)     AS mean_tool_corr,
            AVG(r.cost_usd)::float                                                AS mean_cost,
            AVG(r.latency_ms)::float                                              AS mean_latency_ms
        FROM models m
        LEFT JOIN experiment_runs r ON r.model_id = m.model_id AND r.status = 'done'
        LEFT JOIN last_turn       lt ON lt.run_id = r.run_id
        GROUP BY m.litellm_id, m.publisher, m.backend
        HAVING COUNT(r.run_id) > 0
        ORDER BY runs DESC
        """
    )


@st.cache_data(ttl=60)
def _fallback_leaderboard() -> pd.DataFrame:
    """Fallback when agent_logs.turns has no score_breakdown yet."""
    return db.pg_query(
        """
        SELECT
            m.litellm_id     AS model,
            m.publisher,
            m.backend,
            COUNT(r.run_id)  AS runs,
            AVG(r.cost_usd)::float    AS mean_cost,
            AVG(r.latency_ms)::float  AS mean_latency_ms
        FROM models m
        JOIN experiment_runs r ON r.model_id = m.model_id AND r.status = 'done'
        GROUP BY m.litellm_id, m.publisher, m.backend
        ORDER BY runs DESC
        """
    )


df = _leaderboard()
used_fallback = False
if df.empty or "_error" in df.columns:
    st.warning("No agent_logs scoring data yet - falling back to plain run stats.")
    df = _fallback_leaderboard()
    used_fallback = True

if df.empty or "_error" in df.columns:
    st.error(
        f"Could not load leaderboard: "
        f"{df['_error'].iloc[0] if '_error' in df.columns else 'no data'}"
    )
    st.stop()

# ADR-035 tier classification + partition filter
df["tier"] = df["model"].apply(_classify_tier)
tier_options = ["all", "local", "cloud", "frontier"]
selected_tier = st.radio(
    "Filter by tier (ADR-035)",
    tier_options,
    horizontal=True,
    help=(
        "**local**: 3080 Ti / 12 GB envelope. "
        "**cloud**: Ollama Cloud open-source pool (Kimi K2.6, GLM-5.1, MiniMax M3, ...). "
        "**frontier**: proprietary or expensive OS — soft-gated, "
        "scarcity-disciplined per ADR-035."
    ),
)
if selected_tier != "all":
    df = df[df["tier"] == selected_tier].reset_index(drop=True)

# Per-tier summary header — quick visual of where the lab's runs sit
tier_counts = (
    df.groupby("tier").agg(runs=("runs", "sum"), models=("model", "nunique")).reset_index()
)
if not tier_counts.empty:
    cols = st.columns(len(tier_counts) + 1)
    for i, row in tier_counts.iterrows():
        with cols[int(i)]:
            tier_emoji = {"local": "🟢", "cloud": "☁️", "frontier": "⚠️"}.get(row["tier"], "·")
            st.metric(
                f"{tier_emoji} {row['tier']}",
                f"{int(row['runs'])} runs",
                f"{int(row['models'])} models",
            )

# Display formatted
sort_col = st.selectbox(
    "Sort by",
    [c for c in df.columns if c not in ("model", "publisher", "backend")],
    index=0,
)
df = df.sort_values(sort_col, ascending=False, na_position="last").reset_index(drop=True)

# Round float columns for display
display = df.copy()
for col in display.columns:
    if pd.api.types.is_float_dtype(display[col]):
        display[col] = display[col].round(4)

st.dataframe(display, hide_index=False, use_container_width=True)

if not used_fallback:
    st.caption(
        "mean_end_state / mean_tool_correctness aggregated from the **last turn** "
        "of each run's `agent_logs.turns[*].score_breakdown`."
    )
else:
    st.caption("Fallback view - score_breakdown not yet populated in agent_logs.turns.")
