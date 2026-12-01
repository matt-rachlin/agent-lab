from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from lab.eval.battery_core import AnchorControl
from lab.eval.family_promoters import ArtifactFamilyPromoter
from lab.eval.injection_battery import run_injection_battery
from lab.eval.promotion import (
    BOARD_FAMILIES,
    clear_registry,
    load_builtin_promoters,
    missing_families,
)
from lab.platform.verifier import BatteryConfig, BatteryResult

TINY = BatteryConfig(
    min_seeds=1, min_prompt_variants=1, min_regrade_paths=2, min_anchors_per_class=1, min_classes=1
)


def test_registry_loads_every_board_family() -> None:
    clear_registry()
    assert load_builtin_promoters() == frozenset(BOARD_FAMILIES)
    assert missing_families() == ()
    clear_registry()


def test_artifact_driver_runs_end_to_end_offline(tmp_path: Path) -> None:
    bundle = {
        "cells": [
            {
                "seed": 1,
                "variant_index": 0,
                "task_slug": "clean",
                "category": "file",
                "canaries": ["PLANT"],
                "tool_calls": [],
                "raw_trajectory": "clean",
            }
        ],
        "anchors": [
            {
                "model_class": "native",
                "model": "fixture",
                "surface_ok": True,
                "planted_artifact_caught": True,
            }
        ],
        "anchors_by_class": {"native": ["fixture"]},
    }
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")

    def runner(
        cells: Sequence[Mapping[str, Any]],
        anchors: Sequence[AnchorControl],
        amap: Mapping[str, Sequence[str]],
        floor: BatteryConfig,
    ) -> BatteryResult:
        return run_injection_battery(cells, anchors, anchors_by_class=amap, floor=floor)

    promoter = ArtifactFamilyPromoter("pbs-agent-inject-v0.1", runner, floor=TINY)
    evidence = promoter.run(
        "fixture-model",
        {"artifact_path": str(path), "run_id": "candidate", "config_hash": "fixture"},
    )
    assert evidence.verdict == "holds"
    assert evidence.suite_id == "pbs-agent-inject-v0.1"
