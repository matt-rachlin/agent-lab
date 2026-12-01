"""Shared Eval Lab branding and optional Streamlit CSS.

The colors mirror ``.streamlit/config.toml`` so charts and custom components
can use the same palette as Streamlit's built-in widgets. Pages may opt into
the additional styling after importing Streamlit::

    from lib.theme import ACCENT, STATUS_COLORS, inject_css

    inject_css()

Calling :func:`inject_css` is optional; importing this module has no rendering
side effects.
"""

from __future__ import annotations

import streamlit as st

BRAND_NAME = "Eval Lab"
BRAND_TAGLINE = "Evidence · Reliability · Systems"

BACKGROUND = "#111827"
SURFACE = "#1F2937"
SURFACE_ELEVATED = "#273449"
TEXT = "#E5E7EB"
TEXT_MUTED = "#9CA3AF"
ACCENT = "#7DCFFF"
ACCENT_STRONG = "#2AC3DE"
BORDER = "#374151"

STATUS_COLORS = {
    "success": "#9ECE6A",
    "warning": "#E0AF68",
    "error": "#F7768E",
    "info": ACCENT,
}

CHART_COLORS = (
    ACCENT,
    "#BB9AF7",
    STATUS_COLORS["success"],
    STATUS_COLORS["warning"],
    "#FF9E64",
    "#73DACA",
    STATUS_COLORS["error"],
)

CUSTOM_CSS = f"""
<style>
    :root {{
        --eval-lab-accent: {ACCENT};
        --eval-lab-surface: {SURFACE};
        --eval-lab-border: {BORDER};
        --eval-lab-muted: {TEXT_MUTED};
    }}

    [data-testid="stSidebar"] {{
        border-right: 1px solid var(--eval-lab-border);
    }}

    [data-testid="stMetric"] {{
        background: {SURFACE_ELEVATED};
        border: 1px solid var(--eval-lab-border);
        border-radius: 0.5rem;
        padding: 0.8rem 1rem;
    }}

    [data-testid="stMetricLabel"] {{
        color: var(--eval-lab-muted);
        letter-spacing: 0.04em;
        text-transform: uppercase;
    }}

    div[data-testid="stStatusWidget"] {{
        color: var(--eval-lab-accent);
    }}

    code {{
        border: 1px solid var(--eval-lab-border);
    }}
</style>
"""


def inject_css() -> None:
    """Inject the optional Eval Lab component styles into the current page."""
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
