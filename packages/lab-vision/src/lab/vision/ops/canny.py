"""Canny edge and Canny-derived soft-edge control maps (pure, no weights).

Detectors emit white edges on black — the convention a canny/lineart/scribble
ControlNet slot expects (see the depth/edge polarity risk in the toolbox plan).
The soft-edge approximation is the honest stand-in for the license-blocked
HED/PiDiNet family: it is labelled ``softedge-approx-canny`` so no caller mistakes
it for a real HED map.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


def canny(image: PILImage, *, low: int = 100, high: int = 200) -> PILImage:
    """White-on-black Canny edge map at the source resolution (RGB)."""
    import cv2  # pyright: ignore[reportMissingImports]  # opencv: undeclared runtime dep, not in lock
    import numpy as np
    from PIL import Image

    if not 0 <= low < high <= 255:
        raise ValueError("require 0 <= low < high <= 255")
    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    edges = cv2.Canny(gray, low, high)
    rgb = np.repeat(edges[:, :, None], 3, axis=2)
    return Image.fromarray(rgb, mode="RGB")


def softedge_approx(image: PILImage, *, low: int = 60, high: int = 160, blur: int = 3) -> PILImage:
    """Canny + blur soft-edge approximation for the license-blocked HED slot."""
    import cv2  # pyright: ignore[reportMissingImports]  # opencv: undeclared runtime dep, not in lock
    import numpy as np
    from PIL import Image

    if blur < 1 or blur % 2 == 0:
        raise ValueError("blur must be a positive odd kernel size")
    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    edges = cv2.Canny(gray, low, high)
    softened = cv2.GaussianBlur(edges, (blur, blur), 0)
    rgb = np.repeat(softened[:, :, None], 3, axis=2)
    return Image.fromarray(rgb, mode="RGB")
