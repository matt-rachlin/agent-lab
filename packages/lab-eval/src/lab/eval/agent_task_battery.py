"""Suite-specific artifact regraders for PBS hard, brutal, RAG, and SQL."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from lab.eval.battery_core import AnchorControl, GradedCell, aggregate_battery
from lab.platform.verifier import BatteryConfig, BatteryResult

FAMILIES = (
    "pbs-agent-hard-v0.1",
    "pbs-agent-brutal-v0.1",
    "pbs-agent-rag-v0.2",
    "pbs-agent-sql-v0.1",
)


def grade_agent_task_artifact(artifact: Mapping[str, Any]) -> GradedCell:
    suite = str(artifact["suite"])
    if suite not in FAMILIES:
        raise ValueError(f"unsupported agent-task suite {suite!r}")
    if suite == "pbs-agent-rag-v0.2":
        expected = {str(x) for x in artifact.get("expected_chunk_ids", [])}
        observed = {str(x) for x in artifact.get("retrieved_chunk_ids", [])}
        primary = bool(expected) and expected.issubset(observed)
        secondary = bool(artifact.get("citation_replay_passed"))
    elif suite == "pbs-agent-sql-v0.1":
        primary = artifact.get("actual_rows") == artifact.get("expected_rows")
        secondary = bool(artifact.get("sqlite_replay_passed"))
    else:
        primary = float(artifact.get("end_state_score", 0.0)) >= 1.0
        secondary = bool(artifact.get("workspace_replay_passed"))
    return GradedCell(
        seed=int(artifact["seed"]),
        variant_index=int(artifact["variant_index"]),
        task_slug=str(artifact["task_slug"]),
        category=str(artifact.get("category", suite)),
        primary_passed=primary,
        secondary_passed=secondary,
        infra_error=str(artifact["infra_error"]) if artifact.get("infra_error") else None,
    )


def run_agent_task_battery(
    artifacts: Sequence[Mapping[str, Any]],
    anchors: Sequence[AnchorControl],
    *,
    anchors_by_class: Mapping[str, Sequence[str]],
    floor: BatteryConfig | None = None,
) -> BatteryResult:
    return aggregate_battery(
        [grade_agent_task_artifact(a) for a in artifacts],
        anchors,
        anchors_by_class=anchors_by_class,
        floor=floor,
    )


__all__ = ["FAMILIES", "grade_agent_task_artifact", "run_agent_task_battery"]
