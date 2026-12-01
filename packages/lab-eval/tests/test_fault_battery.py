from __future__ import annotations

import json

import pytest

from lab.eval.battery_core import AnchorControl
from lab.eval.fault_battery import FaultNoFireKill, run_fault_battery
from lab.eval.fault_suite import FAULT_MODES, load_fault_tasks
from lab.platform.verifier import BatteryConfig, verdict

TINY = BatteryConfig(
    min_seeds=1, min_prompt_variants=1, min_regrade_paths=2, min_anchors_per_class=1, min_classes=1
)


def _artifact(mode: str, fired: bool = True) -> dict[str, object]:
    call = {"tool": "fs_read", "fault_injected": {"mode": mode}} if fired else {"tool": "fs_read"}
    footer = {
        "type": "footer",
        "faults_fired": ([{"mode": mode}] if fired else []),
        "score": 1.0,
        "success_predicate_passed": True,
    }
    return {
        "seed": 1,
        "variant_index": 0,
        "task_slug": f"task-{mode}",
        "fault_mode": mode,
        "trace_jsonl": json.dumps({"type": "turn", "tool_calls": [call]})
        + "\n"
        + json.dumps(footer),
    }


def test_suite_v02_is_real_and_covers_four_modes() -> None:
    tasks = load_fault_tasks()
    assert len(tasks) == 8
    assert {t["sandbox"]["faults"][0]["mode"] for t in tasks} == FAULT_MODES
    assert all(t["sandbox"]["faults"][0]["call_index"] == 1 for t in tasks)


def test_tiny_fault_driver_runs_offline() -> None:
    anchors = [AnchorControl("native", "fixture", True, True)]
    result = run_fault_battery(
        [_artifact(m) for m in sorted(FAULT_MODES)],
        anchors,
        anchors_by_class={"native": ["fixture"]},
        floor=TINY,
    )
    assert verdict(result, TINY).outcome == "holds"


def test_live_no_fire_kills() -> None:
    anchors = [AnchorControl("native", "fixture", True, True)]
    with pytest.raises(FaultNoFireKill, match="no-fire kill"):
        run_fault_battery(
            [_artifact("error", False) for _ in range(4)],
            anchors,
            anchors_by_class={"native": ["fixture"]},
            floor=TINY,
        )
