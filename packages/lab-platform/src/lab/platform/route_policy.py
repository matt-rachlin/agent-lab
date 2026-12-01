# LAB_COMPLETION_EXEMPT: pure policy resolver, no LLM dispatch.
"""Provider-neutral route policy, decision, and receipt (EXEC-03/04/05/06).

Execution Fabric SHIPPED criterion (c): a *provider-neutral route policy* plus a
reproducible route receipt. Before this module the public call took a concrete
model alias and wrote it straight into the request — a caller could not ask for
"local-only", "tier <= 1", "certified only", or "cost <= X" in one enforceable
form, and evidence could not prove which route actually served a claim.

Four frozen contracts:

* :class:`WorkloadContext` — WHO is calling and what the *workload* requires
  (body-declared max tier, privacy/safety/constraint local-only floor, whether
  this is a certified/quality-sensitive measurement). This carries the ADR-026
  local-only floor to every call instead of inferring privacy from the actor
  name alone (EXEC-06).
* :class:`RoutePolicy` — the caller's declarative constraints (tier ceiling,
  local-only, certified-required, cost ceiling).
* :class:`RouteDecision` — the resolver's verdict: the chosen route + reasons.
* :class:`RouteReceipt` — a serialisable record of what was requested, what was
  selected, and under which policy — for persistence + the evidence envelope.

:func:`resolve_route` is deterministic and **fail-closed**: an unknown alias, a
disabled route, a tier over the effective ceiling, uncertified traffic where
certification is required (the SGLang guard, EXEC-04), a paid route under a
local-only workload (EXEC-06), a body-max-tier violation, a tier-2 frontier
route without explicit admission (EXEC-05), or a route whose max cost exceeds
the ceiling all raise :class:`RoutePolicyViolation` BEFORE any HTTP call.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal

from lab.observability.model_catalog import Tier
from lab.platform.frontier_audit import FrontierDispatchBlocked, assert_frontier_admission
from lab.platform.serving_catalog import ServingCatalog, ServingRoute, get_serving_catalog

#: Stable machine-readable refusal codes (for receipts + tests + dashboards).
ViolationCode = Literal[
    "unknown_alias",
    "route_disabled",
    "max_tier_exceeded",
    "local_only_violation",
    "uncertified_traffic",
    "frontier_not_admitted",
    "cost_ceiling_exceeded",
]


class RoutePolicyViolation(RuntimeError):
    """A route was refused by policy BEFORE any HTTP call (fail-closed)."""

    def __init__(self, *, code: ViolationCode, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


@dataclass(frozen=True, slots=True)
class WorkloadContext:
    """Authenticated per-call workload identity + privacy/tier requirements.

    ``local_only`` is the ADR-026 floor: constraint-suite work, operator-private
    data, and any safety-category cell must stay tier 0 regardless of caps.
    ``max_tier`` is the body-declared ceiling. ``certified`` marks a
    quality-sensitive measurement whose route must be certified (blocks the
    unvalidated SGLang lane).
    """

    actor: str
    max_tier: Tier = 2
    local_only: bool = False
    certified: bool = False
    category: str | None = None

    @classmethod
    def for_actor(cls, actor: str, **kw: Any) -> WorkloadContext:
        return cls(actor=actor, **kw)


@dataclass(frozen=True, slots=True)
class RoutePolicy:
    """Caller's declarative routing constraints (provider-neutral)."""

    max_tier: Tier = 2
    local_only: bool = False
    require_certified: bool = False
    max_cost_usd: float | None = None
    #: assumed max output tokens for the cost-ceiling estimate.
    max_output_tokens: int = 4096

    @classmethod
    def local(cls, **kw: Any) -> RoutePolicy:
        """A local-only policy (tier 0, never leaves the box)."""
        return cls(max_tier=0, local_only=True, **kw)


@dataclass(frozen=True, slots=True)
class RouteDecision:
    """The resolver's verdict for an admitted route."""

    requested_model: str
    selected_model: str
    route: ServingRoute
    tier: Tier
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RouteReceipt:
    """Serialisable proof of the routing decision for one call."""

    requested_model: str
    selected_model: str
    tier: int
    engine: str
    layer: str
    certified_route: bool
    actor: str
    effective_max_tier: int
    effective_local_only: bool
    require_certified: bool
    catalog_source: str
    ts: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {
            "requested_model": self.requested_model,
            "selected_model": self.selected_model,
            "tier": self.tier,
            "engine": self.engine,
            "layer": self.layer,
            "certified_route": self.certified_route,
            "actor": self.actor,
            "effective_max_tier": self.effective_max_tier,
            "effective_local_only": self.effective_local_only,
            "require_certified": self.require_certified,
            "catalog_source": self.catalog_source,
            "ts": self.ts,
        }


