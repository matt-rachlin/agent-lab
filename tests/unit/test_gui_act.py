"""Unit tests for :mod:`lab.bodies.gui_act`.

The body has grown past its skeleton: :func:`gui_act` now wires GUI-Owl-7B
lazily and parses the model's JSON into an :class:`Action`. These tests cover
the parts that need neither the weights nor torch/PIL:

1. :class:`Action` frozen-dataclass shape (click with bbox, key with none).
2. The cheap guard paths in :func:`gui_act` that fire *before* any model or
   image load — unsupported ``model`` (ValueError) and a missing screenshot
   (FileNotFoundError).
3. The response parser: :func:`_parse_action` / :func:`_balanced_json_objects`
   — the drift-prone surface where format changes bite.

No LLM call, no weights load, no CUDA.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.bodies.gui_act import Action, gui_act
from lab.bodies.gui_act.gui_act import _balanced_json_objects, _parse_action

# ---------------------------------------------------------------------------
# Action dataclass shape.
# ---------------------------------------------------------------------------


def test_action_dataclass_shape() -> None:
    action = Action(
        type="click",
        target_bbox=(10, 20, 100, 200),
        args={},
    )
    assert action.type == "click"
    assert action.target_bbox == (10, 20, 100, 200)
    assert action.args == {}


def test_action_supports_none_bbox_for_key_press() -> None:
    action = Action(
        type="key",
        target_bbox=None,
        args={"key": "enter"},
    )
    assert action.target_bbox is None
    assert action.args["key"] == "enter"


# ---------------------------------------------------------------------------
# gui_act guard paths — these fire before the model / image load.
# ---------------------------------------------------------------------------


def test_gui_act_rejects_unsupported_model() -> None:
    """Only ``gui-owl-7b-bf16`` is wired at this commit; other handles raise
    ValueError before any weights are touched."""
    with pytest.raises(ValueError, match="gui-owl-7b-bf16"):
        gui_act(
            screenshot_path=Path("/tmp/whatever.png"),
            instruction="open the calculator",
            model="some-other-model",
        )


def test_gui_act_raises_file_not_found_for_missing_screenshot() -> None:
    """A missing screenshot fails fast (FileNotFoundError) before the lazy
    model load — so the check is exercisable without GPU/weights."""
    with pytest.raises(FileNotFoundError, match="screenshot not found"):
        gui_act(
            screenshot_path=Path("/tmp/does-not-exist-gui-act.png"),
            instruction="open the calculator",
        )


# ---------------------------------------------------------------------------
# _balanced_json_objects — brace-balanced span extraction.
# ---------------------------------------------------------------------------


def test_balanced_json_objects_handles_nesting() -> None:
    spans = _balanced_json_objects('prefix {"a": {"b": 1}} suffix')
    assert spans == ['{"a": {"b": 1}}']


def test_balanced_json_objects_ignores_braces_in_strings() -> None:
    spans = _balanced_json_objects('{"note": "a } brace in a string"}')
    assert spans == ['{"note": "a } brace in a string"}']


def test_balanced_json_objects_returns_multiple() -> None:
    spans = _balanced_json_objects('{"x": 1} and {"y": 2}')
    assert spans == ['{"x": 1}', '{"y": 2}']


# ---------------------------------------------------------------------------
# _parse_action — the format-drift-prone parser.
# ---------------------------------------------------------------------------


def test_parse_action_click_with_bbox() -> None:
    action = _parse_action('{"type": "click", "target_bbox": [1, 2, 3, 4], "args": {}}')
    assert action.type == "click"
    assert action.target_bbox == (1, 2, 3, 4)
    assert action.args == {}


def test_parse_action_key_with_null_bbox_and_args() -> None:
    action = _parse_action('{"type": "key", "target_bbox": null, "args": {"key": "enter"}}')
    assert action.type == "key"
    assert action.target_bbox is None
    assert action.args == {"key": "enter"}


def test_parse_action_tolerates_markdown_fence_and_prose() -> None:
    raw = (
        "Here is the action:\n```json\n"
        '{"type": "type", "target_bbox": [0, 0, 5, 5], "args": {"text": "hi"}}\n```'
    )
    action = _parse_action(raw)
    assert action.type == "type"
    assert action.target_bbox == (0, 0, 5, 5)
    assert action.args == {"text": "hi"}


def test_parse_action_coerces_float_bbox_to_int() -> None:
    action = _parse_action('{"type": "swipe", "target_bbox": [1.9, 2.1, 3.0, 4.0], "args": {}}')
    assert action.target_bbox == (1, 2, 3, 4)


def test_parse_action_missing_args_defaults_empty() -> None:
    action = _parse_action('{"type": "click", "target_bbox": [1, 2, 3, 4]}')
    assert action.args == {}


def test_parse_action_raises_when_no_json() -> None:
    with pytest.raises(ValueError, match="no JSON object"):
        _parse_action("the model refused to emit JSON")


def test_parse_action_raises_on_unknown_type() -> None:
    with pytest.raises(ValueError, match="unknown action type"):
        _parse_action('{"type": "teleport", "target_bbox": null, "args": {}}')


def test_parse_action_raises_on_malformed_bbox() -> None:
    with pytest.raises(ValueError, match="target_bbox"):
        _parse_action('{"type": "click", "target_bbox": [1, 2, 3], "args": {}}')


def test_parse_action_raises_on_non_dict_args() -> None:
    with pytest.raises(ValueError, match="args must be a dict"):
        _parse_action('{"type": "click", "target_bbox": null, "args": "nope"}')
