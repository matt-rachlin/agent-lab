"""Seam-aware tiled super-resolution shared by the upscale loaders.

The OOM on this box is the output tensor (a 4096-square x4 image is ~800 MB of
fp32 activations), not the weights. Tiling the *input* bounds each forward pass to a
fixed patch while the interior-border crop removes visible seams without a full
feather-blend.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


def _starts(length: int, tile: int, step: int) -> list[int]:
    """Tile-origin offsets covering ``[0, length)`` including a flush last tile."""
    if length <= tile:
        return [0]
    starts = list(range(0, length - tile + 1, step))
    if starts[-1] != length - tile:
        starts.append(length - tile)
    return sorted(set(starts))


def tiled_upscale(
    image: PILImage,
    upscale_tile: Callable[[PILImage], PILImage],
    *,
    scale: int,
    tile: int,
    overlap: int,
) -> PILImage:
    """Upscale ``image`` by ``scale`` by applying ``upscale_tile`` to patches.

    Each patch is enlarged, then its interior overlap border is cropped off
    before it is pasted into the output canvas, so neighbouring patches meet on
    already-consistent pixels.
    """
    from PIL import Image

    if scale < 1:
        raise ValueError("scale must be >= 1")
    if overlap < 0 or overlap >= tile:
        raise ValueError("overlap must satisfy 0 <= overlap < tile")

    width, height = image.size
    step = max(1, tile - overlap)
    canvas = Image.new("RGB", (width * scale, height * scale))
    half = overlap // 2
    for y0 in _starts(height, tile, step):
        for x0 in _starts(width, tile, step):
            x1 = min(x0 + tile, width)
            y1 = min(y0 + tile, height)
            enlarged = upscale_tile(image.crop((x0, y0, x1, y1)))
            left = half if x0 > 0 else 0
            top = half if y0 > 0 else 0
            right = half if x1 < width else 0
            bottom = half if y1 < height else 0
            cropped = enlarged.crop(
                (
                    left * scale,
                    top * scale,
                    enlarged.width - right * scale,
                    enlarged.height - bottom * scale,
                )
            )
            canvas.paste(cropped, ((x0 + left) * scale, (y0 + top) * scale))
    return canvas