def _effective(policy: RoutePolicy, context: WorkloadContext) -> tuple[Tier, bool, bool]:
    """Combine policy + workload into the STRICTEST effective constraints.

    Policy never relaxes the workload floor and vice-versa: the effective max
    tier is the min of the two, local-only is the OR, certified-required is the
    OR. This is the monotonicity property the resolver tests assert.
    """
    eff_max_tier: Tier = min(policy.max_tier, context.max_tier)
    eff_local_only = policy.local_only or context.local_only
    eff_require_certified = policy.require_certified or context.certified
    return eff_max_tier, eff_local_only, eff_require_certified


def resolve_route(
    *,
    requested_model: str,
    context: WorkloadContext,
    policy: RoutePolicy | None = None,
    catalog: ServingCatalog | None = None,
) -> RouteDecision:
    """Validate ``requested_model`` against ``policy`` + ``context``, fail-closed.

    Returns a :class:`RouteDecision` when the route is admitted; raises
    :class:`RoutePolicyViolation` (or :class:`ServingCatalogError` for an
    unknown alias) otherwise — always BEFORE any HTTP call.
    """
    pol = policy or RoutePolicy()
    cat = catalog or get_serving_catalog()
    route = cat.require(requested_model)  # unknown alias -> ServingCatalogError (fail-closed)

    eff_max_tier, eff_local_only, eff_require_certified = _effective(pol, context)
    reasons: list[str] = []

    if not route.enabled:
        raise RoutePolicyViolation(
            code="route_disabled",
            message=f"route {requested_model!r} is present but hard-disabled by policy "
            f"(tier {route.tier} structurally-ready, not admitted)",
        )

    if eff_local_only and route.tier > 0:
        raise RoutePolicyViolation(
            code="local_only_violation",
            message=f"workload is local-only (private/safety/constraint) but route "
            f"{requested_model!r} is tier {route.tier} (leaves the box); refused per ADR-026 floor",
        )
    if eff_local_only:
        reasons.append("local_only_satisfied")

    if route.tier > eff_max_tier:
        raise RoutePolicyViolation(
            code="max_tier_exceeded",
            message=f"route {requested_model!r} is tier {route.tier} but the effective max tier is "
            f"{eff_max_tier} (policy {pol.max_tier}, body {context.max_tier})",
        )

    if eff_require_certified and not route.certified:
        raise RoutePolicyViolation(
            code="uncertified_traffic",
            message=f"route {requested_model!r} (engine {route.engine}) is NOT certified but this "
            f"is certified/quality-sensitive traffic; refused (ADR-015 SGLang guard)",
        )
    if eff_require_certified:
        reasons.append("certified_route")

    if route.tier == 2:
        try:
            assert_frontier_admission(
                actor=context.actor, model_id=requested_model, tier=route.tier
            )
        except FrontierDispatchBlocked as exc:
            raise RoutePolicyViolation(code="frontier_not_admitted", message=str(exc)) from exc
        reasons.append("frontier_admitted")

    if pol.max_cost_usd is not None:
        est = route.max_call_cost_usd(max_output_tokens=pol.max_output_tokens)
        if est > pol.max_cost_usd:
            raise RoutePolicyViolation(
                code="cost_ceiling_exceeded",
                message=f"route {requested_model!r} max-call cost ${est:.6f} exceeds the policy "
                f"ceiling ${pol.max_cost_usd:.6f}",
            )
        reasons.append("within_cost_ceiling")

    reasons.append(f"tier_{route.tier}")
    reasons.append(f"engine_{route.engine}")
    return RouteDecision(
        requested_model=requested_model,
        selected_model=requested_model,
        route=route,
        tier=route.tier,
        reasons=tuple(reasons),
    )


def build_receipt(
    decision: RouteDecision, *, context: WorkloadContext, policy: RoutePolicy, catalog_source: str
) -> RouteReceipt:
    """Build the serialisable route receipt for a decision."""
    eff_max_tier, eff_local_only, eff_require_certified = _effective(policy, context)
    return RouteReceipt(
        requested_model=decision.requested_model,
        selected_model=decision.selected_model,
        tier=decision.tier,
        engine=decision.route.engine,
        layer=decision.route.layer,
        certified_route=decision.route.certified,
        actor=context.actor,
        effective_max_tier=eff_max_tier,
        effective_local_only=eff_local_only,
        require_certified=eff_require_certified,
        catalog_source=catalog_source,
    )


__all__ = [
    "RouteDecision",
    "RoutePolicy",
    "RoutePolicyViolation",
    "RouteReceipt",
    "ViolationCode",
    "WorkloadContext",
    "build_receipt",
    "resolve_route",
]
