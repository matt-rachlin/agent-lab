"""lab.diffusion.media_worker — op dispatch (CPU-only, underlying APIs mocked).

The media worker is the process-per-job execution path behind the media_generator
body's tools. These tests exercise its op routing + result shaping without torch,
GPU, or a real pipeline: each underlying API (worker.run_request, the pipeline
recipes, the scorer suite) is monkeypatched.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from lab.diffusion import media_worker
from lab.diffusion.pipelines.cutout import CutoutResult
from lab.diffusion.pipelines.upscale import UpscaleResult
from lab.diffusion.request import GenerationResult, JobState


def test_generate_op_delegates_to_worker_run_request(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_run_request(request: Any, **_kw: Any) -> GenerationResult:
        return GenerationResult(
            job_id="j1",
            status=JobState.SUCCEEDED,
            model_id="sdxl-base",
            backend="diffusers_local",
            artifact_shas=["c" * 64],
        )

    monkeypatch.setattr("lab.diffusion.worker.run_request", _fake_run_request)
    out = media_worker.run_op("generate", {"request": {"prompt": "a cat"}})
    assert out["op"] == "generate"
    assert out["status"] == "succeeded"
    assert out["artifact_shas"] == ["c" * 64]


def test_edit_op_delegates_to_controlled_recipe(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_controlled(request: Any, **_kw: Any) -> GenerationResult:
        assert request.control_signals  # the inpaint control signal is threaded in
        return GenerationResult(job_id="j2", status=JobState.SUCCEEDED, artifact_shas=["d" * 64])

    monkeypatch.setattr(
        "lab.diffusion.pipelines.controlled_t2i.controlled_text_to_image", _fake_controlled
    )
    payload = {
        "request": {
            "prompt": "green grass",
            "control_signals": [{"kind": "inpaint", "path": "/tmp/mask.png", "weight": 1.0}],
        }
    }
    out = media_worker.run_op("edit", payload)
    assert out["op"] == "edit"
    assert out["artifact_shas"] == ["d" * 64]


def test_upscale_op_shapes_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.diffusion.pipelines.upscale.upscale_image",
        lambda src, **kw: UpscaleResult(
            sha256="e" * 64, method="realesrgan", scale=kw["scale"], width=4096, height=4096
        ),
    )
    out = media_worker.run_op("upscale", {"src": "/tmp/x.png", "scale": 4})
    assert out == {
        "op": "upscale",
        "sha256": "e" * 64,
        "method": "realesrgan",
        "scale": 4,
        "width": 4096,
        "height": 4096,
    }


def test_cutout_op_shapes_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.diffusion.pipelines.cutout.cutout_image",
        lambda src, **kw: CutoutResult(
            sha256="f" * 64, method="birefnet-dynamic", alpha_mean=0.42, detail=""
        ),
    )
    out = media_worker.run_op("cutout", {"src": "/tmp/x.png"})
    assert out["op"] == "cutout"
    assert out["method"] == "birefnet-dynamic"
    assert out["alpha_mean"] == 0.42


def test_score_op_shells_to_eval_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    # ADR-017: the scorer suite is reached via `python -m lab.eval.scorers.diffusion`
    # in a subprocess, never imported from lab.diffusion.
    captured: dict[str, object] = {}

    def fake_run(argv, **kwargs):  # type: ignore[no-untyped-def]
        captured["argv"] = argv
        payload = (
            '{"metric": "pickscore", "version": "v1", "axis": "preference",'
            ' "value": 0.73, "extra": {"n": 1}}'
        )
        return SimpleNamespace(returncode=0, stdout=payload + "\n", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    out = media_worker.run_op(
        "score", {"src": "/tmp/x.png", "prompt": "a cat", "metric": "pickscore"}
    )
    argv = captured["argv"]
    assert argv[1:3] == ["-m", "lab.eval.scorers.diffusion"]
    assert "--metric" in argv
    assert "pickscore" in argv
    assert out == {
        "op": "score",
        "metric": "pickscore",
        "version": "v1",
        "axis": "preference",
        "value": 0.73,
        "extra": {"n": 1},
    }


def test_score_op_surfaces_subprocess_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv, **kwargs):  # type: ignore[no-untyped-def]
        return SimpleNamespace(returncode=2, stdout="", stderr="boom: no such metric")

    monkeypatch.setattr("subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="scorer subprocess failed"):
        media_worker.run_op("score", {"src": "/tmp/x.png", "metric": "nope"})


def test_unknown_op_raises() -> None:
    with pytest.raises(ValueError, match="unknown op"):
        media_worker.run_op("teleport", {})


def test_main_emits_result_line_and_exit_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "lab.diffusion.pipelines.cutout.cutout_image",
        lambda src, **kw: CutoutResult(sha256="0" * 64, method="birefnet-dynamic"),
    )
    rc = media_worker.main(["--op", "cutout", "--payload-json", json.dumps({"src": "/tmp/x.png"})])
    assert rc == 0
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if ln.startswith(media_worker.RESULT_PREFIX))
    parsed = json.loads(line[len(media_worker.RESULT_PREFIX) :])
    assert parsed["op"] == "cutout"


def test_main_reports_error_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _boom(src: Any, **_kw: Any) -> CutoutResult:
        raise RuntimeError("no rembg")

    monkeypatch.setattr("lab.diffusion.pipelines.cutout.cutout_image", _boom)
    rc = media_worker.main(["--op", "cutout", "--payload-json", json.dumps({"src": "/tmp/x.png"})])
    assert rc == 1
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if ln.startswith(media_worker.RESULT_PREFIX))
    assert "error" in json.loads(line[len(media_worker.RESULT_PREFIX) :])
