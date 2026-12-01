# LAB_COMPLETION_EXEMPT: pure selection logic + registry reads, no LLM dispatch.
"""Cost/latency/quality-aware model selection (Wave 4 assurance, roadmap §63).

Given a task's requirements — required capabilities, a minimum measured quality,
a context-window floor, a per-call cost cap, a latency budget, and a local-first
preference — choose the best serving route to run it on. "Best" here is the
charter's *cheapest route that clears every gate*, preferring a local route and
falling back to a cloud route only when no local route can meet the bar
(ADR-018 local-first + cloud fallback).

Design: this is the productisation of the routing signals that were already
scattered across the box — it does not invent new model facts, it *joins* the
existing authoritative surfaces and ranks over them:

* **Admission** is NOT re-derived here. :mod:`lab.platform.route_policy` is the
  authoritative fail-closed resolver (Execution Fabric EXEC-03/04/05/06); it owns
  the disabled / local-only / tier-ceiling / certified / frontier-admission /
  cost-ceiling / unknown-alias filters. This module *delegates* every one of
  those to :func:`~lab.platform.route_policy.resolve_route` (one call per
  candidate route, run against the exact same code path a live dispatch uses) —
  see :func:`_policy_reject_reason`. What remains here is purely *additive*: the
  gates route_policy has no concept of (capability match, context-window floor,
  measured-quality floor, latency budget) and the RANKING of the survivors.
* **Routing / cost / local-vs-cloud** come from :mod:`lab.platform.serving_catalog`
  — the live LiteLLM config parsed into typed :class:`~lab.platform.serving_catalog.ServingRoute`
  rows (engine, tier, ``certified``, ``enabled``, per-token cost). Only routes
  that actually carry traffic (``enabled``) are candidates. This is the ADR-018
  four-engine plane's single source of truth for *how* a model is reached.
* **Capabilities / context window** come from the ``models`` registry table
  (``capabilities[]``, ``context_max``) — the source of truth for model
  *properties*.
* **Quality** is the *measured, verified* BFCL-v3-ast pass rate per model
  (``eval_results`` joined on ``trust_level='verified'``) — the same verified-only
  discipline the ADR-009 scoreboard uses. A model with no verified quality
  measurement cannot *prove* it clears a quality floor, so it is excluded when a
  floor is set (fail-closed — a self-asserted number is never a gate).
* **Latency** is the measured median ``experiment_runs.latency_ms`` per model.
  Same fail-closed rule: no measurement ⇒ cannot clear a latency budget.

The pure core, :func:`select_model`, takes a list of already-joined
:class:`ModelProfile` rows and is fully testable without a DB or network.
:func:`select_from_live` is the thin convenience that assembles profiles from
the live catalog + registry + eval history and calls it.

DAG note (ADR-017): this module lives in ``lab.platform`` and therefore must not
import ``lab.sweep`` (the scoreboard). The verified-quality signal is read here
via a narrow, self-contained query over the shared core schema — the scoreboard
remains the fuller multi-axis *gate*; this is a single-axis *ranking signal*. The
``model_select -> route_policy`` edge is a legal same-package (``lab.platform``)
dependency.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from lab.observability.model_catalog import Tier
from lab.platform.route_policy import (
    RoutePolicy,
    RoutePolicyViolation,
    WorkloadContext,
    resolve_route,
)
from lab.platform.serving_catalog import (
    Engine,
    Layer,
    ServingCatalog,
    ServingCatalogError,
    ServingRoute,
    get_serving_catalog,
)

#: Fixed workload actor used when model_select asks route_policy for an admission
#: verdict. Frontier (tier-2) admission fails at the provider-configured check
#: before the actor allowlist is consulted, so any stable name is fine here.
_SELECT_ACTOR = "model_select"

#: Human-readable reject reason per route_policy :class:`ViolationCode`. Delegation
#: means model_select NO LONGER re-implements these filters — it only labels the
#: verdict route_policy already returned. Wording preserves the substrings the
#: selection contract exposes ("not certified", "cap") so the audit trail reads
#: the same as before the consolidation.
_POLICY_REASON: dict[str, str] = {
    "route_disabled": "route disabled by policy",
    "uncertified_traffic": "route not certified (require_certified)",
    "local_only_violation": "cloud route rejected: local-only policy",
    "max_tier_exceeded": "route tier exceeds policy ceiling",
    "frontier_not_admitted": "tier-2 frontier route not admitted",
    "cost_ceiling_exceeded": "est cost exceeds cost cap",
    "unknown_alias": "unknown alias (not in serving catalog)",
}

__all__ = [
    "Candidate",
    "ModelProfile",
    "Selection",
    "TaskRequirements",
    "build_profiles",
    "canonical_capabilities",
    "load_latency_signal",
    "load_quality_signal",
    "load_registry_metadata",
    "select_from_live",
    "select_model",
]

#: Synonym map for the sparse, inconsistent ``models.capabilities`` text[] on the
#: live box (e.g. ``deepseek-v4-pro-cloud`` tags ``tools``, ``gpt-oss-120b-cloud``
#: tags ``tool_call``, ``kimi-k2.6-cloud`` tags ``coding``). Requirements and model
#: tags are both canonicalised through this before matching so ``tools`` ==
#: ``tool_call`` == ``function_calling``. Unknown tags pass through lowercased.
_CAPABILITY_SYNONYMS: dict[str, str] = {
    "tool_call": "tool_call",
    "tools": "tool_call",
    "tool_use": "tool_call",
    "function_call": "tool_call",
    "function_calling": "tool_call",
    "code": "code",
    "coding": "code",
    "codegen": "code",
    "json": "json",
    "structured_output": "json",
    "reasoning": "reasoning",
    "thinking": "reasoning",
    "vision": "vision",
    "image": "vision",
    "multimodal": "vision",
    "vl": "vision",
}


def canonical_capabilities(caps: Iterable[str]) -> frozenset[str]:
    """Normalise capability tokens through :data:`_CAPABILITY_SYNONYMS`.

    Lowercases, strips, and folds known synonyms to a canonical token so a task's
    ``{"tools"}`` matches a model tagged ``{"tool_call"}``. Unknown tokens are kept
    (lowercased) so a novel capability still gates.
    """
    out: set[str] = set()
    for c in caps:
        token = str(c).strip().lower()
        if not token:
            continue
        out.add(_CAPABILITY_SYNONYMS.get(token, token))
    return frozenset(out)


#: The capability-quality suite whose verified pass rate is the quality signal.
#: Matches ``lab.analyze.scoreboard.CAPABILITY_SUITES[0]`` (kept in sync by
#: cross-reference, not import, to respect the ADR-017 layer boundary).
QUALITY_SUITE = "bfcl-v3-ast"


@dataclass(frozen=True, slots=True)
class TaskRequirements:
    """What a task needs from a model. Every field is an independent constraint.

    An unset (``None`` / empty) constraint is *not* applied — e.g. ``cost_cap_usd
    = None`` means cost is unconstrained (but is still used as a ranking key).
    """

    #: Capabilities the model MUST advertise in the registry (subset match), e.g.
    #: ``{"tool_call"}``, ``{"vision"}``, ``{"code", "reasoning"}``.
    capabilities: frozenset[str] = frozenset()
    #: Minimum context window (tokens). A model whose ``context_max`` is unknown
    #: is excluded when this is set (cannot prove it fits).
    min_context_tokens: int | None = None
    #: Minimum *measured, verified* quality (BFCL-v3-ast pass rate, 0..1). A model
    #: with no verified measurement is excluded when this is set (fail-closed).
    min_quality: float | None = None
    #: Maximum USD for one call, evaluated against the route's per-token price and
    #: the token estimate below. Local routes cost 0.0 and always clear a cap.
    cost_cap_usd: float | None = None
    #: Token estimate used for cost evaluation + ranking.
    est_prompt_tokens: int = 1000
    est_output_tokens: int = 512
    #: Maximum acceptable *measured median* latency (ms). A model with no measured
    #: latency is excluded when this is set (fail-closed).
    latency_budget_ms: int | None = None
    #: Prefer a local route; only fall back to cloud when no local route clears
    #: every gate (ADR-018). When False, local and cloud compete on equal footing.
    local_first: bool = True
    #: Only certified routes are eligible (ADR-015 — an unvalidated engine such as
    #: the SGLang qwen lane must be refused for quality-sensitive traffic).
    require_certified: bool = True


@dataclass(frozen=True, slots=True)
class ModelProfile:
    """One model's fully-joined decision inputs (routing ⋈ registry ⋈ evals)."""

    model_id: str  # canonical litellm_id
    is_local: bool
    tier: int  # ADR-026 spend tier (0 local / 1 cloud / 2 frontier)
    engine: str
    enabled: bool
    certified: bool
    input_cost_per_token: float
    output_cost_per_token: float
    capabilities: frozenset[str] = frozenset()
    context_max: int | None = None
    vram_gb: float | None = None
    #: Measured, verified BFCL-v3-ast pass rate, or None if never measured.
    quality: float | None = None
    #: Measured median latency (ms), or None if never measured.
    median_latency_ms: int | None = None

    def est_cost_usd(self, *, prompt_tokens: int, output_tokens: int) -> float:
        """Estimated USD for one call at the given token volumes."""
        return (
            prompt_tokens * self.input_cost_per_token + output_tokens * self.output_cost_per_token
        )

    @classmethod
    def from_route(
        cls,
        route: ServingRoute,
        *,
        capabilities: Iterable[str] = (),
        context_max: int | None = None,
        vram_gb: float | None = None,
        quality: float | None = None,
        median_latency_ms: int | None = None,
    ) -> ModelProfile:
        return cls(
            model_id=route.model_name,
            is_local=route.is_local,
            tier=int(route.tier),
            engine=route.engine,
            enabled=route.enabled,
            certified=route.certified,
            input_cost_per_token=route.input_cost_per_token or 0.0,
            output_cost_per_token=route.output_cost_per_token or 0.0,
            capabilities=frozenset(capabilities),
            context_max=context_max,
            vram_gb=vram_gb,
            quality=quality,
            median_latency_ms=median_latency_ms,
        )


