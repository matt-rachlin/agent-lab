"""Subprocess entrypoint for the diffusion scorer suite.

Two modes, both loading the scorer backbone **exactly once per process**:

*single* (unchanged; ``lab.diffusion.media_worker``'s ``score`` op uses it)::

    python -m lab.eval.scorers.diffusion --metric pickscore --image <path> \
        --prompt "<text>"        # → one JSON object on stdout

*batch* (the sweep drivers' path)::

    python -m lab.eval.scorers.diffusion --metric pickscore --batch-json items.json
    #  items.json = [{"id": "...", "image": "<path>", "prompt": "<text>"}, ...]
    #  → one JSON line per item on stdout, each echoing its "id"

This exists so lower layers (``lab.diffusion.media_worker``) can score
artifacts WITHOUT importing ``lab.eval`` — ADR-017 puts lab.eval above
lab.diffusion, so the edge must be a process boundary, not an import. It
also keeps GPU-heavy scorer models process-isolated (ADR-076
process-per-job), releasing VRAM on exit.

**Why batch mode exists (2026-07-15).** The sweep drivers used to spawn one
process per (image, metric), so every image cold-loaded Qwen2.5-VL-3B, two
CLIP-H backbones and SigLIP — 5 model loads *per image* (measured: scoring was
430 s of an EXP-080 smoke's 860 s, ~36 s/image). One process per (metric,
block) loads the backbone once and scores the whole block through it. The
per-item output contract is unchanged, so the recorded cells are identical —
only the process count moved. VRAM is unaffected: still ONE scorer resident at
a time (the process exits between metrics), which is ADR-076-compatible.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lab.eval.scorers.diffusion.base import ImageScore


def _score_payload(score: ImageScore) -> dict[str, Any]:
    """The wire form of one :class:`ImageScore` (identical in both modes)."""
    return {
        "metric": score.metric,
        "version": score.version,
        "axis": score.axis.value,
        "value": score.value,
        "extra": score.extra,
    }


def _load_items(batch_json: str) -> list[dict[str, Any]]:
    """Parse the batch manifest from a path (or ``-`` for stdin)."""
    raw = sys.stdin.read() if batch_json == "-" else Path(batch_json).read_text(encoding="utf-8")
    items = json.loads(raw)
    if not isinstance(items, list):
        raise ValueError("--batch-json must carry a JSON array of items")
    for i, item in enumerate(items):
        if not isinstance(item, dict) or "image" not in item:
            raise ValueError(f"batch item {i} must be a mapping with an `image` key: {item!r}")
    return items


def _emit(obj: dict[str, Any]) -> None:
    """Write one JSON line, flushed — the caller streams these."""
    json.dump(obj, sys.stdout)
    sys.stdout.write("\n")
    sys.stdout.flush()


def _run_batch(metric: str, items: list[dict[str, Any]]) -> int:
    """Score every item through ONE loaded backbone; emit one JSON line per item.

    Item ids are echoed back so the caller can re-attribute scores to cells without
    depending on output order. A per-item failure emits ``{"id": ..., "error": ...}``
    and never aborts its block-mates — the caller degrades that ONE cell.
    """
    from lab.eval.scorers.diffusion import get_scorer
    from lab.eval.scorers.diffusion.base import PerImageScorer

    scorer = get_scorer(metric)
    if not isinstance(scorer, PerImageScorer):
        # CMMD et al. are set-level: there is no per-item batch contract to honour.
        raise SystemExit(f"metric {metric!r} is not a per-image scorer; batch mode is unsupported")

    ids = [str(item.get("id", i)) for i, item in enumerate(items)]
    images = [str(item["image"]) for item in items]
    prompts = [str(item.get("prompt", "")) for item in items]

    # ONE load, up front — the entire point of batch mode. Doing it here (rather than
    # implicitly on first score) means a load failure is reported once, not N times.
    scorer.ensure_loaded()

    # A scorer that overrides `score_batch` has a REAL batched forward pass worth using;
    # the base implementation is just a serial loop, and our own loop below adds per-item
    # error isolation on top of it. Either way the model is already loaded.
    batched = type(scorer).score_batch is not PerImageScorer.score_batch
    if batched:
        try:
            for id_, score in zip(ids, scorer.score_batch(images, prompts), strict=True):
                _emit({"id": id_, **_score_payload(score)})
            return 0
        except Exception as exc:  # fall back to per-item; the model is still loaded
            print(
                f"score_batch failed for {metric!r} ({type(exc).__name__}: {exc}); "
                "falling back to per-item scoring in this process",
                file=sys.stderr,
                flush=True,
            )

    for id_, image, prompt in zip(ids, images, prompts, strict=True):
        try:
            score = scorer.score(image, prompt)
        except Exception as exc:  # one bad image must not cost its block-mates
            _emit({"id": id_, "error": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        _emit({"id": id_, **_score_payload(score)})
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lab.eval.scorers.diffusion")
    parser.add_argument("--metric", required=True)
    parser.add_argument("--image", help="single-image mode: the image to score")
    parser.add_argument("--prompt", default="")
    parser.add_argument(
        "--batch-json",
        help="batch mode: path to a JSON array of {id, image, prompt} items "
        "(or '-' to read the array from stdin). ONE model load scores them all.",
    )
    args = parser.parse_args(argv)

    if args.batch_json and args.image:
        parser.error("--batch-json and --image are mutually exclusive")
    if args.batch_json:
        return _run_batch(args.metric, _load_items(args.batch_json))
    if not args.image:
        parser.error("one of --image or --batch-json is required")

    from lab.eval.scorers.diffusion import get_scorer

    scorer = get_scorer(args.metric)
    score = scorer.score(args.image, args.prompt)  # type: ignore[attr-defined]
    json.dump(_score_payload(score), sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
