"""Tile control map (pure, no weights): the control image IS the blurred image.

ControlNet-Union's tile slot conditions on a low-frequency version of the image
itself, so there is no model — just a downsample/blur/upsample that discards
high-frequency detail while preserving structure and colour.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


def tile(image: PILImage, *, downscale: int = 4, blur: int = 3) -> PILImage:
    """Return a low-frequency control image at the source resolution (RGB)."""
    import cv2  # pyright: ignore[reportMissingImports]  # opencv: undeclared runtime dep, not in lock
    import numpy as np
    from PIL import Image

    if downscale < 1:
        raise ValueError("downscale must be >= 1")
    if blur < 1 or blur % 2 == 0:
        raise ValueError("blur must be a positive odd kernel size")
    rgb = image.convert("RGB")
    width, height = rgb.size
    small = rgb.resize(
        (max(1, width // downscale), max(1, height // downscale)),
        Image.Resampling.BILINEAR,
    )
    restored = small.resize((width, height), Image.Resampling.BILINEAR)
    array = cv2.GaussianBlur(np.asarray(restored, dtype=np.uint8), (blur, blur), 0)
    return Image.fromarray(array, mode="RGB")
