"""Process-per-job media-tool worker for the agent tool surface (Phase 4).

The ``media_generator`` body (``lab.bodies.media_generator``) exposes typed tools
to an LLM, but — per ADR-076 rule 4 (process-per-job) and the plan §2.2 rule that
"the body process NEVER loads models in-process" — it must not import torch or
load a pipeline itself. Instead every GPU-touching tool shells out to THIS module
in the torch-carrying ``.venv-diffusion``:

    /data/lab/code/.venv-diffusion/bin/python -m lab.diffusion.media_worker \
        --op edit --payload-json '<json>'

It is a thin, single-op dispatcher over the *existing* ``lab.diffusion.pipelines``
/ ``lab.diffusion.worker`` / ``lab.eval.scorers.diffusion`` APIs — it writes NO new
pipeline logic (plan §Phase-4 constraint). Each invocation loads at most one model
and exits, so VRAM release is provable (the OS reclaims it) exactly like
``lab.diffusion.worker``.

Ops:

* ``generate`` — text-to-image via :func:`lab.diffusion.worker.run_request`.
* ``edit``     — differential-diffusion inpaint via
  :func:`lab.diffusion.pipelines.controlled_t2i.controlled_text_to_image` (the
  request carries an ``inpaint`` control signal; no new pipeline file).
* ``upscale``  — :func:`lab.diffusion.pipelines.upscale.upscale_image`.
* ``cutout``   — :func:`lab.diffusion.pipelines.cutout.cutout_image`.
* ``score``    — one :class:`lab.eval.scorers.diffusion` metric on an image.

The terminal result is written as a single ``RESULT:<json>`` line to stdout so the
torch-less parent (body tool / CLI) can parse it; a non-zero exit signals failure.
``score`` reaches into ``lab.eval`` (lazy, in-branch only) — a deliberate
runtime-only cross-import kept out of module scope so ``import lab.diffusion`` stays
leaf-clean and torch-free in the gate.
"""

from __future__ import annotations

# Pin the HF cache to the /home diffusion cache before ANY heavy import can
# resolve HF paths — identical discipline to lab.diffusion.worker.
from lab.diffusion.hf_env import pin_hf_cache

pin_hf_cache()

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from typing import Any  # noqa: E402

from lab.diffusion.request import GenerationRequest  # noqa: E402

__all__ = ["RESULT_PREFIX", "main", "run_op"]

RESULT_PREFIX = "RESULT:"

#: The ops this worker dispatches. Kept in sync with the media_generator body's
#: tool set (generate/edit/upscale/cutout/score); critique + refine run
#: torch-less in the caller and never reach this module.
OPS = ("generate", "edit", "upscale", "cutout", "score")


def _op_generate(payload: dict[str, Any]) -> dict[str, Any]:
    from lab.diffusion.worker import run_request

    request = GenerationRequest.model_validate(payload["request"])
    result = run_request(
        request,
        gpu_wait_sec=float(payload.get("gpu_wait_sec", 600.0)),
        cert_dir=payload.get("cert_dir"),
    )
    return {"op": "generate", **result.model_dump(mode="json")}


def _op_edit(payload: dict[str, Any]) -> dict[str, Any]:
    """Differential-diffusion inpaint edit via the ControlNet-Union recipe.

    The request must carry at least one ``inpaint`` control signal (the region /
    mask to repaint). We call the *existing* controlled-t2i recipe — no new
    pipeline module — so safety + provenance + the gen_jobs lifecycle stay wired
    exactly once.
    """
    from lab.diffusion.pipelines.controlled_t2i import controlled_text_to_image

    request = GenerationRequest.model_validate(payload["request"])
    result = controlled_text_to_image(
        request,
        base_model_id=payload.get("base_model_id", "sdxl-base"),
        run_ref=payload.get("run_ref"),
        gpu_wait_sec=float(payload.get("gpu_wait_sec", 600.0)),
        cert_dir=payload.get("cert_dir"),
    )
    return {"op": "edit", **result.model_dump(mode="json")}


def _op_upscale(payload: dict[str, Any]) -> dict[str, Any]:
    from lab.diffusion.pipelines.upscale import upscale_image

    res = upscale_image(
        payload["src"],
        scale=int(payload.get("scale", 4)),
        run_ref=payload.get("run_ref"),
        cert_dir=payload.get("cert_dir"),
        parent_sha=payload.get("parent_sha"),
    )
    return {
        "op": "upscale",
        "sha256": res.sha256,
        "method": res.method,
        "scale": res.scale,
        "width": res.width,
        "height": res.height,
    }


def _op_cutout(payload: dict[str, Any]) -> dict[str, Any]:
    from lab.diffusion.pipelines.cutout import cutout_image

    res = cutout_image(
        payload["src"],
        run_ref=payload.get("run_ref"),
        cert_dir=payload.get("cert_dir"),
        parent_sha=payload.get("parent_sha"),
    )
    return {
        "op": "cutout",
        "sha256": res.sha256,
        "method": res.method,
        "alpha_mean": res.alpha_mean,
        "detail": res.detail,
    }


def _op_score(payload: dict[str, Any]) -> dict[str, Any]:
    # ADR-017: lab.eval sits ABOVE lab.diffusion, so the scorer suite is
    # reached across a process boundary (python -m lab.eval.scorers.diffusion),
    # never an import. Doubles as ADR-076 process-per-job isolation for the
    # GPU-heavy scorer models.
    import subprocess

    metric = str(payload.get("metric", "pickscore"))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "lab.eval.scorers.diffusion",
            "--metric",
            metric,
            "--image",
            str(payload["src"]),
            "--prompt",
            str(payload.get("prompt", "")),
        ],
        capture_output=True,
        text=True,
        timeout=float(payload.get("timeout_sec", 600.0)),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"scorer subprocess failed ({metric}): {proc.stderr.strip()[-500:]}")
    result: dict[str, Any] = json.loads(proc.stdout.strip().splitlines()[-1])
    return {"op": "score", **result}


_DISPATCH = {
    "generate": _op_generate,
    "edit": _op_edit,
    "upscale": _op_upscale,
    "cutout": _op_cutout,
    "score": _op_score,
}


def run_op(op: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Dispatch one media op to its underlying diffusion API. Raises on unknown op."""
    try:
        handler = _DISPATCH[op]
    except KeyError:
        raise ValueError(f"unknown op {op!r}; expected one of {OPS}") from None
    return handler(payload)


def main(argv: list[str] | None = None) -> int:
    from lab.diffusion.launch import assert_memory_capped

    assert_memory_capped(role="lab.diffusion.media_worker")
    ap = argparse.ArgumentParser(description="Diffusion media-tool worker (Phase 4, ADR-076).")
    ap.add_argument("--op", required=True, choices=OPS, help="The media op to run.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--payload-json", help="Op payload as a JSON string.")
    src.add_argument("--payload-file", help="Path to a file containing the op payload JSON.")
    args = ap.parse_args(argv)

    raw = (
        args.payload_json
        if args.payload_json is not None
        else open(args.payload_file, encoding="utf-8").read()  # noqa: SIM115
    )
    payload = json.loads(raw)

    try:
        result = run_op(args.op, payload)
    except Exception as exc:  # emit a machine-readable failure, non-zero exit
        print(RESULT_PREFIX + json.dumps({"op": args.op, "error": f"{type(exc).__name__}: {exc}"}))
        sys.stdout.flush()
        return 1

    print(RESULT_PREFIX + json.dumps(result))
    sys.stdout.flush()
    # generate/edit carry a status; treat a non-succeeded status as failure.
    status = result.get("status")
    if status is not None and status != "succeeded":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
