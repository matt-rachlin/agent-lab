"""`lab diffusion refine` + `lab diffusion jobs {list,approve,deny}` — CLI smoke.

Typer CliRunner, everything mocked: refine's loop is stubbed (no worker
subprocess, no GPU); the jobs verbs drive a fake CloudBroker (no DB).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from lab.cli import app

runner = CliRunner()


def test_refine_verb_runs_and_reports_best(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A fake .venv-diffusion so the command's existence check passes.
    venv = tmp_path / ".venv-diffusion"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text("#!/bin/sh\n")
    monkeypatch.setattr("lab.cli.diffusion._DIFFUSION_VENV", venv)

    from lab.diffusion.refine import (
        Critique,
        GeneratedImage,
        RefineResult,
        RefineStep,
        StopReason,
    )

    step = RefineStep(
        iteration=0,
        prompt="a red cube",
        image=GeneratedImage(sha="a" * 64, image_path=Path("/tmp/x.png")),
        critique=Critique(score=0.91),
        gate_score=0.91,
        parent_sha=None,
    )
    result = RefineResult(
        original_prompt="a red cube",
        steps=(step,),
        best_index=0,
        stop_reason=StopReason.THRESHOLD_MET,
    )
    monkeypatch.setattr("lab.diffusion.refine.refine", lambda *a, **k: result)

    out = runner.invoke(app, ["diffusion", "refine", "a red cube", "--budget", "2"])
    assert out.exit_code == 0, out.output
    assert "best" in out.output
    assert "threshold_met" in out.output


class _FakeBroker:
    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    def list_pending(self, *, limit: int = 50) -> list[Any]:
        from lab.diffusion.backends.cloud import CloudHandle

        return [
            CloudHandle(job_id=1, status="pending_approval", provider="openart", cost_usd=3.0),
            CloudHandle(
                job_id=2, status="queued", provider="runpod", cost_usd=2.0, backend="cloud-manual"
            ),
        ]

    def approve(self, job_id: int, **k: Any) -> Any:
        from lab.diffusion.backends.cloud import CloudHandle

        return CloudHandle(
            job_id=job_id,
            status="queued",
            provider="",
            cost_usd=0.0,
            backend="cloud-manual",
            note="approved — execute via the OpenArt MCP in an operator session.",
        )

    def deny(self, job_id: int, **k: Any) -> Any:
        from lab.diffusion.backends.cloud import CloudHandle

        return CloudHandle(job_id=job_id, status="denied", provider="", cost_usd=0.0)


def test_jobs_list_renders(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.diffusion.backends.cloud.CloudBroker", _FakeBroker)
    out = runner.invoke(app, ["diffusion", "jobs", "list"])
    assert out.exit_code == 0, out.output
    assert "pending_approval" in out.output
    assert "openart" in out.output


def test_jobs_approve(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.diffusion.backends.cloud.CloudBroker", _FakeBroker)
    out = runner.invoke(app, ["diffusion", "jobs", "approve", "1"])
    assert out.exit_code == 0, out.output
    assert "approved" in out.output
    assert "cloud-manual" in out.output


def test_jobs_deny(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.diffusion.backends.cloud.CloudBroker", _FakeBroker)
    out = runner.invoke(app, ["diffusion", "jobs", "deny", "2"])
    assert out.exit_code == 0, out.output
    assert "denied" in out.output