@dataclass(frozen=True, slots=True)
class Candidate:
    """A profile paired with its per-requirement eligibility verdict."""

    profile: ModelProfile
    eligible: bool
    #: Ordered list of the gates this profile FAILED (empty ⇒ eligible).
    reject_reasons: tuple[str, ...]
    est_cost_usd: float
    #: True when a required capability could not be *confirmed* because the model
    #: has no capability tags in the registry (unknown ≠ incapable). Such a model
    #: stays eligible but ranks below a model that explicitly declares the need.
    low_confidence: bool = False

    @property
    def reason(self) -> str:
        if self.eligible:
            return "eligible (capability unconfirmed)" if self.low_confidence else "eligible"
        return "; ".join(self.reject_reasons)


@dataclass(frozen=True, slots=True)
class Selection:
    """The chosen route (or none) plus the full audit trail behind the choice."""

    chosen: str | None
    profile: ModelProfile | None
    is_fallback: bool
    rationale: str
    est_cost_usd: float
    quality: float | None
    median_latency_ms: int | None
    #: Every candidate considered, in the order evaluated (eligible + rejected).
    considered: tuple[Candidate, ...] = field(default_factory=tuple)

    @property
    def found(self) -> bool:
        return self.chosen is not None


# --------------------------------------------------------------------------- #
# Admission delegation — route_policy owns the policy filters.                  #
# --------------------------------------------------------------------------- #


