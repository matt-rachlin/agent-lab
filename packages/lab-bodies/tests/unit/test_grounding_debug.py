"""Tests for GUI action visualization and JSONL recording tools."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageChops

from lab.bodies.gui_act.action_recorder import ActionRecorder, load_recording, to_actions
from lab.bodies.gui_act.grounding_debug import (
    overlay_action,
    overlay_trajectory,
    save_annotated,
)
from lab.bodies.gui_act.gui_act import Action, ActionType


@pytest.mark.parametrize(
    ("action_type", "bbox", "args"),
    [
        ("click", (20, 20, 80, 60), {}),
        ("type", (20, 20, 80, 60), {"text": "hello"}),
        ("swipe", (20, 20, 80, 60), {"end_bbox": [100, 100, 120, 120]}),
        ("key", None, {"key": "enter"}),
        ("complete", None, {}),
        ("wait", None, {"seconds": 1}),
        ("open_app", None, {"app": "Settings"}),
        ("navigate_back", None, {}),
    ],
)
def test_overlay_renders_every_action_class(
    action_type: ActionType,
    bbox: tuple[int, int, int, int] | None,
    args: dict[str, object],
) -> None:
    source = Image.new("RGB", (160, 120), "white")

    annotated = overlay_action(source, Action(action_type, bbox, args), label="example")

    assert annotated is not source
    assert ImageChops.difference(source, annotated).getbbox() is not None
    assert source.getpixel((0, 0)) == (255, 255, 255)


def test_overlay_trajectory_marks_parse_failures(tmp_path: Path) -> None:
    screenshot = tmp_path / "screen.png"
    Image.new("RGB", (160, 120), "white").save(screenshot)

    annotated = overlay_trajectory(
        [screenshot, screenshot],
        [Action("click", (20, 20, 80, 60), {}), None],
    )

    assert len(annotated) == 2
    assert ImageChops.difference(annotated[0], annotated[1]).getbbox() is not None
    output = save_annotated(annotated[1], tmp_path / "nested" / "failure.png")
    assert output.is_file()


def test_action_recorder_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "recordings" / "trajectory.jsonl"
    recorder = ActionRecorder(path)
    expected: list[Action | None] = [
        Action("click", (1, 2, 30, 40), {"button": "left"}),
        Action("complete", None, {"reason": "done"}),
        None,
    ]

    recorder.record(expected[0], screenshot_path=tmp_path / "screen.png", note="first")
    recorder.record(expected[1])
    recorder.record(expected[2], note="model output was invalid")

    records = load_recording(path)
    assert len(records) == 3
    assert records[0]["note"] == "first"
    assert records[0]["screenshot_path"] == str(tmp_path / "screen.png")
    assert to_actions(records) == expected
