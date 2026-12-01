"""Surface normals from a depth-gradient (pure, no weights) in the ScanNet convention.

The plan flips the normals recommendation off the openrail++ Marigold model onto a
depth-gradient from the Apache DA-V2-Small depth map. The output follows the ScanNet
protocol so it drops into the normal ControlNet slot (union index 4):

* **blue = front** (+z toward the camera),
* **green = top** (+y up),
* **red = left** (+x to the left).

A flat surface therefore encodes as ~(128, 128, 255): the normal points straight at
the camera. A sign flip on any axis is invisible in review, so the convention lives
here as a pure, unit-tested function (see the toolbox plan §8 "Normals axis signs").
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


def depth_to_normal(depth: PILImage, *, scale: float = 1.0) -> PILImage:
    """Estimate a ScanNet-convention normal map from a single-channel depth map.

    ``depth`` is the DA-V2 relative-depth map (``L`` mode, near = white). ``scale``
    exaggerates the gradient (steeper normals). Returns an RGB image.
    """
    import cv2  # pyright: ignore[reportMissingImports]  # opencv: undeclared runtime dep, not in lock
    import numpy as np
    from PIL import Image

    if scale <= 0.0:
        raise ValueError("scale must be > 0")
    values = np.asarray(depth.convert("L"), dtype=np.float32) / 255.0
    grad_x = cv2.Sobel(values, cv2.CV_32F, 1, 0, ksize=3) * scale
    grad_y = cv2.Sobel(values, cv2.CV_32F, 0, 1, ksize=3) * scale

    # Near is white (larger value), so a brighter-to-the-right gradient tilts the
    # surface normal to the left (+x). Image rows grow downward, so +grad_y is a
    # downward slope, i.e. the normal tilts up (+y = top). z = 1 points at the camera.
    normal_x = -grad_x
    normal_y = grad_y
    normal_z = np.ones_like(values)
    length = np.sqrt(normal_x**2 + normal_y**2 + normal_z**2)
    normal_x /= length
    normal_y /= length
    normal_z /= length

    red = (normal_x + 1.0) * 0.5 * 255.0  # left  = +x
    green = (normal_y + 1.0) * 0.5 * 255.0  # top   = +y
    blue = (normal_z + 1.0) * 0.5 * 255.0  # front = +z
    rgb = np.stack([red, green, blue], axis=-1)
    clamped = np.clip(rgb, 0.0, 255.0).round().astype(np.uint8)
    return Image.fromarray(clamped, mode="RGB")
