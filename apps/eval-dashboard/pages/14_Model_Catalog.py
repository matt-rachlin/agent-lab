"""Searchable browser for the lab's registered models."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import model_catalog  # noqa: E402

st.set_page_config(page_title="Model Catalog", page_icon="🗂️", layout="wide")
st.title("Model catalog")
st.caption("Browse the read-only Postgres model registry used by lab evaluations.")


@st.cache_data(ttl=60)
def _catalog() -> pd.DataFrame:
    return model_catalog.load_model_catalog()


def _display_value(value: Any) -> str:
    """Format nullable values without exposing pandas null sentinels."""
    if value is None:
        return "—"
    try:
        if pd.isna(value):
            return "—"
    except (TypeError, ValueError):
        pass
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item) for item in value) or "—"
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True)
    text = str(value).strip()
    return text or "—"


catalog = _catalog()
if "_error" in catalog.columns:
    st.error(f"Model registry unavailable: {catalog['_error'].iloc[0]}")
    st.stop()
if catalog.empty:
    st.info("The model registry is empty. Register a model to populate this catalog.")
    st.stop()

active_count = int(catalog["retired_at"].isna().sum())
local_count = int((catalog["layer"] == "local").sum())
cloud_count = int((catalog["layer"] == "cloud").sum())
metric_cols = st.columns(4)
metric_cols[0].metric("Registered", len(catalog))
metric_cols[1].metric("Active", active_count)
metric_cols[2].metric("Local", local_count)
metric_cols[3].metric("Cloud", cloud_count)

search_col, layer_col, tag_col = st.columns([2, 1, 2])
with search_col:
    search = (
        st.text_input(
            "Search",
            placeholder="Model, provider, backend, variant…",
        )
        .strip()
        .lower()
    )
with layer_col:
    selected_layers = st.multiselect(
        "Layer",
        options=["local", "cloud"],
        default=["local", "cloud"],
    )
all_tags = sorted({tag for tags in catalog["capability_tags"] for tag in tags})
with tag_col:
    selected_tags = st.multiselect("Capabilities / tags", options=all_tags)

filtered = catalog[catalog["layer"].isin(selected_layers)].copy()
if selected_tags:
    wanted = set(selected_tags)
    filtered = filtered[filtered["capability_tags"].map(lambda tags: wanted.issubset(set(tags)))]
if search:
    search_columns = [
        "litellm_id",
        "provider",
        "backend",
        "name",
        "variant",
        "quant",
        "license",
    ]
    searchable = filtered[search_columns].fillna("").astype(str).agg(" ".join, axis=1)
    searchable = searchable + " " + filtered["capability_tags"].map(" ".join)
    filtered = filtered[searchable.str.lower().str.contains(search, regex=False)]

st.subheader(f"Models ({len(filtered)})")
if filtered.empty:
    st.info("No registered models match these filters.")
    st.stop()

table = filtered[
    [
        "litellm_id",
        "provider",
        "layer",
        "capability_tags",
        "context_window",
        "output_max",
        "backend",
        "variant",
        "retired_at",
    ]
].copy()
table = table.rename(
    columns={
        "litellm_id": "model",
        "capability_tags": "capabilities / tags",
        "context_window": "context window",
        "output_max": "max output",
        "retired_at": "retired",
    }
)
st.dataframe(table, hide_index=True, use_container_width=True)

st.subheader("Model detail")
detail_options = filtered["litellm_id"].astype(str).tolist()
selected_model = st.selectbox("Model", detail_options, label_visibility="collapsed")
row = filtered.loc[filtered["litellm_id"].astype(str) == selected_model].iloc[0]

left, middle, right = st.columns(3)
left.metric("Provider", _display_value(row["provider"]))
middle.metric("Layer", _display_value(row["layer"]).title())
right.metric("Context window", _display_value(row["context_window"]))

detail_left, detail_right = st.columns(2)
with detail_left:
    st.markdown("**Identity and runtime**")
    st.write(f"**Registry ID:** {_display_value(row['id'])}")
    st.write(f"**LiteLLM ID:** {_display_value(row['litellm_id'])}")
    st.write(f"**Backend:** {_display_value(row['backend'])}")
    st.write(f"**Publisher:** {_display_value(row['publisher'])}")
    st.write(f"**Name:** {_display_value(row['name'])}")
    st.write(
        f"**Variant / quant:** {_display_value(row['variant'])} / {_display_value(row['quant'])}"
    )
    st.write(f"**VRAM (GB):** {_display_value(row['vram_gb'])}")
    st.write(f"**Max output:** {_display_value(row['output_max'])}")
with detail_right:
    st.markdown("**Capabilities and provenance**")
    st.write(f"**Capabilities:** {_display_value(row['capabilities'])}")
    st.write(f"**Tags:** {_display_value(row['tags'])}")
    st.write(f"**License:** {_display_value(row['license'])}")
    st.write(f"**Source:** {_display_value(row['source_url'])}")
    st.write(f"**Retired:** {_display_value(row['retired_at'])}")
    st.write(f"**Notes:** {_display_value(row['notes'])}")

cost_values = {
    "input_per_million": row["input_cost_per_million"],
    "output_per_million": row["output_cost_per_million"],
    "cost": row["cost"],
}
if any(_display_value(value) != "—" for value in cost_values.values()):
    st.markdown("**Registered cost**")
    st.json({key: _display_value(value) for key, value in cost_values.items()})
else:
    st.caption("No cost metadata is registered for this model.")
