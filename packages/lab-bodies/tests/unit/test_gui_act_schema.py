"""Tests for the expanded GUI action schema + trajectory evaluator (Codex EXPANSIONS).

The schema adds control actions (complete / wait / open_app / navigate_back) beyond
the original grounding set; the parser must accept them, reject a bbox on a control
action, and still reject unknown types. The trajectory evaluator scores an emitted
action sequence without a live emulator.
"""

from __future__ import annotations

import pytest

from lab.bodies.gui_act.gui_act import (
    CONTROL_ACTIONS,
    GROUNDING_ACTIONS,
    Action,
    _parse_action,
    is_terminal,
)
from lab.bodies.gui_act.trajectory_eval import evaluate_trajectory


def test_parses_new_control_actions() -> None:
    for t in ("complete", "wait", "open_app", "navigate_back"):
        a = _parse_action(f'{{"type": "{t}", "target_bbox": null, "args": {{}}}}')
        assert a.type == t
        assert a.target_bbox is None


def test_grounding_action_still_parses() -> None:
    a = _parse_action('{"type": "click", "target_bbox": [1, 2, 3, 4], "args": {}}')
    assert a.type == "click"
    assert a.target_bbox == (1, 2, 3, 4)


def test_control_action_with_bbox_rejected() -> None:
    with pytest.raises(ValueError, match="must not carry a target_bbox"):
        _parse_action('{"type": "complete", "target_bbox": [1, 2, 3, 4], "args": {}}')


def test_unknown_action_rejected() -> None:
    with pytest.raises(ValueError, match="unknown action type"):
        _parse_action('{"type": "teleport", "target_bbox": null, "args": {}}')


def test_disjoint_action_sets() -> None:
    assert set(GROUNDING_ACTIONS).isdisjoint(CONTROL_ACTIONS)


def test_is_terminal() -> None:
    assert is_terminal(Action("complete", None, {}))
    assert not is_terminal(Action("click", (1, 2, 3, 4), {}))


def _a(t: str, bbox=None):  # type: ignore[no-untyped-def]
    return Action(t, bbox, {})  # type: ignore[arg-type]


def test_trajectory_metrics_completion_and_invalid_rate() -> None:
    traj = [_a("click", (1, 2, 3, 4)), None, _a("complete")]
    m = evaluate_trajectory(traj, task_success=True)
    assert m.n_steps == 3
    assert m.n_invalid == 1
    assert m.invalid_action_rate == pytest.approx(1 / 3)
    assert m.completion_signalled is True
    assert m.task_success is True


def test_trajectory_recovery_efficiency() -> None:
    # back -> click (productive), back -> back (unproductive)
    traj = [
        _a("navigate_back"),
        _a("click", (1, 1, 2, 2)),
        _a("navigate_back"),
        _a("navigate_back"),
    ]
    m = evaluate_trajectory(traj)
    assert m.recovery_actions == 3
    # only back@0 is followed by a non-back valid action (click); back@2 is
    # followed by back@3, and back@3 has no following action -> 1 of 3 productive.
    assert m.recovery_efficiency == pytest.approx(1 / 3)


def test_trajectory_no_recovery_is_perfect_efficiency() -> None:
    m = evaluate_trajectory([_a("click", (1, 1, 2, 2)), _a("complete")])
    assert m.recovery_actions == 0
    assert m.recovery_efficiency == 1.0