def _profile_to_route(profile: ModelProfile) -> ServingRoute:
    """Reconstruct the :class:`ServingRoute` fields route_policy admits on.

    ``ModelProfile`` is the fully-joined decision surface; it already carries
    every field :func:`~lab.platform.route_policy.resolve_route` inspects
    (``enabled``, ``tier``, ``certified``, per-token cost). Rebuilding a route
    lets model_select call the REAL resolver instead of re-deriving the filters,
    even in the pure core where callers pass hand-built profiles with no catalog.
    ``layer`` / ``api_base`` / ``backend_model`` are irrelevant to admission, so
    they are filled with a faithful placeholder.
    """
    layer: Layer = "local" if profile.is_local else ("frontier" if profile.tier == 2 else "cloud")
    return ServingRoute(
        model_name=profile.model_id,
        engine=cast(Engine, profile.engine),
        layer=layer,
        tier=cast(Tier, profile.tier),
        certified=profile.certified,
        enabled=profile.enabled,
        api_base="",
        backend_model="",
        input_cost_per_token=profile.input_cost_per_token,
        output_cost_per_token=profile.output_cost_per_token,
    )


def _synthetic_catalog(profiles: Sequence[ModelProfile]) -> ServingCatalog:
    """A one-off in-memory catalog over the candidate profiles for the resolver."""
    routes = {p.model_id: _profile_to_route(p) for p in profiles}
    return ServingCatalog(routes=routes, source_path=Path("<model_select:synthetic>"), fallbacks={})


