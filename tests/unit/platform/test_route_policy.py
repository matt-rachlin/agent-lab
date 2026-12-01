"""Unit tests for the provider-neutral route policy (EXEC-03/04/05/06).

Pure resolver tests against a synthetic in-memory serving catalog — no DB, no
network. They assert the fail-closed refusals the SHIPPED bar requires:
certified -> SGLang, private/local-only -> cloud, body-max-tier violation,
frontier without admission, and cost ceiling; plus determinism + monotonicity.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from lab.platform.route_policy import (
    RoutePolicy,
    RoutePolicyViolation,
    WorkloadContext,
    build_receipt,
    resolve_route,
)
from lab.platform.serving_catalog import ServingCatalog, ServingCatalogError, load_serving_catalog

_CONFIG = """
model_list:
  - model_name: local-cert
    litellm_params:
      model: ollama_chat/qwen3:8b
      api_base: http://x:11434
  - model_name: sglang-lane
    litellm_params:
      model: openai/qwen3-4b-awq
      api_base: http://x:8080/v1
    model_info:
      lab_engine: sglang
      lab_certified: false
  - model_name: paid-cloud
    litellm_params:
      model: ollama_chat/paid:cloud
      api_base: http://x:11434
    model_info:
      input_cost_per_token: 0.0000002
      output_cost_per_token: 0.0000008
  - model_name: frontier-enabled
    litellm_params:
      model: openrouter/vendor/frontier-enabled
      api_base: http://x
    model_info:
      lab_layer: frontier
      lab_tier: 2
      lab_enabled: true
      input_cost_per_token: 0.000003
      output_cost_per_token: 0.000015
  - model_name: frontier-disabled
    litellm_params:
      model: openrouter/vendor/frontier-disabled
      api_base: http://x
    model_info:
      lab_layer: frontier
      lab_tier: 2
      lab_enabled: false
"""


@pytest.fixture
def catalog(tmp_path: Path) -> ServingCatalog:
    p = tmp_path / "litellm-config.yaml"
    p.write_text(textwrap.dedent(_CONFIG), encoding="utf-8")
    return load_serving_catalog(p)


def _ctx(**kw: object) -> WorkloadContext:
    kw.setdefault("actor", "researcher")
    return WorkloadContext(**kw)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Admission (happy paths)
# ---------------------------------------------------------------------------


def test_local_route_admitted(catalog: ServingCatalog) -> None:
    d = resolve_route(requested_model="local-cert", context=_ctx(), catalog=catalog)
    assert d.tier == 0
    assert d.selected_model == "local-cert"
    assert "tier_0" in d.reasons


def test_cloud_route_admitted_by_default_policy(catalog: ServingCatalog) -> None:
    d = resolve_route(requested_model="paid-cloud", context=_ctx(), catalog=catalog)
    assert d.tier == 1


# ---------------------------------------------------------------------------
# Refusals — the SHIPPED-bar enforcement proofs
# ---------------------------------------------------------------------------


def test_certified_traffic_refuses_sglang(catalog: ServingCatalog) -> None:
    """EXEC-04: certified/quality-sensitive traffic must not reach the
    unvalidated SGLang lane (ADR-015)."""
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="sglang-lane",
            context=_ctx(certified=True),
            catalog=catalog,
        )
    assert ei.value.code == "uncertified_traffic"


def test_require_certified_policy_also_refuses_sglang(catalog: ServingCatalog) -> None:
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="sglang-lane",
            context=_ctx(),
            policy=RoutePolicy(require_certified=True),
            catalog=catalog,
        )
    assert ei.value.code == "uncertified_traffic"


def test_uncertified_sglang_ok_for_noncertified_traffic(catalog: ServingCatalog) -> None:
    """The SGLang lane is still usable for NON-certified throughput work."""
    d = resolve_route(requested_model="sglang-lane", context=_ctx(), catalog=catalog)
    assert d.route.engine == "sglang"


def test_private_workload_refuses_cloud(catalog: ServingCatalog) -> None:
    """EXEC-06: a private/safety/constraint workload (local_only) must not route
    to a tier>0 cloud model — the ADR-026 local-only floor."""
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="paid-cloud",
            context=_ctx(actor="finance-quarterly", local_only=True),
            catalog=catalog,
        )
    assert ei.value.code == "local_only_violation"


def test_local_only_policy_refuses_cloud(catalog: ServingCatalog) -> None:
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="paid-cloud",
            context=_ctx(),
            policy=RoutePolicy.local(),
            catalog=catalog,
        )
    assert ei.value.code in ("local_only_violation", "max_tier_exceeded")


def test_body_max_tier_violation_refused(catalog: ServingCatalog) -> None:
    """EXEC-06: a body-declared max tier is mechanically binding."""
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="paid-cloud",
            context=_ctx(max_tier=0),
            catalog=catalog,
        )
    assert ei.value.code == "max_tier_exceeded"


def test_frontier_refused_without_admission(catalog: ServingCatalog) -> None:
    """EXEC-05: a tier-2 route is refused when no provider is configured
    (frontier inert by owner decision)."""
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="frontier-enabled",
            context=_ctx(),
            catalog=catalog,
        )
    assert ei.value.code == "frontier_not_admitted"


def test_disabled_route_refused(catalog: ServingCatalog) -> None:
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="frontier-disabled",
            context=_ctx(),
            catalog=catalog,
        )
    assert ei.value.code in ("route_disabled", "max_tier_exceeded")


def test_cost_ceiling_refused(catalog: ServingCatalog) -> None:
    with pytest.raises(RoutePolicyViolation) as ei:
        resolve_route(
            requested_model="paid-cloud",
            context=_ctx(),
            policy=RoutePolicy(max_cost_usd=0.0, max_output_tokens=4096),
            catalog=catalog,
        )
    assert ei.value.code == "cost_ceiling_exceeded"


def test_unknown_alias_fails_closed(catalog: ServingCatalog) -> None:
    with pytest.raises(ServingCatalogError):
        resolve_route(requested_model="no-such", context=_ctx(), catalog=catalog)


# ---------------------------------------------------------------------------
# Determinism + monotonicity + receipt
# ---------------------------------------------------------------------------


def test_resolution_is_deterministic(catalog: ServingCatalog) -> None:
    a = resolve_route(requested_model="paid-cloud", context=_ctx(), catalog=catalog)
    b = resolve_route(requested_model="paid-cloud", context=_ctx(), catalog=catalog)
    assert a.reasons == b.reasons
    assert a.selected_model == b.selected_model


def test_stricter_policy_never_admits_what_looser_refused(catalog: ServingCatalog) -> None:
    """Monotonicity: if a permissive policy refuses, a stricter one also refuses."""
    loose = RoutePolicy(max_tier=0)
    strict = RoutePolicy.local()
    with pytest.raises(RoutePolicyViolation):
        resolve_route(requested_model="paid-cloud", context=_ctx(), policy=loose, catalog=catalog)
    with pytest.raises(RoutePolicyViolation):
        resolve_route(requested_model="paid-cloud", context=_ctx(), policy=strict, catalog=catalog)


def test_receipt_serialises(catalog: ServingCatalog) -> None:
    ctx = _ctx()
    pol = RoutePolicy()
    d = resolve_route(requested_model="paid-cloud", context=ctx, policy=pol, catalog=catalog)
    receipt = build_receipt(d, context=ctx, policy=pol, catalog_source=str(catalog.source_path))
    data = receipt.as_dict()
    assert data["selected_model"] == "paid-cloud"
    assert data["tier"] == 1
    assert data["engine"] == "ollama-cloud"
    assert data["actor"] == "researcher"
