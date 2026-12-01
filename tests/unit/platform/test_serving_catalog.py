"""Unit tests for the live serving catalog (EXEC-01 / EXEC-02).

These parse the REAL ``conf/serving/litellm-config.yaml`` (criterion (d):
rosters from live config, not hardcoded lists) and assert the fail-closed
contract on synthetic configs.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from lab.platform.serving_catalog import (
    ServingCatalogError,
    load_serving_catalog,
)

# ---------------------------------------------------------------------------
# The real, live serving config
# ---------------------------------------------------------------------------


def _live() -> object:
    return load_serving_catalog()


def test_live_config_loads_clean() -> None:
    """The real config parses into a catalog with no fail-closed error, and
    every active alias resolves to exactly one tier / engine / layer."""
    cat = load_serving_catalog()
    assert len(cat.routes) > 20
    for name, route in cat.routes.items():
        assert route.tier in (0, 1, 2), name
        assert route.engine in ("ollama", "ollama-cloud", "llama-swap", "sglang", "openrouter")
        assert route.layer in ("local", "cloud", "frontier")


def test_live_paid_routes_have_price() -> None:
    """Every enabled tier>0 route has resolvable cost metadata (EXEC-07)."""
    from lab.observability.cost import resolve_price

    cat = load_serving_catalog()
    for name, route in cat.routes.items():
        if route.tier > 0 and route.enabled:
            has_explicit = (
                route.input_cost_per_token is not None or route.output_cost_per_token is not None
            )
            assert has_explicit or resolve_price(name) is not None, name


def test_live_frontier_tier2_is_inert() -> None:
    """Owner decision: tier-2 frontier stays INERT — no enabled tier-2 route in
    the live serving config (zero live frontier spend). The refusal guard lives
    in frontier_audit; the roster simply carries no frontier route."""
    cat = load_serving_catalog()
    enabled_t2 = [n for n in cat.by_tier(2) if cat.routes[n].enabled]
    assert enabled_t2 == [], f"unexpected enabled tier-2 route(s): {enabled_t2}"


def test_live_sglang_lane_is_uncertified() -> None:
    """The SGLang qwen3-4b-awq lane is engine=sglang and NOT certified
    (ADR-015 — unvalidated corrected-parser)."""
    cat = load_serving_catalog()
    route = cat.require("qwen3-4b-awq")
    assert route.engine == "sglang"
    assert route.certified is False
    assert route.tier == 0  # local throughput lane


def test_live_fallbacks_preserve_tier() -> None:
    """No fallback edge crosses a tier or the local/remote privacy boundary
    (EXEC-02)."""
    cat = load_serving_catalog()
    assert cat.fallback_violations() == []


def test_live_rosters_are_nonempty_and_typed() -> None:
    cat = load_serving_catalog()
    rosters = cat.rosters()
    assert rosters["tier_0"], "expected some local routes"
    assert rosters["tier_1"], "expected some cloud routes"
    assert rosters["tier_2"] == [] or all(not cat.routes[n].enabled for n in rosters["tier_2"])
    assert "qwen3-4b-awq" in rosters["sglang"]


def test_require_unknown_alias_fails_closed() -> None:
    cat = load_serving_catalog()
    with pytest.raises(ServingCatalogError):
        cat.require("no-such-model-xyz")


# ---------------------------------------------------------------------------
# Fail-closed contract on synthetic configs
# ---------------------------------------------------------------------------


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "litellm-config.yaml"
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return p


def test_duplicate_alias_fails_closed(tmp_path: Path) -> None:
    cfg = _write(
        tmp_path,
        """
        model_list:
          - model_name: dup
            litellm_params:
              model: ollama_chat/qwen3:8b
              api_base: http://x:11434
          - model_name: dup
            litellm_params:
              model: ollama_chat/qwen3:8b
              api_base: http://x:11434
        """,
    )
    with pytest.raises(ServingCatalogError, match="duplicate"):
        load_serving_catalog(cfg)


def test_paid_route_without_price_fails_closed(tmp_path: Path) -> None:
    cfg = _write(
        tmp_path,
        """
        model_list:
          - model_name: mystery-provider-cloud
            litellm_params:
              model: ollama_chat/mystery:cloud
              api_base: http://x:11434
        """,
    )
    with pytest.raises(ServingCatalogError, match="no cost metadata"):
        load_serving_catalog(cfg)


def test_unclassifiable_engine_fails_closed(tmp_path: Path) -> None:
    cfg = _write(
        tmp_path,
        """
        model_list:
          - model_name: weird
            litellm_params:
              model: some-unknown-backend/weird
              api_base: http://x:9999
        """,
    )
    with pytest.raises(ServingCatalogError, match="cannot derive engine"):
        load_serving_catalog(cfg)


def test_cross_tier_fallback_detected(tmp_path: Path) -> None:
    cfg = _write(
        tmp_path,
        """
        model_list:
          - model_name: paid-cloud
            litellm_params:
              model: ollama_chat/paid:cloud
              api_base: http://x:11434
            model_info:
              input_cost_per_token: 0.0000002
              output_cost_per_token: 0.0000008
          - model_name: cheap-local
            litellm_params:
              model: ollama_chat/qwen3:8b
              api_base: http://x:11434
        litellm_settings:
          fallbacks:
            - paid-cloud: ["cheap-local"]
        """,
    )
    cat = load_serving_catalog(cfg)
    violations = cat.fallback_violations()
    assert violations
    assert any("crosses tier" in v for v in violations)


def test_structural_tier2_alias_can_be_disabled(tmp_path: Path) -> None:
    """A tier-2 alias may be declared structurally-ready but hard-disabled with
    no price (no live frontier spend). It loads without the paid-route check
    firing because it is disabled."""
    cfg = _write(
        tmp_path,
        """
        model_list:
          - model_name: some-frontier
            litellm_params:
              model: openrouter/vendor/some-frontier
              api_base: http://x
            model_info:
              lab_layer: frontier
              lab_tier: 2
              lab_enabled: false
        """,
    )
    cat = load_serving_catalog(cfg)
    route = cat.require("some-frontier")
    assert route.tier == 2
    assert route.enabled is False


def test_max_call_cost_math(tmp_path: Path) -> None:
    cfg = _write(
        tmp_path,
        """
        model_list:
          - model_name: paid-cloud
            litellm_params:
              model: ollama_chat/paid:cloud
              api_base: http://x:11434
            model_info:
              input_cost_per_token: 0.000001
              output_cost_per_token: 0.000002
        """,
    )
    cat = load_serving_catalog(cfg)
    r = cat.require("paid-cloud")
    # 100 prompt * 1e-6 + 500 out * 2e-6 = 1e-4 + 1e-3 = 0.0011
    assert abs(r.max_call_cost_usd(max_output_tokens=500, prompt_tokens=100) - 0.0011) < 1e-12
