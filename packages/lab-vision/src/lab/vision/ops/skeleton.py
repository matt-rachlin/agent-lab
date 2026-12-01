"""COCO-17 -> OpenPose-18 keypoint conversion and skeleton rendering (pure, no weights).

A pose ControlNet slot (union index 0) was trained on OpenPose skeletons, not on
raw COCO-17 keypoints. Two conventions are load-bearing and produce a coherent,
confidently-wrong image if either is missed (see the toolbox plan §8):

* **The Neck joint.** COCO-17 has no Neck; OpenPose-18 index 1 is Neck, synthesised
  as the midpoint of the two shoulders. Skipping it yields a skeleton the ControlNet
  was never trained on.
* **Limb colours are not decorative.** The 18 fixed RGB colours encode limb identity;
  the model reads them. This table mirrors ``controlnet_aux``'s verified convention
  (18-keypoint order, the 17-entry ``limbSeq``, ``stickwidth=4`` filled ellipses blended
  at 60% intensity onto a black canvas).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

#: COCO-17 keypoint order (matches ``lab.vision.loaders.vitpose.COCO17_KEYPOINTS``).
COCO17_ORDER: tuple[str, ...] = (
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)

#: OpenPose-18 keypoint order. Index 1 (Neck) has no COCO-17 source and is synthesised.
OPENPOSE18_KEYPOINTS: tuple[str, ...] = (
    "nose",
    "neck",
    "right_shoulder",
    "right_elbow",
    "right_wrist",
    "left_shoulder",
    "left_elbow",
    "left_wrist",
    "right_hip",
    "right_knee",
    "right_ankle",
    "left_hip",
    "left_knee",
    "left_ankle",
    "right_eye",
    "left_eye",
    "right_ear",
    "left_ear",
)

#: OpenPose-18 index -> COCO-17 index, or ``None`` for the synthesised Neck (index 1).
_OPENPOSE_FROM_COCO: tuple[int | None, ...] = (
    0,  # 0 nose
    None,  # 1 neck (shoulder midpoint)
    6,  # 2 right_shoulder
    8,  # 3 right_elbow
    10,  # 4 right_wrist
    5,  # 5 left_shoulder
    7,  # 6 left_elbow
    9,  # 7 left_wrist
    12,  # 8 right_hip
    14,  # 9 right_knee
    16,  # 10 right_ankle
    11,  # 11 left_hip
    13,  # 12 left_knee
    15,  # 13 left_ankle
    2,  # 14 right_eye
    1,  # 15 left_eye
    4,  # 16 right_ear
    3,  # 17 left_ear
)

# COCO-17 shoulder indices used to synthesise the Neck.
_LEFT_SHOULDER = 5
_RIGHT_SHOULDER = 6

#: 17 limbs as pairs of OpenPose-18 indices (the ``controlnet_aux`` ``limbSeq``,
#: converted from 1-indexed to 0-indexed).
LIMB_SEQ: tuple[tuple[int, int], ...] = (
    (1, 2),  # neck -> right_shoulder
    (1, 5),  # neck -> left_shoulder
    (2, 3),  # right_shoulder -> right_elbow
    (3, 4),  # right_elbow -> right_wrist
    (5, 6),  # left_shoulder -> left_elbow
    (6, 7),  # left_elbow -> left_wrist
    (1, 8),  # neck -> right_hip
    (8, 9),  # right_hip -> right_knee
    (9, 10),  # right_knee -> right_ankle
    (1, 11),  # neck -> left_hip
    (11, 12),  # left_hip -> left_knee
    (12, 13),  # left_knee -> left_ankle
    (1, 0),  # neck -> nose
    (0, 14),  # nose -> right_eye
    (14, 16),  # right_eye -> right_ear
    (0, 15),  # nose -> left_eye
    (15, 17),  # left_eye -> left_ear
)

#: 18 fixed RGB colours (the canonical OpenPose limb/joint palette). Colour ``i``
#: paints both keypoint ``i`` and limb ``i``.
POSE_COLORS: tuple[tuple[int, int, int], ...] = (
    (255, 0, 0),
    (255, 85, 0),
    (255, 170, 0),
    (255, 255, 0),
    (170, 255, 0),
    (85, 255, 0),
    (0, 255, 0),
    (0, 255, 85),
    (0, 255, 170),
    (0, 255, 255),
    (0, 170, 255),
    (0, 85, 255),
    (0, 0, 255),
    (85, 0, 255),
    (170, 0, 255),
    (255, 0, 255),
    (255, 0, 170),
    (255, 0, 85),
)

#: OpenPose keypoint = 2D point plus a scalar confidence.
CocoKeypoint = tuple[float, float, float]
#: A rendered OpenPose-18 pose: 18 optional (x, y) points (``None`` = below threshold).
BodyPose = list[tuple[float, float] | None]


def coco17_to_openpose18(
    keypoints: Sequence[CocoKeypoint],
    *,
    min_score: float = 0.0,
) -> BodyPose:
    """Reorder 17 COCO keypoints into 18-joint OpenPose order, synthesising the Neck.

    ``keypoints`` is a length-17 sequence of ``(x, y, score)`` in COCO-17 order.
    A keypoint whose score is below ``min_score`` is dropped (``None``). The Neck
    (OpenPose index 1) is the midpoint of the two shoulders when both are present,
    else ``None``.
    """
    if len(keypoints) != len(COCO17_ORDER):
        raise ValueError(f"expected {len(COCO17_ORDER)} COCO-17 keypoints, got {len(keypoints)}")

    def _point(coco_index: int) -> tuple[float, float] | None:
        x, y, score = keypoints[coco_index]
        if score < min_score:
            return None
        return (float(x), float(y))

    pose: BodyPose = []
    for coco_index in _OPENPOSE_FROM_COCO:
        if coco_index is None:
            left = _point(_LEFT_SHOULDER)
            right = _point(_RIGHT_SHOULDER)
            if left is None or right is None:
                pose.append(None)
            else:
                pose.append(((left[0] + right[0]) / 2.0, (left[1] + right[1]) / 2.0))
        else:
            pose.append(_point(coco_index))
    return pose


def draw_bodypose(
    size: tuple[int, int],
    poses: Sequence[BodyPose],
    *,
    stickwidth: int = 4,
) -> PILImage:
    """Render OpenPose-18 skeletons on a black canvas (``controlnet_aux`` convention).

    ``size`` is ``(width, height)``; each pose is a length-18 list of ``(x, y)`` or
    ``None``. Joints are radius-4 filled circles; limbs are filled ellipses blended
    at 60% intensity. Returns an RGB image ready for the pose ControlNet slot.
    """
    import cv2  # pyright: ignore[reportMissingImports]  # opencv: undeclared runtime dep, not in lock
    import numpy as np
    from PIL import Image

    width, height = size
    if width < 1 or height < 1:
        raise ValueError("canvas size must be positive")
    canvas = np.zeros((height, width, 3), dtype=np.uint8)

    for pose in poses:
        if len(pose) != len(OPENPOSE18_KEYPOINTS):
            raise ValueError(f"expected {len(OPENPOSE18_KEYPOINTS)} OpenPose points per pose")
        for index, point in enumerate(pose):
            if point is None:
                continue
            centre = (round(point[0]), round(point[1]))
            cv2.circle(canvas, centre, 4, POSE_COLORS[index], thickness=-1)

    for pose in poses:
        for limb_index, (start, end) in enumerate(LIMB_SEQ):
            point_a = pose[start]
            point_b = pose[end]
            if point_a is None or point_b is None:
                continue
            x_a, y_a = point_a
            x_b, y_b = point_b
            mid_x = (x_a + x_b) / 2.0
            mid_y = (y_a + y_b) / 2.0
            length = math.hypot(x_a - x_b, y_a - y_b)
            angle = math.degrees(math.atan2(y_a - y_b, x_a - x_b))
            polygon = np.asarray(
                cv2.ellipse2Poly(
                    (round(mid_x), round(mid_y)),
                    (round(length / 2.0), stickwidth),
                    round(angle),
                    0,
                    360,
                    1,
                )
            )
            color = [float(channel) for channel in POSE_COLORS[limb_index]]
            overlay = canvas.copy()
            cv2.fillConvexPoly(overlay, polygon, color)
            canvas[:] = cv2.addWeighted(canvas, 0.4, overlay, 0.6, 0.0)

    return Image.fromarray(canvas, mode="RGB")
