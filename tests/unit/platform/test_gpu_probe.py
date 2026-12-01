"""Unit tests for `lab.platform.gpu_probe`.

Covers the fail-safe soft-degrade contract (nvidia-smi missing → returns
None / treated as busy, ollama unreachable → returns empty list) and the
busy/wait logic.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from unittest.mock import patch

import pytest

from lab.platform.gpu_probe import (
    DEFAULT_BUSY_THRESHOLD_MB,
    available_gpu_mb,
    current_gpu_use_mb,
    gpu_busy,
    gpu_state_summary,
    ollama_loaded_models,
    unload_ollama_model,
    wait_for_gpu_free,
)


@pytest.fixture(autouse=True)
def _patch_lease_held(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most probe tests don't have Valkey; pretend no lease is held."""
    monkeypatch.setattr("lab.platform.gpu_probe.lease_held", lambda: False)


# ---------- current_gpu_use_mb ----------


def test_current_gpu_use_parses_nvidia_smi() -> None:
    """Standard nvidia-smi output → int."""
    with patch("subprocess.check_output", return_value=b"3233\n"):
        assert current_gpu_use_mb() == 3233


def test_current_gpu_use_sums_multi_gpu() -> None:
    """Multiple GPUs → sum across all."""
    with patch("subprocess.check_output", return_value=b"3233\n4000\n"):
        assert current_gpu_use_mb() == 7233


def test_current_gpu_use_fail_safe_on_missing_nvidia_smi() -> None:
    """No nvidia-smi → returns None (unknown), doesn't raise."""
    with patch("subprocess.check_output", side_effect=FileNotFoundError):
        assert current_gpu_use_mb() is None


def test_current_gpu_use_fail_safe_on_timeout() -> None:
    """nvidia-smi hangs → returns None (unknown)."""
    import subprocess

    with patch("subprocess.check_output", side_effect=subprocess.TimeoutExpired("nvidia-smi", 5)):
        assert current_gpu_use_mb() is None


# ---------- available_gpu_mb ----------


def test_available_gpu_mb_parses() -> None:
    with patch("subprocess.check_output", return_value=b"8601\n"):
        assert available_gpu_mb() == 8601


def test_available_gpu_mb_handles_garbage() -> None:
    """Non-int lines are ignored."""
    with patch("subprocess.check_output", return_value=b"8601\nerror\n123\n"):
        # Two valid numbers: 8601 + 123
        assert available_gpu_mb() == 8724


def test_available_gpu_mb_fail_safe_on_error() -> None:
    with patch("subprocess.check_output", side_effect=FileNotFoundError):
        assert available_gpu_mb() is None


# ---------- gpu_busy ----------


def test_gpu_busy_when_above_threshold() -> None:
    with patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=10000):
        assert gpu_busy(threshold_mb=2000) is True


def test_gpu_not_busy_when_below_threshold() -> None:
    with patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=500):
        assert gpu_busy(threshold_mb=2000) is False


def test_gpu_busy_treats_unknown_as_busy() -> None:
    """Probe failure (None) is fail-safe busy — never claim free when blind."""
    with patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=None):
        assert gpu_busy(threshold_mb=2000) is True


def test_gpu_busy_default_threshold() -> None:
    """Default threshold = 2000 MB (Chrome baseline ~200 MB)."""
    assert DEFAULT_BUSY_THRESHOLD_MB == 2000


def test_gpu_busy_respects_lease() -> None:
    """A held lease makes gpu_busy True even when nvidia-smi looks empty."""
    with (
        patch("lab.platform.gpu_probe.lease_held", return_value=True),
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=500),
    ):
        assert gpu_busy(threshold_mb=2000) is True


def test_gpu_busy_can_ignore_lease() -> None:
    """respect_lease=False lets callers probe raw memory regardless of lease."""
    with (
        patch("lab.platform.gpu_probe.lease_held", return_value=True),
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=500),
    ):
        assert gpu_busy(threshold_mb=2000, respect_lease=False) is False


# ---------- wait_for_gpu_free ----------


def test_wait_for_gpu_free_returns_true_when_already_free() -> None:
    with patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=500):
        assert wait_for_gpu_free(threshold_mb=2000, timeout_sec=1.0) is True


def test_wait_for_gpu_free_returns_true_when_freed_mid_wait() -> None:
    """First check busy, second check free → returns True."""
    states = iter([10000, 10000, 500])
    with (
        patch("lab.platform.gpu_probe.current_gpu_use_mb", side_effect=lambda: next(states)),
        patch("time.sleep"),
    ):
        assert wait_for_gpu_free(threshold_mb=2000, timeout_sec=10.0) is True


def test_wait_for_gpu_free_returns_false_on_timeout() -> None:
    """Stays busy → returns False after timeout."""
    with (
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=10000),
        patch("time.sleep"),
    ):
        assert wait_for_gpu_free(threshold_mb=2000, timeout_sec=0.1) is False


