"""Online AndroidWorld/OSWorld trajectory-evaluation integration for gui_act.

The offline half (:mod:`lab.bodies.gui_act.trajectory_eval`) scores a recorded
action sequence *after the fact*. This module is the **online** half: it drives
:func:`lab.bodies.gui_act.gui_act` over a live (or replayed) task, records the
emitted :class:`~lab.bodies.gui_act.gui_act.Action` sequence plus a per-step
task-success signal, then feeds the sequence to
:func:`~lab.bodies.gui_act.trajectory_eval.evaluate_trajectory` to produce
per-episode metrics, and aggregates across episodes into an
AndroidWorld/OSWorld-style report (completion rate, invalid-action rate,
recovery efficiency, task-success rate — partitioned by task).

Two episode sources are provided:

* :class:`ReplayEpisodeSource` — reads recorded trajectories (Action + success
  flags) from JSONL. Fully deterministic, needs no emulator; this is the tested
  path and the one an offline-analysis / regression sweep uses.
* :class:`AndroidWorldEpisodeSource` — wires the real AndroidWorld runner via
  :func:`lab.bodies.gui_act.androidworld_agent.make_androidworld_agent`. Its
  constructor performs an availability check (dataset present + ``android_world``
  importable + a live ``env`` supplied) and raises
  :class:`EmulatorUnavailableError` immediately if any is missing — it never
  blocks or hangs waiting on an absent emulator.

Both sources yield :class:`RecordedEpisode` objects, so downstream reporting is
identical whether the trajectory came from a live emulator run or a replay file.

The live-emulator path (:class:`AndroidWorldEpisodeSource.iter_episodes`) is
written against the upstream contract but is NOT exercised in a GPU-less /
emulator-less session; it is gated behind the availability check.

Pre-reg lineage: ``docs/exp/EXP-050-gui-owl-deploy-smoke.md`` (Codex EXPANSIONS #8).
"""

from __future__ import annotations

import importlib.util
import json
import os
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast, runtime_checkable

from lab.bodies.gui_act.gui_act import (
    VALID_ACTIONS,
    Action,
    ActionType,
    is_terminal,
)
from lab.bodies.gui_act.trajectory_eval import TrajectoryMetrics, evaluate_trajectory

if TYPE_CHECKING:
    from collections.abc import Callable


# Canonical AndroidWorld checkout (referenced by androidworld_agent.py).
# Derived from the re-rootable data_home setting (default /data/lab) rather than a
# hardcoded literal; overridable via LAB_ANDROIDWORLD_DIR.
def _androidworld_dataset_dir() -> Path:
    override = os.environ.get("LAB_ANDROIDWORLD_DIR")
    if override:
        return Path(override)
    from lab.core.settings import get_settings

    return get_settings().data_home / "datasets" / "androidworld"


ANDROIDWORLD_DATASET_DIR = _androidworld_dataset_dir()

# Default step ceiling for a live episode, mirroring AndroidWorld's
# ``run_episode(max_n_steps=...)`` convention (upstream default 10; we allow a
# roomier default so recovery loops are observable before truncation).
DEFAULT_MAX_STEPS = 30

# A step seam: given the 0-based step index, return the emitted action (``None``
# on a failed parse, matching the offline evaluator's null-step convention) and
# the ground-truth per-step task-success signal (``None`` when unknown). Raise
# ``StopIteration`` to signal the episode's action stream is exhausted.
if TYPE_CHECKING:
    StepFn = Callable[[int], "tuple[Action | None, bool | None]"]


class EmulatorUnavailableError(RuntimeError):
    """Raised when the live AndroidWorld emulator path cannot be wired.

    Carries a human-readable reason (missing dataset, un-importable
    ``android_world``, or no live ``env``) so a caller can decide to fall back
    to :class:`ReplayEpisodeSource` rather than hang on an absent emulator.
    """


# --------------------------------------------------------------------------
# Recorded-episode model + recorder seam.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RecordedEpisode:
    """One episode's captured trajectory.

    ``actions`` follows the offline-evaluator convention: a ``None`` entry is a
    step whose model output failed to parse. ``step_success`` is the per-step
    ground-truth signal (``None`` when unknown at that step). ``task_success`` is
    the final episode outcome (AndroidWorld/OSWorld ``is_successful``).
    """

    task_id: str
    actions: tuple[Action | None, ...]
    step_success: tuple[bool | None, ...]
    task_success: bool | None


