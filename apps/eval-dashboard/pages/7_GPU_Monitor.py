"""Live NVIDIA GPU, Ollama residency, and Valkey lease monitor."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st  # type: ignore[import-not-found]

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import gpu_monitor  # noqa: E402

st.set_page_config(page_title="GPU monitor", layout="wide")
st.title("GPU monitor")

REFRESH_SECONDS = 3
auto_refresh = st.checkbox("Auto-refresh every ~3 seconds", value=True)


def _render_gpu(gpu: gpu_monitor.GPUStats) -> None:
    """Render utilization for one GPU."""
    st.subheader(f"GPU {gpu.index}: {gpu.name}")
    used_gib = gpu.memory_used_mib / 1024
    total_gib = gpu.memory_total_mib / 1024
    fraction = gpu.memory_used_mib / gpu.memory_total_mib if gpu.memory_total_mib else 0.0
    st.write(f"VRAM: **{used_gib:.2f} / {total_gib:.2f} GiB**")
    st.progress(min(max(fraction, 0.0), 1.0))

    util_col, temp_col, power_col = st.columns(3)
    util_col.metric("GPU utilization", f"{gpu.utilization_pct}%")
    temp_col.metric("Temperature", f"{gpu.temperature_c} °C")
    power_col.metric("Power draw", "N/A" if gpu.power_w is None else f"{gpu.power_w:.1f} W")


def _render_monitor() -> None:
    """Fetch and render one live monitor snapshot."""
    gpus = gpu_monitor.get_gpu_stats()
    if not gpus:
        st.warning("No NVIDIA GPU statistics available. Is nvidia-smi installed and accessible?")
    for gpu in gpus:
        _render_gpu(gpu)

    st.divider()
    st.subheader("Ollama-resident models")
    models = gpu_monitor.get_ollama_models()
    if models:
        table = [
            {
                "Model": model.name,
                "VRAM (MiB)": model.vram_mib,
                "Total size (MiB)": model.size_mib,
                "Processor": model.processor,
                "Expires at": model.expires_at,
            }
            for model in models
        ]
        st.dataframe(table, hide_index=True, use_container_width=True)
    else:
        st.caption("No models are currently reported by Ollama.")

    st.divider()
    st.subheader("GPU lease (Valkey)")
    lease = gpu_monitor.get_gpu_lease()
    holder_col, ttl_col = st.columns(2)
    holder_col.metric("Holder", lease.holder or "Unclaimed")
    ttl_col.metric("TTL", f"{lease.ttl_s}s" if lease.ttl_s is not None else "N/A")


if auto_refresh:
    st.fragment(run_every=REFRESH_SECONDS)(_render_monitor)()
else:
    _render_monitor()

st.caption("Live data from nvidia-smi, Ollama, and Valkey.")
