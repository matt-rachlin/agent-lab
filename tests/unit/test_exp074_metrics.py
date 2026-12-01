"""Unit tests for EXP-074's pure-numeric localization statistics.

Covers H1 (``loc_frac`` / ``band_width_80``), H2 (``mlp_share``), H3
(sufficiency/necessity Spearman consistency), and H4 (TOST specificity) on
synthetic per-layer effect arrays — no model, no GPU, no transformer_lens.

The driver lives in ``scripts/``; it is imported by path so these tests run in
the lean ``.venv`` (the GPU-guarded model code is never touched here — every
function under test is stdlib/numpy/scipy only).
"""

from __future__ import annotations

import importlib.util
import random
from pathlib import Path
from types import ModuleType

import pytest

_DRIVER_PATH = Path(__file__).resolve().parents[2] / "scripts" / "exp074_toolcall_ft_mech_diff.py"


def _load_driver() -> ModuleType:
    spec = importlib.util.spec_from_file_location("exp074_driver", _DRIVER_PATH)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


exp074 = _load_driver()


# --- target-token constants (build-time, recorded in the driver) -----------
def test_target_token_constants() -> None:
    # Resolved against the Qwen3-4B tokenizer on 2026-07-11; guard against drift.
    assert exp074.TOOL_CALL_TOKEN_ID == 151657  # "<tool_call>"
    assert exp074.NL_OPENER_TOKEN_ID == 785  # "The"
    assert exp074.TOP_K_LAYERS == 9  # ceil(36/4)


# --- recovery_curve --------------------------------------------------------
def test_recovery_curve_clips_and_normalizes() -> None:
    # base_diff=0, gap=2. Layer diffs [2, 1, -1] -> r = [1, .5, -.5] -> clip 0.
    r = exp074.recovery_curve([2.0, 1.0, -1.0], base_diff=0.0, gap=2.0)
    assert r == pytest.approx([1.0, 0.5, 0.0])


def test_recovery_curve_nonpositive_gap_is_all_zero() -> None:
    assert exp074.recovery_curve([5.0, 3.0], base_diff=0.0, gap=0.0) == [0.0, 0.0]
    assert exp074.recovery_curve([5.0, 3.0], base_diff=0.0, gap=-1.0) == [0.0, 0.0]


# --- H1: localization ------------------------------------------------------
def test_loc_frac_localized_is_high() -> None:
    # All mass in a single layer -> loc_frac == 1, band_width_80 == 1.
    r = [0.0] * exp074.N_LAYERS
    r[18] = 1.0
    loc = exp074.localization(r)
    assert loc["loc_frac"] == pytest.approx(1.0)
    assert loc["band_width_80"] == pytest.approx(1.0)
    assert loc["mass"] == pytest.approx(1.0)


def test_loc_frac_diffuse_matches_top_k_fraction() -> None:
    # Uniform mass -> loc_frac == top_k / n_layers == 9/36 == 0.25.
    r = [1.0] * exp074.N_LAYERS
    loc = exp074.localization(r)
    assert loc["loc_frac"] == pytest.approx(exp074.TOP_K_LAYERS / exp074.N_LAYERS)
    assert loc["loc_frac"] == pytest.approx(0.25)
    # A uniform curve needs ~80% of the stack to cover 80% of the mass.
    assert loc["band_width_80"] >= 0.80 * exp074.N_LAYERS - 1


def test_loc_frac_zero_mass_is_safe() -> None:
    loc = exp074.localization([0.0] * exp074.N_LAYERS)
    assert loc["mass"] == 0.0
    assert loc["loc_frac"] == 0.0
    assert loc["band_width_80"] == float(exp074.N_LAYERS)


def test_band_width_80_contiguous_peak() -> None:
    # A triangular peak over layers 16..20: 80% of mass sits in a narrow band.
    r = [0.0] * exp074.N_LAYERS
    for layer, v in zip(range(16, 21), [1.0, 2.0, 3.0, 2.0, 1.0], strict=True):
        r[layer] = v
    loc = exp074.localization(r)
    assert loc["band_width_80"] <= 5.0
    assert loc["band_width_80"] >= 1.0