@dataclass
class TrajectoryRecorder:
    """Mutable accumulator for a single episode's steps.

    Drive it via :func:`run_episode`, or call :meth:`record` directly from a
    custom loop and :meth:`finalize` to seal the :class:`RecordedEpisode`.
    """

    task_id: str
    actions: list[Action | None] = field(default_factory=list)
    step_success: list[bool | None] = field(default_factory=list)

    def record(self, action: Action | None, success: bool | None = None) -> None:
        """Append one step's emitted action and per-step success signal."""
        self.actions.append(action)
        self.step_success.append(success)

    def finalize(self, task_success: bool | None = None) -> RecordedEpisode:
        """Seal the episode.

        If ``task_success`` is given (including ``False``) it is authoritative;
        otherwise the outcome is derived from the last non-``None`` per-step
        signal (mirroring AndroidWorld, where the terminal step's
        ``is_successful`` is the episode verdict).
        """
        resolved = task_success
        if resolved is None:
            for signal in reversed(self.step_success):
                if signal is not None:
                    resolved = signal
                    break
        return RecordedEpisode(
            task_id=self.task_id,
            actions=tuple(self.actions),
            step_success=tuple(self.step_success),
            task_success=resolved,
        )


def run_episode(
    step_fn: StepFn,
    *,
    task_id: str,
    max_steps: int = DEFAULT_MAX_STEPS,
    task_success: bool | None = None,
) -> RecordedEpisode:
    """Drive one episode through ``step_fn`` and record its trajectory.

    Steps until a terminal ``complete`` action is emitted, ``step_fn`` raises
    ``StopIteration`` (stream exhausted), or ``max_steps`` is reached — mirroring
    AndroidWorld ``episode_runner.run_episode`` semantics. The emitted action
    sequence + per-step success signals are captured and sealed into a
    :class:`RecordedEpisode`.

    Args:
        step_fn: The per-step seam (see :data:`StepFn`).
        task_id: Identifier used to partition the aggregate report.
        max_steps: Hard ceiling on steps.
        task_success: Authoritative episode outcome; when ``None`` it is derived
            from the last known per-step signal at finalize time.
    """
    recorder = TrajectoryRecorder(task_id=task_id)
    for i in range(max_steps):
        try:
            action, success = step_fn(i)
        except StopIteration:
            break
        recorder.record(action, success)
        if action is not None and is_terminal(action):
            break
    return recorder.finalize(task_success=task_success)


# --------------------------------------------------------------------------
# Episode-source protocol.
# --------------------------------------------------------------------------


@runtime_checkable
class EpisodeSource(Protocol):
    """A source of recorded episodes (live emulator run or replay file)."""

    def iter_episodes(self) -> Iterator[RecordedEpisode]:
        """Yield each episode's captured trajectory."""
        ...


# --------------------------------------------------------------------------
# Action (de)serialization for the replay path.
# --------------------------------------------------------------------------


def _coerce_bbox(raw: object) -> tuple[int, int, int, int] | None:
    if raw is None:
        return None
    if (
        isinstance(raw, list | tuple)
        and len(raw) == 4
        and all(isinstance(v, int | float) and not isinstance(v, bool) for v in raw)
    ):
        vals = cast("Sequence[float]", raw)
        return (int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3]))
    raise ValueError(f"target_bbox must be a 4-number list or null, got {raw!r}")


def action_from_obj(obj: Mapping[str, Any] | None) -> Action | None:
    """Rebuild an :class:`Action` from a plain dict, or ``None`` for a null step.

    ``None`` (or an object flagged ``{"invalid": true}``) reconstructs the
    failed-parse step the offline evaluator counts toward ``invalid_action_rate``.
    """
    if obj is None:
        return None
    if obj.get("invalid") is True:
        return None
    raw_type = obj.get("type")
    if raw_type not in VALID_ACTIONS:
        raise ValueError(f"unknown action type {raw_type!r}")
    bbox = _coerce_bbox(obj.get("target_bbox"))
    args_raw = obj.get("args") or {}
    if not isinstance(args_raw, dict):
        raise ValueError(f"args must be a dict, got {type(args_raw).__name__}")
    return Action(
        type=cast("ActionType", raw_type),
        target_bbox=bbox,
        args=dict(args_raw),
    )


