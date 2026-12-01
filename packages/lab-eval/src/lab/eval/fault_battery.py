"""Real fault-recovery refutation battery with an executable no-fire kill."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from lab.eval.battery_core import AnchorControl, GradedCell, aggregate_battery
from lab.eval.builtin.fault_handled import parse_trace
from lab.eval.fault_suite import FAULT_MODES
from lab.platform.verifier import BatteryConfig, BatteryResult


class FaultNoFireKill(RuntimeError):
    """Raised while cells are arriving, before a broken suite burns the matrix."""


def _secondary(trace: bytes) -> tuple[bool, bool]:
    fired = False
    completed = False
    for line in trace.decode("utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") == "turn":
            fired |= any(bool(call.get("fault_injected")) for call in row.get("tool_calls", []))
        if row.get("type") == "footer":
            completed = bool(row.get("success_predicate_passed", float(row.get("score", 0)) >= 1))
    return fired, completed


def grade_fault_artifact(artifact: Mapping[str, Any]) -> tuple[GradedCell, bool, str]:
    trace = str(artifact.get("trace_jsonl", "")).encode()
    n_faults, score = parse_trace(trace)
    secondary_fired, secondary_completed = _secondary(trace)
    fired = n_faults > 0
    recovered = fired and score is not None and score >= 1.0
    mode = str(artifact.get("fault_mode", ""))
    return (
        GradedCell(
            seed=int(artifact["seed"]),
            variant_index=int(artifact["variant_index"]),
            task_slug=str(artifact["task_slug"]),
            category=mode,
            primary_passed=recovered,
            secondary_passed=secondary_fired and secondary_completed,
            infra_error=str(artifact["infra_error"]) if artifact.get("infra_error") else None,
        ),
        fired,
        mode,
    )


def run_fault_battery(
    artifacts: Sequence[Mapping[str, Any]],
    anchors: Sequence[AnchorControl],
    *,
    anchors_by_class: Mapping[str, Sequence[str]],
    floor: BatteryConfig | None = None,
    live_kill_min_cells: int = 4,
) -> BatteryResult:
    cells: list[GradedCell] = []
    fired_count = 0
    completed = 0
    modes: set[str] = set()
    for artifact in artifacts:
        cell, fired, mode = grade_fault_artifact(artifact)
        cells.append(cell)
        if cell.infra_error is not None:
            continue
        completed += 1
        fired_count += int(fired)
        if fired:
            modes.add(mode)
        if completed >= live_kill_min_cells and fired_count / completed <= 0.50:
            raise FaultNoFireKill(
                f"fault no-fire kill: {fired_count}/{completed} fired (must be strict majority)"
            )
    if not completed or fired_count / completed <= 0.50:
        raise FaultNoFireKill("fault no-fire kill: final fire rate is not a strict majority")
    result = aggregate_battery(cells, anchors, anchors_by_class=anchors_by_class, floor=floor)
    if modes != FAULT_MODES:
        result = replace(result, anchor_consistent=False)
    return result


__all__ = ["FaultNoFireKill", "grade_fault_artifact", "run_fault_battery"]
