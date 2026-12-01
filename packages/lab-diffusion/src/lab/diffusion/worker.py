"""Process-per-job generation worker (ADR-076 rule 4).

Run in ``.venv-diffusion`` as a fresh process that loads exactly one model, runs
the request, persists the result, and **exits** — so VRAM release is provable (the
OS reclaims it) and CUDA-cache fragmentation cannot leak into the next job. The
torch-less CLI (``lab diffusion generate``) shells out to this module:

    /data/lab/code/.venv-diffusion/bin/python -m lab.diffusion.worker \
        --request-json '<GenerationRequest JSON>'

The worker pins the HuggingFace cache to the /home diffusion cache **before any
diffusers/huggingface import** (the box default HF cache is a symlink onto /data
RAID0 — see :mod:`lab.diffusion.hf_env`), then generates through
:class:`DiffusersLocalBackend` under the full GPU-lease discipline, wrapped in a
labjobs :class:`Job` for TUI visibility. The terminal
:class:`~lab.diffusion.request.GenerationResult` is written as a single JSON line
to stdout (prefixed ``RESULT:``) so the parent process can parse it; a non-zero
exit code signals a failed job.
"""

from __future__ import annotations

# NOTE: pin the HF cache to the /home diffusion cache before ANY heavy import can
# resolve HF paths. This must be the first thing that runs.
from lab.diffusion.hf_env import pin_hf_cache

pin_hf_cache()

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402

from lab.diffusion.request import GenerationRequest, GenerationResult, JobState  # noqa: E402

__all__ = ["main", "run_request"]

RESULT_PREFIX = "RESULT:"


def _make_job(title: str, kind: str, description: str):  # type: ignore[no-untyped-def]
    """labjobs Job, or a no-op stub when lab.platform.labjobs is unavailable."""
    try:
        from lab.platform.labjobs import Job

        return Job.submit(title=title, kind=kind, description=description)
    except Exception:  # pragma: no cover - platform absent
        return _StubJob(title)


class _StubBar:
    def update(self, *_a: object, **_k: object) -> None: ...


class _StubJob:
    def __init__(self, label: str) -> None:
        self.id = "stub"
        self.label = label

    def __enter__(self) -> _StubJob:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def bar(self, name: str, total: int) -> _StubBar:
        return _StubBar()

    def log(self, *_a: object, **_k: object) -> None: ...


def run_request(
    request: GenerationRequest,
    *,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
) -> GenerationResult:
    """Generate ``request`` through the local backend under a labjobs Job.

    Returns the terminal :class:`GenerationResult`. Model + torch imports happen
    lazily inside the backend, after the HF cache is pinned at module load.
    """
    from lab.diffusion.backends.diffusers_local import DiffusersLocalBackend

    n_seeds = len(request.seeds) or 1
    with _make_job(
        f"diffusion generate: {request.prompt[:48]}",
        "pipeline",
        f"Generate {n_seeds} image(s) for one prompt through the local diffusers backend "
        "(ADR-076 process-per-job worker): take the GPU lease, load the model, sample each "
        "seed, and certify the artifacts.",
    ) as job:
        bar = job.bar("seeds", total=n_seeds)
        bar.update(0, message="loading model")
        backend = DiffusersLocalBackend(
            gpu_wait_sec=gpu_wait_sec, cert_dir=cert_dir, run_ref=str(job.id)
        )
        handle = backend.submit(
            request,
            progress=lambda done, total: bar.update(done, message=f"{done}/{total} images"),
        )
        result = backend.fetch(handle)
        backend.close()
        job.log(f"status={result.status.value} artifacts={len(result.artifact_shas)}")
    return result


def main(argv: list[str] | None = None) -> int:
    from lab.diffusion.launch import assert_memory_capped

    assert_memory_capped(role="lab.diffusion.worker")
    ap = argparse.ArgumentParser(description="Diffusion process-per-job worker (ADR-076).")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--request-json", help="GenerationRequest as a JSON string.")
    src.add_argument("--request-file", help="Path to a file containing the GenerationRequest JSON.")
    ap.add_argument(
        "--gpu-wait-sec",
        type=float,
        default=600.0,
        help="Max seconds to wait for the shared GPU to free (yielding tenant).",
    )
    ap.add_argument("--cert-dir", default=None, help="Override the C2PA signing-material dir.")
    args = ap.parse_args(argv)

    raw = (
        args.request_json
        if args.request_json is not None
        else open(args.request_file, encoding="utf-8").read()  # noqa: SIM115
    )
    request = GenerationRequest.model_validate_json(raw)

    result = run_request(request, gpu_wait_sec=args.gpu_wait_sec, cert_dir=args.cert_dir)
    # Single machine-readable result line for the parent process.
    print(RESULT_PREFIX + json.dumps(result.model_dump(mode="json")))
    sys.stdout.flush()
    return 0 if result.status is JobState.SUCCEEDED else 1


if __name__ == "__main__":
    raise SystemExit(main())
