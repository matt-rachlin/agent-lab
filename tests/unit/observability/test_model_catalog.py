"""Consistency tests for the model-classification catalog (model_catalog.py).

This module is the single source of truth that previously drifted across four
copies (see its docstring). These tests guard the specific drift the 2026-07-10
fix corrected and keep the quota cost-weight table cross-referenced with the
price table so a future rename is caught here rather than in production quota
math.
"""

from __future__ import annotations

from lab.observability import cost
from lab.observability import model_catalog as mc


def test_drift_fix_canonical_cloud_names_present() -> None:
    # The 2026-07-10 fix: v31-671b -> v4-pro, k2-thinking -> k2.6.
    assert "deepseek-v4-pro-cloud" in mc.MODEL_WEIGHTS
    assert "kimi-k2.6-cloud" in mc.MODEL_WEIGHTS


def test_drifted_old_names_are_gone() -> None:
    assert "kimi-k2-thinking-cloud" not in mc.MODEL_WEIGHTS


def test_weight_keys_cross_reference_price_table() -> None:
    """Every quota weight key (bar the one documented legacy route) must exist
    in cost.MODEL_PRICES, so a rename can't silently orphan a weight."""
    legacy = {"deepseek-v31-671b-cloud"}
    for mid in mc.MODEL_WEIGHTS:
        if mid in legacy:
            continue
        assert mid in cost.MODEL_PRICES, f"{mid} weighted but has no price entry"


def test_default_weight_is_positive() -> None:
    assert mc.DEFAULT_MODEL_WEIGHT > 0


def test_local_hints_cover_quantized_suffixes() -> None:
    # A local q4 build must be recognised by at least one hint substring.
    name = "qwen3-14b-q4"
    assert any(h in name for h in mc.LOCAL_MODEL_HINTS)


def test_suffix_constants_stable() -> None:
    assert mc.CLOUD_SUFFIX == "-cloud"
    assert mc.FRONTIER_SUFFIX == "-frontier"
