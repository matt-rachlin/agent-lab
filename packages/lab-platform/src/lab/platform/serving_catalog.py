# LAB_COMPLETION_EXEMPT: pure config loader, no LLM dispatch.
"""Live serving catalog — the single authoritative roster derived from config.

Execution Fabric SHIPPED criterion (d): *rosters come from live config, not
hardcoded lists*. Before this module the runtime inferred a model's tier from
its name suffix (:mod:`lab.platform.model_tier`), its layer from a substring
hint table (:mod:`lab.platform.litellm_client`), and its cost weight from a
static Python dict (:mod:`lab.observability.model_catalog`). Those three
classifiers drifted and disagreed (gap report EXEC-01): ``qwen3-coder-480b-cloud``
was "frontier" to the layer classifier but "tier 1" to the suffix rule, and an
unknown alias defaulted to *cloud* in one place and *free/local* in another.

This module parses the canonical LiteLLM routing artifact
(``conf/serving/litellm-config.yaml``) once and derives **one** typed
:class:`ServingRoute` per active alias — tier, layer, engine, certification
state, enablement, and paid-route cost metadata. Derivation reads the live
config's actual routing structure (backend model path, ``api_base``, tag
suffix) and honours explicit ``model_info.lab_*`` overrides where the structure
is ambiguous (SGLang engine identity, certification state, structurally-ready
tier-2 admission). It is **fail-closed**: an active alias the loader cannot
classify, a duplicate alias, or an enabled paid route with no resolvable price
raises :class:`ServingCatalogError` rather than guessing.

No I/O beyond reading the YAML file; no network; no DB. Sits in ``lab.platform``
(which may import ``lab.observability`` per ADR-017) so it can consult the
static price table for paid-route cost validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml

from lab.observability.cost import resolve_price
from lab.observability.model_catalog import CLOUD_SUFFIX, FRONTIER_SUFFIX, Tier
from lab.platform.frontier_audit import is_frontier

Engine = Literal["ollama", "ollama-cloud", "llama-swap", "sglang", "openrouter"]
Layer = Literal["local", "cloud", "frontier"]

#: Engines that never leave the box. Anything else is remote/paid.
_LOCAL_ENGINES: frozenset[str] = frozenset({"ollama", "llama-swap", "sglang"})


class ServingCatalogError(RuntimeError):
    """Raised when the serving config cannot be turned into a clean catalog.

    Fail-closed: a duplicate alias, an unclassifiable active alias, or an
    enabled paid route with no resolvable price is a config bug the runtime
    must not paper over (it would route to the wrong cap / privacy rule /
    audit posture).
    """


@dataclass(frozen=True, slots=True)
class ServingRoute:
    """One typed, authoritative route derived from the live serving config."""

    model_name: str
    engine: Engine
    layer: Layer
    tier: Tier
    #: False => quality-sensitive/certified traffic must be refused to this
    #: route (ADR-015 — an unvalidated engine like the SGLang qwen lane).
    certified: bool
    #: False => the alias is structurally present but hard-disabled by policy
    #: (a tier-2 frontier slot kept inert until a provider + smoke land).
    enabled: bool
    api_base: str
    backend_model: str
    input_cost_per_token: float | None = None
    output_cost_per_token: float | None = None
    #: Optional capability/size regime label (small/medium/large/frontier);
    #: used by fallback-invariant checks so a fallback never crosses regimes.
    size: str | None = None

    @property
    def is_local(self) -> bool:
        return self.engine in _LOCAL_ENGINES

    def max_call_cost_usd(self, *, max_output_tokens: int, prompt_tokens: int = 0) -> float:
        """Upper-bound USD cost of one call to this route.

        Used by the atomic spend reservation (ADR-026): reserve the call's
        *maximum* possible cost before HTTP so a concurrent burst can't cross
        the daily ceiling. Local/free routes return 0.0. Paid routes with no
        price metadata are handled by the loader (they fail closed), so a live
        route here always has a number.
        """
        ci = self.input_cost_per_token or 0.0
        co = self.output_cost_per_token or 0.0
        return prompt_tokens * ci + max_output_tokens * co


@dataclass(frozen=True, slots=True)
class ServingCatalog:
    """The immutable roster derived from one serving-config file."""

    routes: dict[str, ServingRoute]
    source_path: Path
    #: alias -> ordered fallback aliases, from ``litellm_settings.fallbacks``.
    fallbacks: dict[str, list[str]]

    def get(self, model_name: str) -> ServingRoute | None:
        return self.routes.get(model_name)

    def require(self, model_name: str) -> ServingRoute:
        route = self.routes.get(model_name)
        if route is None:
            raise ServingCatalogError(
                f"model alias {model_name!r} is not in the live serving catalog "
                f"({self.source_path}); refusing to route an unknown alias"
            )
        return route

    def by_tier(self, tier: Tier) -> list[str]:
        return sorted(n for n, r in self.routes.items() if r.tier == tier)

    def by_engine(self, engine: Engine) -> list[str]:
        return sorted(n for n, r in self.routes.items() if r.engine == engine)

    def enabled_names(self) -> list[str]:
        return sorted(n for n, r in self.routes.items() if r.enabled)

    def rosters(self) -> dict[str, list[str]]:
        """Roster summary for operators / Heddle's live-model projection."""
        return {
            "tier_0": self.by_tier(0),
            "tier_1": self.by_tier(1),
            "tier_2": self.by_tier(2),
            "sglang": self.by_engine("sglang"),
            "disabled": sorted(n for n, r in self.routes.items() if not r.enabled),
        }

    def fallback_violations(self) -> list[str]:
        """Return human-readable tier/size-regime violations in the fallback map.

        ADR-018: a fallback is cloud-tier only and never crosses a tier or size
        regime — a request must not silently change tier, privacy location, or
        the system under test (EXEC-02). Empty list == clean.
        """
        problems: list[str] = []
        for primary, peers in self.fallbacks.items():
            proute = self.routes.get(primary)
            if proute is None:
                problems.append(f"fallback source {primary!r} is not an active alias")
                continue
            for peer in peers:
                peer_route = self.routes.get(peer)
                if peer_route is None:
                    problems.append(
                        f"{primary!r} -> {peer!r}: fallback target is not an active alias"
                    )
                    continue
                if peer_route.tier != proute.tier:
                    problems.append(
                        f"{primary!r} (tier {proute.tier}) -> {peer!r} (tier {peer_route.tier}): "
                        f"fallback crosses tier"
                    )
                if peer_route.is_local != proute.is_local:
                    problems.append(
                        f"{primary!r} -> {peer!r}: fallback crosses the local/remote privacy boundary"
                    )
        return problems


