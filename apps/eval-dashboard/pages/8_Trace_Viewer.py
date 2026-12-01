"""Browse local ExpRun JSONL traces and inspect individual cells."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import trace_view  # noqa: E402

st.set_page_config(page_title="ExpRun Trace Viewer", layout="wide")
st.title("ExpRun Trace Viewer")

LAB_HOME = Path("/data/lab/code")


@st.cache_data(show_spinner=False)
def _load_trace(path: str, modified_ns: int):
    del modified_ns  # Included in the cache key so changed traces are reloaded.
    return trace_view.parse_trace(path)


def _trace_label(path: Path) -> str:
    try:
        relative = path.relative_to(LAB_HOME)
    except ValueError:
        relative = path
    try:
        modified = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        modified = "unknown time"
    return f"{relative} — {modified}"


def _filter_value(value: Any) -> str:
    return "(missing)" if value is None or value == "" else str(value)


traces = trace_view.discover_traces(LAB_HOME)
if not traces:
    st.info(f"No ExpRun traces found under {LAB_HOME / 'analysis'}.")
    st.stop()

picked = st.selectbox("Trace", traces, format_func=_trace_label)
try:
    modified_ns = picked.stat().st_mtime_ns
except OSError:
    modified_ns = 0
header, cells = _load_trace(str(picked), modified_ns)
summary = trace_view.compute_summary(cells)

st.caption(str(picked.relative_to(LAB_HOME)))
c1, c2, c3, c4 = st.columns(4)
c1.metric("Cells", summary["n"])
c2.metric("Verified", f"{summary['verified_rate']:.1%}")
mean_elapsed = summary["mean_elapsed_ms"]
c3.metric("Mean elapsed", "—" if mean_elapsed is None else f"{mean_elapsed:,.0f} ms")
c4.metric("Statuses", len(summary["status_counts"]))

summary_left, summary_right = st.columns(2)
with summary_left:
    st.markdown("#### Status counts")
    st.dataframe(
        pd.DataFrame(summary["status_counts"].items(), columns=["status", "cells"]),
        hide_index=True,
        use_container_width=True,
    )
with summary_right:
    st.markdown("#### Category counts")
    st.dataframe(
        pd.DataFrame(summary["category_counts"].items(), columns=["category", "cells"]),
        hide_index=True,
        use_container_width=True,
    )

with st.expander("Trace header", expanded=False):
    st.json(header, expanded=False)

st.markdown("### Cells")
if not cells:
    st.info("This trace has no readable cell records.")
    st.stop()

statuses = sorted({_filter_value(cell.get("status")) for cell in cells})
categories = sorted({_filter_value(cell.get("category")) for cell in cells})
f1, f2, f3, f4 = st.columns([2, 2, 1, 3])
selected_statuses = f1.multiselect("Status", statuses, default=statuses)
selected_categories = f2.multiselect("Category", categories, default=categories)
verified_filter = f3.selectbox("Verified", ["All", "True", "False", "Missing"])
search = f4.text_input("Search cells", placeholder="task, error, proof, or any JSON value")
search_term = search.casefold()


def _matches(cell: dict[str, Any]) -> bool:
    if _filter_value(cell.get("status")) not in selected_statuses:
        return False
    if _filter_value(cell.get("category")) not in selected_categories:
        return False
    verified = cell.get("verified")
    if verified_filter == "True" and verified is not True:
        return False
    if verified_filter == "False" and verified is not False:
        return False
    if verified_filter == "Missing" and verified is not None:
        return False
    return not search_term or search_term in json.dumps(cell, default=str).casefold()


filtered = [(position, cell) for position, cell in enumerate(cells) if _matches(cell)]
st.caption(f"Showing {len(filtered):,} of {len(cells):,} cells")

if not filtered:
    st.info("No cells match the current filters.")
else:
    display_rows = []
    for position, cell in filtered:
        row = dict(cell)
        row.setdefault("_cell_idx", position)
        display_rows.append(row)
    st.dataframe(pd.DataFrame(display_rows), hide_index=True, use_container_width=True)

    def _cell_label(item: tuple[int, dict[str, Any]]) -> str:
        position, cell = item
        index = cell.get("_cell_idx", position)
        task = cell.get("task_slug", "(no task)")
        seed = cell.get("seed", "—")
        status = cell.get("status", "—")
        return f"#{index} · {task} · seed {seed} · {status}"

    selected_cell = st.selectbox("Inspect full cell JSON", filtered, format_func=_cell_label)
    with st.expander("Full cell JSON (including proof)", expanded=True):
        st.json(selected_cell[1], expanded=False)
