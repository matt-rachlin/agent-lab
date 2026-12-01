"""Mask primitives and the repaint/inpaint control image (pure, no weights).

The repaint ControlNet slot (union index 7) conditions on the *kept* content: it
wants an RGB image where the region to be regenerated is black (0, 0, 0) and every
other pixel carries the original colour. The mask that defines the hole travels in
the source image's alpha channel (transparent = repaint here); an opaque RGB image
is assumed to be pre-masked and passes through unchanged.

``binarize`` / ``dilate`` / ``feather`` are the reusable mask primitives the higher
layers (matte refinement, trimap construction) compose.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


def binarize(mask: PILImage, *, threshold: int = 127) -> PILImage:
    """Threshold a single-channel mask to a hard {0, 255} ``L`` image."""
    import numpy as np
    from PIL import Image

    if not 0 <= threshold <= 255:
        raise ValueError("threshold must be in [0, 255]")
    gray = np.asarray(mask.convert("L"), dtype=np.uint8)
    hard = np.where(gray > threshold, np.uint8(255), np.uint8(0)).astype(np.uint8)
    return Image.fromarray(hard, mode="L")


def dilate(mask: PILImage, *, radius: int = 4) -> PILImage:
    """Grow the white region of a mask by ``radius`` px (square structuring element)."""
    import cv2  # pyright: ignore[reportMissingImports]  # opencv: undeclared runtime dep, not in lock
    import numpy as np
    from PIL import Image

    if radius < 1:
        raise ValueError("radius must be >= 1")
    gray = np.asarray(mask.convert("L"), dtype=np.uint8)
    kernel = np.ones((2 * radius + 1, 2 * radius + 1), dtype=np.uint8)
    grown = cv2.dilate(gray, kernel)
    return Image.fromarray(grown, mode="L")


def feather(mask: PILImage, *, blur: int = 5) -> PILImage:
    """Soften mask edges with an odd-kernel Gaussian blur (keeps the ``L`` mode)."""
    import cv2  # pyright: ignore[reportMissingImports]  # opencv: undeclared runtime dep, not in lock
    import numpy as np
    from PIL import Image

    if blur < 1 or blur % 2 == 0:
        raise ValueError("blur must be a positive odd kernel size")
    gray = np.asarray(mask.convert("L"), dtype=np.uint8)
    softened = cv2.GaussianBlur(gray, (blur, blur), 0)
    return Image.fromarray(softened, mode="L")


def repaint_control(image: PILImage, mask: PILImage | None = None) -> PILImage:
    """Produce a repaint/inpaint control image: the hole is black, the rest is kept.

    When ``mask`` is supplied (white = repaint), those pixels are zeroed. When it is
    ``None`` the image's own alpha channel supplies the hole (fully transparent =
    repaint); an opaque RGB image with no alpha is treated as already prepared and
    returned unchanged as RGB. Never a silent identity when a hole is actually present.
    """
    import numpy as np
    from PIL import Image

    rgb = np.asarray(image.convert("RGB"), dtype=np.uint8).copy()
    height, width = rgb.shape[:2]

    if mask is not None:
        hole = np.asarray(mask.convert("L").resize((width, height)), dtype=np.uint8) > 127
    elif image.mode in {"RGBA", "LA", "PA"}:
        alpha = np.asarray(image.convert("RGBA").split()[3], dtype=np.uint8)
        hole = alpha <= 127
    else:
        # Opaque RGB with no mask: assume the caller pre-masked the control image.
        return Image.fromarray(rgb, mode="RGB")

    rgb[hole] = 0
    return Image.fromarray(rgb, mode="RGB")
