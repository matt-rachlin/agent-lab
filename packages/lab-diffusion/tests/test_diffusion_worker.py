"""Worker JSON round-trip tests — CPU-only, backend behind a fake."""

from __future__ import annotations

import json

import pytest
from lab.diffusion import worker
from lab.diffusion.request import GenerationRequest, GenerationResult, JobState


def test_generation_request_json_roundtrip() -> None:
    req = GenerationRequest(prompt="a fox", seeds=[1, 2], width=512, height=512, steps=4)
    raw = req.model_dump_json()
    back = GenerationRequest.model_validate_json(raw)
    assert back == req


def test_worker_main_emits_parseable_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    canned = GenerationResult(
        job_id="abc",
        status=JobState.SUCCEEDED,
        model_id="sdxl-base",
        backend="diffusers_local",
        seeds=[1],
        artifact_shas=["deadbeef" * 8],
    )
    monkeypatch.setattr(worker, "run_request", lambda req, **kw: canned)

    req = GenerationRequest(prompt="a fox", seeds=[1])
    rc = worker.main(["--request-json", req.model_dump_json()])
    assert rc == 0

    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith(worker.RESULT_PREFIX))
    payload = json.loads(line[len(worker.RESULT_PREFIX) :])
    assert payload["status"] == "succeeded"
    assert payload["artifact_shas"] == ["deadbeef" * 8]


def test_worker_main_nonzero_exit_on_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    canned = GenerationResult(job_id="x", status=JobState.FAILED, error="boom")
    monkeypatch.setattr(worker, "run_request", lambda req, **kw: canned)

    rc = worker.main(["--request-json", GenerationRequest(prompt="x").model_dump_json()])
    assert rc == 1
    out = capsys.readouterr().out
    assert worker.RESULT_PREFIX in out


def test_run_request_uses_backend_and_bar(monkeypatch: pytest.MonkeyPatch) -> None:
    import lab.diffusion.backends.diffusers_local as backend_mod
    from lab.diffusion.backends.base import JobHandle

    class _FakeBackend:
        def __init__(self, **kw: object) -> None:
            self.kw = kw

        def submit(self, request: GenerationRequest, *, progress=None):  # type: ignore[no-untyped-def]
            if progress is not None:
                progress(1, 1)  # drive the labjobs bar path
            return JobHandle(job_id="j1", backend="diffusers_local", status=JobState.SUCCEEDED)

        def fetch(self, handle: JobHandle) -> GenerationResult:
            return GenerationResult(
                job_id="j1", status=JobState.SUCCEEDED, artifact_shas=["a" * 64]
            )

        def close(self) -> None: ...

    monkeypatch.setattr(backend_mod, "DiffusersLocalBackend", _FakeBackend)
    result = worker.run_request(GenerationRequest(prompt="hi", seeds=[5]))
    assert result.status is JobState.SUCCEEDED
    assert result.artifact_shas == ["a" * 64]
