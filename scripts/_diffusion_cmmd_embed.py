#!/usr/bin/env python3
"""CLIP-embed a manifest of images for EXP-082 CMMD (runs under .venv-diffusion).

The CMMD distance itself (``lab.eval.scorers.diffusion.cmmd.clip_mmd``) is pure
numpy and runs in-driver under the gate ``.venv``; only the CLIP embedding step
needs torch. This helper does exactly that step and nothing else: read an image
manifest, embed each image with the pinned CLIP-L/14-336 backbone (the CMMDScorer
embedder), and write the ``(n, d)`` float32 array to ``--out`` as ``.npy``.

    .venv-diffusion/bin/python scripts/_diffusion_cmmd_embed.py \
        --manifest paths.txt --out emb.npy [--clip openai/clip-vit-large-patch14-336]

The driver then bootstraps ``clip_mmd(reference_emb, generated_subsample)`` over the
saved embeddings — no re-embedding per subsample. Embedding once and resampling the
vectors is what makes B=1000 subsamples affordable.

Not a lab experiment driver (no sweep, no cells) — persistence-gate exempt. It DOES
load CLIP-L/14-336 onto the GPU and embed a manifest, so it registers a labjobs card
(fail-soft; import guarded because this runs under ``.venv-diffusion``).
"""

# LAB_GATES: exempt=persistence reason=one-shot CLIP embedder helper for EXP-082 CMMD; no ExpRun cell-loop

from __future__ import annotations

# Pin the HF cache before any transformers import (same discipline as worker.py).
from lab.diffusion.hf_env import pin_hf_cache

pin_hf_cache()

import argparse  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402


def _read_manifest(path: Path) -> list[Path]:
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    return [Path(ln) for ln in lines if ln and not ln.startswith("#")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", type=Path, required=True, help="one image path per line")
    ap.add_argument("--out", type=Path, required=True, help="output .npy embedding array")
    ap.add_argument("--clip", default="openai/clip-vit-large-patch14-336")
    ap.add_argument("--batch-size", type=int, default=32)
    args = ap.parse_args(argv)

    from lab.eval.scorers.diffusion.cmmd import CMMDScorer

    images = _read_manifest(args.manifest)
    if not images:
        raise SystemExit(f"empty manifest: {args.manifest}")

    # @register_scorer erases the subclass type to type[BaseScorer], so pyright
    # loses the CMMDScorer-specific __init__ kwarg + the _embed embedder.
    # labjobs card for the GPU model-load + embed (ADR-077). Import guarded +
    # optional so a missing labjobs in .venv-diffusion never breaks the embed.
    try:
        from lab.platform.labjobs import Job
    except Exception:
        Job = None  # type: ignore[misc,assignment]

    labjob = (
        Job.submit(
            title="CMMD CLIP embed",
            kind="pipeline",
            description=(
                f"Embed {len(images)} images with {args.clip} (CMMD embedder) for EXP-082."
            ),
            links={"exp": "EXP-082"},
        )
        if Job is not None
        else None
    )
    if labjob is not None:
        labjob.__enter__()

    try:
        scorer = CMMDScorer(clip_model=args.clip)  # pyright: ignore[reportCallIssue]
        scorer.ensure_loaded()

        embed_bar = labjob.bar("embed_images", total=len(images)) if labjob is not None else None
        chunks: list[np.ndarray] = []
        for start in range(0, len(images), args.batch_size):
            batch = images[start : start + args.batch_size]
            chunks.append(scorer._embed(batch))  # pyright: ignore[reportAttributeAccessIssue]
            if embed_bar is not None:
                embed_bar.advance(len(batch), message=f"{min(start + len(batch), len(images))}")
        embeddings = np.concatenate(chunks, axis=0).astype(np.float32)

        args.out.parent.mkdir(parents=True, exist_ok=True)
        np.save(args.out, embeddings)
        print(f"embedded {embeddings.shape[0]} images -> {args.out} (dim={embeddings.shape[1]})")
        return 0
    finally:
        if labjob is not None:
            labjob.__exit__(None, None, None)


if __name__ == "__main__":
    raise SystemExit(main())
