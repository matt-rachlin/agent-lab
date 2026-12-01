"""PIL-only visual debugging helpers for GUI action trajectories."""

from __future__ import annotations

from collections.abc import Sequence
from os import PathLike
from pathlib import Path

from PIL import Image, ImageDraw

from lab.bodies.gui_act.gui_act import GROUNDING_ACTIONS, Action

_GROUNDING_COLOR = "#ff8c00"
_CONTROL_COLOR = "#1976d2"
_PARSE_FAIL_COLOR = "#c62828"
_TEXT_COLOR = "#ffffff"
_LINE_WIDTH = 3
_PADDING = 4


def _draw_banner(
    image: Image.Image,
    text: str,
    color: str,
    *,
    xy: tuple[int, int] = (0, 0),
) -> None:
    """Draw a compact, readable label with a solid background."""
    draw = ImageDraw.Draw(image)
    left, top, right, bottom = draw.textbbox(xy, text)
    background = (
        max(0, left - _PADDING),
        max(0, top - _PADDING),
        min(image.width, right + _PADDING),
        min(image.height, bottom + _PADDING),
    )
    draw.rectangle(background, fill=color)
    draw.text((background[0] + _PADDING, background[1] + _PADDING), text, fill=_TEXT_COLOR)


def overlay_action(
    image: Image.Image,
    action: Action,
    label: str = "",
) -> Image.Image:
    """Return a copy of ``image`` annotated with one GUI action.

    Grounding actions use orange and control actions use blue. Actions without
    a bounding box are represented by a banner, so control actions and keys are
    still visible in an annotated trajectory.
    """
    annotated = image.copy()
    color = _GROUNDING_COLOR if action.type in GROUNDING_ACTIONS else _CONTROL_COLOR
    text = f"{label}: {action.type}" if label else action.type

    if action.target_bbox is None:
        _draw_banner(annotated, text, color)
        return annotated

    x1, y1, x2, y2 = action.target_bbox
    left, right = sorted((x1, x2))
    top, bottom = sorted((y1, y2))
    draw = ImageDraw.Draw(annotated)
    draw.rectangle((left, top, right, bottom), outline=color, width=_LINE_WIDTH)
    label_y = max(0, top - 16)
    _draw_banner(annotated, text, color, xy=(max(0, left), label_y))
    return annotated


def _overlay_parse_failure(image: Image.Image, step: int) -> Image.Image:
    annotated = image.copy()
    _draw_banner(annotated, f"step {step}: PARSE-FAIL", _PARSE_FAIL_COLOR)
    return annotated


def overlay_trajectory(
    image_paths: Sequence[str | PathLike[str]],
    actions: Sequence[Action | None],
) -> list[Image.Image]:
    """Load and annotate a screenshot for every action trajectory step."""
    if len(image_paths) != len(actions):
        raise ValueError("image_paths and actions must contain the same number of steps")

    annotated: list[Image.Image] = []
    for step, (image_path, action) in enumerate(zip(image_paths, actions, strict=True)):
        with Image.open(image_path) as source:
            image = source.convert("RGB")
        if action is None:
            annotated.append(_overlay_parse_failure(image, step))
        else:
            annotated.append(overlay_action(image, action, label=f"step {step}"))
    return annotated


def save_annotated(image: Image.Image, output_path: str | PathLike[str]) -> Path:
    """Save an annotated image, creating its output directory if necessary."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path


__all__ = ["overlay_action", "overlay_trajectory", "save_annotated"]
