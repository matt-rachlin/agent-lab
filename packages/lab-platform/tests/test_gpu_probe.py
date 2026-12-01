"""Tests for GPU availability probing."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# The requested direct ``pytest`` invocation does not install workspace
# packages, so expose the two namespace-package roots needed by gpu_probe.
_PACKAGES = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_PACKAGES / "lab-platform" / "src"), str(_PACKAGES / "lab-core" / "src")]

from lab.platform import gpu_probe  # noqa: E402


class Test_threshold_polarity:
    def test_total_gpu_memory_without_devices_is_unknown(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "lab.platform.gpu_probe.subprocess.check_output", lambda *args, **kwargs: b""
        )

        assert gpu_probe.total_gpu_memory_mb() is None

    def test_threshold_mb_misuse_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(gpu_probe, "total_gpu_memory_mb", lambda: 12288)
        monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", lambda: 0)

        with pytest.raises(ValueError, match="used-memory ceiling, not a free-memory floor"):
            gpu_probe.wait_for_gpu_free(
                threshold_mb=11000,
                timeout_sec=0.02,
                poll_interval_sec=0.001,
                respect_lease=False,
            )

    def test_free_floor_computes_ceiling(self, monkeypatch: pytest.MonkeyPatch) -> None:
        readings = iter((1289, 1288))
        seen_readings = 0

        def current_use() -> int:
            nonlocal seen_readings
            seen_readings += 1
            return next(readings)

        monkeypatch.setattr(gpu_probe, "total_gpu_memory_mb", lambda: 12288)
        monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", current_use)
        monkeypatch.setattr("lab.platform.gpu_probe.time.sleep", lambda _seconds: None)

        assert gpu_probe.wait_for_gpu_free(
            free_floor_mb=11000,
            timeout_sec=0.02,
            poll_interval_sec=0.001,
            respect_lease=False,
        )
        assert seen_readings == 2, "used memory must fall to the computed 1288 MiB ceiling"

    def test_free_floor_validates_floor_not_derived_ceiling(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gpu_probe, "total_gpu_memory_mb", lambda: 12288)
        monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", lambda: 11288)

        assert gpu_probe.wait_for_gpu_free(
            free_floor_mb=1000,
            timeout_sec=0.02,
            poll_interval_sec=0.001,
            respect_lease=False,
        )

        for invalid_floor in (-1, 12289):
            with pytest.raises(ValueError, match="free_floor_mb"):
                gpu_probe.wait_for_gpu_free(
                    free_floor_mb=invalid_floor,
                    timeout_sec=0.02,
                    poll_interval_sec=0.001,
                    respect_lease=False,
                )
