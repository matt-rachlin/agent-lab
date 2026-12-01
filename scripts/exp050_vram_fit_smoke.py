# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: one-shot smoke test.
"""EXP-050 bf16 12 GB VRAM fit smoke (Dispatch dep #3).

Loads GUI-Owl-7B in bf16, runs one inference on a synthetic 1080x1920
screenshot (mobile-typical resolution; AndroidWorld's emulator default),
and reports peak VRAM via ``torch.cuda.max_memory_allocated``. Per the
pre-reg sweep yaml, the hard cap is **11.5 GB** (12 GB - 0.5 GB safety
margin); above that the EXP-050 sweep refuses to dispatch.

The smoke uses a synthetic screenshot rather than a vendored real one
because (a) the VRAM measurement doesn't depend on image content and
(b) the AndroidWorld emulator / OSWorld VM doesn't need to be live for
the fit check.

Output: ``analysis/exp-050/vram-fit-smoke.json`` with the peak VRAM,
the model parameters count, and the generation latency for the test cell.
Exit 0 if under cap, 2 if over.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = REPO_ROOT / "analysis" / "exp-050" / "vram-fit-smoke.json"

VRAM_CAP_GB = 11.5  # 12 GB - 0.5 GB safety margin per pre-reg
DEFAULT_RESOLUTION = (1080, 1920)  # mobile portrait, AndroidWorld default


def _make_synthetic_screenshot(path: Path, size: tuple[int, int]) -> None:
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGB", (w, h), color=(245, 245, 250))
    draw = ImageDraw.Draw(img)
    # Draw a few synthetic UI elements so the model has something to
    # ground against (the VRAM measurement does not depend on what it
    # is, but a non-trivial image exercises the vision encoder).
    for i, (x0, y0, x1, y1, fill) in enumerate(
        [
            (50, 80, w - 50, 200, (100, 130, 200)),
            (50, 240, w - 50, 360, (220, 230, 240)),
            (50, 400, w - 50, 520, (220, 230, 240)),
            (50, 1700, w // 2 - 20, 1820, (180, 200, 100)),
            (w // 2 + 20, 1700, w - 50, 1820, (200, 100, 100)),
        ]
    ):
        draw.rectangle([x0, y0, x1, y1], fill=fill)
        draw.text((x0 + 16, y0 + 16), f"Button {i + 1}", fill=(20, 20, 20))
    img.save(path, format="PNG")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument(
        "--vram-cap-gb",
        type=float,
        default=VRAM_CAP_GB,
        help="Hard cap; exit 2 if exceeded.",
    )
    p.add_argument(
        "--resolution",
        type=str,
        default=f"{DEFAULT_RESOLUTION[0]}x{DEFAULT_RESOLUTION[1]}",
        help="Synthetic screenshot WxH (default 1080x1920).",
    )
    args = p.parse_args(argv)

    try:
        w_str, h_str = args.resolution.split("x")
        size = (int(w_str), int(h_str))
    except ValueError:
        print(f"ERROR: bad --resolution {args.resolution!r}", file=sys.stderr)
        return 3

    # Defer heavy imports until args are validated.
    import torch

    if not torch.cuda.is_available():
        print("ERROR: CUDA not available; the EXP-050 VRAM cap is GPU-only.", file=sys.stderr)
        return 3

    from lab.bodies.gui_act.gui_act import gui_act

    with tempfile.TemporaryDirectory() as td:
        shot_path = Path(td) / "synth.png"
        _make_synthetic_screenshot(shot_path, size)

        torch.cuda.reset_peak_memory_stats()
        t0 = time.monotonic()
        try:
            action = gui_act(
                screenshot_path=shot_path,
                instruction="Tap the green button at the bottom of the screen.",
                model="gui-owl-7b-bf16",
                seed=0,
            )
            action_summary = {
                "type": action.type,
                "target_bbox": list(action.target_bbox) if action.target_bbox else None,
                "args": action.args,
            }
            inference_error = None
        except ValueError as exc:
            # Parser failure on a synthetic screen is acceptable for the
            # VRAM check — the load happened, we still got peak memory.
            action_summary = None
            inference_error = f"{type(exc).__name__}: {exc}"
        wall = time.monotonic() - t0
        peak_bytes = torch.cuda.max_memory_allocated()
        peak_gb = peak_bytes / 1024**3

    n_params: int | None = None
    from lab.bodies.gui_act.gui_act import _model

    if _model is not None:
        try:
            n_params = sum(int(p.numel()) for p in _model.parameters())
        except Exception:  # pragma: no cover
            n_params = None

    cap_bytes = args.vram_cap_gb * 1024**3
    over = peak_bytes > cap_bytes

    payload = {
        "model": "gui-owl-7b-bf16",
        "model_dir": os.environ.get("LAB_GUI_OWL_MODEL_DIR") or "/data/lab/models/gui-owl-7b-bf16",
        "resolution": list(size),
        "vram_cap_gb": args.vram_cap_gb,
        "peak_vram_gb": round(peak_gb, 4),
        "peak_vram_bytes": peak_bytes,
        "wall_seconds": round(wall, 3),
        "n_parameters": n_params,
        "inference_error": inference_error,
        "action_summary": action_summary,
        "under_cap": not over,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    status = "UNDER" if not over else "OVER"
    print(
        f"[vram_fit] peak={peak_gb:.2f} GB cap={args.vram_cap_gb} GB {status} "
        f"wall={wall:.1f}s err={inference_error or 'none'}",
        file=sys.stderr,
    )
    return 0 if not over else 2


if __name__ == "__main__":
    raise SystemExit(main())
