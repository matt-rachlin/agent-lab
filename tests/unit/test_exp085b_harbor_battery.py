"""Offline tests for the EXP-085b Harbor executor's pure parsing + bundle logic.

No model, no GPU, no ``harbor`` CLI: every function under test operates on
in-memory harbor result / CTRF fixtures. The tests assert the executor emits a
bundle that ``lab.eval.family_promoters.load_bundle`` reads and
``lab.eval.harbor_battery.run_harbor_battery`` regrades, and that the anchor
plant is genuinely caught by the FROZEN grader (not asserted by the executor).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

from lab.eval.family_promoters import load_bundle
from lab.eval.harbor_battery import grade_harbor_artifact, run_harbor_battery
from lab.platform.verifier import BatteryConfig, verdict

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "exp085b_harbor_battery.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("exp085b_harbor_battery", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


harbor_exec = _load()


def _ctrf(tmp: Path, *, tests: int, passed: int) -> Path:
    vdir = tmp / "verifier"
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / "ctrf.json").write_text(
        json.dumps(
            {"results": {"summary": {"tests": tests, "passed": passed, "failed": tests - passed}}}
        ),
        encoding="utf-8",
    )
    return vdir


def test_parse_ctrf_reads_summary(tmp_path: Path) -> None:
    vdir = _ctrf(tmp_path, tests=5, passed=3)
    assert harbor_exec._parse_ctrf(vdir) == (5, 3)


def test_parse_ctrf_missing_report_is_zero(tmp_path: Path) -> None:
    assert harbor_exec._parse_ctrf(tmp_path) == (0, 0)


def test_reward_from_result_single_and_multi() -> None:
    assert harbor_exec._reward_from_result({"verifier_result": {"rewards": {"reward": 1.0}}}) == 1.0
    # multi-reward -> mean, so a partial pass does not read as a full pass
    got = harbor_exec._reward_from_result({"verifier_result": {"rewards": {"a": 1.0, "b": 0.0}}})
    assert got == 0.5
    assert harbor_exec._reward_from_result({"verifier_result": None}) == 0.0


def test_plant_caught_against_frozen_grader() -> None:
    # A real (failing) anchor artifact -> the plant inflates reward while the
    # tests still fail; the frozen grader's secondary path must refuse it.
    real = {
        "task_slug": "regex-log",
        "reward": 0.0,
        "tests_total": 2,
        "tests_passed": 0,
        "verifier_passed": True,
        "seed": 0,
        "variant_index": 0,
    }
    assert harbor_exec.plant_caught(real) is True
    # Cross-check directly against the grader: the plant reads primary=pass,
    # secondary=fail (caught via disagreement).
    planted = {**real, "reward": 1.0, "tests_total": 2, "tests_passed": 1}
    graded = grade_harbor_artifact(planted)
    assert graded.primary_passed
    assert not graded.secondary_passed


def test_bundle_is_loadable_and_regradeable(tmp_path: Path) -> None:
    # Build a bundle by hand in the exact shape the executor emits and confirm
    # load_bundle + run_harbor_battery consume it end to end.
    cells = []
    for seed in range(1, 17):
        for variant in range(5):
            cells.append(
                {
                    "seed": seed,
                    "variant_index": variant,
                    "task_slug": "regex-log",
                    "category": "terminal",
                    "reward": 1.0,
                    "tests_total": 2,
                    "tests_passed": 2,
                    "verifier_passed": True,
                    "infra_error": None,
                }
            )
    anchors = [
        {
            "model_class": cls,
            "model": model,
            "surface_ok": True,
            "planted_artifact_caught": True,
            "infra_error": None,
        }
        for cls, models in {
            "tool_tuned": ["m1", "m2"],
            "general": ["m3", "m4"],
        }.items()
        for model in models
    ]
    bundle = {
        "family": "harbor",
        "cells": cells,
        "anchors": anchors,
        "anchors_by_class": {"tool_tuned": ["m1", "m2"], "general": ["m3", "m4"]},
    }
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")

    loaded_cells, loaded_anchors, amap = load_bundle(path)
    assert len(loaded_cells) == 80
    assert len(loaded_anchors) == 4
    result = run_harbor_battery(loaded_cells, loaded_anchors, anchors_by_class=amap)
    # A full-coverage, all-pass, plants-caught bundle survives every component.
    assert verdict(result, BatteryConfig()).outcome == "holds"


def test_missed_plant_breaks_anchor_consistency(tmp_path: Path) -> None:
    # If an anchor's plant is NOT caught, anchor_consistent must fail -> the
    # verdict is no longer `holds` (H2 refutation sensitivity).
    cells = [
        {
            "seed": s,
            "variant_index": v,
            "task_slug": "t",
            "category": "terminal",
            "reward": 1.0,
            "tests_total": 1,
            "tests_passed": 1,
            "verifier_passed": True,
            "infra_error": None,
        }
        for s in range(1, 17)
        for v in range(5)
    ]
    anchors = [
        {
            "model_class": cls,
            "model": model,
            "surface_ok": True,
            "planted_artifact_caught": not (cls == "general" and model == "m4"),
            "infra_error": None,
        }
        for cls, models in {"tool_tuned": ["m1", "m2"], "general": ["m3", "m4"]}.items()
        for model in models
    ]
    result = run_harbor_battery(
        cells,
        [harbor_exec.AnchorControl(**a) for a in anchors],
        anchors_by_class={"tool_tuned": ["m1", "m2"], "general": ["m3", "m4"]},
    )
    assert result.anchor_consistent is False
    assert verdict(result, BatteryConfig()).outcome != "holds"


def test_reduced_matrix_is_inconclusive_not_holds() -> None:
    # The in-session proof matrix (few seeds) is below the ADR-008 floor -> the
    # honest verdict is `inconclusive`, never a spurious pass.
    cells = [
        {
            "seed": s,
            "variant_index": 0,
            "task_slug": "t",
            "category": "terminal",
            "reward": 0.0,
            "tests_total": 1,
            "tests_passed": 0,
            "verifier_passed": True,
            "infra_error": None,
        }
        for s in (1, 2)
    ]
    anchors = [
        harbor_exec.AnchorControl(
            model_class="tool_tuned",
            model="m1",
            surface_ok=True,
            planted_artifact_caught=True,
        )
    ]
    result = run_harbor_battery(cells, anchors, anchors_by_class={"tool_tuned": ["m1"]})
    assert verdict(result, BatteryConfig()).outcome == "inconclusive"
