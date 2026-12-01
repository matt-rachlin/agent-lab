"""Unit tests for lab.analyze.counterfactual (B10 scaffold)."""

from __future__ import annotations

from typing import Any

import pytest

from lab.analyze.counterfactual import (
    diff_pipeline_results,
    replay_remaining_stages,
)
from lab.platform.composition import pipeline


def _make_stages(behaviors: list[Any]) -> list[tuple[str, Any]]:
    """Build named stages from a list of behaviors.

    Each behavior is either a value (stage returns it) or a callable
    (stage applies it to the prev output).
    """
    stages: list[tuple[str, Any]] = []
    for i, b in enumerate(behaviors):
        if callable(b):
            stages.append((f"stage{i}", b))
        else:
            captured = b
            stages.append((f"stage{i}", lambda _x, v=captured: v))
    return stages


def test_replay_from_start_runs_all_stages() -> None:
    stages = _make_stages(["a", lambda x: x + "b", lambda x: x + "c"])
    res = replay_remaining_stages(stages, substitute="z", start_index=0)
    assert res.ok
    # stage0 ignores substitute and returns "a", then +b, +c chain.
    assert res.final_output == "abc"


def test_replay_from_middle_swaps_input() -> None:
    """Swap stage 1's input to 'INJECTED' — stages 1 and 2 reflect that."""
    stages = _make_stages(["original", lambda x: x + "-stage1", lambda x: x + "-stage2"])
    res = replay_remaining_stages(stages, substitute="INJECTED", start_index=1)
    assert res.ok
    assert res.final_output == "INJECTED-stage1-stage2"


def test_replay_at_end_returns_substitute() -> None:
    """start_index == len(stages) means nothing to replay; the substitute
    is the final output."""
    stages = _make_stages(["a", "b", "c"])
    res = replay_remaining_stages(stages, substitute="FINAL", start_index=3)
    assert res.ok
    assert res.final_output == "FINAL"


def test_replay_out_of_range_raises() -> None:
    stages = _make_stages(["a"])
    with pytest.raises(ValueError, match="out of range"):
        replay_remaining_stages(stages, substitute="x", start_index=-1)
    with pytest.raises(ValueError, match="out of range"):
        replay_remaining_stages(stages, substitute="x", start_index=5)


def test_diff_fail_to_ok() -> None:
    """Original fails at stage 1; replay swaps to a value the
    downstream stage accepts → flip = fail_to_ok."""

    def _bad_stage(_x: Any) -> Any:
        raise RuntimeError("downstream sad")

    def _good_stage(x: Any) -> Any:
        if x == "GOOD":
            return "ok"
        raise RuntimeError("downstream sad")

    original_stages = _make_stages(["original", _bad_stage])
    original = pipeline(original_stages)
    replay_stages = _make_stages(["IGNORED", _good_stage])
    replay = replay_remaining_stages(replay_stages, substitute="GOOD", start_index=1)
    d = diff_pipeline_results(original, replay)
    assert d["flip"] == "fail_to_ok"
    assert d["original_error_stage"] == "stage1"
    assert d["replay_ok"]


def test_diff_stayed_fail() -> None:
    """Replay still fails — fault is downstream of the swap."""

    def _always_fail(_x: Any) -> Any:
        raise RuntimeError("downstream always fails")

    original_stages = _make_stages(["original", _always_fail])
    original = pipeline(original_stages)
    replay = replay_remaining_stages(original_stages, substitute="DIFFERENT", start_index=1)
    d = diff_pipeline_results(original, replay)
    assert d["flip"] == "stayed_fail"


def test_diff_stayed_ok() -> None:
    stages = _make_stages(["a", lambda x: x + "b"])
    original = pipeline(stages)
    replay = replay_remaining_stages(stages, substitute="x", start_index=1)
    d = diff_pipeline_results(original, replay)
    assert d["flip"] == "stayed_ok"
