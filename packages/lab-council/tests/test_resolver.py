"""Resolver policy tests: cheapest / strongest / diverse (R4, R5a).

Policy tests that depend on *cost* shape use a synthetic in-memory registry
(the live seed's three active cloud cards deliberately share one $0.20/$0.80
proxy cost, so cheapest-selection needs a purpose-built fixture rather than
coupling to the seed). Tag/strength/diversity tests run against the real seed.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from lab.council.registry import Registry, ResolveFilters, load_registry, resolve


def _strength(as_of: date = date(2026, 1, 1)) -> dict[str, Any]:
    return {
        "claim": "c",
        "benchmark": "b",
        "score": "s",
        "source_url": "https://example.com",
        "as_of": as_of,
    }


def _synthetic(cards: list[dict[str, Any]]) -> Registry:
    """Build a validated Registry in-memory from raw card dicts."""
    return Registry.model_validate(
        {
            "version": 1,
            "routing_vocab": ["general", "bulk-code", "cheap-local", "long-context"],
            "panel_synthesizer": cards[0]["id"],
            "cards": cards,
        }
    )


# --- cost-based policy on a synthetic registry -----------------------------


def test_advise_picks_cheapest() -> None:
    reg = _synthetic(
        [
            {
                "id": "cloud-a",
                "litellm_route": "cloud-a",
                "provider": "ollama-cloud",
                "cost_per_mtok_out": 0.80,
                "routing_tags": ["general"],
                "strengths": [_strength()],
            },
            {
                "id": "local-z",
                "litellm_route": "local-z",
                "provider": "ollama-local",
                "cost_per_mtok_out": 0.0,
                "routing_tags": ["general", "cheap-local"],
                "strengths": [_strength()],
            },
        ]
    )
    assert [c.id for c in resolve(reg, tag="general", mode="advise")] == ["local-z"]


def test_delegate_picks_cheapest() -> None:
    reg = _synthetic(
        [
            {
                "id": "cloud-a",
                "litellm_route": "cloud-a",
                "provider": "ollama-cloud",
                "cost_per_mtok_out": 0.80,
                "routing_tags": ["general"],
                "strengths": [_strength()],
            },
            {
                "id": "local-z",
                "litellm_route": "local-z",
                "provider": "ollama-local",
                "cost_per_mtok_out": 0.0,
                "routing_tags": ["general"],
                "strengths": [_strength()],
            },
        ]
    )
    assert resolve(reg, tag="general", mode="delegate")[0].id == "local-z"


def test_cheapest_tiebreak_is_deterministic() -> None:
    # Two cards, identical cost, identical evidence date -> id breaks the tie
    # (lexicographic, never insertion order).
    reg = _synthetic(
        [
            {
                "id": "zzz-card",
                "litellm_route": "zzz",
                "provider": "ollama-cloud",
                "cost_per_mtok_out": 0.80,
                "routing_tags": ["general"],
                "strengths": [_strength(date(2026, 6, 15))],
            },
            {
                "id": "aaa-card",
                "litellm_route": "aaa",
                "provider": "ollama-cloud",
                "cost_per_mtok_out": 0.80,
                "routing_tags": ["general"],
                "strengths": [_strength(date(2026, 6, 15))],
            },
        ]
    )
    assert resolve(reg, tag="general", mode="advise")[0].id == "aaa-card"


def test_cheapest_prefers_recent_evidence_over_id() -> None:
    # Same cost, different evidence date -> more-recent wins before id.
    reg = _synthetic(
        [
            {
                "id": "aaa-old",
                "litellm_route": "aaa",
                "provider": "ollama-cloud",
                "cost_per_mtok_out": 0.80,
                "routing_tags": ["general"],
                "strengths": [_strength(date(2025, 1, 1))],
            },
            {
                "id": "zzz-new",
                "litellm_route": "zzz",
                "provider": "ollama-cloud",
                "cost_per_mtok_out": 0.80,
                "routing_tags": ["general"],
                "strengths": [_strength(date(2026, 6, 15))],
            },
        ]
    )
    assert resolve(reg, tag="general", mode="advise")[0].id == "zzz-new"


def test_filter_max_cost_excludes_cloud() -> None:
    reg = _synthetic(
        [
            {
                "id": "cloud-a",
                "litellm_route": "cloud-a",
                "provider": "ollama-cloud",
                "cost_per_mtok_out": 0.80,
                "routing_tags": ["general"],
                "strengths": [_strength()],
            },
            {
                "id": "local-z",
                "litellm_route": "local-z",
                "provider": "ollama-local",
                "cost_per_mtok_out": 0.0,
                "routing_tags": ["general"],
                "strengths": [_strength()],
            },
        ]
    )
    picks = resolve(
        reg, tag="general", mode="advise", filters=ResolveFilters(max_cost_per_mtok_out=0.0)
    )
    assert picks[0].id == "local-z"


# --- tag / strength / diversity policy on the real seed --------------------


def test_advise_general_is_deterministic_on_seed(registry_path: Path) -> None:
    # All three active cloud cards share the $0.80 proxy cost; the tie-break
    # (evidence recency then id) resolves general/advise to deepseek-v4-pro.
    reg = load_registry(registry_path)
    picks = resolve(reg, tag="general", mode="advise")
    assert [c.id for c in picks] == ["deepseek-v4-pro"]


def test_math_routes_to_deepseek(registry_path: Path) -> None:
    reg = load_registry(registry_path)
    assert resolve(reg, tag="math", mode="critique")[0].id == "deepseek-v4-pro"


def test_critique_picks_strongest(registry_path: Path) -> None:
    reg = load_registry(registry_path)
    # critique priority list ranks kimi-k2.6 first
    picks = resolve(reg, tag="critique", mode="critique")
    assert picks[0].id == "kimi-k2.6"


def test_critique_long_context_strongest(registry_path: Path) -> None:
    reg = load_registry(registry_path)
    picks = resolve(reg, tag="long-context", mode="critique")
    assert picks[0].id == "glm-5.2"


def test_panel_is_diverse(registry_path: Path) -> None:
    reg = load_registry(registry_path)
    picks = resolve(reg, tag="general", mode="panel", panel_n=3)
    ids = [c.id for c in picks]
    # 3 distinct active families (kimi / glm / deepseek); baseline never routed
    assert len(ids) == 3
    assert set(ids) == {"kimi-k2.6", "glm-5.2", "deepseek-v4-pro"}
    assert "claude-baseline" not in ids


def test_panel_excludes_baseline_and_retired(registry_path: Path) -> None:
    reg = load_registry(registry_path)
    picks = resolve(reg, tag="general", mode="panel", panel_n=3)
    assert all(c.id != "claude-baseline" for c in picks)
    assert all(c.is_routable for c in picks)
    # retired qwen cards never appear
    assert all(not c.id.startswith("qwen3-coder") for c in picks)


def test_filter_min_context(registry_path: Path) -> None:
    reg = load_registry(registry_path)
    # only glm-5.2 has a 1M context among general cards
    picks = resolve(
        reg,
        tag="general",
        mode="advise",
        filters=ResolveFilters(min_context=500000),
    )
    assert picks[0].id == "glm-5.2"