def _policy_for(reqs: TaskRequirements) -> RoutePolicy:
    """Map a task's declarative constraints onto a route_policy :class:`RoutePolicy`.

    ``require_certified`` and ``cost_cap_usd`` are the two constraints route_policy
    also owns; they move wholesale onto the policy so route_policy — not this
    module — enforces them. ``max_output_tokens`` feeds route_policy's max-call
    cost estimate. ``local_first`` is deliberately NOT mapped to ``local_only``:
    it is a ranking *preference* (cloud stays eligible as a fallback), whereas
    route_policy's ``local_only`` is a hard privacy floor — a different thing.
    """
    return RoutePolicy(
        require_certified=reqs.require_certified,
        max_cost_usd=reqs.cost_cap_usd,
        max_output_tokens=reqs.est_output_tokens,
    )


def _policy_reject_reason(
    model_id: str,
    *,
    catalog: ServingCatalog,
    policy: RoutePolicy,
    context: WorkloadContext,
) -> str | None:
    """Ask route_policy whether this route is admissible; ``None`` == admitted.

    This is the consolidation seam: every disabled / local-only / tier-ceiling /
    certified / frontier / cost-ceiling filter now comes from a single
    :func:`~lab.platform.route_policy.resolve_route` call, not a re-implementation
    here. route_policy is fail-closed and raises on the FIRST violation, so at
    most one policy reason is reported (matching its live-dispatch behaviour).
    """
    try:
        resolve_route(requested_model=model_id, context=context, policy=policy, catalog=catalog)
    except RoutePolicyViolation as exc:
        return _POLICY_REASON.get(exc.code, str(exc))
    except ServingCatalogError:
        return _POLICY_REASON["unknown_alias"]
    return None


