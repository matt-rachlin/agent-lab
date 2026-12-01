"""Unit tests for the diffusion scorer suite — CPU-only, no model weights.

Covers the load-bearing pure-math cores (CMMD formula, VQAScore yes-probability
extraction), the two-axis validating suite, and the scorer registry/inventory.
The learned GPU backbones are never loaded here; only the math and metadata.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from lab.eval.scorers.diffusion import (
    MetricAxis,
    TwoAxisSuite,
    TwoAxisViolation,
    clip_mmd,
    list_scorers,
    scorer_inventory,
    yes_probability,
)
from lab.eval.scorers.diffusion.base import DistributionalScorer, PerImageScorer
from lab.eval.scorers.diffusion.pickscore import projected_embedding

# ---------------------------------------------------------------------------
# CMMD (CLIP-MMD) formula
# ---------------------------------------------------------------------------


def test_cmmd_identical_sets_is_zero() -> None:
    x = np.array([[0.0, 0.0], [1.0, 2.0], [3.0, 1.0]])
    assert clip_mmd(x, x) == pytest.approx(0.0, abs=1e-9)


def test_cmmd_matches_hand_computed_value() -> None:
    # One embedding each: ref=[0,0], gen=[1,0]. sigma=10 → gamma=1/(2·100)=0.005.
    # k_xx = k_yy = exp(0) = 1; k_xy = exp(-gamma·||[0,0]-[1,0]||²) = exp(-0.005).
    # MMD² = 1 + 1 - 2·exp(-0.005); scale = 1000.
    ref = [[0.0, 0.0]]
    gen = [[1.0, 0.0]]
    expected = 1000.0 * (2.0 - 2.0 * math.exp(-0.005))
    assert clip_mmd(ref, gen) == pytest.approx(expected, rel=1e-9)


def test_cmmd_symmetric_and_nonnegative() -> None:
    rng = np.random.default_rng(0)
    a = rng.normal(size=(5, 4))
    b = rng.normal(size=(7, 4)) + 2.0
    d_ab = clip_mmd(a, b)
    d_ba = clip_mmd(b, a)
    assert d_ab == pytest.approx(d_ba, rel=1e-9)
    assert d_ab > 0.0


def test_cmmd_rejects_dim_mismatch_and_empty() -> None:
    with pytest.raises(ValueError, match="dim mismatch"):
        clip_mmd([[0.0, 0.0]], [[0.0, 0.0, 0.0]])
    with pytest.raises(ValueError, match="non-empty"):
        clip_mmd(np.zeros((0, 3)), np.zeros((2, 3)))
    with pytest.raises(ValueError, match="2-D"):
        clip_mmd(np.zeros(3), np.zeros((2, 3)))


# ---------------------------------------------------------------------------
# VQAScore yes-token probability extraction
# ---------------------------------------------------------------------------


def test_yes_probability_uniform_logits() -> None:
    # 5-way uniform softmax → each token 0.2; P(Yes) over one yes id = 0.2.
    logits = np.zeros(5)
    assert yes_probability(logits, yes_token_ids=[1]) == pytest.approx(0.2)
    # Two yes ids → 0.4.
    assert yes_probability(logits, yes_token_ids=[1, 3]) == pytest.approx(0.4)


def test_yes_probability_matches_hand_softmax() -> None:
    logits = np.array([2.0, 1.0, 0.0])
    exps = [math.exp(2.0), math.exp(1.0), math.exp(0.0)]
    total = sum(exps)
    p_yes_full = exps[0] / total
    assert yes_probability(logits, yes_token_ids=[0]) == pytest.approx(p_yes_full)
    # Renormalised over yes={0} / no={2}: P(Yes) / (P(Yes)+P(No)).
    p_no = exps[2] / total
    expected_norm = p_yes_full / (p_yes_full + p_no)
    got = yes_probability(logits, yes_token_ids=[0], no_token_ids=[2], normalize_over_yes_no=True)
    assert got == pytest.approx(expected_norm)


def test_yes_probability_validation() -> None:
    with pytest.raises(ValueError, match="1-D"):
        yes_probability(np.zeros((2, 2)), yes_token_ids=[0])
    with pytest.raises(ValueError, match="non-empty"):
        yes_probability(np.zeros(3), yes_token_ids=[])
    with pytest.raises(ValueError, match="no_token_ids required"):
        yes_probability(np.zeros(3), yes_token_ids=[0], normalize_over_yes_no=True)


# ---------------------------------------------------------------------------
# PickScore — CLIP feature-getter return shape (transformers 4 vs 5)
# ---------------------------------------------------------------------------


def test_projected_embedding_unwraps_transformers5_pooling_output() -> None:
    """transformers >=5 returns BaseModelOutputWithPooling, not a bare tensor.

    Regression: the live path did ``get_image_features(...).norm(...)`` and blew up
    with ``AttributeError: 'BaseModelOutputWithPooling' object has no attribute
    'norm'``. The projected embedding lives in ``pooler_output``.
    """

    class FakePoolingOutput:
        def __init__(self, pooled: object) -> None:
            self.pooler_output = pooled
            self.last_hidden_state = "raw-unprojected-do-not-use"

    sentinel = object()
    assert projected_embedding(FakePoolingOutput(sentinel)) is sentinel


def test_projected_embedding_passes_bare_tensor_through() -> None:
    """transformers <5 (and any tensor-returning backend) must still work."""
    bare = np.zeros(3)
    assert projected_embedding(bare) is bare


# ---------------------------------------------------------------------------
# Two-axis suite contract
# ---------------------------------------------------------------------------


def test_two_axis_rejects_preference_only() -> None:
    with pytest.raises(TwoAxisViolation, match="alignment"):
        TwoAxisSuite.from_metrics(["hpsv2", "pickscore"])


def test_two_axis_rejects_alignment_only() -> None:
    with pytest.raises(TwoAxisViolation, match="preference"):
        TwoAxisSuite.from_metrics(["vqascore"])


def test_two_axis_rejects_empty() -> None:
    with pytest.raises(TwoAxisViolation):
        TwoAxisSuite(scorers=())


def test_two_axis_distributional_does_not_satisfy_axes() -> None:
    # cmmd (distributional) + vqascore (alignment) still lacks a preference metric.
    with pytest.raises(TwoAxisViolation, match="preference"):
        TwoAxisSuite.from_metrics(["vqascore", "cmmd"])


def test_two_axis_accepts_alignment_plus_preference() -> None:
    suite = TwoAxisSuite.from_metrics(["vqascore", "hpsv2", "cmmd"])
    assert suite.metrics == ["vqascore", "hpsv2", "cmmd"]
    assert [s.metric for s in suite.alignment_scorers] == ["vqascore"]
    assert [s.metric for s in suite.preference_scorers] == ["hpsv2"]
    assert [s.metric for s in suite.distributional_scorers] == ["cmmd"]


# ---------------------------------------------------------------------------
# Registry + inventory
# ---------------------------------------------------------------------------


def test_all_scorers_registered_with_expected_axes() -> None:
    reg = list_scorers()
    expected = {
        "vqascore": MetricAxis.ALIGNMENT,
        "hpsv2": MetricAxis.PREFERENCE,
        "imagereward": MetricAxis.PREFERENCE,
        "pickscore": MetricAxis.PREFERENCE,
        "aesthetic_v2_5": MetricAxis.PREFERENCE,
        "cmmd": MetricAxis.DISTRIBUTIONAL,
    }
    assert set(reg) == set(expected)
    for metric, axis in expected.items():
        assert reg[metric].axis is axis


def test_scorer_types_split_per_image_vs_distributional() -> None:
    reg = list_scorers()
    assert issubclass(reg["cmmd"], DistributionalScorer)
    for m in ("vqascore", "hpsv2", "imagereward", "pickscore", "aesthetic_v2_5"):
        assert issubclass(reg[m], PerImageScorer)


def test_scorer_inventory_shape() -> None:
    inv = {row["metric"]: row for row in scorer_inventory()}
    assert inv["pickscore"]["cpu_ok"] is True
    assert inv["hpsv2"]["pip_head"] == "hpsv2"
    assert inv["vqascore"]["weights_repo"].startswith("Qwen/")
    # every row carries the full metadata contract
    for row in inv.values():
        assert set(row) == {
            "metric",
            "version",
            "axis",
            "weights_repo",
            "hf_cache",
            "pip_head",
            "requires_gpu",
            "cpu_ok",
        }


def test_lazy_scorers_construct_without_torch() -> None:
    # Constructing every scorer must not import torch/transformers (gate venv).
    for metric, cls in list_scorers().items():
        obj = cls()
        assert obj.loaded is False, metric
