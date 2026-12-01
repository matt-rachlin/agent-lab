"""Global search across findings, experiments, ADRs, and docs."""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import search_index  # noqa: E402

st.set_page_config(page_title="Global Search", layout="wide")
st.title("Global Search")
st.caption("Search findings, experiments, ADRs, and lab documentation.")


@st.cache_data(ttl=60, show_spinner=False)
def _search(query: str) -> list[dict]:
    return search_index.search(query)


def _facet_value(result: dict, key: str) -> str:
    value = result.get(key)
    return str(value) if value not in (None, "") else "(not set)"


query = st.text_input(
    "Search",
    placeholder="Try an experiment ID, claim, decision, tag, or phrase…",
)
if not query.strip():
    st.info("Enter a query to search across the lab.")
    st.stop()

with st.spinner("Searching…"):
    results = _search(query.strip())

if not results:
    st.info(f'No results found for "{query.strip()}".')
    st.stop()

kinds = sorted({_facet_value(result, "kind") for result in results})
statuses = sorted({_facet_value(result, "status") for result in results})
trust_levels = sorted({_facet_value(result, "trust_level") for result in results})
tags = sorted({tag for result in results for tag in result.get("tags", [])})
importance_values = [
    float(result["importance"]) for result in results if result.get("importance") is not None
]

with st.sidebar:
    st.header("Filters")
    selected_kinds = st.multiselect("Kind", kinds, default=kinds)
    selected_statuses = st.multiselect("Status", statuses, default=statuses)
    selected_trust = st.multiselect("Trust level", trust_levels, default=trust_levels)
    selected_tags = st.multiselect("Tag", tags)

    importance_range: tuple[float, float] | None = None
    include_unrated = True
    if importance_values:
        lower, upper = min(importance_values), max(importance_values)
        if lower == upper:
            st.caption(f"Importance: {lower:g}")
            importance_range = (lower, upper)
        else:
            importance_range = st.slider(
                "Importance range",
                min_value=lower,
                max_value=upper,
                value=(lower, upper),
                step=1.0,
            )
        include_unrated = st.checkbox("Include results without importance", value=True)
    else:
        st.caption("No results have an importance rating.")


def _included(result: dict) -> bool:
    if _facet_value(result, "kind") not in selected_kinds:
        return False
    if _facet_value(result, "status") not in selected_statuses:
        return False
    if _facet_value(result, "trust_level") not in selected_trust:
        return False
    if selected_tags and not set(selected_tags).intersection(result.get("tags", [])):
        return False
    importance = result.get("importance")
    if importance is None:
        return include_unrated
    if importance_range is not None:
        return importance_range[0] <= float(importance) <= importance_range[1]
    return True


filtered = [result for result in results if _included(result)]
st.caption(f"{len(filtered)} of {len(results)} results")
if not filtered:
    st.info("No results match the selected filters.")
    st.stop()

grouped: dict[str, list[dict]] = defaultdict(list)
for result in filtered:
    grouped[result["kind"]].append(result)

for kind in ("finding", "experiment", "adr", "doc"):
    kind_results = grouped.get(kind, [])
    if not kind_results:
        continue
    st.subheader(f"{kind.replace('_', ' ').title()}s ({len(kind_results)})")
    for result in kind_results:
        st.page_link(result["link"], label=f"{result['id']} — {result['title']}")
        metadata = []
        if result.get("status"):
            metadata.append(f"status: `{result['status']}`")
        if result.get("trust_level"):
            metadata.append(f"trust: `{result['trust_level']}`")
        if result.get("importance") is not None:
            metadata.append(f"importance: `{result['importance']}`")
        if result.get("tags"):
            metadata.append("tags: " + ", ".join(f"`{tag}`" for tag in result["tags"][:8]))
        if metadata:
            st.caption(" · ".join(metadata))
        if result.get("snippet"):
            st.write(result["snippet"])
        if result.get("path"):
            st.code(result["path"], language=None)
        st.divider()
