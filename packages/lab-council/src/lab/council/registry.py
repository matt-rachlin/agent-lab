"""Model-card registry: load, validate, and resolve (R1-R5).

The registry is a single hand-curated YAML file at
``conf/council/registry.yaml`` (design §3). It is loaded and pydantic-
validated at council startup; an invalid registry is a hard error
(``council models --validate``), never a silent partial load (R1).

Resolver policy (R4, design §3):

* ``advise`` / ``delegate`` -> the *cheapest* card whose ``routing_tags``
  contains ``tag`` and that passes the filters.
* ``critique`` -> the *strongest* card for the tag. Strength is ranked by
  a per-tag priority list (``TAG_STRENGTH_ORDER`` below), tie-broken by
  evidence recency (most-recent ``as_of`` wins).
* ``panel`` -> a *diverse* set (distinct providers/families) of size N
  (default 3), plus the synthesizer (OPEN-6, default ``kimi-k2.6``).

The ``baseline`` card is always available for scoring but is never routed
to (design §3): it represents "what the caller would have done alone".
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Provider = Literal["ollama-local", "ollama-cloud", "llama-swap", "openrouter", "anthropic"]
LatencyClass = Literal["fast", "medium", "slow"]

# Controlled routing vocabulary (R2). The registry file also declares its
# own ``routing_vocab``; the loaded value takes precedence, this is the
# fallback / documentation of the default set.
DEFAULT_ROUTING_VOCAB: tuple[str, ...] = (
    "orchestration",
    "bulk-code",
    "long-context",
    "math",
    "vision",
    "critique",
    "general",
    "cheap-local",
)

# Per-tag strength priority for ``critique`` resolution (R4). Cards earlier
# in a tag's list are considered stronger; ties fall through to evidence
# recency. Any card carrying the tag but not listed sorts last (still
# eligible, ranked only by recency). Documented here so routing is
# inspectable rather than "vibes-based".
#
# Only *active* cards appear here (R5a: the v1 admission set is kimi-k2.6 /
# glm-5.2 / deepseek-v4-pro, each an evidenced advantage over claude-baseline).
# The retired ``bulk-code`` / ``cheap-local`` lanes are intentionally absent —
# that work is Claude-native (Haiku/Sonnet subagents), out of council scope.
TAG_STRENGTH_ORDER: dict[str, tuple[str, ...]] = {
    "orchestration": ("kimi-k2.6",),
    "critique": ("kimi-k2.6", "deepseek-v4-pro", "glm-5.2"),
    "long-context": ("glm-5.2",),
    "math": ("deepseek-v4-pro",),
    "general": ("kimi-k2.6", "glm-5.2", "deepseek-v4-pro"),
}


class Strength(BaseModel):
    """A single benchmark-cited capability claim (R2, R3).

    Every field is required: a strength with no evidence fails validation
    (the guard against vibes-based routing).
    """

    model_config = ConfigDict(extra="forbid")

    claim: str = Field(min_length=1)
    benchmark: str = Field(min_length=1)
    score: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    as_of: date


class ModelCard(BaseModel):
    """A curated model card (R2). Validated against the routing vocab and
    the evidence requirement by :class:`Registry`."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    litellm_route: str | None = None
    # Optional Ollama tag for the headless Claude Code executor (R41, design
    # §10): the model the executor runs behind, e.g. ``kimi-k2.6:cloud``. Only
    # required for cards actually used for executor work — validation stays
    # tolerant (the resolver/engine never need it; the executor checks it).
    ollama_tag: str | None = None
    provider: Provider
    cost_per_mtok_in: float | None = None
    cost_per_mtok_out: float | None = None
    cost_is_estimate: bool = False
    context_window: int | None = None
    latency_class: LatencyClass | None = None
    routing_tags: list[str] = Field(default_factory=list)
    baseline: bool = False
    status: Literal["active", "retired"] = "active"
    strengths: list[Strength] = Field(default_factory=list)

    @property
    def is_routable(self) -> bool:
        """A card is routable if it is active and not the baseline row."""
        return not self.baseline and self.status == "active"

    @property
    def latest_evidence(self) -> date:
        """Most-recent ``as_of`` across strengths (min date if none)."""
        if not self.strengths:
            return date.min
        return max(s.as_of for s in self.strengths)

    @model_validator(mode="after")
    def _check_evidence_and_route(self) -> ModelCard:
        # R3: at least one strength, each fully evidenced (field presence is
        # enforced by Strength itself).
        if not self.strengths:
            raise ValueError(
                f"card {self.id!r} has no strengths (R3: >=1 evidenced strength required)"
            )
        # R2/R3: a non-baseline card must carry a litellm_route.
        if not self.baseline and not self.litellm_route:
            raise ValueError(f"card {self.id!r} is non-baseline but has no litellm_route (R2)")
        return self


