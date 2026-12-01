"""Unit tests for the nvidia-smi Prometheus exporter (gpu_exporter.py).

Mocks subprocess at the _query boundary and asserts CSV parsing, the DCGM-compat
metric rendering (with byte-scaling), non-numeric field skipping, and the
fail-soft comment line when nvidia-smi is missing.
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from lab.observability import gpu_exporter as ge


def test_try_float_handles_non_numeric() -> None:
    assert ge._try_float("3.5") == 3.5
    assert ge._try_float("[N/A]") is None
    assert ge._try_float("") is None


def test_emit_metric_no_labels_and_labeled() -> None:
    out = ge._emit_metric("m", "help", "gauge", [({}, 1.0)])
    assert "m 1.0" in out
    out2 = ge._emit_metric("m", "help", "gauge", [({"gpu": "0"}, 2.0)])
    assert 'm{gpu="0"} 2.0' in out2


def _one_row() -> dict[str, str]:
    return dict.fromkeys(ge.QUERIES, "0") | {
        "index": "0",
        "name": "RTX 3080 Ti",
        "uuid": "GPU-abc",
        "memory.total": "12288",
        "memory.used": "4096",
        "memory.free": "8192",
        "utilization.gpu": "77",
        "temperature.gpu": "65",
        "power.draw": "220.5",
        "fan.speed": "[N/A]",  # non-numeric -> that metric family omitted
    }


def test_query_parses_csv(monkeypatch: pytest.MonkeyPatch) -> None:
    csv = ",".join(_one_row()[q] for q in ge.QUERIES)
    monkeypatch.setattr(ge.subprocess, "check_output", lambda *a, **k: csv + "\n")
    rows = ge._query()
    assert len(rows) == 1
    assert rows[0]["name"] == "RTX 3080 Ti"
    assert rows[0]["utilization.gpu"] == "77"


def test_query_skips_malformed_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    good = ",".join(_one_row()[q] for q in ge.QUERIES)
    monkeypatch.setattr(ge.subprocess, "check_output", lambda *a, **k: good + "\ntoo,few,cols\n")
    assert len(ge._query()) == 1


def test_render_metrics_scales_and_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ge, "_query", lambda: [_one_row()])
    out = ge.render_metrics()
    # memory.total 12288 MiB * (1024*1024) bytes.
    assert (
        f'DCGM_FI_DEV_FB_TOTAL{{gpu="0",name="RTX 3080 Ti",uuid="GPU-abc"}} {12288 * 1024 * 1024}'
        in out
    )
    assert 'DCGM_FI_DEV_GPU_UTIL{gpu="0",name="RTX 3080 Ti",uuid="GPU-abc"} 77.0' in out
    assert "DCGM_FI_DEV_POWER_USAGE" in out
    # fan.speed was [N/A] -> that family is omitted entirely.
    assert "nvidia_smi_fan_speed_pct" not in out


def test_render_metrics_nvidia_smi_missing_is_fail_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(ge, "_query", boom)
    out = ge.render_metrics()
    assert out.startswith("# nvidia-smi failed")


def test_render_metrics_called_process_error_is_fail_soft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise subprocess.CalledProcessError(1, "nvidia-smi")

    monkeypatch.setattr(ge, "_query", boom)
    assert ge.render_metrics().startswith("# nvidia-smi failed")
