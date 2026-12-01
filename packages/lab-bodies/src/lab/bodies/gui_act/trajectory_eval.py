"""AndroidWorld/OSWorld-style trajectory metrics over GUI action sequences (Codex EXPANSIONS).

Operates on a recorded sequence of parsed :class:`~lab.bodies.gui_act.gui_act.Action`
objects (and the null entries a failed parse produces), so it runs WITHOUT a live
emulator — it scores what the agent *emitted*, complementing an online
task-success signal rather than replacing it.

Metrics (all derivable from the sequence alone):

* **completion_signalled** — did the agent emit a terminal ``complete`` action?
* **invalid_action_rate** — fraction of steps that failed to parse (``None`` entries).
* **recovery_actions** / **recovery_efficiency** — ``navigate_back`` steps are the
  agent's structured-recovery move; efficiency is the share of recovery steps
  that were followed by a non-recovery, valid action (i.e. recovery that led back
  to progress rather than a back-button loop).

``task_success`` (the ground-truth online signal, when available) is carried
through untouched so callers can join emitted-behavior metrics to real outcomes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from lab.bodies.gui_act.gui_act import Action


@dataclass(frozen=True)
class TrajectoryMetrics:
    n_steps: int
    n_valid: int
    n_invalid: int
    invalid_action_rate: float
    completion_signalled: bool
    recovery_actions: int
    recovery_efficiency: float
    task_success: bool | None = None


def evaluate_trajectory(
    actions: Sequence[Action | None],
    *,
    task_success: bool | None = None,
) -> TrajectoryMetrics:
    """Score a recorded action sequence. ``None`` entries are failed-parse steps."""
    n = len(actions)
    n_invalid = sum(1 for a in actions if a is None)
    n_valid = n - n_invalid
    completion = any(a is not None and a.type == "complete" for a in actions)

    recovery_idx = [i for i, a in enumerate(actions) if a is not None and a.type == "navigate_back"]
    productive = 0
    for i in recovery_idx:
        # Look ahead for the next valid action; recovery is "efficient" if the
        # agent then did something other than another back-navigation.
        nxt = next((a for a in actions[i + 1 :] if a is not None), None)
        if nxt is not None and nxt.type != "navigate_back":
            productive += 1
    recovery_efficiency = (productive / len(recovery_idx)) if recovery_idx else 1.0

    return TrajectoryMetrics(
        n_steps=n,
        n_valid=n_valid,
        n_invalid=n_invalid,
        invalid_action_rate=(n_invalid / n) if n else 0.0,
        completion_signalled=completion,
        recovery_actions=len(recovery_idx),
        recovery_efficiency=recovery_efficiency,
        task_success=task_success,
    )


__all__ = ["TrajectoryMetrics", "evaluate_trajectory"]