class Registry(BaseModel):
    """The whole registry file (R1). ``routing_vocab`` gates card tags."""

    model_config = ConfigDict(extra="forbid")

    version: int = 1
    routing_vocab: list[str] = Field(default_factory=lambda: list(DEFAULT_ROUTING_VOCAB))
    panel_synthesizer: str = "kimi-k2.6"
    cards: list[ModelCard]

    @model_validator(mode="after")
    def _check_tags_and_ids(self) -> Registry:
        vocab = set(self.routing_vocab)
        seen: set[str] = set()
        for card in self.cards:
            if card.id in seen:
                raise ValueError(f"duplicate card id {card.id!r}")
            seen.add(card.id)
            unknown = set(card.routing_tags) - vocab
            if unknown:
                raise ValueError(
                    f"card {card.id!r} has routing_tags outside routing_vocab: {sorted(unknown)}"
                )
        if self.panel_synthesizer not in seen:
            raise ValueError(
                f"panel_synthesizer {self.panel_synthesizer!r} is not a registered card id"
            )
        return self

    # --- accessors ---

    def by_id(self, card_id: str) -> ModelCard | None:
        for card in self.cards:
            if card.id == card_id:
                return card
        return None

    def routable(self) -> list[ModelCard]:
        return [c for c in self.cards if c.is_routable]

    def for_tag(self, tag: str, *, include_baseline: bool = False) -> list[ModelCard]:
        out = [
            c for c in self.cards if tag in c.routing_tags and (include_baseline or c.is_routable)
        ]
        return out


class ResolveFilters(BaseModel):
    """Optional resolver filters (R4)."""

    model_config = ConfigDict(extra="forbid")

    max_cost_per_mtok_out: float | None = None
    min_context: int | None = None
    latency_class: LatencyClass | None = None

    def passes(self, card: ModelCard) -> bool:
        cost = card.cost_per_mtok_out
        if (
            self.max_cost_per_mtok_out is not None
            and cost is not None
            and cost > self.max_cost_per_mtok_out
        ):
            return False
        if self.min_context is not None and (
            card.context_window is None or card.context_window < self.min_context
        ):
            return False
        return not (self.latency_class is not None and card.latency_class != self.latency_class)


class RegistryError(RuntimeError):
    """Raised for load/validation failures (R1)."""


def load_registry(path: Path | str) -> Registry:
    """Load and validate the registry YAML. Raises :class:`RegistryError`
    on any parse or schema failure (R1 — never a silent partial load)."""
    p = Path(path)
    if not p.exists():
        raise RegistryError(f"registry file not found: {p}")
    try:
        raw = yaml.safe_load(p.read_text())
    except yaml.YAMLError as exc:
        raise RegistryError(f"registry YAML parse error: {exc}") from exc
    if not isinstance(raw, dict):
        raise RegistryError("registry root must be a mapping")
    try:
        return Registry.model_validate(raw)
    except ValidationError as exc:
        raise RegistryError(f"registry validation failed:\n{exc}") from exc