def test_wait_for_gpu_free_unknown_never_declares_free() -> None:
    """A blind probe (None) is treated as busy → times out, returns False."""
    with (
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=None),
        patch("time.sleep"),
    ):
        assert wait_for_gpu_free(threshold_mb=2000, timeout_sec=0.1) is False


def test_wait_for_gpu_free_honors_lease() -> None:
    """A held lease keeps wait_for_gpu_free waiting until it times out."""
    with (
        patch("lab.platform.gpu_probe.lease_held", return_value=True),
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=500),
        patch("time.sleep"),
    ):
        assert wait_for_gpu_free(threshold_mb=2000, timeout_sec=0.1) is False


def test_wait_for_gpu_free_can_ignore_lease() -> None:
    """respect_lease=False sees the empty GPU and returns True immediately."""
    with (
        patch("lab.platform.gpu_probe.lease_held", return_value=True),
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=500),
    ):
        assert wait_for_gpu_free(threshold_mb=2000, timeout_sec=1.0, respect_lease=False) is True


# ---------- ollama_loaded_models ----------


def test_ollama_loaded_models_parses_response() -> None:
    from unittest.mock import MagicMock

    fake_response = MagicMock()
    fake_response.raise_for_status.return_value = None
    fake_response.json.return_value = {
        "models": [
            {"name": "deepseek-r1:7b", "size_vram": 6000000000},
            {"name": "gemma4:12b", "size_vram": 10000000000},
        ]
    }
    with patch("httpx.get", return_value=fake_response):
        models = ollama_loaded_models()
    assert len(models) == 2
    assert models[0]["name"] == "deepseek-r1:7b"


def test_ollama_loaded_models_soft_degrades_when_unreachable() -> None:
    """ollama down → empty list, no raise."""
    with patch("httpx.get", side_effect=Exception("connection refused")):
        assert ollama_loaded_models() == []


# ---------- unload_ollama_model ----------


def test_unload_ollama_model_returns_true_on_200() -> None:
    import httpx

    fake_response = httpx.Response(200, json={"done": True})
    with patch("httpx.post", return_value=fake_response):
        assert unload_ollama_model("gemma4:12b") is True


def test_unload_ollama_model_returns_false_on_error() -> None:
    with patch("httpx.post", side_effect=Exception("network error")):
        assert unload_ollama_model("anything") is False


# ---------- gpu_state_summary ----------


def test_gpu_state_summary_structure() -> None:
    """Result has all expected keys."""
    with (
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=3000),
        patch("lab.platform.gpu_probe.available_gpu_mb", return_value=8000),
        patch("lab.platform.gpu_probe.ollama_loaded_models", return_value=[]),
        patch("lab.platform.gpu_probe.current_lease", return_value=(None, -1, None)),
    ):
        summary = gpu_state_summary()
    required = {
        "used_mb",
        "free_mb",
        "total_mb",
        "busy_at_2gb_threshold",
        "ollama_loaded",
        "lease_held",
        "lease_holder",
        "lease_ttl_sec",
        "lease_vram_threshold_mb",
    }
    assert required.issubset(summary.keys())
    assert summary["used_mb"] == 3000
    assert summary["free_mb"] == 8000
    assert summary["total_mb"] == 11000
    assert summary["busy_at_2gb_threshold"] is True
    assert summary["lease_held"] is False


def test_gpu_state_summary_unknown_is_fail_safe_busy() -> None:
    """When the probe is blind, summary reports None totals and busy=True."""
    with (
        patch("lab.platform.gpu_probe.current_gpu_use_mb", return_value=None),
        patch("lab.platform.gpu_probe.available_gpu_mb", return_value=None),
        patch("lab.platform.gpu_probe.ollama_loaded_models", return_value=[]),
        patch("lab.platform.gpu_probe.current_lease", return_value=(None, -1, None)),
    ):
        summary = gpu_state_summary()
    assert summary["used_mb"] is None
    assert summary["total_mb"] is None
    assert summary["busy_at_2gb_threshold"] is True
    assert summary["lease_held"] is False


# ---------- retired compatibility shim ----------


def test_gpu_lease_shim_is_removed_and_canonical_surfaces_are_distinct() -> None:
    """The retired probe alias cannot recreate the lease/probe naming trap."""
    probe_module = importlib.import_module("lab.platform.gpu_probe")
    lease_module = importlib.import_module("lab.core.gpu_lease")
    assert probe_module.__file__ is not None
    platform_module_dir = Path(probe_module.__file__).parent

    assert not (platform_module_dir / "gpu_lease.py").exists()
    assert importlib.util.find_spec("lab.platform.gpu_lease") is None
    assert probe_module.wait_for_gpu_free.__module__ == "lab.platform.gpu_probe"
    assert lease_module.gpu_lease.__module__ == "lab.core.gpu_lease"