def _coerce_success(raw: object) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    raise ValueError(f"success flag must be a bool or null, got {raw!r}")


def _steps_from_record(obj: Mapping[str, Any]) -> list[tuple[Action | None, bool | None]]:
    """Parse a JSONL record into a per-step ``(action, success)`` list.

    Two on-disk shapes are accepted:

    * ``{"steps": [{"action": {...}|null, "success": bool|null}, ...]}`` — the
      canonical form with a per-step success signal.
    * ``{"actions": [{...}|null, ...]}`` — a shorthand without per-step signals.
    """
    steps_raw = obj.get("steps")
    if steps_raw is not None:
        if not isinstance(steps_raw, list):
            raise ValueError("'steps' must be a list")
        out: list[tuple[Action | None, bool | None]] = []
        for step in steps_raw:
            if not isinstance(step, dict):
                raise ValueError(f"each step must be an object, got {type(step).__name__}")
            action = action_from_obj(step.get("action"))
            success = _coerce_success(step.get("success"))
            out.append((action, success))
        return out
    actions_raw = obj.get("actions")
    if actions_raw is not None:
        if not isinstance(actions_raw, list):
            raise ValueError("'actions' must be a list")
        return [(action_from_obj(a), None) for a in actions_raw]
    raise ValueError("record must carry either 'steps' or 'actions'")


# --------------------------------------------------------------------------
# ReplayEpisodeSource — deterministic, emulator-free.
# --------------------------------------------------------------------------


