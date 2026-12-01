"""Unit tests for `lab.platform.gpu_coordination`."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from lab.core.gpu_lease import LeaseTimeout
from lab.platform import gpu_coordination


def test_is_gpu_free_service_reads_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in gpu_coordination.GPU_FREE_ENV_VARS:
        monkeypatch.setenv(key, "1")
        assert gpu_coordination.is_gpu_free_service() is True
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setenv("LAB_AGENT_GPU_FREE", "true")
    assert gpu_coordination.is_gpu_free_service() is True


def test_is_gpu_free_service_defaults_to_false(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in gpu_coordination.GPU_FREE_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    assert gpu_coordination.is_gpu_free_service() is False


def test_with_gpu_for_yields_when_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LAB_AGENT_GPU_FREE", raising=False)
    monkeypatch.delenv("LAB_GPU_COORDINATION_MODE", raising=False)

    with (
        patch("lab.platform.gpu_probe.gpu_busy", return_value=False),
        patch("lab.platform.gpu_probe.wait_for_gpu_free", return_value=True) as wait_mock,
        patch("lab.platform.gpu_coordination.gpu_lease") as lease_mock,
    ):
        cm = MagicMock()
        cm.__enter__ = MagicMock(return_value="holder-tag")
        cm.__exit__ = MagicMock(return_value=False)
        lease_mock.return_value = cm

        with gpu_coordination.with_gpu_for("test-owner", vram_threshold_mb=5000) as tag:
            assert tag == "holder-tag"

    wait_mock.assert_not_called()
    lease_mock.assert_called_once_with(
        "test-owner",
        vram_threshold_mb=5000,
        ttl_sec=1800,
        wait_sec=0.0,
    )


def test_with_gpu_for_waits_then_acquires() -> None:
    with (
        patch("lab.platform.gpu_probe.gpu_busy", return_value=True),
        patch("lab.platform.gpu_probe.wait_for_gpu_free", return_value=True) as wait_mock,
        patch("lab.platform.gpu_coordination.gpu_lease") as lease_mock,
    ):
        cm = MagicMock()
        cm.__enter__ = MagicMock(return_value="holder-tag")
        cm.__exit__ = MagicMock(return_value=False)
        lease_mock.return_value = cm

        with gpu_coordination.with_gpu_for("test-owner"):
            pass

    wait_mock.assert_called_once()


def test_with_gpu_for_raises_when_gpu_stays_busy() -> None:
    with (
        patch("lab.platform.gpu_probe.gpu_busy", return_value=True),
        patch("lab.platform.gpu_probe.wait_for_gpu_free", return_value=False),
        patch("lab.platform.gpu_coordination.gpu_lease") as lease_mock,
        pytest.raises(LeaseTimeout),
        gpu_coordination.with_gpu_for("test-owner"),
    ):
        pass  # pragma: no cover

    lease_mock.assert_not_called()


def test_with_gpu_for_skips_lease_when_gpu_free_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAB_AGENT_GPU_FREE", "1")

    with (
        patch("lab.platform.gpu_coordination.gpu_lease") as lease_mock,
        gpu_coordination.with_gpu_for("test-owner") as tag,
    ):
        assert tag == "gpu-free"

    lease_mock.assert_not_called()


# ---------------------------------------------------------------------------
# labjobs v2 GPU-holder stamping (ADR-077 section 6)
# ---------------------------------------------------------------------------


def test_stamp_gpu_warns_when_no_current_job(caplog: pytest.LogCaptureFixture) -> None:
    """A lease taken with no current labjob is an unattributable-holder violation
    and must WARN (fail-soft, never raise)."""
    import logging

    with (
        patch("lab.platform.labjobs.current_job", return_value=None),
        caplog.at_level(logging.WARNING, logger="lab.platform.gpu_coordination"),
    ):
        gpu_coordination._stamp_gpu_on_current_job("holder-1")
    assert any("no current labjob" in r.message for r in caplog.records)


def test_stamp_gpu_writes_resources_and_meta() -> None:
    """With a current job, the holder is stamped onto resources/meta + the hash."""
    job = MagicMock()
    job.id = "J1"
    job.resources = {}
    job.meta = {}

    with (
        patch("lab.platform.labjobs.current_job", return_value=job),
        patch("lab.platform.labjobs._store.set_resources") as set_res,
        patch("lab.platform.labjobs._store.set_meta") as set_meta,
    ):
        gpu_coordination._stamp_gpu_on_current_job("holder-tag")

    set_res.assert_called_once_with("J1", {"gpu": True})
    set_meta.assert_called_once_with("J1", {"gpu_holder": "holder-tag"})
    assert job.resources["gpu"] is True
    assert job.meta["gpu_holder"] == "holder-tag"


def test_stamp_gpu_failsoft_on_store_error() -> None:
    """A store failure during stamping is swallowed — GPU coordination must not
    break because the registry is down."""
    job = MagicMock()
    job.id = "J1"
    job.resources = {}
    job.meta = {}
    with (
        patch("lab.platform.labjobs.current_job", return_value=job),
        patch(
            "lab.platform.labjobs._store.set_resources",
            side_effect=RuntimeError("PG down"),
        ),
    ):
        # Must not raise.
        gpu_coordination._stamp_gpu_on_current_job("holder-tag")


def test_with_gpu_for_stamps_current_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """with_gpu_for stamps the holder onto the current job on lease acquire."""
    monkeypatch.delenv("LAB_AGENT_GPU_FREE", raising=False)
    monkeypatch.delenv("LAB_GPU_COORDINATION_MODE", raising=False)

    with (
        patch("lab.platform.gpu_probe.gpu_busy", return_value=False),
        patch("lab.platform.gpu_coordination.gpu_lease") as lease_mock,
        patch("lab.platform.gpu_coordination._stamp_gpu_on_current_job") as stamp_mock,
    ):
        cm = MagicMock()
        cm.__enter__ = MagicMock(return_value="holder-tag")
        cm.__exit__ = MagicMock(return_value=False)
        lease_mock.return_value = cm

        with gpu_coordination.with_gpu_for("test-owner"):
            pass

    stamp_mock.assert_called_once_with("holder-tag")