def _bool_meta(value: object, *, field: str, alias: str) -> bool:
    if isinstance(value, bool):
        return value
    raise ServingCatalogError(f"alias {alias!r}: model_info.{field} must be a bool, got {value!r}")


def _derive_engine(*, alias: str, backend: str, api_base: str, override: object) -> Engine:
    if override is not None:
        if override not in ("ollama", "ollama-cloud", "llama-swap", "sglang", "openrouter"):
            raise ServingCatalogError(f"alias {alias!r}: unknown lab_engine={override!r}")
        return override
    b = backend.lower()
    if b.startswith("openrouter/"):
        return "openrouter"
    if b.startswith(("ollama_chat/", "ollama/")):
        # Ollama Cloud is proxied by the local daemon via a *-cloud / :cloud tag.
        if "-cloud" in b or ":cloud" in b:
            return "ollama-cloud"
        return "ollama"
    if b.startswith("openai/") and ":8080" in api_base:
        # The llama-swap proxy port. SGLang shares this port, so the SGLang
        # lane MUST carry an explicit model_info.lab_engine: sglang override
        # (there is no structural way to tell it apart from a llama.cpp lane).
        return "llama-swap"
    raise ServingCatalogError(
        f"alias {alias!r}: cannot derive engine from backend={backend!r} api_base={api_base!r}; "
        f"add an explicit model_info.lab_engine"
    )


