"""Unit tests for the EXP-019 steward-parity scoring / gating logic.

No network, no GPU: loads ``scripts/exp019_parity_steward.py`` directly and
exercises the pure completion predicate, the four hypothesis gates, the verdict
map, and the robust judge-JSON parser against fixtures.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "exp019_parity_steward.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("exp019_parity_steward", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["exp019_parity_steward"] = mod
    spec.loader.exec_module(mod)
    return mod


exp = _load()


# --------------------------------------------------------------------------- #
# Completion predicate
# --------------------------------------------------------------------------- #


def test_completion_requires_all_nine_at_threshold_090() -> None:
    # gold n=9, threshold 0.90 -> 8/9 = 0.889 fails, 9/9 = 1.0 passes.
    assert exp.completion_from_coverage(9, 9, 0.90) is True
    assert exp.completion_from_coverage(8, 9, 0.90) is False


def test_completion_edge_cases() -> None:
    assert exp.completion_from_coverage(0, 0, 0.90) is False  # empty gold
    assert exp.completion_from_coverage(5, 10, 0.50) is True  # exactly at threshold


def test_real_gold_loads_with_nine_items() -> None:
    checklist = exp.load_checklist()
    assert len(checklist["items"]) == 9
    assert checklist["threshold"] == 0.90


# --------------------------------------------------------------------------- #
# Judge JSON parsing
# --------------------------------------------------------------------------- #


def test_parse_judge_plain_json() -> None:
    obj = exp.parse_judge_json('{"present": 9, "total": 9, "items": []}')
    assert obj == {"present": 9, "total": 9, "items": []}


def test_parse_judge_strips_code_fence() -> None:
    obj = exp.parse_judge_json('```json\n{"present": 7, "total": 9}\n```')
    assert obj is not None
    assert obj["present"] == 7


def test_parse_judge_falls_back_to_reasoning_content() -> None:
    # Visible content truncated before the closing brace; the JSON is in the
    # reasoning stream (glm-5.2 budget confound).
    obj = exp.parse_judge_json("thinking...", reasoning='{"present": 8, "total": 9}')
    assert obj is not None
    assert obj["present"] == 8


def test_parse_judge_unparseable_returns_none() -> None:
    assert exp.parse_judge_json("no json here") is None


# --------------------------------------------------------------------------- #
# H1 drive
# --------------------------------------------------------------------------- #


def test_h1_true_when_any_local_completes() -> None:
    assert exp.h1_drive([False, False, True, False]) is True
    assert exp.h1_drive([False, False]) is False


# --------------------------------------------------------------------------- #
# H2 parity (deterministic bootstrap seed)
# --------------------------------------------------------------------------- #


def test_h2_parity_passes_when_local_matches_cloud() -> None:
    # local 8/8, cloud 8/8 -> local CI-lo is 1.0 >= 1.0 - 0.10.
    h2 = exp.h2_parity([True] * 8, [True] * 8)
    assert h2["passed"] is True
    assert h2["local_rate"] == 1.0
    assert h2["cloud_rate"] == 1.0


def test_h2_parity_fails_when_local_far_below_cloud() -> None:
    # local 2/8 (0.25), cloud 8/8 (1.0): CI-lo well below 0.90.
    h2 = exp.h2_parity([True, True] + [False] * 6, [True] * 8)
    assert h2["passed"] is False
    assert h2["gap_pp"] < 0  # local trails cloud


def test_h2_parity_threshold_is_cloud_minus_margin() -> None:
    # local 7/8 (0.875), cloud 7/8 (0.875): threshold = 0.875 - 0.10 = 0.775.
    # With only 8 seeds the local CI is WIDE (lower bound ~0.625 < 0.775), so a
    # matched-rate arm still MISSES parity — the gate is deliberately strict at
    # small N (this is the honest ADR-004 behavior, not a bug).
    h2 = exp.h2_parity([True] * 7 + [False], [True] * 7 + [False])
    assert h2["cloud_rate"] == 0.875
    assert h2["parity_threshold"] == 0.775
    assert h2["local_ci95"][0] < 0.775
    assert h2["passed"] is False


def test_h2_parity_perfect_local_passes_moderate_cloud() -> None:
    # local 8/8 (CI-lo 1.0), cloud 6/8 (0.75) -> threshold 0.65; 1.0 >= 0.65.
    h2 = exp.h2_parity([True] * 8, [True] * 6 + [False] * 2)
    assert h2["parity_threshold"] == 0.65
    assert h2["passed"] is True


def test_h2_bootstrap_seed_is_reproducible() -> None:
    a = exp.h2_parity([True] * 6 + [False] * 2, [True] * 8)
    b = exp.h2_parity([True] * 6 + [False] * 2, [True] * 8)
    assert a["local_ci95"] == b["local_ci95"]


# --------------------------------------------------------------------------- #
# H3 latency
# --------------------------------------------------------------------------- #


def test_h3_latency_passes_within_3x() -> None:
    h3 = exp.h3_latency([3000.0, 3200.0], [1500.0, 1600.0])  # 3.1k <= 3x 1.55k
    assert h3["passed"] is True


def test_h3_latency_fails_beyond_3x() -> None:
    h3 = exp.h3_latency([6000.0, 6200.0], [1500.0, 1600.0])
    assert h3["passed"] is False


def test_h3_latency_no_samples_fails() -> None:
    assert exp.h3_latency([], [1000.0])["passed"] is False


# --------------------------------------------------------------------------- #
# H4 VRAM
# --------------------------------------------------------------------------- #


def test_h4_vram_passes_under_cap() -> None:
    h4 = exp.h4_vram([9000, 9500, 10000])
    assert h4["passed"] is True
    assert h4["peak_mb"] == 10000


def test_h4_vram_fails_over_cap() -> None:
    h4 = exp.h4_vram([9000, 13000])
    assert h4["passed"] is False


def test_h4_vram_incomplete_sampling_fails() -> None:
    # A None (unsampled) seed must not let a green H4 through.
    h4 = exp.h4_vram([9000, None, 9500])
    assert h4["passed"] is False
    assert "incomplete" in h4["reason"]


# --------------------------------------------------------------------------- #
# Verdict map (pre-reg §Acceptance)
# --------------------------------------------------------------------------- #

_PASS_H3 = {"passed": True}
_PASS_H4 = {"passed": True}
_FAIL_H4 = {"passed": False}


def test_verdict_confirmed() -> None:
    h2 = {"passed": True, "gap_pp": 0.0, "margin_pp": 10.0}
    assert exp.verdict(True, h2, _PASS_H3, _PASS_H4).startswith("CONFIRMED")


def test_verdict_refuted_when_h1_fails() -> None:
    h2 = {"passed": True, "gap_pp": 0.0, "margin_pp": 10.0}
    assert exp.verdict(False, h2, _PASS_H3, _PASS_H4).startswith("REFUTED")


def test_verdict_partial_parity_near_miss() -> None:
    # H2 fails by ~13pp gap => within the near band (margin 10 + 5).
    h2 = {"passed": False, "gap_pp": -13.0, "margin_pp": 10.0}
    v = exp.verdict(True, h2, _PASS_H3, _PASS_H4)
    assert v.startswith("PARTIAL (parity miss, near")


def test_verdict_partial_budget_bust() -> None:
    h2 = {"passed": True, "gap_pp": 2.0, "margin_pp": 10.0}
    v = exp.verdict(True, h2, _PASS_H3, _FAIL_H4)
    assert v.startswith("PARTIAL (budget bust")


def test_dispatch_command_shape() -> None:
    import argparse

    ns = argparse.Namespace(
        seeds=8,
        local_model="gemma4-12b",
        cloud_model="deepseek-v4-pro-cloud",
        judge_model="glm-5.2-cloud",
        max_cloud_usd=20.0,
    )
    cmd = exp.dispatch_command(ns)
    assert cmd.startswith("~/scripts/lab-dispatch --group gpu ")
    assert "scripts/exp019_parity_steward.py" in cmd
    assert "--seeds 8" in cmd
