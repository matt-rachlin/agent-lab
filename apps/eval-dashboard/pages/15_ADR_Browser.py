"""Browse architecture decision records and their supersession links."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import adr_browser  # noqa: E402


def _short_title(record: dict[str, Any]) -> str:
    return re.sub(r"^ADR-\d+\s*:\s*", "", str(record["title"]), flags=re.IGNORECASE)


def _supersession_edges(
    selected: dict[str, Any], records: list[dict[str, Any]]
) -> list[tuple[str, str]]:
    """Return all known supersession edges in the selected ADR's component."""
    edges: set[tuple[str, str]] = set()
    for record in records:
        number = str(record["number"])
        edges.update((str(older), number) for older in record["supersedes"])
        edges.update((number, str(newer)) for newer in record["superseded_by"])

    component = {str(selected["number"])}
    changed = True
    while changed:
        changed = False
        for older, newer in edges:
            if older in component or newer in component:
                before = len(component)
                component.update((older, newer))
                changed = changed or len(component) != before
    return sorted(edge for edge in edges if edge[0] in component and edge[1] in component)


st.set_page_config(page_title="ADR Browser", layout="wide")
st.title("ADR Browser")
st.caption("Architecture decisions and the records that supersede them.")


@st.cache_data(ttl=60, show_spinner=False)
def _load_adrs() -> list[dict[str, Any]]:
    return adr_browser.parse_adrs()


records = _load_adrs()
if not records:
    st.info("No ADRs found in docs/adr.")
    st.stop()

statuses = sorted({str(record["status"]) for record in records})
selected_statuses = st.multiselect("Status", statuses, default=statuses)
filtered = [record for record in records if record["status"] in selected_statuses]
st.caption(f"{len(filtered)} of {len(records)} ADRs")

if not filtered:
    st.info("No ADRs match the selected statuses.")
    st.stop()

table = pd.DataFrame(
    {
        "Number": [record["number"] for record in filtered],
        "Title": [_short_title(record) for record in filtered],
        "Status": [record["status"] for record in filtered],
        "Supersedes": [", ".join(record["supersedes"]) or "—" for record in filtered],
        "Superseded by": [", ".join(record["superseded_by"]) or "—" for record in filtered],
    }
)
event = st.dataframe(
    table,
    hide_index=True,
    use_container_width=True,
    on_select="rerun",
    selection_mode="single-row",
    key="adr_table",
)

selected_rows = event.selection.rows
if not selected_rows:
    st.info("Click a row to view the ADR.")
    st.stop()

selected = filtered[selected_rows[0]]
st.divider()
st.subheader(str(selected["title"]))
st.caption(f"status: {selected['status']} · {selected['path']}")

st.markdown("**Supersession chain**")
edges = _supersession_edges(selected, records)
if edges:
    for older, newer in edges:
        st.markdown(f"`{older}` → `{newer}`")
else:
    st.caption("No supersession links.")

st.markdown(selected["markdown"])