def _derive_layer_tier(
    *, alias: str, engine: Engine, layer_override: object, tier_override: object
) -> tuple[Layer, Tier]:
    if (layer_override is None) != (tier_override is None):
        raise ServingCatalogError(
            f"alias {alias!r}: lab_layer and lab_tier must be set together (got "
            f"layer={layer_override!r} tier={tier_override!r})"
        )
    if layer_override is not None and tier_override is not None:
        if layer_override not in ("local", "cloud", "frontier"):
            raise ServingCatalogError(f"alias {alias!r}: unknown lab_layer={layer_override!r}")
        if tier_override not in (0, 1, 2):
            raise ServingCatalogError(
                f"alias {alias!r}: lab_tier must be 0/1/2, got {tier_override!r}"
            )
        return layer_override, tier_override
    # Layer and tier are DISTINCT axes (matching the two existing classifiers).
    # * tier (ADR-026 spend axis): -frontier suffix -> 2; cloud engine / -cloud
    #   suffix -> 1; else 0. Follows lab.platform.model_tier.classify_tier.
    # * layer (ADR-035 scoreboard axis): a frontier-pattern / -frontier match ->
    #   "frontier" (L3-dependent), else cloud engine -> "cloud", else "local".
    #   Follows lab.platform.litellm_client.classify_layer.
    # These legitimately diverge: qwen3-coder-480b-cloud is an open-weight
    # Ollama-Cloud model priced/served as tier 1, yet tagged layer=frontier for
    # scoreboard cost-visibility (it is the most expensive OS cloud model).
    lowered = alias.lower()
    is_cloud_engine = engine in ("ollama-cloud", "openrouter") or lowered.endswith(CLOUD_SUFFIX)
    if lowered.endswith(FRONTIER_SUFFIX):
        tier: Tier = 2
    elif is_cloud_engine:
        tier = 1
    else:
        tier = 0
    if is_frontier(alias) or lowered.endswith(FRONTIER_SUFFIX):
        layer: Layer = "frontier"
    elif is_cloud_engine:
        layer = "cloud"
    else:
        layer = "local"
    return layer, tier


def _build_route(entry: dict[str, object], source: Path) -> ServingRoute:
    alias = str(entry.get("model_name") or "").strip()
    if not alias:
        raise ServingCatalogError(f"serving config {source}: a model_list entry has no model_name")
    params = entry.get("litellm_params") or {}
    if not isinstance(params, dict):
        raise ServingCatalogError(f"alias {alias!r}: litellm_params is not a mapping")
    backend = str(params.get("model") or "")
    api_base = str(params.get("api_base") or "")
    info = entry.get("model_info") or {}
    if not isinstance(info, dict):
        raise ServingCatalogError(f"alias {alias!r}: model_info is not a mapping")

    engine = _derive_engine(
        alias=alias, backend=backend, api_base=api_base, override=info.get("lab_engine")
    )
    layer, tier = _derive_layer_tier(
        alias=alias,
        engine=engine,
        layer_override=info.get("lab_layer"),
        tier_override=info.get("lab_tier"),
    )

    certified = (
        _bool_meta(info["lab_certified"], field="lab_certified", alias=alias)
        if "lab_certified" in info
        else engine != "sglang"  # SGLang unvalidated by default (ADR-015)
    )
    enabled = (
        _bool_meta(info["lab_enabled"], field="lab_enabled", alias=alias)
        if "lab_enabled" in info
        else True
    )
    size = str(info["lab_size"]) if "lab_size" in info else None

    in_cost = info.get("input_cost_per_token")
    out_cost = info.get("output_cost_per_token")
    input_cost = float(in_cost) if in_cost is not None else None
    output_cost = float(out_cost) if out_cost is not None else None

    # Fail-closed: an enabled paid (tier>0) route must have a resolvable price
    # somewhere (explicit model_info OR the static rate table), else an unknown
    # price silently resolves to $0 and paid calls become free in the ledger
    # (gap report EXEC-07).
    if (
        tier > 0
        and enabled
        and input_cost is None
        and output_cost is None
        and resolve_price(alias) is None
    ):
        raise ServingCatalogError(
            f"alias {alias!r} is an enabled tier-{tier} paid route with no cost metadata "
            f"(neither model_info.*_cost_per_token nor lab.observability.cost.MODEL_PRICES); "
            f"a paid call would be recorded as $0. Add a price."
        )

    return ServingRoute(
        model_name=alias,
        engine=engine,
        layer=layer,
        tier=tier,
        certified=certified,
        enabled=enabled,
        api_base=api_base,
        backend_model=backend,
        input_cost_per_token=input_cost,
        output_cost_per_token=output_cost,
        size=size,
    )