def _evaluate_candidate(
    profile: ModelProfile, reqs: TaskRequirements, *, policy_reason: str | None
) -> Candidate:
    """Combine the delegated policy verdict with model_select's ADDITIVE gates.

    ``policy_reason`` is route_policy's verdict for this route (``None`` when
    admitted). On top of it this function applies only the gates route_policy has
    no concept of — capability match, context-window floor, measured-quality
    floor, latency budget — plus the cost ESTIMATE used for ranking.

    Fail-closed applies ONLY when a real bar is set: a ``min_quality``/
    ``latency_budget_ms`` of ``None`` or ``<= 0`` is *no bar*, so an unmeasured
    model is not excluded (the box has verified quality for ~1 model and latency
    for few — gating unmeasured out would reject nearly everything). Capabilities
    match on canonicalised tokens; a model with NO registry tags is treated as
    *unknown, not incapable* — it stays eligible but is flagged low-confidence.
    """
    reasons: list[str] = []
    # Cost is still ESTIMATED here (prompt + output) for RANKING; the cost-ceiling
    # GATE is delegated to route_policy (which reserves the output-dominated
    # max-call cost per ADR-026) and arrives via ``policy_reason``.
    cost = profile.est_cost_usd(
        prompt_tokens=reqs.est_prompt_tokens, output_tokens=reqs.est_output_tokens
    )

    if policy_reason is not None:
        reasons.append(policy_reason)

    low_confidence = False
    req_caps = canonical_capabilities(reqs.capabilities)
    if req_caps:
        model_caps = canonical_capabilities(profile.capabilities)
        if not model_caps:
            # Untagged in the registry: unknown ≠ incapable — do not exclude, but
            # rank below models that explicitly declare the capability.
            low_confidence = True
        else:
            missing = req_caps - model_caps
            if missing:
                reasons.append(f"missing capabilities {sorted(missing)}")

    if reqs.min_context_tokens is not None and reqs.min_context_tokens > 0:
        if profile.context_max is None:
            reasons.append(f"context window unknown (need >= {reqs.min_context_tokens})")
        elif profile.context_max < reqs.min_context_tokens:
            reasons.append(f"context {profile.context_max} < required {reqs.min_context_tokens}")

    # Only a POSITIVE quality bar gates; 0.0 / None mean "no quality bar".
    if reqs.min_quality is not None and reqs.min_quality > 0:
        if profile.quality is None:
            reasons.append(f"no verified quality measurement (need >= {reqs.min_quality:.2f})")
        elif profile.quality < reqs.min_quality:
            reasons.append(f"quality {profile.quality:.2f} < required {reqs.min_quality:.2f}")

    # Only a POSITIVE latency budget gates; 0 / None mean "no latency budget".
    if reqs.latency_budget_ms is not None and reqs.latency_budget_ms > 0:
        if profile.median_latency_ms is None:
            reasons.append(f"no measured latency (budget {reqs.latency_budget_ms} ms)")
        elif profile.median_latency_ms > reqs.latency_budget_ms:
            reasons.append(
                f"latency {profile.median_latency_ms} ms > budget {reqs.latency_budget_ms} ms"
            )

    return Candidate(
        profile=profile,
        eligible=not reasons,
        reject_reasons=tuple(reasons),
        est_cost_usd=cost,
        low_confidence=low_confidence,
    )


def _rank_key(candidate: Candidate) -> tuple[float, int, float, float, str]:
    """Lexicographic ranking within a chosen pool: cheapest-that-meets-the-bar.

    1. cost ascending — the primary objective (all in the pool already clear
       every gate, so this picks the cheapest that meets the bar);
    2. confidence — a model that explicitly declares the required capability
       beats an untagged (low-confidence) one at the same cost;
    3. measured quality descending — break remaining ties toward the better model
       (all local routes cost $0, so this is what actually orders them);
    4. measured latency ascending — then the faster route;
    5. model id — a stable, deterministic final tiebreak.
    """
    p = candidate.profile
    quality = p.quality if p.quality is not None else -1.0
    latency = float(p.median_latency_ms) if p.median_latency_ms is not None else float("inf")
    return (candidate.est_cost_usd, int(candidate.low_confidence), -quality, latency, p.model_id)


