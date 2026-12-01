"""Falsifiability guard for the GPU co-tenancy cert.

The cert (``scripts/certify_gpu_cotenancy.py``) certifies that
``gpu_probe.wait_for_gpu_free`` refuses to declare an occupied GPU "free" — the
threshold comparison that prevents a second big load co-tenanting onto the 12 GB
card. These CPU-only tests inject readings through the probe's real query seam
(no GPU needed) to prove:

1. the real code blocks under a high reading and returns promptly under a low one;
2. the cert goes RED if that threshold check is removed (the regression).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from lab.platform import gpu_probe

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CERT_PATH = _REPO_ROOT / "scripts" / "certify_gpu_cotenancy.py"


def _load_cert() -> object:
    spec = importlib.util.spec_from_file_location("_gpu_cotenancy_cert", _CERT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass field resolution needs it in sys.modules
    spec.loader.exec_module(module)
    return module


def test_real_probe_blocks_under_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SAFETY property: a high used-VRAM reading => never declared free."""
    monkeypatch.setattr(gpu_probe, "total_gpu_memory_mb", lambda: 12288)
    monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", lambda: 11000)
    monkeypatch.setattr("lab.platform.gpu_probe.time.sleep", lambda _s: None)
    assert (
        gpu_probe.wait_for_gpu_free(
            threshold_mb=2000, timeout_sec=0.05, poll_interval_sec=0.01, respect_lease=False
        )
        is False
    )
    assert gpu_probe.gpu_busy(threshold_mb=2000, respect_lease=False) is True


def test_real_probe_free_returns_promptly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Positive control: a low reading => promptly free (block is a real decision)."""
    monkeypatch.setattr(gpu_probe, "total_gpu_memory_mb", lambda: 12288)
    monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", lambda: 150)
    assert (
        gpu_probe.wait_for_gpu_free(
            threshold_mb=2000, timeout_sec=1.0, poll_interval_sec=0.01, respect_lease=False
        )
        is True
    )
    assert gpu_probe.gpu_busy(threshold_mb=2000, respect_lease=False) is False


def test_cert_passes_under_a_working_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """With a healthy (mockable) probe seam the cert's checks all hold."""
    monkeypatch.setattr(gpu_probe, "total_gpu_memory_mb", lambda: 12288)
    # A realistic idle baseline so real_read_corroboration also exercises.
    monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", lambda: 982)
    monkeypatch.setattr("lab.platform.gpu_probe.time.sleep", lambda _s: None)
    cert = _load_cert()
    result = cert.run()  # type: ignore[attr-defined]
    assert result.ran is True
    assert result.passed is True, result.checks
    assert result.checks["occupied_gpu_blocks"] is True
    assert result.checks["free_gpu_returns_promptly"] is True
    assert result.checks["falsifiable_regression_detected"] is True


def test_cert_fails_closed_without_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    """No GPU visibility => fail-closed, never a silent pass."""
    monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", lambda: None)
    cert = _load_cert()
    result = cert.run()  # type: ignore[attr-defined]
    assert result.ran is False
    assert result.passed is False
    assert result.checks["nvidia_smi_reachable"] is False


def test_cert_goes_red_when_threshold_check_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    """THE regression proof: strip the threshold check => the cert's safety check flips.

    We monkeypatch ``wait_for_gpu_free`` to the broken variant (always "free",
    ignoring the reading) and assert the cert's ``occupied_gpu_blocks`` /
    ``falsifiable_regression_detected`` checks go False, i.e. the cert goes RED.
    """
    monkeypatch.setattr(gpu_probe, "total_gpu_memory_mb", lambda: 12288)
    monkeypatch.setattr(gpu_probe, "current_gpu_use_mb", lambda: 982)
    monkeypatch.setattr("lab.platform.gpu_probe.time.sleep", lambda _s: None)

    def _broken_wait_always_free(**_kwargs: object) -> bool:
        return True  # the bug: never consult the used-VRAM reading

    monkeypatch.setattr(gpu_probe, "wait_for_gpu_free", _broken_wait_always_free)
    cert = _load_cert()
    result = cert.run()  # type: ignore[attr-defined]
    assert result.passed is False
    assert result.checks["occupied_gpu_blocks"] is False