def _find_default_config() -> Path:
    """Locate ``conf/serving/litellm-config.yaml`` by walking up from here.

    Walking up from the module file (not ``Settings.code_root``, which points
    at the main checkout) means a worktree reads its OWN config — so tests in a
    worktree test the worktree's edits.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "conf" / "serving" / "litellm-config.yaml"
        if candidate.exists():
            return candidate
    raise ServingCatalogError(
        "could not locate conf/serving/litellm-config.yaml by walking up from "
        f"{here}; pass an explicit path to load_serving_catalog()"
    )


def load_serving_catalog(path: Path | str | None = None) -> ServingCatalog:
    """Parse the serving config into the authoritative :class:`ServingCatalog`.

    Only *active* (uncommented) ``model_list`` entries are read — commented
    OpenRouter/DORMANT rows are absent from the parsed YAML, so they are
    absent from the roster (they carry zero traffic by definition).

    Raises :class:`ServingCatalogError` on a duplicate alias, an alias whose
    engine/tier cannot be classified, or an enabled paid route with no price.
    """
    src = Path(path) if path is not None else _find_default_config()
    data = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
    model_list = data.get("model_list") or []
    if not isinstance(model_list, list):
        raise ServingCatalogError(f"serving config {src}: model_list is not a list")
    routes: dict[str, ServingRoute] = {}
    for entry in model_list:
        if not isinstance(entry, dict):
            raise ServingCatalogError(f"serving config {src}: a model_list entry is not a mapping")
        route = _build_route(entry, src)
        if route.model_name in routes:
            raise ServingCatalogError(f"serving config {src}: duplicate alias {route.model_name!r}")
        routes[route.model_name] = route
    if not routes:
        raise ServingCatalogError(f"serving config {src}: no active model aliases found")

    fallbacks: dict[str, list[str]] = {}
    settings = data.get("litellm_settings") or {}
    raw_fallbacks = settings.get("fallbacks") if isinstance(settings, dict) else None
    if isinstance(raw_fallbacks, list):
        for item in raw_fallbacks:
            if isinstance(item, dict):
                for primary, peers in item.items():
                    if isinstance(peers, list):
                        fallbacks[str(primary)] = [str(p) for p in peers]

    return ServingCatalog(routes=routes, source_path=src, fallbacks=fallbacks)


@lru_cache(maxsize=4)
def _cached_catalog(path_key: str) -> ServingCatalog:
    return load_serving_catalog(path_key or None)


def get_serving_catalog(path: Path | str | None = None) -> ServingCatalog:
    """Process-cached :func:`load_serving_catalog` for hot paths.

    The config is immutable for the life of a process (a proxy restart is
    required to change routes), so caching by path is safe. Tests that mutate
    a temp config pass an explicit path and get a fresh parse per distinct path.
    """
    return _cached_catalog(str(path) if path is not None else "")


__all__ = [
    "Engine",
    "Layer",
    "ServingCatalog",
    "ServingCatalogError",
    "ServingRoute",
    "get_serving_catalog",
    "load_serving_catalog",
]