def select_model(reqs: TaskRequirements, profiles: Sequence[ModelProfile]) -> Selection:
    """Choose the cheapest route that clears every gate, local-first (pure core).

    Partitioning: with ``local_first`` (the default), local routes are chosen
    whenever at least one local route is eligible; only if the local pool is
    empty does the selector fall back to the cloud pool (``is_fallback=True``).
    With ``local_first=False`` local and cloud compete in one pool (local still
    tends to win, being $0). Within the chosen pool, :func:`_rank_key` orders by
    cost, then measured quality, then latency.

    Returns a :class:`Selection` with ``chosen=None`` when nothing is eligible;
    the ``considered`` trail always lists every candidate with its reject reason.

    Admission (disabled / local-only / tier / certified / frontier / cost) is
    delegated to :mod:`lab.platform.route_policy` via a single resolver call per
    candidate; only the additive gates + ranking live here.
    """
    catalog = _synthetic_catalog(profiles)
    policy = _policy_for(reqs)
    context = WorkloadContext(actor=_SELECT_ACTOR)
    considered = tuple(
        _evaluate_candidate(
            p,
            reqs,
            policy_reason=_policy_reject_reason(
                p.model_id, catalog=catalog, policy=policy, context=context
            ),
        )
        for p in profiles
    )
    eligible = [c for c in considered if c.eligible]
    local_pool = [c for c in eligible if c.profile.is_local]
    cloud_pool = [c for c in eligible if not c.profile.is_local]

    is_fallback = False
    if reqs.local_first:
        if local_pool:
            pool = local_pool
        else:
            pool = cloud_pool
            is_fallback = bool(cloud_pool)
    else:
        pool = eligible

    if not pool:
        n_rejected = len(considered)
        top = sorted(considered, key=lambda c: len(c.reject_reasons))[:3]
        detail = "; ".join(f"{c.profile.model_id}: {c.reason}" for c in top)
        rationale = (
            f"no eligible route among {n_rejected} candidate(s). Closest misses — {detail}"
            if detail
            else "no candidate routes were supplied"
        )
        return Selection(
            chosen=None,
            profile=None,
            is_fallback=False,
            rationale=rationale,
            est_cost_usd=0.0,
            quality=None,
            median_latency_ms=None,
            considered=considered,
        )

    best = min(pool, key=_rank_key)
    p = best.profile
    locality = "local" if p.is_local else "cloud"
    fallback_note = " (cloud FALLBACK — no local route met the bar)" if is_fallback else ""
    quality_note = f"quality {p.quality:.2f}" if p.quality is not None else "quality unmeasured"
    latency_note = (
        f"{p.median_latency_ms} ms" if p.median_latency_ms is not None else "latency unmeasured"
    )
    confidence_note = (
        "; capability UNCONFIRMED (untagged in registry — unknown, not incapable)"
        if best.low_confidence
        else ""
    )
    rationale = (
        f"chose {locality} route {p.model_id!r}{fallback_note}: cheapest of "
        f"{len(pool)} eligible route(s) at ~${best.est_cost_usd:.6f}/call "
        f"(tier {p.tier}, {p.engine}, {quality_note}, {latency_note}){confidence_note}"
    )
    return Selection(
        chosen=p.model_id,
        profile=p,
        is_fallback=is_fallback,
        rationale=rationale,
        est_cost_usd=best.est_cost_usd,
        quality=p.quality,
        median_latency_ms=p.median_latency_ms,
        considered=considered,
    )


# --------------------------------------------------------------------------- #
# Live assembly — join the catalog with the registry + eval history.          #
# These do DB I/O; the pure core above stays testable without them.           #
# --------------------------------------------------------------------------- #


def load_registry_metadata() -> dict[str, dict[str, object]]:
    """``litellm_id -> {capabilities, context_max, vram_gb}`` from the registry.

    Reads the ``models`` table (the source of truth for model *properties*).
    Retired models are excluded.
    """
    import psycopg

    from lab.core.settings import get_settings

    sql = """
        SELECT litellm_id, capabilities, context_max, vram_gb
        FROM models
        WHERE retired_at IS NULL
    """
    out: dict[str, dict[str, object]] = {}
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(sql)
        for litellm_id, caps, context_max, vram_gb in cur.fetchall():
            out[str(litellm_id)] = {
                "capabilities": frozenset(caps or ()),
                "context_max": int(context_max) if context_max is not None else None,
                "vram_gb": float(vram_gb) if vram_gb is not None else None,
            }
    return out


