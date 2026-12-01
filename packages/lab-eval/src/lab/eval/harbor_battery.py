"""Harbor battery: official reward checked against verifier/test artifacts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from lab.eval.battery_core import AnchorControl, GradedCell, aggregate_battery
from lab.platform.verifier import BatteryConfig, BatteryResult


def grade_harbor_artifact(artifact: Mapping[str, Any]) -> GradedCell:
    primary = float(artifact.get("reward", 0.0)) >= 1.0
    tests_total = int(artifact.get("tests_total", 0))
    secondary = (
        bool(artifact.get("verifier_passed"))
        and tests_total > 0
        and int(artifact.get("tests_passed", 0)) == tests_total
    )
    return GradedCell(
        seed=int(artifact["seed"]),
        variant_index=int(artifact["variant_index"]),
        task_slug=str(artifact["task_slug"]),
        category=str(artifact.get("category", "terminal")),
        primary_passed=primary,
        secondary_passed=secondary,
        infra_error=str(artifact["infra_error"]) if artifact.get("infra_error") else None,
    )


def run_harbor_battery(
    artifacts: Sequence[Mapping[str, Any]],
    anchors: Sequence[AnchorControl],
    *,
    anchors_by_class: Mapping[str, Sequence[str]],
    floor: BatteryConfig | None = None,
) -> BatteryResult:
    return aggregate_battery(
        [grade_harbor_artifact(a) for a in artifacts],
        anchors,
        anchors_by_class=anchors_by_class,
        floor=floor,
    )


__all__ = ["grade_harbor_artifact", "run_harbor_battery"]
