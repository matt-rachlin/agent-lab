"""ADR-026 control 2: classify a `model_litellm_id` into a tier.

Used by the sweep runner's `_call_litellm` shim BEFORE invoking the spend
authority check. The classifier is intentionally **conservative** — anything
it can't recognize falls to tier 0 so a misnamed model never silently spends
cloud money. The reverse failure mode (a cloud model misclassified as
tier 0) is much rarer because cloud models follow the lab's naming
convention.

Tier-classification rules:

- Suffix ``-cloud`` (case-insensitive) → tier **1** (open-weight cloud).
- Suffix ``-frontier`` → tier **2** (frontier; reserved, no model fills
  this slot yet — placeholder per ADR-026 §criteria-for-frontier).
- Explicit override in :data:`TIER_OVERRIDES` (rare; for models whose names
  don't match a suffix rule but route cloud).
- Else → tier **0** (local).

The suffix rules + override table now live in
:mod:`lab.observability.model_catalog` (the single source of truth shared with
the quota tracker's cost weights). ``TIER_OVERRIDES`` is re-exported here so
existing importers — and the runtime-override monkeypatch in tests — keep
working unchanged. Caller code uses :func:`classify_tier` only.
"""

from __future__ import annotations

from lab.observability.model_catalog import (
    CLOUD_SUFFIX,
    FRONTIER_SUFFIX,
    TIER_OVERRIDES,
    Tier,
)


def _catalog_tier(model_litellm_id: str) -> Tier | None:
    """Authoritative tier from the live serving catalog, or None.

    The serving catalog (parsed from ``conf/serving/litellm-config.yaml``) is
    the single source of truth (EXEC-01). We consult it first so an alias's
    tier comes from the same live config that routes it — not a name heuristic
    that can disagree. Fail-SOFT: any catalog error (broken/absent config)
    returns None and the suffix rules below take over, so tier classification
    never becomes a hard dependency on a parseable config.
    """
    try:
        from lab.platform.serving_catalog import get_serving_catalog

        route = get_serving_catalog().get(model_litellm_id)
    except Exception:  # pragma: no cover - fail-soft to suffix rules
        return None
    return route.tier if route is not None else None


def classify_tier(model_litellm_id: str) -> Tier:
    """Return the tier (0 / 1 / 2) for `model_litellm_id`.

    Resolution order (EXEC-01): explicit override → **live serving catalog**
    → name-suffix rules. The catalog is authoritative for any alias actually
    present in the serving config; the suffix rules remain the conservative
    fallback for off-config names.

    Conservative fallback: unknown / unmatched → tier 0. The cost of a
    tier-1 model misclassified as tier 0 is "the spend cap is not enforced
    on that call" — which is why the operator should add an override the
    moment they wire a new cloud model with a non-conventional name.
    """
    if not model_litellm_id:
        return 0
    if model_litellm_id in TIER_OVERRIDES:
        return TIER_OVERRIDES[model_litellm_id]
    catalog_tier = _catalog_tier(model_litellm_id)
    if catalog_tier is not None:
        return catalog_tier
    lowered = model_litellm_id.lower()
    if lowered.endswith(FRONTIER_SUFFIX):
        return 2
    if lowered.endswith(CLOUD_SUFFIX):
        return 1
    return 0


__all__ = ["TIER_OVERRIDES", "Tier", "classify_tier"]