def load_quality_signal(suite: str = QUALITY_SUITE) -> dict[str, float]:
    """``litellm_id -> verified pass rate`` on ``suite`` (default BFCL-v3-ast).

    Verified-only (``trust_level='verified'``) — the same discipline the ADR-009
    scoreboard applies. This is a single-axis ranking/gate signal; the scoreboard
    remains the fuller multi-axis deployable gate. Narrow query kept here rather
    than importing ``lab.analyze`` (that lives in ``lab.sweep``, above this layer
    in the ADR-017 DAG).
    """
    import psycopg

    from lab.core.settings import get_settings

    sql = """
        SELECT m.litellm_id,
               AVG(CASE WHEN er.passed THEN 1.0 ELSE 0.0 END) AS pass_rate
        FROM eval_results er
        JOIN experiment_runs r ON r.run_id = er.run_id
        JOIN models m          ON m.model_id = r.model_id
        JOIN tasks t           ON t.task_id = r.task_id
        WHERE r.trust_level = 'verified' AND t.suite = %s
        GROUP BY m.litellm_id
    """
    out: dict[str, float] = {}
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(sql, (suite,))
        for litellm_id, pass_rate in cur.fetchall():
            if pass_rate is not None:
                out[str(litellm_id)] = float(pass_rate)
    return out


def load_latency_signal() -> dict[str, int]:
    """``litellm_id -> median measured latency (ms)`` from ``experiment_runs``.

    Uses the DB's ``percentile_cont(0.5)`` over non-null ``latency_ms`` for
    completed runs — the honest, measured latency signal (no fabricated numbers).
    """
    import psycopg

    from lab.core.settings import get_settings

    sql = """
        SELECT m.litellm_id,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY r.latency_ms) AS p50
        FROM experiment_runs r
        JOIN models m ON m.model_id = r.model_id
        WHERE r.latency_ms IS NOT NULL AND r.status = 'done'
        GROUP BY m.litellm_id
    """
    out: dict[str, int] = {}
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(sql)
        for litellm_id, p50 in cur.fetchall():
            if p50 is not None:
                out[str(litellm_id)] = round(float(p50))
    return out


def build_profiles(
    catalog: ServingCatalog,
    *,
    registry: Mapping[str, Mapping[str, object]],
    quality: Mapping[str, float] | None = None,
    latency: Mapping[str, int] | None = None,
) -> list[ModelProfile]:
    """Join the live catalog's routes with registry + eval signals into profiles.

    Every *enabled* route in the catalog becomes a profile. Registry / quality /
    latency signals are looked up by ``litellm_id``; absent signals stay ``None``
    so the selector's fail-closed gates handle them.
    """
    quality = quality or {}
    latency = latency or {}
    profiles: list[ModelProfile] = []
    for name, route in catalog.routes.items():
        if not route.enabled:
            continue
        meta = registry.get(name, {})
        caps = meta.get("capabilities", frozenset())
        profiles.append(
            ModelProfile.from_route(
                route,
                capabilities=caps if isinstance(caps, Iterable) else (),
                context_max=_as_int(meta.get("context_max")),
                vram_gb=_as_float(meta.get("vram_gb")),
                quality=quality.get(name),
                median_latency_ms=latency.get(name),
            )
        )
    return profiles


def select_from_live(reqs: TaskRequirements) -> Selection:
    """Assemble profiles from the live catalog + DB and run :func:`select_model`.

    The one-call entry point a Bundle / body invokes at dispatch time.
    """
    catalog = get_serving_catalog()
    profiles = build_profiles(
        catalog,
        registry=load_registry_metadata(),
        quality=load_quality_signal(),
        latency=load_latency_signal(),
    )
    return select_model(reqs, profiles)


def _as_int(value: object) -> int | None:
    return int(value) if isinstance(value, (int, float)) else None


def _as_float(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None