# --- H2: mlp_share ---------------------------------------------------------
def test_mlp_share_basic() -> None:
    assert exp074.mlp_share(3.0, 1.0) == pytest.approx(0.75)
    assert exp074.mlp_share(1.0, 1.0) == pytest.approx(0.5)
    assert exp074.mlp_share(0.0, 4.0) == pytest.approx(0.0)


def test_mlp_share_zero_mass_is_neutral() -> None:
    assert exp074.mlp_share(0.0, 0.0) == pytest.approx(0.5)


# --- H3: sufficiency/necessity Spearman consistency ------------------------
def test_spearman_monotone_agreement() -> None:
    a = [float(i) for i in range(exp074.N_LAYERS)]
    b = [2.0 * i + 1.0 for i in range(exp074.N_LAYERS)]  # strictly increasing
    assert exp074.spearman_consistency(a, b) == pytest.approx(1.0)


def test_spearman_anticorrelated() -> None:
    a = [float(i) for i in range(exp074.N_LAYERS)]
    b = [float(exp074.N_LAYERS - i) for i in range(exp074.N_LAYERS)]
    assert exp074.spearman_consistency(a, b) == pytest.approx(-1.0)


def test_spearman_constant_is_zero() -> None:
    a = [0.0] * exp074.N_LAYERS
    b = [float(i) for i in range(exp074.N_LAYERS)]
    assert exp074.spearman_consistency(a, b) == 0.0


def test_spearman_length_mismatch_raises() -> None:
    with pytest.raises(ValueError, match="length"):
        exp074.spearman_consistency([1.0, 2.0], [1.0, 2.0, 3.0])


# --- H4: TOST specificity --------------------------------------------------
def test_tost_within_margin_passes() -> None:
    assert exp074.tost_equivalence(-0.05, 0.08) is True
    assert exp074.tost_equivalence(-0.10, 0.10) is True


def test_tost_outside_margin_fails() -> None:
    assert exp074.tost_equivalence(-0.05, 0.30) is False  # hi exceeds +margin
    assert exp074.tost_equivalence(-0.20, 0.05) is False  # lo below -margin


# --- H4 amended: softmax_prob (full-vocab probability) ---------------------
def test_softmax_prob_known_values() -> None:
    # Uniform logits over 4 tokens -> each prob == 0.25.
    assert exp074.softmax_prob([0.0, 0.0, 0.0, 0.0], 2) == pytest.approx(0.25)
    # Two tokens, logits [0, ln 3] -> probs [1/4, 3/4].
    import math

    assert exp074.softmax_prob([0.0, math.log(3.0)], 0) == pytest.approx(0.25)
    assert exp074.softmax_prob([0.0, math.log(3.0)], 1) == pytest.approx(0.75)


def test_softmax_prob_is_stable_for_large_logits() -> None:
    # Max-shift must prevent overflow; the dominant token gets ~all the mass.
    p = exp074.softmax_prob([1000.0, 0.0, -1000.0], 0)
    assert p == pytest.approx(1.0)
    # And an off-distribution token gets an astronomically small (finite) prob,
    # mirroring the control's p(<tool_call>) ~1e-10 in the pilot.
    p_small = exp074.softmax_prob([50.0, 0.0], 1)
    assert 0.0 < p_small < 1e-20


def test_softmax_prob_full_vocab_kills_scale_confound() -> None:
    # The crux of the amendment: a "hotter" model (base) and a "cooler" model
    # (FT) that BOTH rank <tool_call> far down the vocab yield p(<tool_call>)
    # that is negligible for both, so Δp is ~0 — even though the raw-logit gap
    # logit[t_tc]-logit[t_nl] differs a lot between them (the confound).
    t_tc, t_nl = 0, 1  # token 0 == "<tool_call>", token 1 == the NL opener "The"
    # <tool_call> is ranked far down the vocab for BOTH models (as in the pilot,
    # rank ~24k-98k), so p(<tool_call>) is astronomically small for both. base
    # assigns "The" a hotter logit (14) than FT (9) — the diagnosed per-model
    # scale difference the raw-gap metric surfaces.
    base_logits = [-15.0, 14.0] + [8.0] * 200  # t_tc buried; t_nl hot (14)
    ft_logits = [-15.0, 9.0] + [8.0] * 200  # t_tc buried; t_nl cooler (9)
    p_base = exp074.softmax_prob(base_logits, t_tc)
    p_ft = exp074.softmax_prob(ft_logits, t_tc)
    assert p_base < 1e-9  # behaviorally null for base
    assert p_ft < 1e-9  # behaviorally null for FT
    dp = p_ft - p_base
    # Δp within the amended 1e-6 band (behaviorally null)...
    assert abs(dp) <= exp074.DP_EQUIV_MARGIN
    # ...while the RAW-logit gap the pre-amendment H4 used is large: the confound.
    raw_gap = (ft_logits[t_tc] - ft_logits[t_nl]) - (base_logits[t_tc] - base_logits[t_nl])
    assert raw_gap == pytest.approx(5.0)  # (-15-9)-(-15-14) = -24 - -29 = +5


