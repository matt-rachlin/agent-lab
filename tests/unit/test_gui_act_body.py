"""Unit tests for lab.bodies.gui_act.

These tests do NOT load the 16 GB GUI-Owl-7B weights — they cover the
parser surface and the BODY_VERIFICATION registry round-trip. The
end-to-end load + inference is the EXP-050 bf16 fit smoke at
``scripts/exp050_vram_fit_smoke.py``.
"""

from __future__ import annotations

import json

import pytest

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.bodies.gui_act import Action, gui_act
from lab.bodies.gui_act.gui_act import _parse_action
from lab.platform.body_metadata import BodyVerification


def test_gui_act_registered_as_required() -> None:
    """ADR-014 amendment 2026-06-18: gui_act must declare REQUIRED verification.

    gui_act emits actions that can change real system state (clicks, types,
    swipes, key presses) — there's no plausible posture other than REQUIRED.
    EXP-050's H3 smoke gate checks that the body's audit record round-trips
    the verifier_stage declaration; this test gates the declaration itself.
    """
    meta = BODY_VERIFICATION["gui_act"]
    assert meta.verification == BodyVerification.REQUIRED, (
        f"gui_act must be REQUIRED; got {meta.verification}"
    )


def test_parse_action_click() -> None:
    text = '{"type": "click", "target_bbox": [100, 200, 150, 250], "args": {}}'
    action = _parse_action(text)
    assert action.type == "click"
    assert action.target_bbox == (100, 200, 150, 250)
    assert action.args == {}


def test_parse_action_type_with_text() -> None:
    text = json.dumps(
        {
            "type": "type",
            "target_bbox": [50, 100, 200, 150],
            "args": {"text": "hello world"},
        }
    )
    action = _parse_action(text)
    assert action.type == "type"
    assert action.args == {"text": "hello world"}


def test_parse_action_key_null_bbox() -> None:
    text = '{"type": "key", "target_bbox": null, "args": {"key": "enter"}}'
    action = _parse_action(text)
    assert action.type == "key"
    assert action.target_bbox is None
    assert action.args == {"key": "enter"}


def test_parse_action_swipe_with_end_bbox() -> None:
    text = json.dumps(
        {
            "type": "swipe",
            "target_bbox": [100, 600, 200, 700],
            "args": {"end_bbox": [100, 100, 200, 200]},
        }
    )
    action = _parse_action(text)
    assert action.type == "swipe"
    assert action.args["end_bbox"] == [100, 100, 200, 200]


def test_parse_action_strips_chat_chrome() -> None:
    text = (
        'Here is the action:\n\n{"type": "click", '
        '"target_bbox": [10, 20, 30, 40], "args": {}}\n\nLet me know if...'
    )
    action = _parse_action(text)
    assert action.type == "click"


def test_parse_action_rejects_unknown_type() -> None:
    text = '{"type": "scroll", "target_bbox": null, "args": {}}'
    with pytest.raises(ValueError, match="unknown action type"):
        _parse_action(text)


def test_parse_action_rejects_no_json() -> None:
    with pytest.raises(ValueError, match="no JSON object"):
        _parse_action("I think you should click the button")


def test_parse_action_rejects_malformed_bbox() -> None:
    text = '{"type": "click", "target_bbox": [10, 20], "args": {}}'
    with pytest.raises(ValueError, match="target_bbox must be 4-int list"):
        _parse_action(text)


def test_action_dataclass_frozen() -> None:
    a = Action(type="click", target_bbox=(0, 0, 10, 10), args={})
    with pytest.raises(AttributeError):
        a.type = "type"  # type: ignore[misc]


def test_gui_act_rejects_unsupported_model() -> None:
    """Forward-looking ``model`` arg only supports ``gui-owl-7b-bf16`` at this commit."""
    from pathlib import Path

    with pytest.raises(ValueError, match="only model='gui-owl-7b-bf16'"):
        gui_act(
            screenshot_path=Path("/dev/null"),  # never reached — raises before
            instruction="x",
            model="mobile-agent-v3",
        )
