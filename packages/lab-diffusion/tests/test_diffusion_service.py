"""UDS service protocol tests — the job state machine, CPU-only, fake runner."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from lab.diffusion.request import GenerationRequest, JobState
from lab.diffusion.service import (
    DiffusionService,
    _BadArtifactRef,
    _NotTerminal,
    _parse_worker_result,
    _UnknownArtifact,
    _UnknownJob,
)
from lab.diffusion.worker import RESULT_PREFIX


def _wait_terminal(svc: DiffusionService, job_id: str, timeout: float = 2.0) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        h = svc.poll(job_id)
        if h["status"] in (JobState.SUCCEEDED.value, JobState.FAILED.value):
            return h
        time.sleep(0.01)
    raise AssertionError("job did not reach a terminal state")


def test_submit_poll_fetch_success_with_fake_runner() -> None:
    done = threading.Event()

    def _runner(svc: DiffusionService, request: GenerationRequest, job_id: str) -> None:
        svc.set_running(job_id)
        svc.complete(
            job_id,
            {"job_id": job_id, "status": "succeeded", "artifact_shas": ["z" * 64]},
        )
        done.set()

    svc = DiffusionService(runner=_runner)
    handle = svc.submit(GenerationRequest(prompt="a boat"))
    # The runner may already have advanced the state by the time submit returns
    # (it runs in a thread started before handle_dict is snapshotted); just assert
    # the handle shape + a valid state.
    assert handle["status"] in {s.value for s in JobState}
    assert handle["backend"] == "diffusers_local"

    done.wait(timeout=2.0)
    final = _wait_terminal(svc, handle["job_id"])
    assert final["status"] == JobState.SUCCEEDED.value

    result = svc.fetch(handle["job_id"])
    assert result["artifact_shas"] == ["z" * 64]


def test_fetch_before_terminal_raises_not_terminal() -> None:
    block = threading.Event()

    def _runner(svc: DiffusionService, request: GenerationRequest, job_id: str) -> None:
        svc.set_running(job_id)
        block.wait(timeout=2.0)  # hold non-terminal until released

    svc = DiffusionService(runner=_runner)
    handle = svc.submit(GenerationRequest(prompt="x"))
    # Give the thread a moment to flip to running.
    time.sleep(0.05)
    with pytest.raises(_NotTerminal):
        svc.fetch(handle["job_id"])
    block.set()


def test_failed_job_carries_error() -> None:
    def _runner(svc: DiffusionService, request: GenerationRequest, job_id: str) -> None:
        svc.set_running(job_id)
        svc.fail(job_id, "worker exploded")

    svc = DiffusionService(runner=_runner)
    handle = svc.submit(GenerationRequest(prompt="x"))
    _wait_terminal(svc, handle["job_id"])
    result = svc.fetch(handle["job_id"])
    assert result["status"] == JobState.FAILED.value
    assert result["error"] == "worker exploded"


def test_unknown_job_raises() -> None:
    svc = DiffusionService(runner=lambda *a: None)
    with pytest.raises(_UnknownJob):
        svc.poll("nope")


def test_parse_worker_result_reads_last_result_line() -> None:
    stdout = "loading model\n" + RESULT_PREFIX + '{"job_id":"j","status":"succeeded"}\n'
    parsed = _parse_worker_result(stdout)
    assert parsed is not None
    assert parsed["status"] == "succeeded"


def test_parse_worker_result_none_when_absent() -> None:
    assert _parse_worker_result("no result here\n") is None


# ── /artifact route (the container's pixel channel) ──────────────────────────
# The containerized media_generator body cannot read the host artifact store
# (0750 dirs / 0640 files owned by uid 1000 vs the body's uid 10001), so the VLM
# critic reads pixels over this route instead. See lab.diffusion.service.


def test_artifact_bytes_returns_stored_pixels(tmp_path: Path) -> None:
    from lab.diffusion.artifacts import ArtifactStore

    payload = b"\x89PNG\r\n\x1a\nnot-really-a-png-but-content-addressed"
    sha = ArtifactStore(root=tmp_path).store_bytes(payload, "image", "png").sha256
    svc = DiffusionService(runner=lambda *_a: None, store_root=tmp_path)
    assert svc.artifact_bytes(sha, "image", "png") == payload


@pytest.mark.parametrize(
    "bad",
    [
        "../../../../etc/passwd",
        "not-a-sha",
        "",
        "a" * 63,
        "A" * 64,  # uppercase is not the store's lowercase-hex address
        "z" * 64,
        "0" * 32 + "/../../etc/passwd",
    ],
)
def test_artifact_bytes_rejects_non_content_address(bad: str) -> None:
    """A non-sha ref must be refused BEFORE it reaches the filesystem.

    The ref is interpolated into a path and the caller is an untrusted container,
    so anything but a 64-hex address is a traversal primitive.
    """
    svc = DiffusionService(runner=lambda *_a: None)
    with pytest.raises(_BadArtifactRef):
        svc.artifact_bytes(bad, "image", "png")


def test_artifact_bytes_rejects_unknown_type() -> None:
    svc = DiffusionService(runner=lambda *_a: None)
    with pytest.raises(_BadArtifactRef):
        svc.artifact_bytes("a" * 64, "image", "exe")
    with pytest.raises(_BadArtifactRef):
        svc.artifact_bytes("a" * 64, "passwd", "png")


def test_artifact_bytes_missing_artifact_raises_unknown(tmp_path: Path) -> None:
    svc = DiffusionService(runner=lambda *_a: None, store_root=tmp_path)
    with pytest.raises(_UnknownArtifact):
        svc.artifact_bytes("b" * 64, "image", "png")
