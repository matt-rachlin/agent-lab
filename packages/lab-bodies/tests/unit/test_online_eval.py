"""Tests for the online trajectory-evaluation integration (Codex EXPANSIONS #8).

Exercises the emulator-free :class:`ReplayEpisodeSource` end-to-end (synthetic
recorded episodes → aggregate report with expected metrics) and asserts the
live :class:`AndroidWorldEpisodeSource` fails cleanly when no emulator is
available, rather than blocking.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from lab.bodies.gui_act.gui_act import Action
from lab.bodies.gui_act.online_eval import (
    AndroidWorldEpisodeSource,
    EmulatorUnavailableError,
    EpisodeSource,
    RecordedEpisode,
    ReplayEpisodeSource,
    TrajectoryRecorder,
    action_from_obj,
    aggregate_report,
    check_androidworld_available,
    episode_report,
    run_episode,
)

# --------------------------------------------------------------------------
# Fixtures / helpers.
# --------------------------------------------------------------------------


def _click(bbox: tuple[int, int, int, int]) -> dict[str, Any]:
    return {"type": "click", "target_bbox": list(bbox), "args": {}}


def _complete() -> dict[str, Any]:
    return {"type": "complete", "target_bbox": None, "args": {}}


def _back() -> dict[str, Any]:
    return {"type": "navigate_back", "target_bbox": None, "args": {}}


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# Action (de)serialization.
# --------------------------------------------------------------------------


def test_action_from_obj_roundtrip() -> None:
    a = action_from_obj(_click((1, 2, 3, 4)))
    assert a == Action("click", (1, 2, 3, 4), {})


def test_action_from_obj_null_is_invalid_step() -> None:
    assert action_from_obj(None) is None
    assert action_from_obj({"invalid": True}) is None


def test_action_from_obj_unknown_type_rejected() -> None:
    with pytest.raises(ValueError, match="unknown action type"):
        action_from_obj({"type": "teleport", "target_bbox": None, "args": {}})


# --------------------------------------------------------------------------
# Recorder + run_episode seam.
# --------------------------------------------------------------------------


def test_run_episode_stops_at_terminal_complete() -> None:
    steps: list[tuple[Action | None, bool | None]] = [
        (Action("click", (1, 1, 2, 2), {}), None),
        (Action("complete", None, {}), True),
        (Action("click", (5, 5, 6, 6), {}), None),  # must NOT be recorded
    ]

    def step_fn(i: int) -> tuple[Action | None, bool | None]:
        return steps[i]

    ep = run_episode(step_fn, task_id="t", max_steps=10)
    assert len(ep.actions) == 2
    assert ep.actions[-1] == Action("complete", None, {})
    assert ep.task_success is True  # derived from terminal step signal


def test_run_episode_respects_max_steps() -> None:
    def step_fn(_i: int) -> tuple[Action | None, bool | None]:
        return Action("wait", None, {}), None  # never terminal

    ep = run_episode(step_fn, task_id="t", max_steps=3)
    assert len(ep.actions) == 3


def test_run_episode_stops_on_stopiteration() -> None:
    actions: list[Action | None] = [Action("click", (1, 1, 2, 2), {}), None]

    def step_fn(i: int) -> tuple[Action | None, bool | None]:
        if i >= len(actions):
            raise StopIteration
        return actions[i], None

    ep = run_episode(step_fn, task_id="t", max_steps=100)
    assert len(ep.actions) == 2


def test_recorder_explicit_success_overrides_derivation() -> None:
    rec = TrajectoryRecorder(task_id="t")
    rec.record(Action("click", (1, 1, 2, 2), {}), success=True)
    ep = rec.finalize(task_success=False)
    assert ep.task_success is False  # explicit False is authoritative


# --------------------------------------------------------------------------
# ReplayEpisodeSource end-to-end.
# --------------------------------------------------------------------------


def test_replay_source_is_episode_source(tmp_path: Path) -> None:
    path = tmp_path / "eps.jsonl"
    _write_jsonl(path, [{"task_id": "a", "task_success": True, "actions": [_complete()]}])
    src = ReplayEpisodeSource(path)
    assert isinstance(src, EpisodeSource)


def test_replay_source_parses_steps_and_invalid(tmp_path: Path) -> None:
    path = tmp_path / "eps.jsonl"
    _write_jsonl(
        path,
        [
            {
                "task_id": "clock.timer",
                "task_success": True,
                "steps": [
                    {"action": _click((1, 2, 3, 4)), "success": False},
                    {"action": None, "success": False},  # failed-parse step
                    {"action": _complete(), "success": True},
                ],
            }
        ],
    )
    episodes = list(ReplayEpisodeSource(path).iter_episodes())
    assert len(episodes) == 1
    ep = episodes[0]
    assert ep.task_id == "clock.timer"
    assert ep.actions == (Action("click", (1, 2, 3, 4), {}), None, Action("complete", None, {}))
    assert ep.task_success is True

    report = episode_report(ep)
    assert report["n_steps"] == 3
    assert report["n_invalid"] == 1
    assert report["invalid_action_rate"] == pytest.approx(1 / 3)
    assert report["completion_signalled"] is True
    assert report["task_success"] is True


def test_replay_source_derives_success_when_omitted(tmp_path: Path) -> None:
    path = tmp_path / "eps.jsonl"
    _write_jsonl(
        path,
        [
            {
                "task_id": "a",
                "steps": [
                    {"action": _click((1, 1, 2, 2)), "success": False},
                    {"action": _complete(), "success": True},
                ],
            }
        ],
    )
    ep = next(iter(ReplayEpisodeSource(path).iter_episodes()))
    assert ep.task_success is True  # last per-step signal


def test_aggregate_report_end_to_end(tmp_path: Path) -> None:
    path = tmp_path / "eps.jsonl"
    _write_jsonl(
        path,
        [
            # Episode 1: task "alpha" — clean success, no invalid, no recovery.
            {
                "task_id": "alpha",
                "task_success": True,
                "steps": [
                    {"action": _click((1, 1, 2, 2)), "success": False},
                    {"action": _complete(), "success": True},
                ],
            },
            # Episode 2: task "alpha" — one invalid step, failed task, no complete.
            {
                "task_id": "alpha",
                "task_success": False,
                "steps": [
                    {"action": _click((3, 3, 4, 4)), "success": False},
                    {"action": None, "success": False},
                ],
            },
            # Episode 3: task "beta" — recovery loop: back->click (productive), then complete.
            {
                "task_id": "beta",
                "task_success": True,
                "steps": [
                    {"action": _back(), "success": False},
                    {"action": _click((5, 5, 6, 6)), "success": False},
                    {"action": _complete(), "success": True},
                ],
            },
        ],
    )
    report = aggregate_report(ReplayEpisodeSource(path).iter_episodes())

    assert report["n_episodes"] == 3
    overall = report["overall"]
    # 2 of 3 episodes signalled complete.
    assert overall["completion_rate"] == pytest.approx(2 / 3)
    # Macro invalid rate: (0 + 1/2 + 0) / 3.
    assert overall["invalid_action_rate"] == pytest.approx((0 + 0.5 + 0) / 3)
    # Micro invalid rate: 1 invalid of 7 total steps.
    assert overall["invalid_action_rate_micro"] == pytest.approx(1 / 7)
    # 2 of 3 tasks succeeded.
    assert overall["task_success_rate"] == pytest.approx(2 / 3)
    assert overall["n_with_known_success"] == 3
    # Only episode 3 has a recovery action, and it was productive -> efficiency 1.0
    # for that episode; episodes 1 & 2 have no recovery -> efficiency 1.0 each.
    assert overall["recovery_efficiency"] == pytest.approx(1.0)
    assert overall["total_recovery_actions"] == 1

    by_task = report["by_task"]
    assert set(by_task) == {"alpha", "beta"}
    assert by_task["alpha"]["n_episodes"] == 2
    assert by_task["alpha"]["completion_rate"] == pytest.approx(0.5)
    assert by_task["alpha"]["task_success_rate"] == pytest.approx(0.5)
    assert by_task["beta"]["n_episodes"] == 1
    assert by_task["beta"]["task_success_rate"] == pytest.approx(1.0)

    assert len(report["episodes"]) == 3


def test_aggregate_report_unknown_success_is_none() -> None:
    # No task_success anywhere -> task_success_rate is None, not 0.0.
    episodes = [
        RecordedEpisode(
            task_id="x",
            actions=(Action("wait", None, {}),),
            step_success=(None,),
            task_success=None,
        )
    ]
    report = aggregate_report(episodes)
    assert report["overall"]["task_success_rate"] is None
    assert report["overall"]["n_with_known_success"] == 0


def test_from_episodes_writes_and_reads_back(tmp_path: Path) -> None:
    dest = tmp_path / "written.jsonl"
    src = ReplayEpisodeSource.from_episodes(
        [{"task_id": "a", "task_success": True, "actions": [_complete()]}],
        dest,
    )
    episodes = list(src.iter_episodes())
    assert len(episodes) == 1
    assert episodes[0].task_success is True


# --------------------------------------------------------------------------
# AndroidWorldEpisodeSource availability gating.
# --------------------------------------------------------------------------


def test_androidworld_source_raises_without_emulator() -> None:
    # In a GPU-less / emulator-less session this must raise cleanly at
    # construction (never block). Passing a dummy env still fails because
    # android_world is not importable in the lab venv.
    with pytest.raises(EmulatorUnavailableError):
        AndroidWorldEpisodeSource(env=object(), tasks=[])


def test_check_availability_reports_reason_when_env_missing(tmp_path: Path) -> None:
    # Point at an existing dir so the dataset check passes; env=None must still
    # produce a False verdict with a reason (never a hang).
    available, reason = check_androidworld_available(dataset_dir=tmp_path, env=None)
    assert available is False
    assert reason  # non-empty human-readable reason


def test_check_availability_missing_dataset(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    available, reason = check_androidworld_available(dataset_dir=missing, env=object())
    assert available is False
    assert "dataset not found" in reason
