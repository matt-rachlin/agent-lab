"""Cost, token, and GPU consumption across evaluation runs."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import cost_view  # noqa: E402

st.set_page_config(page_title="Cost & Spend", layout="wide")
st.title("Cost & Spend")


@st.cache_data(ttl=60)
def _cost_data() -> dict[str, object]:
    """Load all read-only aggregates behind one short-lived cache."""
    return {
        "totals": cost_view.headline_totals(),
        "experiments": cost_view.spend_by_experiment(),
        "models": cost_view.spend_by_model(),
        "days": cost_view.spend_by_day(),
        "gpu": cost_view.gpu_seconds_by_experiment(),
        "breakdown": cost_view.spend_breakdown(),
    }


data = _cost_data()
totals = data["totals"]
assert isinstance(totals, dict)

metric_cost, metric_tokens, metric_gpu = st.columns(3)
metric_cost.metric("Total spend", f"${float(totals['cost_usd']):,.2f}")
metric_tokens.metric("Total tokens", f"{int(totals['tokens']):,}")
metric_gpu.metric("GPU hours", f"{float(totals['gpu_seconds']) / 3600:,.2f}")

by_model = data["models"]
by_experiment = data["experiments"]
assert isinstance(by_model, pd.DataFrame)
assert isinstance(by_experiment, pd.DataFrame)

left, right = st.columns(2)
with left:
    st.subheader("Cost by model")
    if by_model.empty:
        st.info("No model spend recorded yet.")
    else:
        chart = by_model.set_index("model")[["cost_usd"]]
        st.bar_chart(chart, x_label="Model", y_label="Cost (USD)")

with right:
    st.subheader("Cost by experiment")
    if by_experiment.empty:
        st.info("No experiment spend recorded yet.")
    else:
        chart = by_experiment.set_index("experiment")[["cost_usd"]]
        st.bar_chart(chart, x_label="Experiment", y_label="Cost (USD)")

st.subheader("Daily burn-down")
by_day = data["days"]
assert isinstance(by_day, pd.DataFrame)
if by_day.empty:
    st.info("No completed-run spend is available for the daily view.")
else:
    daily = by_day.copy()
    daily["day"] = pd.to_datetime(daily["day"])
    st.line_chart(
        daily.set_index("day")[["cost_usd"]],
        x_label="Completion day",
        y_label="Cost (USD)",
    )

st.subheader("Spend details")
breakdown = data["breakdown"]
assert isinstance(breakdown, pd.DataFrame)
if breakdown.empty:
    st.info("No experiment run costs have been recorded yet.")
else:
    table = breakdown.copy()
    table["total_tokens"] = table["tokens_in"] + table["tokens_out"]
    table["gpu_hours"] = table["gpu_seconds"] / 3600
    st.dataframe(
        table[
            [
                "experiment",
                "model",
                "runs",
                "tokens_in",
                "tokens_out",
                "total_tokens",
                "cost_usd",
                "gpu_hours",
                "last_completed_at",
            ]
        ],
        column_config={
            "cost_usd": st.column_config.NumberColumn("Cost (USD)", format="$%.4f"),
            "gpu_hours": st.column_config.NumberColumn("GPU hours", format="%.3f"),
        },
        hide_index=True,
        use_container_width=True,
    )

gpu = data["gpu"]
assert isinstance(gpu, pd.DataFrame)
if not gpu.empty:
    with st.expander("GPU seconds by experiment"):
        st.dataframe(gpu, hide_index=True, use_container_width=True)
