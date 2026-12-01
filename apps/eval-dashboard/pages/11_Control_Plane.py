"""Control Plane (M3 human-oversight seed).

A web-operator surface to observe — and, where safe, halt — lab agent/sweep
runs, alongside a live view of the tamper-evident agent action log.

Panels:
  1. What's running — in-flight experiment_runs (model / seed / started) +
     GPU-lease holder & TTL + pueue running/queued counts.
  2. Action audit log — recent ``agent_action_log`` rows with a tamper-evidence
     banner (green intact / yellow historical / red broken), from ``verify_chain``.
  3. Guarded cancel — per running sweep, a Cancel control gated behind an
     "I understand" checkbox + confirm button before it calls ``request_cancel``.

Everything is READ-ONLY except the guarded cancel. No launch-arbitrary-agent or
other destructive control ships in this draft (see the TODO block at the bottom).
"""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path

import streamlit as st

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import control_plane  # noqa: E402

st.set_page_config(page_title="Control Plane", layout="wide")
st.title("Control Plane")
st.caption(
    "Human oversight for lab agent/sweep runs (M3 seed). Read-only, except the "
    "guarded cancel below."
)

REFRESH_S = 10
# Shim the autorefresh component name across streamlit versions (see 4_Sweep_Monitor).
with contextlib.suppress(AttributeError):
    st.autorefresh = st.experimental_autorefresh
if hasattr(st, "autorefresh"):
    with contextlib.suppress(Exception):
        st.autorefresh(interval=REFRESH_S * 1000, key="control-plane-tick")


# --- Panel 1: what's running ------------------------------------------------
st.subheader("What's running")

view = control_plane.inflight_runs()

col_gpu, col_pue = st.columns(2)
with col_gpu:
    st.markdown("**GPU lease**")
    if view.gpu_lease_holder:
        st.metric("Held by", view.gpu_lease_holder)
        if view.gpu_lease_ttl is not None:
            st.caption(f"TTL: {view.gpu_lease_ttl}s")
    else:
        st.caption("No active GPU lease.")
with col_pue:
    st.markdown("**pueue queue**")
    pue = control_plane.pueue_summary()
    if pue.get("available"):
        m1, m2, m3 = st.columns(3)
        m1.metric("Running", pue.get("running", 0))
        m2.metric("Queued", pue.get("queued", 0))
        m3.metric("Other", pue.get("other", 0))
    else:
        st.caption(f"pueue unavailable: {pue.get('error', 'unknown')}")

if view.source == "fallback-sql":
    st.warning(
        "Showing a direct-SQL fallback — `lab.sweep` was not importable "
        f"({view.error}). Pidfiles and the authoritative lease reader are skipped."
    )
elif view.source == "unavailable":
    st.error(f"In-flight state unavailable: {view.error}")

if view.in_progress:
    st.dataframe(
        view.in_progress,
        hide_index=True,
        use_container_width=True,
        column_order=("experiment_slug", "model", "seed", "task_id", "started_at", "run_id"),
    )
else:
    st.info("No experiment runs currently in progress.")

if view.sweep_pids:
    st.caption("Sweep runner pidfiles: " + ", ".join(f"{s} (pid {p})" for s, p in view.sweep_pids))

st.divider()

# --- Panel 2: tamper-evident action log -------------------------------------
st.subheader("Agent action log (tamper-evident)")

chain = control_plane.chain_status()
_banner = {
    "green": st.success,
    "yellow": st.warning,
    "red": st.error,
    "gray": st.info,
}.get(chain.color, st.info)
_dot = {"green": "🟢", "yellow": "🟡", "red": "🔴", "gray": "⚪"}.get(chain.color, "⚪")
_banner(f"{_dot} Chain status: {chain.label} — {chain.detail}")

actions = control_plane.recent_actions(limit=50)
if getattr(actions, "empty", True) or "_error" in getattr(actions, "columns", []):
    detail = ""
    if not getattr(actions, "empty", True):
        with contextlib.suppress(Exception):
            detail = f" ({actions['_error'].iloc[0]})"
    st.caption(f"No action-log rows to show{detail}.")
else:
    st.dataframe(
        actions,
        hide_index=True,
        use_container_width=True,
        column_order=("created_at", "actor", "action", "approved_by", "outcome", "id"),
    )

st.divider()

# --- Panel 3: guarded cancel ------------------------------------------------
st.subheader("Cancel a running sweep (guarded)")
st.caption(
    "Sends SIGTERM to the sweep runner and releases the GPU lease. Irreversible: "
    "in-flight cells are lost. Requires the acknowledgement checkbox + confirm."
)

running = view.running_slugs
if not running:
    st.info("No running sweeps to cancel.")
else:
    for slug in running:
        with st.expander(f"Cancel: {slug}"):
            st.warning(
                f"This will terminate **{slug}** (SIGTERM + GPU-lease release). "
                "This cannot be undone."
            )
            ack = st.checkbox("I understand this will terminate the run", key=f"ack_{slug}")
            confirm = st.button(
                "Confirm cancel",
                key=f"confirm_{slug}",
                type="primary",
                disabled=not ack,
            )
            if confirm and ack:
                result = control_plane.request_cancel(slug)
                if result.get("ok"):
                    st.success(
                        f"Cancel requested for {slug}: "
                        f"signaled pid={result.get('signaled')}, "
                        f"lease_released={result.get('released_lease')}."
                    )
                else:
                    st.error(f"Cancel failed for {slug}: {result.get('error')}")
            elif confirm and not ack:
                st.error("Tick the acknowledgement checkbox first.")

# --- Not-yet-built controls (deliberately out of scope for this draft) ------
st.divider()
with st.expander("Richer controls (TODO — not in this draft)"):
    st.markdown(
        "- **Launch agent / dispatch sweep** — needs ADR-039 container spec "
        "selection + pre-registration gate wiring before it's safe to expose.\n"
        "- **Global kill switch** (`lab.platform.control.kill`) — a single toggle "
        "that halts every agent; gate behind stronger auth than a checkbox.\n"
        "- **Budget caps view/edit** (`budget_status` / `agent_control`) — surface "
        "today's spend vs caps; edits are a write and stay out of this draft.\n"
        "- **Per-run trace drill-down** — link each in-flight run to its trace.jsonl."
    )

st.caption(f"Auto-refreshing every {REFRESH_S}s. Read-only except the guarded cancel above.")
