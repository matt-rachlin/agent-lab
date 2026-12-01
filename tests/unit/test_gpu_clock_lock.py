"""Unit tests for lab.core.gpu_clock.

These tests do not touch real GPU hardware. Subprocess + sudo are mocked or the
disable env var is set so we exercise the nesting + defensive-skip logic only.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from lab.core import gpu_clock


@pytest.fixture(autouse=True)
def _reset_module_state():
    """Reset module-level holder count between tests to avoid bleed."""
    gpu_clock._holder_count = 0
    gpu_clock._active = False
    yield
    gpu_clock._holder_count = 0
    gpu_clock._active = False


def test_disabled_via_env_yields_false_and_does_nothing(monkeypatch):
    monkeypatch.setenv("GPU_CLOCK_LOCK", "0")
    with patch.object(gpu_clock, "_apply_lock") as apply_mock:
        with gpu_clock.locked_high() as applied:
            assert applied is False
        apply_mock.assert_not_called()


def test_no_nvidia_smi_yields_false(monkeypatch):
    monkeypatch.setenv("GPU_CLOCK_LOCK", "1")
    with (
        patch("lab.core.gpu_clock.shutil.which", return_value=None),
        gpu_clock.locked_high() as applied,
    ):
        assert applied is False


def test_no_sudo_yields_false(monkeypatch):
    monkeypatch.setenv("GPU_CLOCK_LOCK", "1")
    with (
        patch("lab.core.gpu_clock.shutil.which", return_value="/usr/bin/nvidia-smi"),
        patch.object(gpu_clock, "_sudo_works", return_value=False),
        patch.object(gpu_clock, "_apply_lock") as apply_mock,
    ):
        with gpu_clock.locked_high() as applied:
            assert applied is False
        apply_mock.assert_not_called()


def test_happy_path_applies_and_releases(monkeypatch):
    monkeypatch.setenv("GPU_CLOCK_LOCK", "1")
    monkeypatch.setenv("GPU_CLOCK_LOCK_MEM_MHZ", "9501")
    monkeypatch.setenv("GPU_CLOCK_LOCK_GFX_MHZ", "2100")
    with (
        patch("lab.core.gpu_clock.shutil.which", return_value="/usr/bin/nvidia-smi"),
        patch.object(gpu_clock, "_sudo_works", return_value=True),
        patch.object(gpu_clock, "_apply_lock", return_value=True) as apply_mock,
        patch.object(gpu_clock, "_release_lock") as release_mock,
    ):
        with gpu_clock.locked_high() as applied:
            assert applied is True
            apply_mock.assert_called_once_with(9501, 2100)
        release_mock.assert_called_once()


def test_release_runs_even_on_exception(monkeypatch):
    monkeypatch.setenv("GPU_CLOCK_LOCK", "1")
    with (
        patch("lab.core.gpu_clock.shutil.which", return_value="/usr/bin/nvidia-smi"),
        patch.object(gpu_clock, "_sudo_works", return_value=True),
        patch.object(gpu_clock, "_apply_lock", return_value=True),
        patch.object(gpu_clock, "_query_max", return_value=9501),
        patch.object(gpu_clock, "_release_lock") as release_mock,
    ):
        with pytest.raises(RuntimeError, match="boom"), gpu_clock.locked_high():
            raise RuntimeError("boom")
        release_mock.assert_called_once()


def test_nested_calls_only_lock_once_and_release_once(monkeypatch):
    monkeypatch.setenv("GPU_CLOCK_LOCK", "1")
    with (
        patch("lab.core.gpu_clock.shutil.which", return_value="/usr/bin/nvidia-smi"),
        patch.object(gpu_clock, "_sudo_works", return_value=True),
        patch.object(gpu_clock, "_apply_lock", return_value=True) as apply_mock,
        patch.object(gpu_clock, "_query_max", return_value=9501),
        patch.object(gpu_clock, "_release_lock") as release_mock,
    ):
        with gpu_clock.locked_high() as outer:
            with gpu_clock.locked_high() as inner:
                assert outer is True
                assert inner is True
                assert apply_mock.call_count == 1  # not called again for inner
            release_mock.assert_not_called()  # outer still holding
        apply_mock.assert_called_once()
        release_mock.assert_called_once()


def test_apply_failure_yields_false_and_does_not_release(monkeypatch):
    monkeypatch.setenv("GPU_CLOCK_LOCK", "1")
    with (
        patch("lab.core.gpu_clock.shutil.which", return_value="/usr/bin/nvidia-smi"),
        patch.object(gpu_clock, "_sudo_works", return_value=True),
        patch.object(gpu_clock, "_apply_lock", return_value=False),
        patch.object(gpu_clock, "_query_max", return_value=9501),
        patch.object(gpu_clock, "_release_lock") as release_mock,
    ):
        with gpu_clock.locked_high() as applied:
            assert applied is False
        release_mock.assert_not_called()


def test_apply_failure_does_not_hold_lock_during_block(monkeypatch):
    """Regression: the apply-failed path used to `yield False` from INSIDE the
    `with _lock` block, suspending the generator while holding the non-reentrant
    lock — deadlocking any nested locked_high()/other thread. The lock must be
    FREE for the duration of the yielded block."""
    monkeypatch.setenv("GPU_CLOCK_LOCK", "1")
    with (
        patch("lab.core.gpu_clock.shutil.which", return_value="/usr/bin/nvidia-smi"),
        patch.object(gpu_clock, "_sudo_works", return_value=True),
        patch.object(gpu_clock, "_apply_lock", return_value=False),
        patch.object(gpu_clock, "_query_max", return_value=9501),
        gpu_clock.locked_high() as applied,
    ):
        assert applied is False
        got = gpu_clock._lock.acquire(blocking=False)
        assert got is True, "failure path must not hold _lock during the yielded block"
        gpu_clock._lock.release()
        # A nested call inside the failed block must not deadlock either.
        with gpu_clock.locked_high() as nested:
            assert nested is False