class ReplayEpisodeSource:
    """Replay recorded trajectories from a JSONL file — no emulator required.

    Each line is one episode::

        {"task_id": "clock.timer", "task_success": true,
         "steps": [
             {"action": {"type": "click", "target_bbox": [1,2,3,4], "args": {}}, "success": false},
             {"action": null, "success": false},
             {"action": {"type": "complete", "target_bbox": null, "args": {}}, "success": true}
         ]}

    A ``null`` action is a failed-parse step (counts toward invalid-action rate).
    ``task_success`` is optional; when omitted it is derived from the last known
    per-step ``success``. The shorthand ``{"actions": [...]}`` form (no per-step
    signals) is also accepted.
    """

    def __init__(self, path: str | Path, *, max_steps: int = DEFAULT_MAX_STEPS) -> None:
        self.path = Path(path)
        self.max_steps = max_steps

    @classmethod
    def from_episodes(
        cls,
        episodes: Iterable[Mapping[str, Any]],
        dest: str | Path,
        *,
        max_steps: int = DEFAULT_MAX_STEPS,
    ) -> ReplayEpisodeSource:
        """Write ``episodes`` (record dicts) to ``dest`` as JSONL and return a source."""
        dest_path = Path(dest)
        with dest_path.open("w", encoding="utf-8") as fh:
            for record in episodes:
                fh.write(json.dumps(record) + "\n")
        return cls(dest_path, max_steps=max_steps)

    def iter_episodes(self) -> Iterator[RecordedEpisode]:
        with self.path.open(encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    obj = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{self.path}:{lineno}: invalid JSON: {exc}") from exc
                if not isinstance(obj, dict):
                    raise ValueError(f"{self.path}:{lineno}: record must be a JSON object")
                yield self._episode_from_obj(obj)

    def _episode_from_obj(self, obj: Mapping[str, Any]) -> RecordedEpisode:
        task_id = str(obj.get("task_id", "unknown"))
        explicit_success = _coerce_success(obj.get("task_success"))
        parsed = _steps_from_record(obj)

        def step_fn(i: int) -> tuple[Action | None, bool | None]:
            if i >= len(parsed):
                raise StopIteration
            return parsed[i]

        return run_episode(
            step_fn,
            task_id=task_id,
            max_steps=max(len(parsed), 1),
            task_success=explicit_success,
        )


# --------------------------------------------------------------------------
# AndroidWorldEpisodeSource — real runner, gated behind availability.
# --------------------------------------------------------------------------


def check_androidworld_available(
    *,
    dataset_dir: Path = ANDROIDWORLD_DATASET_DIR,
    env: object | None = None,
) -> tuple[bool, str]:
    """Report whether the live AndroidWorld path can be wired, with a reason.

    Checks, in order: the dataset checkout exists, ``android_world`` is
    importable in the current interpreter, and a live ``env`` was supplied.
    Returns ``(True, "")`` only when all hold. Never imports heavy modules and
    never touches the emulator — a pure, fast, non-blocking probe.
    """
    if not dataset_dir.exists():
        return False, f"AndroidWorld dataset not found at {dataset_dir}"
    # `android_world` is only importable when the dataset checkout is on
    # sys.path (i.e. running inside the androidworld venv/container). find_spec
    # is non-executing and cannot hang.
    try:
        spec = importlib.util.find_spec("android_world")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return (
            False,
            "android_world is not importable in this interpreter "
            "(run inside the androidworld venv/container to enable the live path)",
        )
    if env is None:
        return (
            False,
            "no live Android emulator env supplied (emulator not available in this session)",
        )
    return True, ""


class AndroidWorldEpisodeSource:
    """Drive the real AndroidWorld runner over a set of tasks.

    Construction fails fast with :class:`EmulatorUnavailableError` unless the
    dataset is present, ``android_world`` is importable, and a live ``env``
    (an ``android_world.env.interface.AsyncEnv``) is supplied. In a GPU-less /
    emulator-less session this raises at construction and never blocks.

    The ``tasks`` argument is a sequence of ``(task_id, goal, success_fn)``
    triples, where ``success_fn(env) -> bool`` reports the task's ground-truth
    success (typically ``lambda env: task.is_successful(env) == 1``).

    NOTE: :meth:`iter_episodes` is written against the upstream contract but is
    not exercised without a live emulator; it is gated behind the constructor's
    availability check.
    """

    def __init__(
        self,
        env: object,
        tasks: Sequence[tuple[str, str, Callable[[object], bool]]],
        *,
        model: str = "gui-owl-7b-bf16",
        seed: int = 0,
        max_steps: int = DEFAULT_MAX_STEPS,
        dataset_dir: Path = ANDROIDWORLD_DATASET_DIR,
    ) -> None:
        available, reason = check_androidworld_available(dataset_dir=dataset_dir, env=env)
        if not available:
            raise EmulatorUnavailableError(reason)
        self.env = env
        self.tasks = list(tasks)
        self.model = model
        self.seed = seed
        self.max_steps = max_steps

    def iter_episodes(self) -> Iterator[RecordedEpisode]:
        """Run each task on the live emulator and yield its recorded trajectory.

        Real-emulator path — not exercised in an emulator-less session.
        """
        from lab.bodies.gui_act.androidworld_agent import make_androidworld_agent

        for task_id, goal, success_fn in self.tasks:
            agent = make_androidworld_agent(self.env, model=self.model, seed=self.seed)
            agent.reset(go_home=True)

            def step_fn(
                _i: int,
                _agent: Any = agent,
                _goal: str = goal,
                _success_fn: Callable[[object], bool] = success_fn,
            ) -> tuple[Action | None, bool | None]:
                result = _agent.step(_goal)
                action = _action_from_step_data(result.data)
                try:
                    success: bool | None = _success_fn(self.env)
                except Exception:  # a flaky success checker must not kill the run
                    success = None
                if result.done:
                    # Record this step, then let run_episode stop on the terminal
                    # action if one was emitted; otherwise mark exhaustion next call.
                    return action, success
                return action, success

            yield run_episode(step_fn, task_id=task_id, max_steps=self.max_steps)


def _action_from_step_data(data: Mapping[str, Any]) -> Action | None:
    """Reconstruct an :class:`Action` from an AndroidWorld step's ``result.data``.

    ``make_androidworld_agent`` stores ``gui_act_action_type`` and
    ``gui_act_target_bbox`` on each step; a missing/unknown type reconstructs a
    ``None`` (invalid) step, matching the offline evaluator's convention.
    """
    raw_type = data.get("gui_act_action_type")
    if raw_type not in VALID_ACTIONS:
        return None
    bbox_raw = data.get("gui_act_target_bbox")
    try:
        bbox = _coerce_bbox(bbox_raw)
    except ValueError:
        bbox = None
    return Action(type=cast("ActionType", raw_type), target_bbox=bbox, args={})


# --------------------------------------------------------------------------
# Reporting.
# --------------------------------------------------------------------------


def _episode_metrics(episode: RecordedEpisode) -> TrajectoryMetrics:
    return evaluate_trajectory(episode.actions, task_success=episode.task_success)


def episode_report(episode: RecordedEpisode) -> dict[str, Any]:
    """Per-episode metrics dict (offline metrics + task id + outcome)."""
    m = _episode_metrics(episode)
    return {
        "task_id": episode.task_id,
        "n_steps": m.n_steps,
        "n_valid": m.n_valid,
        "n_invalid": m.n_invalid,
        "invalid_action_rate": m.invalid_action_rate,
        "completion_signalled": m.completion_signalled,
        "recovery_actions": m.recovery_actions,
        "recovery_efficiency": m.recovery_efficiency,
        "task_success": m.task_success,
    }


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _summarize(metrics: Sequence[TrajectoryMetrics]) -> dict[str, Any]:
    """Aggregate a group of episode metrics into AndroidWorld/OSWorld-style rates."""
    n = len(metrics)
    known_success = [m.task_success for m in metrics if m.task_success is not None]
    total_steps = sum(m.n_steps for m in metrics)
    total_invalid = sum(m.n_invalid for m in metrics)
    return {
        "n_episodes": n,
        # Macro completion rate: fraction of episodes that signalled `complete`.
        "completion_rate": _mean([1.0 if m.completion_signalled else 0.0 for m in metrics]),
        # Macro invalid-action rate: mean of per-episode rates.
        "invalid_action_rate": _mean([m.invalid_action_rate for m in metrics]),
        # Micro invalid-action rate: total invalid steps / total steps.
        "invalid_action_rate_micro": (total_invalid / total_steps) if total_steps else 0.0,
        "recovery_efficiency": _mean([m.recovery_efficiency for m in metrics]),
        "total_recovery_actions": sum(m.recovery_actions for m in metrics),
        # AndroidWorld/OSWorld headline: fraction of episodes with a known-True
        # outcome, over episodes with a known outcome. None when no ground truth.
        "task_success_rate": (
            _mean([1.0 if s else 0.0 for s in known_success]) if known_success else None
        ),
        "n_with_known_success": len(known_success),
    }


def aggregate_report(episodes: Iterable[RecordedEpisode]) -> dict[str, Any]:
    """Aggregate per-episode metrics into an overall + per-task report.

    Returns a dict with ``overall`` (completion rate, macro/micro invalid-action
    rate, recovery efficiency, task-success rate) and ``by_task`` (the same
    summary computed per ``task_id``), plus the per-episode rows under
    ``episodes`` for drill-down.
    """
    eps = list(episodes)
    metrics = [_episode_metrics(e) for e in eps]

    by_task: dict[str, list[TrajectoryMetrics]] = {}
    for episode, m in zip(eps, metrics, strict=True):
        by_task.setdefault(episode.task_id, []).append(m)

    return {
        "n_episodes": len(eps),
        "overall": _summarize(metrics),
        "by_task": {task_id: _summarize(group) for task_id, group in sorted(by_task.items())},
        "episodes": [episode_report(e) for e in eps],
    }


__all__ = [
    "ANDROIDWORLD_DATASET_DIR",
    "DEFAULT_MAX_STEPS",
    "AndroidWorldEpisodeSource",
    "EmulatorUnavailableError",
    "EpisodeSource",
    "RecordedEpisode",
    "ReplayEpisodeSource",
    "TrajectoryRecorder",
    "action_from_obj",
    "aggregate_report",
    "check_androidworld_available",
    "episode_report",
    "run_episode",
]