# --- H4 amended: behavioral Δp gate in evaluate_hypotheses -----------------
def _base_localized_per_seed() -> dict[str, list[float]]:
    return {
        "loc_frac": [0.85, 0.88, 0.83, 0.9, 0.86, 0.84, 0.87, 0.89],
        "mlp_share": [0.6] * 8,
        "rho": [0.7, 0.75, 0.68, 0.72, 0.71, 0.69, 0.73, 0.74],
        # RAW gap sits OUTSIDE ±0.10 (the diagnosed scale artifact) — so if the
        # gate still used the raw gap this would FAIL. The behavioral Δp decides.
        "gap_nontool_ci_lo": [4.0] * 8,
        "gap_nontool_ci_hi": [6.5] * 8,
    }


def test_evaluate_hypotheses_dp_gate_passes_over_raw_gap_fail() -> None:
    # Behavioral control is null (Δp ~1e-10) even though the raw gap is huge:
    # the amended gate PASSES H4, and the raw gap is reported non-gated.
    per_seed = _base_localized_per_seed()
    per_seed["dp_nontool"] = [1e-10, 2e-10, 5e-11, 1e-10, 3e-10, 8e-11, 1e-10, 2e-10]
    v = exp074.evaluate_hypotheses(per_seed, 2000, random.Random(7))
    h4 = v["h4_specificity"]
    assert h4["gated_on"] == "dp"
    assert h4["dp_pass"] is True
    assert h4["pass"] is True
    # raw gap still reported, and it (correctly) shows the pre-amendment fail:
    assert h4["gap_nontool_pass"] is False
    assert h4["gap_nontool_ci_hi"] == pytest.approx(6.5)
    assert v["overall_verdict"] == "PASS"  # H1 ∧ H3 ∧ H4(behavioral)
    assert v["outcome"] == "LOCALIZED-PASS"


def test_evaluate_hypotheses_dp_gate_fails_on_real_behavioral_shift() -> None:
    # Δp exceeds 1e-6 -> the FT genuinely raises tool-calling on the control ->
    # not tool-specific -> H4 FAILS even though the raw gap is irrelevant now.
    per_seed = _base_localized_per_seed()
    per_seed["dp_nontool"] = [1e-3] * 8
    v = exp074.evaluate_hypotheses(per_seed, 2000, random.Random(8))
    h4 = v["h4_specificity"]
    assert h4["gated_on"] == "dp"
    assert h4["dp_pass"] is False
    assert h4["pass"] is False
    assert v["overall_verdict"] == "FAIL"
    assert v["outcome"] == "INCONCLUSIVE"


def test_evaluate_hypotheses_legacy_gap_gate_when_no_dp() -> None:
    # No dp_nontool supplied -> gate falls back to the raw-gap TOST (legacy).
    per_seed = _base_localized_per_seed()
    per_seed["gap_nontool_ci_lo"] = [-0.04] * 8
    per_seed["gap_nontool_ci_hi"] = [0.05] * 8
    v = exp074.evaluate_hypotheses(per_seed, 2000, random.Random(9))
    h4 = v["h4_specificity"]
    assert h4["gated_on"] == "gap_nontool"
    assert "dp_pass" not in h4
    assert h4["pass"] is True