def default_registry_path() -> Path:
    """Locate ``conf/council/registry.yaml`` relative to the repo root.

    Resolution: ``COUNCIL_REGISTRY`` env override, else walk up from this
    module to find a ``conf/council/registry.yaml``.
    """
    import os

    env = os.environ.get("COUNCIL_REGISTRY")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "conf" / "council" / "registry.yaml"
        if candidate.exists():
            return candidate
    # Walk found nothing — fail loudly rather than hardcoding an absolute
    # /data/lab path (audit P3.1). A valid checkout always has
    # conf/council/registry.yaml above this module; otherwise set
    # COUNCIL_REGISTRY explicitly.
    raise RegistryError(
        "could not locate conf/council/registry.yaml relative to the "
        "lab.council package; set COUNCIL_REGISTRY to its absolute path"
    )


# --- resolver (R4) ---

Mode = Literal["advise", "critique", "panel", "delegate"]


def _cheapest(cards: list[ModelCard]) -> ModelCard | None:
    """Cheapest by output cost; None-cost (local, 0) sorts cheapest.

    Tie-break (load-bearing since v1): the three active cloud cards
    (kimi-k2.6, glm-5.2, deepseek-v4-pro) all carry the **same** $0.20/$0.80
    Ollama-cloud proxy estimate (F-026), so ``cost`` alone is a 3-way tie.
    We break it deterministically by (1) most-recent evidence ``as_of``, then
    (2) card ``id`` lexicographically — never insertion order — so the same
    ``(tag, mode)`` always resolves to the same card run-to-run.
    """

    def key(c: ModelCard) -> tuple[float, float, str]:
        cost = c.cost_per_mtok_out if c.cost_per_mtok_out is not None else float("inf")
        # negative ordinal of evidence date so more-recent sorts earlier
        return (cost, -c.latest_evidence.toordinal(), c.id)

    return min(cards, key=key) if cards else None


def _strongest(tag: str, cards: list[ModelCard]) -> ModelCard | None:
    """Strongest for ``tag`` per :data:`TAG_STRENGTH_ORDER`, tie-broken by
    evidence recency then id."""
    order = TAG_STRENGTH_ORDER.get(tag, ())

    def key(c: ModelCard) -> tuple[int, float, str]:
        rank = order.index(c.id) if c.id in order else len(order)
        return (rank, -c.latest_evidence.toordinal(), c.id)

    return min(cards, key=key) if cards else None


def _diverse(cards: list[ModelCard], n: int) -> list[ModelCard]:
    """Pick up to ``n`` cards maximizing provider/family diversity.

    Greedy: sort by strength-ish signal (recent evidence, then cheapest),
    then take cards preferring an unseen provider before repeating one.
    """
    ranked = sorted(
        cards,
        key=lambda c: (
            -c.latest_evidence.toordinal(),
            c.cost_per_mtok_out if c.cost_per_mtok_out is not None else float("inf"),
            c.id,
        ),
    )
    chosen: list[ModelCard] = []
    seen_providers: set[str] = set()
    # first pass: one per provider
    for c in ranked:
        if len(chosen) >= n:
            break
        if c.provider not in seen_providers:
            chosen.append(c)
            seen_providers.add(c.provider)
    # second pass: fill remaining slots regardless of provider
    if len(chosen) < n:
        for c in ranked:
            if len(chosen) >= n:
                break
            if c not in chosen:
                chosen.append(c)
    return chosen


def resolve(
    registry: Registry,
    *,
    tag: str,
    mode: Mode,
    filters: ResolveFilters | None = None,
    panel_n: int = 3,
) -> list[ModelCard]:
    """Resolve ``(tag, mode)`` to the routed model card(s) (R4).

    Returns the member cards (for ``panel`` the synthesizer is *not*
    included here — the engine looks it up via ``registry.panel_synthesizer``).
    Raises :class:`RegistryError` if nothing qualifies.
    """
    flt = filters or ResolveFilters()
    candidates = [c for c in registry.for_tag(tag) if flt.passes(c)]
    if not candidates:
        raise RegistryError(f"no routable card qualifies for tag {tag!r} (mode {mode})")

    if mode in ("advise", "delegate"):
        pick = _cheapest(candidates)
        return [pick] if pick else []
    if mode == "critique":
        pick = _strongest(tag, candidates)
        return [pick] if pick else []
    if mode == "panel":
        return _diverse(candidates, panel_n)
    raise RegistryError(f"unknown mode {mode!r}")
