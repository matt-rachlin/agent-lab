"""Reusable, dependency-light chart specifications for the eval dashboard.

The helpers return Vega-Lite dictionaries accepted by
``st.vega_lite_chart``.  Keeping rendering out of this module makes each chart
reusable from any Streamlit page and avoids requiring Plotly or Altair.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pandas as pd

ChartSpec = dict[str, Any]

_SCHEMA = "https://vega.github.io/schema/vega-lite/v5.json"
_MODEL_SCALE = {"scheme": "tableau10"}
_TRUST_ORDER = [
    "raw",
    "validity_passed",
    "reliability_confirmed",
    "verification_attempted",
    "verified",
    "finding",
]


def _records(data: pd.DataFrame, required: Sequence[str]) -> list[dict[str, Any]]:
    """Return JSON-safe records after checking the chart's input contract."""
    missing = [column for column in required if column not in data.columns]
    if missing:
        raise ValueError(f"chart data is missing columns: {', '.join(missing)}")
    return json.loads(data.loc[:, list(dict.fromkeys(required))].to_json(orient="records"))


def pass_at_k_chart(
    data: pd.DataFrame,
    *,
    title: str = "Reliability by model",
    model_col: str = "model",
    value_col: str = "pass_k",
    lower_col: str = "ci_lower",
    upper_col: str = "ci_upper",
) -> ChartSpec:
    """Build a pass^k point chart with bootstrap confidence-interval bars."""
    values = _records(data, [model_col, value_col, lower_col, upper_col])
    model = {"field": model_col, "type": "nominal", "sort": "-y", "title": "Model"}
    tooltip = [
        {"field": model_col, "type": "nominal", "title": "Model"},
        {"field": value_col, "type": "quantitative", "title": "pass^k", "format": ".3f"},
        {"field": lower_col, "type": "quantitative", "title": "CI low", "format": ".3f"},
        {"field": upper_col, "type": "quantitative", "title": "CI high", "format": ".3f"},
    ]
    return {
        "$schema": _SCHEMA,
        "title": title,
        "data": {"values": values},
        "width": "container",
        "height": 340,
        "layer": [
            {
                "mark": {"type": "rule", "strokeWidth": 3},
                "encoding": {
                    "x": model,
                    "y": {
                        "field": lower_col,
                        "type": "quantitative",
                        "scale": {"domain": [0, 1]},
                        "title": "pass^k (95% bootstrap CI)",
                    },
                    "y2": {"field": upper_col},
                    "color": {"field": model_col, "type": "nominal", "scale": _MODEL_SCALE},
                    "tooltip": tooltip,
                },
            },
            {
                "mark": {"type": "point", "filled": True, "size": 110},
                "encoding": {
                    "x": model,
                    "y": {
                        "field": value_col,
                        "type": "quantitative",
                        "scale": {"domain": [0, 1]},
                    },
                    "color": {"field": model_col, "type": "nominal", "scale": _MODEL_SCALE},
                    "tooltip": tooltip,
                },
            },
        ],
        "resolve": {"scale": {"color": "shared"}},
    }


def leaderboard_trend_chart(
    data: pd.DataFrame,
    *,
    title: str = "Leaderboard trend",
    date_col: str = "date",
    model_col: str = "model",
    score_col: str = "score",
    samples_col: str = "samples",
) -> ChartSpec:
    """Build per-model leaderboard lines over time."""
    required = [date_col, model_col, score_col]
    if samples_col in data.columns:
        required.append(samples_col)
    values = _records(data, required)
    tooltip: list[dict[str, Any]] = [
        {"field": date_col, "type": "temporal", "title": "Date"},
        {"field": model_col, "type": "nominal", "title": "Model"},
        {"field": score_col, "type": "quantitative", "title": "Pass rate", "format": ".3f"},
    ]
    if samples_col in data.columns:
        tooltip.append(
            {"field": samples_col, "type": "quantitative", "title": "Runs", "format": ",d"}
        )
    return {
        "$schema": _SCHEMA,
        "title": title,
        "data": {"values": values},
        "width": "container",
        "height": 360,
        "mark": {"type": "line", "point": True, "strokeWidth": 2},
        "encoding": {
            "x": {"field": date_col, "type": "temporal", "title": "Date"},
            "y": {
                "field": score_col,
                "type": "quantitative",
                "scale": {"domain": [0, 1]},
                "title": "Mean run pass rate",
            },
            "color": {
                "field": model_col,
                "type": "nominal",
                "title": "Model",
                "scale": _MODEL_SCALE,
            },
            "tooltip": tooltip,
        },
    }


def stratum_breakdown_chart(
    data: pd.DataFrame,
    *,
    title: str = "Performance by stratum",
    stratum_col: str = "stratum",
    model_col: str = "model",
    value_col: str = "score",
    samples_col: str = "samples",
) -> ChartSpec:
    """Build grouped bars for model performance within each task stratum."""
    required = [stratum_col, model_col, value_col]
    if samples_col in data.columns:
        required.append(samples_col)
    values = _records(data, required)
    tooltip: list[dict[str, Any]] = [
        {"field": stratum_col, "type": "nominal", "title": "Stratum"},
        {"field": model_col, "type": "nominal", "title": "Model"},
        {"field": value_col, "type": "quantitative", "title": "Pass rate", "format": ".3f"},
    ]
    if samples_col in data.columns:
        tooltip.append(
            {"field": samples_col, "type": "quantitative", "title": "Runs", "format": ",d"}
        )
    return {
        "$schema": _SCHEMA,
        "title": title,
        "data": {"values": values},
        "width": "container",
        "height": 380,
        "mark": {"type": "bar", "cornerRadiusTopLeft": 2, "cornerRadiusTopRight": 2},
        "encoding": {
            "x": {"field": stratum_col, "type": "nominal", "title": "Task stratum"},
            "xOffset": {"field": model_col},
            "y": {
                "field": value_col,
                "type": "quantitative",
                "scale": {"domain": [0, 1]},
                "title": "Mean run pass rate",
            },
            "color": {
                "field": model_col,
                "type": "nominal",
                "title": "Model",
                "scale": _MODEL_SCALE,
            },
            "tooltip": tooltip,
        },
    }


def trust_distribution_chart(
    data: pd.DataFrame,
    *,
    title: str = "Run trust-level distribution",
    level_col: str = "trust_level",
    count_col: str = "runs",
) -> ChartSpec:
    """Build an ordered horizontal bar chart for the ADR-008 trust ladder."""
    values = _records(data, [level_col, count_col])
    return {
        "$schema": _SCHEMA,
        "title": title,
        "data": {"values": values},
        "width": "container",
        "height": 300,
        "mark": {"type": "bar", "cornerRadiusEnd": 3},
        "encoding": {
            "y": {
                "field": level_col,
                "type": "ordinal",
                "sort": _TRUST_ORDER,
                "title": "Trust level",
            },
            "x": {"field": count_col, "type": "quantitative", "title": "Runs"},
            "color": {
                "field": level_col,
                "type": "nominal",
                "legend": None,
                "scale": {"scheme": "blues"},
            },
            "tooltip": [
                {"field": level_col, "type": "nominal", "title": "Trust level"},
                {"field": count_col, "type": "quantitative", "title": "Runs", "format": ",d"},
            ],
        },
    }