# --- bootstrap_ci ----------------------------------------------------------
def test_bootstrap_ci_mean_and_bracket() -> None:
    rng = random.Random(0)
    vals = [0.7, 0.8, 0.75, 0.82, 0.78, 0.79, 0.81, 0.76]
    mean, lo, hi = exp074.bootstrap_ci(vals, 2000, rng)
    assert mean == pytest.approx(sum(vals) / len(vals))
    assert lo <= mean <= hi
    assert lo >= min(vals) - 1e-9
    assert hi <= max(vals) + 1e-9


def test_bootstrap_ci_singleton() -> None:
    mean, lo, hi = exp074.bootstrap_ci([0.9], 1000, random.Random(0))
    assert (mean, lo, hi) == (0.9, 0.9, 0.9)


# --- evaluate_hypotheses: end-to-end verdict wiring ------------------------
def test_evaluate_hypotheses_localized_pass() -> None:
    per_seed = {
        "loc_frac": [0.85, 0.88, 0.83, 0.9, 0.86, 0.84, 0.87, 0.89],
        "mlp_share": [0.6, 0.62, 0.58, 0.61, 0.59, 0.6, 0.63, 0.57],
        "rho": [0.7, 0.75, 0.68, 0.72, 0.71, 0.69, 0.73, 0.74],
        "gap_nontool_ci_lo": [-0.04] * 8,
        "gap_nontool_ci_hi": [0.05] * 8,
    }
    v = exp074.evaluate_hypotheses(per_seed, 2000, random.Random(1))
    assert v["h1_loc_frac"]["pass"] is True
    assert v["h3_rho"]["pass"] is True
    assert v["h4_specificity"]["pass"] is True
    assert v["overall_verdict"] == "PASS"
    assert v["outcome"] == "LOCALIZED-PASS"
    assert v["h2_mlp_share"]["verdict"] == "CONFIRMED"


def test_evaluate_hypotheses_diffuse_null() -> None:
    # Instrument + control sound (H3, H4 hold) but no localization (H1 fails).
    per_seed = {
        "loc_frac": [0.26, 0.24, 0.27, 0.25, 0.23, 0.28, 0.25, 0.26],
        "mlp_share": [0.5] * 8,
        "rho": [0.7, 0.72, 0.68, 0.71, 0.69, 0.73, 0.7, 0.74],
        "gap_nontool_ci_lo": [-0.03] * 8,
        "gap_nontool_ci_hi": [0.04] * 8,
    }
    v = exp074.evaluate_hypotheses(per_seed, 2000, random.Random(2))
    assert v["h1_loc_frac"]["pass"] is False
    assert v["h3_rho"]["pass"] is True
    assert v["h4_specificity"]["pass"] is True
    assert v["overall_verdict"] == "FAIL"
    assert v["outcome"] == "DIFFUSE-NULL"


def test_evaluate_hypotheses_h4_control_leak_fails() -> None:
    # Non-tool gap CI escapes the equivalence margin -> H4 fails -> not a PASS.
    per_seed = {
        "loc_frac": [0.85] * 8,
        "mlp_share": [0.6] * 8,
        "rho": [0.7] * 8,
        "gap_nontool_ci_lo": [0.2] * 8,
        "gap_nontool_ci_hi": [0.5] * 8,
    }
    v = exp074.evaluate_hypotheses(per_seed, 2000, random.Random(3))
    assert v["h4_specificity"]["pass"] is False
    assert v["overall_verdict"] == "FAIL"
    assert v["outcome"] == "INCONCLUSIVE"


# --- stratified_draw (pure, reads the committed bank) ----------------------
def test_stratified_draw_balanced_and_deterministic() -> None:
    bank = exp074.load_bank()
    d1 = exp074.stratified_draw(bank, 96, seed=1)
    d2 = exp074.stratified_draw(bank, 96, seed=1)
    assert [p["id"] for p in d1] == [p["id"] for p in d2]  # deterministic
    assert len(d1) == 96
    from collections import Counter

    counts = Counter(p["category"] for p in d1)
    assert set(counts.values()) == {12}  # 96 / 8 categories == 12 each
    # different seed -> different draw
    d3 = exp074.stratified_draw(bank, 96, seed=2)
    assert [p["id"] for p in d1] != [p["id"] for p in d3]
